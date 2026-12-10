"""Hardware (dropped by the old bot) joins quietly: recorded once without alerts, dated by the source's
post date, and alerting like any other role after that."""
import copy
import unittest

from engine import config, pipeline
from tests import helpers


def hardware(raw):
    return [p for p in raw if p.get("quiet_new")]


class HardwareJoinsQuietly(unittest.TestCase):
    def setUp(self):
        self.state, self.seeded = helpers.scenario_state()  # built without hardware, like production today
        self.raw = helpers.fixture_postings(legacy=False)

    def test_fixtures_have_hardware_and_only_simplify_style_lists_flag_it(self):
        hw = hardware(self.raw)
        self.assertGreater(len(hw), 50)
        self.assertEqual({p["source"] for p in hw} - {"simplify", "vanshb03"}, set())

    def test_first_run_records_hardware_without_alerting_and_backdates_it(self):
        res = pipeline.decide(self.raw, {}, copy.deepcopy(self.state), set(self.seeded), helpers.LATER)
        self.assertFalse([p for p, _ in res.log_rows if p.get("quiet_new")], "hardware alerted on its first run")
        self.assertFalse([p for p in res.a_new + res.b_new if p.get("quiet_new")])
        # roles only the hardware lists carry (a role another list also has was already known)
        quiet = [p for p in pipeline.dedupe(copy.deepcopy(self.raw)) if p.get("quiet_new")]
        written = [res.writes[p["url_key"]] for p in quiet]
        self.assertGreater(len(written), 50)
        self.assertTrue(all(r.get("seeded") for r in written))
        # hardware, except the odd PM role filed under it ("Product Manager, Hardware")
        self.assertEqual({r["track"] for r in written}, {"hardware", "pm"})
        # dated when Simplify says it was posted, not "now"
        self.assertTrue(any(r["first_seen"] < "2026-12-01" for r in written))
        self.assertIn(config.QUIET_SEED, res.seeded_after)

    def test_after_that_a_new_hardware_role_alerts_normally(self):
        one = pipeline.decide(self.raw, {}, copy.deepcopy(self.state), set(self.seeded), helpers.LATER)
        state = {**self.state, **one.writes}
        # drop one open hardware role from what we've seen, so the next run finds it new
        hw = [p for p in pipeline.dedupe(copy.deepcopy(self.raw)) if p.get("quiet_new") and p["is_open"]]
        target = hw[0]
        for k in target["keys"]:
            state.pop(k, None)
        two = pipeline.decide(self.raw, {}, state, one.seeded_after, "2026-12-05T18:30:00Z")
        self.assertIn(target["url_key"], {p["url_key"] for p, _ in two.log_rows})

    def test_soft_launch_without_hardware_seed_keeps_other_alerts(self):
        # Roles that aren't hardware still alert on the first run, as before.
        res = pipeline.decide(self.raw, {}, copy.deepcopy(self.state), set(self.seeded), helpers.LATER)
        self.assertTrue(res.log_rows)


if __name__ == "__main__":
    unittest.main()
