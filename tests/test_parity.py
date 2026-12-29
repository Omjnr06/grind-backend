"""The new engine must make exactly the same decisions as the old bot (tests/legacy)."""
import copy
import csv
import importlib
import json
import os
import sys
import tempfile
import types
import unittest

from unittest import mock

from engine import config, pipeline, sources
from tests import helpers

LEGACY = os.path.join(helpers.HERE, "legacy")


class FakeNotify(types.ModuleType):
    def __init__(self):
        super().__init__("notify")
        self.calls = []
        for name in ("ntfy_push", "send_email_digest", "ntfy_push_friends", "flood_summary"):
            setattr(self, name, self._recorder(name))

    def _recorder(self, name):
        return lambda *a, **k: self.calls.append((name, a))


def load_legacy():
    """Import the old bot's modules in isolation, with notify replaced by a recorder."""
    saved = {m: sys.modules.pop(m) for m in ("config", "sources", "classify", "main", "notify") if m in sys.modules}
    fake = FakeNotify()
    sys.modules["notify"] = fake
    sys.path.insert(0, LEGACY)
    try:
        mods = {m: importlib.import_module(m) for m in ("config", "sources", "classify", "main")}
    finally:
        sys.path.remove(LEGACY)
        for m in ("config", "sources", "classify", "main", "notify"):
            sys.modules.pop(m, None)
        sys.modules.update(saved)
    return mods, fake


def run_legacy(state, seeded, now):
    mods, fake = load_legacy()
    by_url = {src["url"]: name for name, src in mods["config"].SOURCES.items()}
    mods["sources"]._fetch_text = lambda src: helpers.fixture_text(by_url[src["url"]])
    mods["main"]._now = lambda: now
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory() as d:
        os.chdir(d)
        try:
            if state is not None:
                with open("seen.json", "w") as f:
                    json.dump(state, f)
            if seeded is not None:
                with open("seeded_sources.json", "w") as f:
                    json.dump(sorted(seeded), f)
            mods["main"].main()
            with open("seen.json") as f:
                out_state = json.load(f)
            with open("seeded_sources.json") as f:
                out_seeded = set(json.load(f))
            with open("open_roles.json") as f:
                out_roles = json.load(f)
            log = []
            if os.path.exists("log.csv"):
                with open("log.csv", newline="") as f:
                    log = list(csv.DictReader(f))
        finally:
            os.chdir(cwd)
    return out_state, out_seeded, out_roles, log, fake.calls


def _legacy_track(r):
    if r.get("track") not in (None, "pm", "swe"):
        r["track"] = "swe"
    return r


def run_new(state, seeded, now):
    """The new engine with what it does beyond the old bot set aside: categories the old bot dropped are
    dropped again, and the newer tracks (data/quant/hardware) read as the old bot's "swe"."""
    with mock.patch.object(config, "SKIP_CATEGORIES", config.LEGACY_SKIP_CATEGORIES):
        raw, errors = sources.fetch_all(helpers.fixture_text)
    res = pipeline.decide(raw, errors, copy.deepcopy(state), set(seeded) if seeded is not None else None, now)
    for r in [*res.writes.values(), *res.open_roles]:
        _legacy_track(r)
    new_state = copy.deepcopy(state or {})
    new_state.update(copy.deepcopy(res.writes))
    return res, new_state


def strip_last_seen(state):
    return {k: {f: v for f, v in r.items() if f != "last_seen"} for k, r in state.items()}


class ParityTest(unittest.TestCase):
    def check(self, state, seeded, now=helpers.LATER):
        # scenario states are built by the new engine, so they carry the newer tracks too
        state = None if state is None else {k: _legacy_track(dict(r)) for k, r in state.items()}
        old_state, old_seeded, old_roles, old_log, calls = run_legacy(copy.deepcopy(state), seeded, now)
        res, new_state = run_new(state, seeded, now)

        self.assertEqual(strip_last_seen(old_state), new_state, "seen state differs")
        self.assertEqual(old_seeded, res.seeded_after, "seeded sources differ")
        self.assertEqual(old_roles, pipeline.open_roles_payload(res.open_roles, now), "open_roles.json differs")

        new_log = [{"tier": t, "company": p["company"], "title": p["title"], "location": p["location"],
                    "season": p.get("season", ""), "sponsorship": p.get("sponsorship", ""),
                    "source": p["source"], "url": p["url"]} for p, t in res.log_rows]
        self.assertEqual([{k: v for k, v in r.items() if k != "ts"} for r in old_log], new_log, "log differs")

        pushed = [(a[1], a[0]["url"]) for name, a in calls if name == "ntfy_push"]
        expected = [] if res.flood else [("A", p["url"]) for p in res.a_new] + [("B", p["url"]) for p in res.b_new]
        self.assertEqual(pushed, expected, "alerts differ")
        self.assertEqual(any(n == "flood_summary" for n, _ in calls), res.should_notify and res.flood)
        # only changed keys are written, and every changed key is
        changed = {k for k, r in new_state.items() if k not in (state or {}) or (state or {})[k] != r}
        # Writes beyond that are records whose only change is a newer track (they re-tag themselves),
        # which read the same once the tracks are mapped back.
        self.assertEqual({k for k in res.writes if (state or {}).get(k) != new_state[k]}, changed)
        return res

    def test_first_ever_run(self):
        res = self.check(None, None, helpers.NOW)
        self.assertTrue(res.seeding)
        self.assertFalse(res.log_rows)

    def test_realistic_run_with_every_edge_case(self):
        state, seeded = helpers.scenario_state()
        res = self.check(state, seeded)
        # the scenario must actually exercise the interesting paths
        self.assertFalse(res.flood, "scenario should alert role by role, not flood")
        self.assertTrue(res.a_new, "no target alerts")
        self.assertTrue(res.b_new, "no relevant alerts")
        reopened = [p for p, _ in res.log_rows
                    if any(k in state and not state[k]["is_open"] for k in p["keys"])]
        self.assertTrue(reopened, "no reopened roles")
        self.assertTrue(any(r.get("seeded") for r in res.writes.values()), "no silently seeded records")

    def test_reopen_needs_a_seeded_source(self):
        # Real case from Oct 2026: zshah lists a role as closed, Simplify/speedyapply as open.
        # While Simplify/speedyapply are unseeded, that must NOT count as a reopened role.
        state, _ = helpers.scenario_state()
        unseeded = {"simplify", "speedyapply"}
        seeded = {"vanshb03", "zshah101", "speedyapply_intl", "sndsh404", "earlycareers_eu"}
        case_keys = set()
        for p in pipeline.dedupe(helpers.fixture_postings()):
            if p["open_sources"] and p["open_sources"] <= unseeded and p["sources"] & seeded:
                for k in p["keys"]:
                    state[k] = {**state.get(k, {"tier": "B", "company": p["company"], "title": p["title"],
                                                "first_seen": "2026-11-01T12:00:00Z"}), "is_open": False}
                case_keys |= p["keys"]
        self.assertGreaterEqual(len(case_keys), 5)
        res = self.check(state, seeded)
        self.assertFalse([p for p, _ in res.log_rows if p["keys"] & case_keys])

    def test_bootstrap_when_seeded_file_missing(self):
        # vanshb03 ~85% known (just under the 90% bar -> silent), zshah101 ~95% (-> seeded)
        state, _ = helpers.scenario_state()
        for source, drop_every in (("vanshb03", 7), ("zshah101", 20)):
            keys = sorted({p["url_key"] for p in helpers.fixture_postings() if p["source"] == source})
            for k in keys[::drop_every]:
                state.pop(k, None)
        res = self.check(state, None)
        only = lambda s: [p for p, _ in res.log_rows if p["sources"] == {s}]  # noqa: E731
        self.assertFalse(only("vanshb03"), "an unseeded source alerted on its own")
        self.assertTrue(only("zshah101"), "a seeded source should alert on its own")

    def test_nothing_new_second_run(self):
        state, seeded = helpers.scenario_state()
        res, after = run_new(state, seeded, helpers.LATER)
        res2 = self.check(after, res.seeded_after, "2026-12-05T18:30:00Z")
        self.assertFalse(res2.log_rows)
        # with the real tracks (not mapped back for the comparison), a second run writes nothing
        raw = helpers.fixture_postings(legacy=False)
        one = pipeline.decide(raw, {}, copy.deepcopy(state), set(seeded), helpers.LATER)
        real = {**state, **one.writes}
        two = pipeline.decide(raw, {}, real, one.seeded_after, "2026-12-05T18:30:00Z")
        self.assertFalse(two.log_rows)
        self.assertFalse(two.writes, "a quiet run should write nothing")

    def _state_under_old_keys(self):
        """The scenario as it was recorded before Dec 2026, when keys dropped the whole query string."""
        with mock.patch.object(sources, "norm_url", sources.norm_url_v1):
            state, seeded = helpers.scenario_state()
        return state, set(seeded) - {config.KEYS_SEED}

    def test_switch_to_new_keys_is_quiet(self):
        """The key change must not re-announce known roles, in the old bot or the engine (check() runs
        both), and roles that hid behind one shared key (6 MongoDB roles in the fixtures) come back."""
        state, seeded = self._state_under_old_keys()
        res = self.check(state, seeded)
        rekeyed = [p for p in pipeline.dedupe(helpers.fixture_postings())
                   if not p["keys"] & state.keys() and p["legacy_keys"] & state.keys()]
        self.assertGreaterEqual(len(rekeyed), 5, "the fixtures should exercise the switch")
        rekeyed_keys = set().union(*(p["keys"] for p in rekeyed))
        self.assertFalse([p for p, _ in res.log_rows if p["keys"] & rekeyed_keys], "a known role alerted again")
        for k in rekeyed_keys & res.writes.keys():
            rec = res.writes[k]
            self.assertTrue(rec.get("seeded"))
            self.assertLess(rec["first_seen"], helpers.LATER, "a re-keyed role lost its first-seen date")
        mongo = {r["url"] for r in res.open_roles if "mongodb.com/careers/job" in r["url"]}
        self.assertGreater(len(mongo), 1, "MongoDB's roles should no longer collapse into one")
        self.assertIn(config.KEYS_SEED, res.seeded_after)

    def test_after_the_switch_new_roles_on_shared_pages_alert(self):
        state, seeded = self._state_under_old_keys()
        raw = helpers.fixture_postings()
        one = pipeline.decide(raw, {}, copy.deepcopy(state), set(seeded), helpers.LATER)
        after = {**state, **one.writes}
        mongo_keys = sorted(k for k in after if k.startswith("mongodb.com/careers/job?"))
        self.assertTrue(mongo_keys)
        del after[mongo_keys[0]]  # as if MongoDB had just posted it
        two = pipeline.decide(raw, {}, after, one.seeded_after, "2026-12-05T18:30:00Z")
        self.assertEqual([p["url_key"] for p, _ in two.log_rows if p["url_key"].startswith("mongodb")],
                         [mongo_keys[0]])

    def test_switch_waits_for_every_source(self):
        """If a source is down during the switch, the marker isn't set, so its known roles are still
        recorded quietly when it comes back instead of alerting."""
        state, seeded = self._state_under_old_keys()
        res = pipeline.decide(helpers.fixture_postings(), {"zshah101": "down"}, copy.deepcopy(state),
                              set(seeded), helpers.LATER)
        self.assertNotIn(config.KEYS_SEED, res.seeded_after)

    def test_flood(self):
        state, seeded = helpers.scenario_state()
        for k in list(state)[: len(state) // 2]:
            del state[k]
        res = self.check(state, seeded)
        self.assertTrue(res.flood)


if __name__ == "__main__":
    unittest.main()
