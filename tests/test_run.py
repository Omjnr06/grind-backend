"""engine.run with the in-memory store: no network, notification gate, failure handling."""
import copy
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from engine import run
from engine.store import MemoryStore
from tests import helpers


def no_network(*a, **k):
    raise AssertionError(f"unexpected network call: {a[0] if a else k}")


class RunTest(unittest.TestCase):
    def setUp(self):
        self.out = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.out, True)
        env = {k: v for k, v in os.environ.items() if k not in ("NOTIFY_MODE", "NTFY_TOPIC", "OPS_MUTE_UNTIL")}
        patcher = mock.patch.dict(os.environ, env, clear=True)
        patcher.start()
        self.addCleanup(patcher.stop)

    def store(self):
        state, seeded = helpers.scenario_state()
        return MemoryStore(copy.deepcopy(state), seeded)

    def test_notify_off_sends_nothing(self):
        store = self.store()
        with mock.patch("urllib.request.urlopen", no_network):
            res = run.run(store, helpers.fixture_text, now=helpers.LATER, out_dir=self.out)
        self.assertTrue(res.a_new and res.b_new)  # there was something it *would* have sent
        self.assertEqual(store.runs[1]["status"], "ok")

    def test_ops_alerts_are_muted_until_date(self):
        os.environ.update(NTFY_TOPIC="t", OPS_MUTE_UNTIL="2999-01-01")
        store = self.store()

        def failing(name, src):
            if name == "sndsh404":
                raise OSError("boom")  # triggers a source-problem ops alert
            return helpers.fixture_text(name)
        with mock.patch("urllib.request.urlopen", no_network):
            run.run(store, failing, now=helpers.LATER, out_dir=self.out)
        self.assertIn("sndsh404", store.runs[1]["errors"])

    def test_ops_alert_is_sent_when_not_muted(self):
        os.environ.update(NTFY_TOPIC="t")
        calls = []
        with mock.patch("urllib.request.urlopen", lambda req, timeout=None: calls.append(req.full_url)):
            run.run(self.store(), lambda n, s: (_ for _ in ()).throw(OSError("x")) if n == "sndsh404"
                    else helpers.fixture_text(n), now=helpers.LATER, out_dir=self.out)
        self.assertEqual(calls, ["https://ntfy.sh/t"])

    def test_unsupported_mode_refuses_before_anything(self):
        os.environ["NOTIFY_MODE"] = "all"
        store = self.store()
        with self.assertRaises(SystemExit):
            run.run(store, helpers.fixture_text, now=helpers.LATER, out_dir=self.out)
        self.assertEqual(store.runs, {})

    def test_all_sources_down_leaves_state_untouched(self):
        store = self.store()
        before = copy.deepcopy(store.state)

        def down(name, src):
            raise OSError("offline")
        with mock.patch("urllib.request.urlopen", no_network):
            self.assertIsNone(run.run(store, down, now=helpers.LATER, out_dir=self.out))
        self.assertEqual(store.state, before)
        self.assertEqual(store.runs[1]["status"], "aborted")
        self.assertFalse(os.path.exists(os.path.join(self.out, "open_roles.json")))

    def test_feed_file_matches_result(self):
        res = run.run(self.store(), helpers.fixture_text, now=helpers.LATER, out_dir=self.out)
        with open(os.path.join(self.out, "open_roles.json")) as f:
            feed = json.load(f)
        self.assertEqual(feed["generated_at"], helpers.LATER)
        self.assertEqual(len(feed["roles"]), len(res.open_roles))
        self.assertEqual(feed["counts"]["target"], sum(r["tier"] == "A" for r in res.open_roles))

    def test_companies_file_lists_targets_with_every_name(self):
        run.run(self.store(), helpers.fixture_text, now=helpers.LATER, out_dir=self.out)
        with open(os.path.join(self.out, "companies.json")) as f:
            data = json.load(f)
        by_key = {t["key"]: t for t in data["targets"]}
        from engine import config
        self.assertEqual(set(by_key), set(config.TIER_A_TARGETS))
        self.assertEqual(by_key["ibm"]["name"], "IBM")
        self.assertIn("international business machines", by_key["ibm"]["match"])
        self.assertIn("youtube", by_key["google"]["match"])
        self.assertEqual(data["generated_at"], helpers.LATER)


if __name__ == "__main__":
    unittest.main()
