"""Real-Postgres tests. Skipped unless TEST_DATABASE_URL points at a throwaway database
(CI starts one; locally: docker run postgres:17). Every test starts from an empty schema."""
import copy
import os
import unittest
import unittest.mock

from engine import pipeline, run, sources
from tests import helpers

URL = os.environ.get("TEST_DATABASE_URL")


@unittest.skipUnless(URL, "TEST_DATABASE_URL not set")
class StoreTest(unittest.TestCase):
    def setUp(self):
        from engine import db
        from engine.store import PgStore
        self.db = db
        self.conn = db.connect(URL)
        self.conn.execute("drop schema public cascade; create schema public;")
        db.migrate(self.conn)
        self.store = PgStore(self.conn)

    def tearDown(self):
        self.conn.close()

    def count(self, table):
        return self.conn.execute(f"select count(*) from {table}").fetchone()[0]

    def test_migrate_is_idempotent(self):
        self.db.migrate(self.conn)
        self.assertEqual(self.count("schema_migrations"), len([f for f in os.listdir(self.db.MIGRATIONS) if f.endswith(".sql")]))

    def test_empty_database_means_first_run(self):
        self.assertIsNone(self.store.load_state())
        self.assertIsNone(self.store.load_seeded())

    def test_round_trip_matches_memory_store(self):
        """Two runs through Postgres must end in exactly the same state as the in-memory store."""
        from engine.store import MemoryStore
        state, seeded = helpers.scenario_state()
        mem = MemoryStore(copy.deepcopy(state), seeded)
        res = pipeline.decide(helpers.fixture_postings(), {}, None, None, "2026-11-01T12:00:00Z")
        # put the scenario state into Postgres via a commit
        res.writes, res.seeded_after, res.log_rows = state, seeded, []
        self.store.commit(self.store.start_run(helpers.NOW), res, helpers.NOW, finish={})
        self.assertEqual(self.store.load_state(), mem.load_state())

        for now in (helpers.LATER, "2026-12-05T18:30:00Z"):
            run.run(self.store, helpers.fixture_text, now=now, out_dir=self._tmp())
            run.run(mem, helpers.fixture_text, now=now, out_dir=self._tmp())
            self.assertEqual(self.store.load_state(), mem.load_state())
            self.assertEqual(self.store.load_seeded(), mem.load_seeded())
        self.assertEqual(self.count("detections"), len(mem.detections))
        self.assertGreater(self.count("detections"), 0)
        statuses = [r[0] for r in self.conn.execute("select status from runs order by id")]
        self.assertEqual(statuses, ["ok", "ok", "ok"])

    def _seed_scenario(self):
        state, seeded = helpers.scenario_state()
        res = pipeline.decide(helpers.fixture_postings(), {}, None, None, "2026-11-01T12:00:00Z")
        res.writes, res.seeded_after, res.log_rows = copy.deepcopy(state), seeded, []
        self.store.commit(self.store.start_run(helpers.NOW), res, helpers.NOW, finish={})
        return state, seeded

    def test_copy_of_seen_matches_the_database_and_is_used(self):
        """Runs with the copy end exactly where runs without it do, and later runs don't download seen."""
        from engine import statecache
        from engine.store import MemoryStore, PgStore
        state, seeded = self._seed_scenario()
        mem = MemoryStore(copy.deepcopy(state), seeded)
        path = os.path.join(self._tmp(), "state", "seen.json.gz")
        reads = []
        for now in (helpers.LATER, "2026-12-05T18:30:00Z", "2026-12-05T18:45:00Z"):
            store = PgStore(self.conn)
            real_rows = store._rows
            def counting_rows(keys=None, real_rows=real_rows):
                reads.append("all" if keys is None else len(keys))
                return real_rows(keys)
            store._rows = counting_rows
            run.run(store, helpers.fixture_text, now=now, out_dir=self._tmp(), cache_path=path)
            run.run(mem, helpers.fixture_text, now=now, out_dir=self._tmp())
            saved = statecache.load(path)
            fresh = PgStore(self.conn)
            self.assertEqual(saved["state"], fresh.load_state())          # copy == table, exactly
            self.assertEqual(saved["version"], fresh.version)
            self.assertEqual(fresh.load_state(), mem.load_state())        # same outcome as before
            self.assertEqual(store.read_from, "database" if now == helpers.LATER else "cache")
        self.assertEqual(reads.count("all"), 1)  # the whole table was read once, on the first run

    def test_out_of_date_copy_is_ignored(self):
        from engine import statecache
        from engine.store import PgStore
        self._seed_scenario()
        path = os.path.join(self._tmp(), "seen.json.gz")
        run.run(PgStore(self.conn), helpers.fixture_text, now=helpers.LATER, out_dir=self._tmp(), cache_path=path)
        key = next(iter(statecache.load(path)["state"]))
        self.conn.execute("update seen set title = 'Changed by hand' where url_key = %s", (key,))
        store = PgStore(self.conn)
        state = store.load_state(statecache.load(path))
        self.assertEqual(store.read_from, "database")
        self.assertEqual(state[key]["title"], "Changed by hand")

    def test_copy_is_dropped_if_seen_changes_during_a_run(self):
        from engine import statecache
        from engine.store import PgStore
        self._seed_scenario()
        path = os.path.join(self._tmp(), "seen.json.gz")
        run.run(PgStore(self.conn), helpers.fixture_text, now=helpers.LATER, out_dir=self._tmp(), cache_path=path)
        store = PgStore(self.conn)
        real_load = store.load_state
        def load_then_someone_else_writes(cache=None):
            out = real_load(cache)
            other = self.db.connect(URL)
            other.execute("update seen set title = title || '!' where url_key = (select min(url_key) from seen)")
            other.close()
            return out
        store.load_state = load_then_someone_else_writes
        run.run(store, helpers.fixture_text, now="2026-12-05T18:30:00Z", out_dir=self._tmp(), cache_path=path)
        self.assertIsNone(store.cache_after)
        self.assertIsNone(statecache.load(path)["version"])  # the seen copy is marked untrusted

    def test_broken_copy_file_means_no_copy(self):
        from engine import statecache
        path = os.path.join(self._tmp(), "seen.json.gz")
        with open(path, "wb") as f:
            f.write(b"not gzip")
        self.assertIsNone(statecache.load(path))
        self.assertIsNone(statecache.load(os.path.join(self._tmp(), "missing.json.gz")))

    def test_direct_sightings_and_report(self):
        """Test-mode sightings are only ever added, and the report's lead times come out right."""
        from scripts import direct_report
        t0 = "2026-12-28T12:00:00Z"
        row = lambda k, when, baseline=False: {  # noqa: E731
            "ats_key": k, "board": "greenhouse/x", "company": "X", "title": "SWE Intern", "location": "",
            "url": "https://x", "department": None, "posted_at": None, "first_seen": when, "baseline": baseline}
        trow = lambda k, when, board="greenhouse/x", baseline=False: {  # noqa: E731
            "ats_key": k, "board": board, "source": "simplify", "first_seen": when, "baseline": baseline}
        self.store.record_direct(
            [row("greenhouse:1", t0), row("greenhouse:2", t0), row("greenhouse:3", "2026-12-28T15:00:00Z"),
             row("greenhouse:4", t0), row("greenhouse:9", t0, baseline=True)],
            [trow("greenhouse:1", "2026-12-28T18:00:00Z"), trow("greenhouse:2", "2026-12-28T14:00:00Z"),
             trow("greenhouse:3", "2026-12-28T14:00:00Z"), trow("greenhouse:5", t0),
             trow("greenhouse:6", t0, board=None), trow("greenhouse:9", "2026-12-29T00:00:00Z", baseline=True)],
            "direct:v1")
        # adding again never overwrites (first sighting wins)
        self.store.record_direct([row("greenhouse:1", "2026-12-29T00:00:00Z")], [], "direct:v1")
        self.assertEqual(self.count("direct_sightings"), 5)
        self.assertIn("direct:v1", self.store.load_seeded())
        with unittest.mock.patch.object(direct_report, "SQL", direct_report.SQL.replace("now()", "'2026-12-30'::timestamptz")):
            r = direct_report.report(self.conn, 7)
        self.assertEqual((r["both_saw"], r["board_first"], r["tracker_first"]), (3, 2, 1))
        self.assertAlmostEqual(r["median_lead_h"], 2.0)    # leads of 6 h, 2 h and -1 h
        self.assertEqual(r["only_on_boards"], 1)           # greenhouse:4
        self.assertEqual(r["only_on_trackers"], 1)         # greenhouse:5 (6 has no known board)
        self.assertIn("median 2.0 h", direct_report.render(r, 7))

    def test_failed_commit_writes_nothing(self):
        res = pipeline.decide(helpers.fixture_postings(), {}, None, None, helpers.NOW)
        bad = dict(next(iter(res.writes.values())))
        bad["tier"] = None  # violates NOT NULL halfway through the batch
        res.writes["zzz-broken"] = bad
        run_id = self.store.start_run(helpers.NOW)
        with self.assertRaises(Exception):
            self.store.commit(run_id, res, helpers.NOW, finish={})
        self.assertEqual(self.count("seen"), 0)
        self.assertEqual(self.count("seeded_sources"), 0)

    def test_run_marks_failure(self):
        class Boom(Exception):
            pass

        def explode(*a, **k):
            raise Boom("db went away")
        self.store.commit = explode
        with self.assertRaises(Boom):
            run.run(self.store, helpers.fixture_text, now=helpers.NOW, out_dir=self._tmp())
        status, note = self.conn.execute("select status, note from runs").fetchone()
        self.assertEqual(status, "failed")
        self.assertIn("db went away", note)

    def test_import_legacy(self):
        from scripts import import_legacy
        state, seeded = helpers.scenario_state()
        for r in state.values():
            r["last_seen"] = "2026-12-01T00:00:00Z"
        log = [{"ts": "2026-12-01T10:00:00Z", "tier": "A", "company": "Tesla", "title": "SWE Intern",
                "location": "Palo Alto, CA", "season": "", "sponsorship": "", "source": "vanshb03",
                "url": "https://Example.com/Job/1?ref=x"}]
        import_legacy.import_into(self.conn, state, sorted(seeded), log)
        self.assertEqual(self.store.load_state(), {k: {f: v for f, v in r.items() if f != "last_seen"}
                                                   for k, r in state.items()})
        self.assertEqual(self.conn.execute("select url_key from detections").fetchone()[0],
                         sources.norm_url(log[0]["url"]))
        with self.assertRaises(SystemExit):
            import_legacy.import_into(self.conn, state, sorted(seeded), log)

    def _tmp(self):
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(lambda: __import__("shutil").rmtree(d, ignore_errors=True))
        return d


if __name__ == "__main__":
    unittest.main()
