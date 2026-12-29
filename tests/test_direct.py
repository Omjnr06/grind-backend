"""Direct sources in test mode (engine/direct.py): finding boards, matching roles across links, keeping only
early-career roles, never failing or slowing a run, and never changing what the engine decides or alerts."""
import copy
import json
import os
import time
import unittest

from engine import direct, run
from engine.store import MemoryStore
from tests import helpers

FIX = os.path.join(helpers.HERE, "fixtures", "direct")
NOW = helpers.LATER


def fixture(name):
    with open(os.path.join(FIX, f"{name}.json"), encoding="utf-8") as f:
        return json.load(f)


def fake_fetch(responses):
    """responses: {board: ("ok", etag, data) | ("same",) | Exception | ("slow", seconds)}"""
    def fetch(board, etag):
        r = responses.get(board, ("same",))
        if isinstance(r, Exception):
            raise r
        if r[0] == "slow":
            time.sleep(r[1])
            return "same", etag, None, 0
        if r[0] == "same":
            return "same", etag, None, 0
        return "ok", r[1], r[2], len(json.dumps(r[2]))
    return fetch


TRACKER_RAW = [
    {"url": "https://stripe.com/jobs/search?gh_jid=8128745", "company": "Stripe", "source": "simplify"},
    {"url": "https://boards.greenhouse.io/stripe/jobs/8194291", "company": "Stripe", "source": "vanshb03"},
    {"url": "https://jobs.ashbyhq.com/ramp/b0000000-0000-4000-8000-000000000001?utm_source=x", "company": "Ramp", "source": "simplify"},
    {"url": "https://careers.ibm.com/en_US/careers/JobDetail?jobId=1", "company": "IBM", "source": "simplify"},
]


class KeysAndBoardsTest(unittest.TestCase):
    def test_one_role_many_links(self):
        for u in ("https://stripe.com/jobs/search?gh_jid=8128745",
                  "https://boards.greenhouse.io/stripe/jobs/8128745",
                  "https://job-boards.greenhouse.io/stripe/jobs/8128745?gh_src=abc",
                  "https://boards.greenhouse.io/embed/job_app?for=stripe&token=8128745"):
            self.assertEqual(direct.ats_key(u), "greenhouse:8128745", u)
        uuid = "6ed76ce8-4156-4b60-b120-403538bd66cd"
        self.assertEqual(direct.ats_key(f"https://jobs.lever.co/palantir/{uuid}/apply"), f"lever:{uuid}")
        self.assertEqual(direct.ats_key(f"https://jobs.eu.lever.co/x/{uuid}"), f"lever:{uuid}")
        self.assertEqual(direct.ats_key(f"https://jobs.ashbyhq.com/Ramp/{uuid.upper()}"), f"ashby:{uuid}")
        self.assertIsNone(direct.ats_key("https://careers.ibm.com/en_US/careers/JobDetail?jobId=1"))
        self.assertIsNone(direct.ats_key(""))

    def test_boards_found_from_tracker_links(self):
        self.assertEqual(direct.board_of("https://boards.greenhouse.io/stripe/jobs/1"), "greenhouse/stripe")
        self.assertEqual(direct.board_of("https://boards.greenhouse.io/embed/job_app?for=coinbase&token=1"), "greenhouse/coinbase")
        self.assertEqual(direct.board_of("https://jobs.eu.lever.co/acme/x"), "lever_eu/acme")
        self.assertIsNone(direct.board_of("https://stripe.com/jobs/search?gh_jid=1"))  # own site: board unknown
        # Lever names are case-sensitive; Ashby names can have spaces (decoded once, encoded once on fetch)
        self.assertEqual(direct.board_of("https://jobs.lever.co/Wayground/abc"), "lever/Wayground")
        self.assertEqual(direct.board_of("https://jobs.ashbyhq.com/Skyband%20Systems/x"), "ashby/Skyband Systems")
        two = direct.discover([{"url": "https://jobs.lever.co/Acme/1", "company": "Acme"},
                               {"url": "https://jobs.lever.co/acme/2", "company": "Acme"}])
        self.assertEqual([b for b in two if b.lower() == "lever/acme"], ["lever/Acme"])
        boards = direct.discover(TRACKER_RAW)
        self.assertIn("greenhouse/stripe", boards)
        self.assertIn("ashby/ramp", boards)
        self.assertIn("greenhouse/waymo", boards)  # pinned target, no tracker link needed

    def test_the_cap_keeps_targets_and_open_roles(self):
        raw = [{"url": f"https://boards.greenhouse.io/closed{i}/jobs/1", "company": "c", "is_open": False} for i in range(30)]
        raw.append({"url": "https://jobs.ashbyhq.com/zzopen/x", "company": "Z", "is_open": True})
        with unittest.mock.patch.object(direct, "MAX_BOARDS", len(direct.config.DIRECT_PINNED) + 1):
            boards = direct.discover(raw)
        self.assertEqual(set(boards), set(direct.config.DIRECT_PINNED) | {"ashby/zzopen"})

    def test_early_career_whole_words(self):
        yes = ["Software Engineer Intern", "Marketing Intern, Brand", "New Grad Software Engineer",
               "Co-op Student, Finance", "Summer Analyst, Business Operations"]
        no = ["Paid Growth Lead, International", "Senior Software Engineer, Internal Tools",
              "Administrative Business Partner", "Senior Intern Recruiter"]
        for t in yes:
            self.assertTrue(direct.is_early_career(t), t)
        for t in no:
            self.assertFalse(direct.is_early_career(t), t)


class PolitenessTest(unittest.TestCase):
    """Can't get Grind blocked, can't waste requests, and the watch list only grows."""

    def test_backs_off_a_service_that_says_too_many_requests(self):
        calls = []
        raw = [{"url": f"https://boards.greenhouse.io/co{i}/jobs/1", "company": "c", "is_open": True} for i in range(40)]
        def fetch(board, etag):
            calls.append(board)
            if board.startswith("greenhouse/"):
                raise direct.TooManyRequests(429)
            return "same", etag, None, 0
        with unittest.mock.patch.object(direct, "WORKERS", 1):
            res = direct.check(raw, {}, fetch=fetch)
        greenhouse_calls = [b for b in calls if b.startswith("greenhouse/")]
        self.assertEqual(len(greenhouse_calls), 1, "kept calling a service that asked us to slow down")
        self.assertTrue(any(b.startswith("ashby/") or b.startswith("lever/") for b in calls))  # others unaffected
        self.assertEqual(res["stats"]["failed"], 0)  # not the boards' fault: no strikes against them
        self.assertEqual(res["fails"], {})

    def test_a_dead_board_rests_then_gets_another_chance(self):
        raw = [{"url": "https://boards.greenhouse.io/gone/jobs/1", "company": "Gone", "is_open": True}]
        calls, state, t = [], {}, [1_000_000.0]
        def fetch(board, etag):
            calls.append(board)
            if board == "greenhouse/gone":
                raise RuntimeError("404")
            return "same", etag, None, 0
        for _ in range(direct.DEAD_AFTER + 3):
            res = direct.check(raw, state, fetch=fetch, clock=lambda: t[0])
            state = {"fails": res["fails"], "known": res["known"]}
            t[0] += 900
        self.assertEqual(calls.count("greenhouse/gone"), direct.DEAD_AFTER)   # then it rests
        t[0] += direct.DEAD_RETRY_S
        direct.check(raw, state, fetch=fetch, clock=lambda: t[0])
        self.assertEqual(calls.count("greenhouse/gone"), direct.DEAD_AFTER + 1)  # once a day after that

    def test_the_watch_list_only_grows(self):
        first = direct.check(TRACKER_RAW, {}, fetch=fake_fetch({}))
        self.assertIn("greenhouse/stripe", first["known"])
        later = direct.check([], {"known": first["known"]}, fetch=fake_fetch({}))  # Stripe left the trackers
        self.assertIn("greenhouse/stripe", later["known"])
        self.assertIn("ashby/ramp", later["known"])


class ParseTest(unittest.TestCase):
    def keys(self, board, name):
        return {r["ats_key"]: r for r in direct.parse(board, "Co", fixture(name))}

    def test_greenhouse(self):
        rows = self.keys("greenhouse/stripe", "greenhouse")
        self.assertEqual(set(rows), {"greenhouse:8128745", "greenhouse:8194291", "greenhouse:8200001"})
        self.assertEqual(rows["greenhouse:8128745"]["posted_at"], "2026-12-20T14:02:11-05:00")

    def test_lever(self):
        rows = self.keys("lever/palantir", "lever")
        self.assertEqual(len(rows), 2)  # the full-time role is left out
        r = rows["lever:6ed76ce8-4156-4b60-b120-403538bd66cd"]
        self.assertTrue(r["posted_at"].startswith("2025-12-23T"))  # milliseconds -> ISO
        self.assertEqual(rows["lever:11111111-2222-3333-4444-555555555555"]["department"], "Operations")

    def test_ashby(self):
        rows = self.keys("ashby/ramp", "ashby")
        # "International" isn't an internship; the unlisted Finance Intern is hidden by the company
        self.assertEqual(set(rows), {"ashby:b0000000-0000-4000-8000-000000000001",
                                     "ashby:b0000000-0000-4000-8000-000000000002"})


class CheckTest(unittest.TestCase):
    def test_reads_boards_and_survives_failures(self):
        res = direct.check(TRACKER_RAW, {"etags": {"ashby/ramp": "old"}}, fetch=fake_fetch({
            "greenhouse/stripe": ("ok", 'W/"gh1"', fixture("greenhouse")),
            "ashby/ramp": ("same",),
            "greenhouse/waymo": RuntimeError("500"),
        }))
        st = res["stats"]
        self.assertEqual((st["changed"], st["failed"]), (1, 1))
        self.assertEqual(res["etags"]["greenhouse/stripe"], 'W/"gh1"')
        self.assertEqual(res["etags"]["ashby/ramp"], "old")             # unchanged board keeps its tag
        self.assertEqual(res["boards_ok"], ["greenhouse/stripe"])       # failed or unchanged: not "read"
        self.assertEqual(len(res["rows"]), 3)

    def test_a_slow_board_cannot_stall_the_run(self):
        t = time.monotonic()
        res = direct.check(TRACKER_RAW, {}, deadline_s=0.5, fetch=fake_fetch({"greenhouse/stripe": ("slow", 3)}))
        self.assertLess(time.monotonic() - t, 2.5)
        self.assertGreaterEqual(res["stats"]["late"], 1)


class PlanTest(unittest.TestCase):
    def first_check(self):
        return direct.check(TRACKER_RAW, {}, fetch=fake_fetch({
            "greenhouse/stripe": ("ok", "e1", fixture("greenhouse")), "ashby/ramp": ("ok", "e2", fixture("ashby"))}))

    def test_trackers_first_time_is_baseline_then_only_new_roles(self):
        rows, known = direct.plan_trackers(TRACKER_RAW, {}, NOW)
        self.assertEqual({r["ats_key"] for r in rows}, {"greenhouse:8128745", "greenhouse:8194291",
                                                        "ashby:b0000000-0000-4000-8000-000000000001"})
        self.assertTrue(all(r["baseline"] for r in rows))
        more = TRACKER_RAW + [{"url": "https://boards.greenhouse.io/stripe/jobs/777", "source": "simplify"}]
        rows, _ = direct.plan_trackers(more, {"known_tracker": known, "started": True}, NOW)
        self.assertEqual([(r["ats_key"], r["baseline"]) for r in rows], [("greenhouse:777", False)])

    def test_board_roles_are_baseline_until_the_board_was_read_once(self):
        new, after = direct.plan_direct(self.first_check(), {}, NOW)
        self.assertTrue(new and all(r["baseline"] for r in new))
        self.assertEqual(after["pending"], new)
        self.assertIn("greenhouse/stripe", after["boards_seen"])
        extra = copy.deepcopy(fixture("greenhouse"))
        extra["jobs"].append({"id": 9000001, "title": "Product Manager Intern", "absolute_url": "https://stripe.com/jobs/search?gh_jid=9000001",
                              "location": {"name": "Toronto"}, "updated_at": "2026-12-23T10:00:00Z"})
        res = direct.check(TRACKER_RAW, after, fetch=fake_fetch({
            "greenhouse/stripe": ("ok", "e3", extra), "lever/palantir": ("ok", "e4", fixture("lever"))}))
        new2, after2 = direct.plan_direct(res, after, "2026-12-05T18:30:00Z")
        got = {r["ats_key"]: r["baseline"] for r in new2}
        self.assertEqual(got.pop("greenhouse:9000001"), False)          # a genuinely new role: measured
        self.assertTrue(got and all(got.values()))                      # Palantir's board, read for the first time
        self.assertEqual(len(after2["pending"]), len(new) + len(new2))  # queued until the engine writes them


class RunTest(unittest.TestCase):
    def setUp(self):
        self.state, self.seeded = helpers.scenario_state()

    def _tmp(self):
        import shutil
        import tempfile
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d, True)
        return d

    def test_test_mode_changes_nothing_the_engine_decides(self):
        plain = MemoryStore(copy.deepcopy(self.state), set(self.seeded))
        withd = MemoryStore(copy.deepcopy(self.state), set(self.seeded))
        a = run.run(plain, helpers.fixture_text, now=NOW, out_dir=self._tmp())
        b = run.run(withd, helpers.fixture_text, now=NOW, out_dir=self._tmp(), direct_on=True)
        self.assertEqual(a.writes, b.writes)
        self.assertEqual([p["url"] for p, _ in a.log_rows], [p["url"] for p, _ in b.log_rows])
        self.assertEqual(a.open_roles, b.open_roles)
        self.assertTrue(withd.tracker)
        self.assertIn(direct.MARKER, withd.seeded)

    def test_a_recording_failure_never_fails_the_run(self):
        store = MemoryStore(copy.deepcopy(self.state), set(self.seeded))
        def boom(*a, **k):
            raise RuntimeError("db hiccup")
        store.record_direct = boom
        res = run.run(store, helpers.fixture_text, now=NOW, out_dir=self._tmp(), direct_on=True)
        self.assertIsNotNone(res)
        self.assertEqual(store.runs[1]["status"], "ok")

    def test_full_cycle_engine_then_board_check_then_next_engine(self):
        """Run 1 lists the boards; the board check (no database) queues what it finds with run 1's time;
        run 2 writes it. A role that appears later is measured, not baseline."""
        from engine import statecache
        path = os.path.join(self._tmp(), "seen.json.gz")
        store = MemoryStore(copy.deepcopy(self.state), set(self.seeded))
        run.run(store, helpers.fixture_text, now=NOW, out_dir=self._tmp(), cache_path=path, direct_on=True)
        board = next(b for b in statecache.load(path)["direct"]["known"] if b.startswith("greenhouse/"))
        boards = {board: ("ok", "e1", fixture("greenhouse"))}
        with unittest.mock.patch.object(direct, "_fetch", fake_fetch(boards)), \
                unittest.mock.patch.dict(os.environ, {"GRIND_STATE_CACHE": path, "DIRECT_MODE": ""}):
            direct.main()
        queued = statecache.load(path)["direct"]["pending"]
        self.assertTrue(queued and all(r["first_seen"] == NOW and r["baseline"] for r in queued))
        self.assertEqual(store.direct, {})  # nothing written by the board check itself

        later = "2026-12-05T18:45:00Z"
        run.run(store, helpers.fixture_text, now=later, out_dir=self._tmp(), cache_path=path, direct_on=True)
        self.assertEqual(set(store.direct), {r["ats_key"] for r in queued})
        self.assertEqual(statecache.load(path)["direct"]["pending"], [])

        extra = copy.deepcopy(fixture("greenhouse"))
        extra["jobs"].append({"id": 9000002, "title": "Software Engineer Intern", "absolute_url": "https://x/9000002",
                              "location": {"name": "Toronto"}, "updated_at": "2026-12-23T10:00:00Z"})
        with unittest.mock.patch.object(direct, "_fetch", fake_fetch({board: ("ok", "e2", extra)})), \
                unittest.mock.patch.dict(os.environ, {"GRIND_STATE_CACHE": path, "DIRECT_MODE": ""}):
            direct.main()
        run.run(store, helpers.fixture_text, now="2026-12-05T19:00:00Z", out_dir=self._tmp(), cache_path=path, direct_on=True)
        self.assertEqual((store.direct["greenhouse:9000002"]["baseline"], store.direct["greenhouse:9000002"]["first_seen"]),
                         (False, later))

    def test_board_check_never_touches_the_database(self):
        with unittest.mock.patch.dict(os.environ, {"GRIND_STATE_CACHE": os.path.join(self._tmp(), "none.gz"),
                                                   "DIRECT_MODE": "", "DATABASE_URL": ""}), \
                unittest.mock.patch("engine.db.connect", side_effect=AssertionError("touched the database")):
            direct.main()  # no saved state yet: does nothing, quietly

    def test_off_switch(self):
        with unittest.mock.patch.dict(os.environ, {"DIRECT_MODE": "off"}):
            self.assertFalse(direct.enabled())
            store = MemoryStore(copy.deepcopy(self.state), set(self.seeded))
            run.run(store, helpers.fixture_text, now=NOW, out_dir=self._tmp(), direct_on=direct.enabled())
            self.assertEqual((store.direct, store.tracker), ({}, {}))
        with unittest.mock.patch.dict(os.environ, {"DIRECT_MODE": ""}):
            self.assertTrue(direct.enabled())


import unittest.mock  # noqa: E402

if __name__ == "__main__":
    unittest.main()
