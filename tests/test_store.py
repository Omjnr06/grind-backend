"""Real-Postgres tests. Skipped unless TEST_DATABASE_URL points at a throwaway database
(CI starts one; locally: docker run postgres:17). Every test starts from an empty schema."""
import copy
import os
import unittest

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
