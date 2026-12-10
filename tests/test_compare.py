import datetime as dt
import unittest

from engine import ops
from scripts import compare

DAY = dt.date(2026, 12, 6)


def det(key, hhmm, tier="B", day=DAY):
    h, m = map(int, hhmm.split(":"))
    ts = dt.datetime.combine(day, dt.time(h, m), dt.timezone.utc)
    return {"url_key": key, "ts": ts, "tier": tier, "company": "Co", "title": "Intern"}


def roles(*rows):
    return {"generated_at": "x", "roles": [
        {"url": u, "tier": t, "track": "swe", "first_seen": fs} for u, t, fs in rows]}


class CompareTest(unittest.TestCase):
    def test_matching_within_tolerance(self):
        r = compare.compare_detections([det("a", "10:00")], [det("a", "10:20")], DAY)
        self.assertEqual((r["matched"], r["missed_by_new"], r["extra_in_new"]), (1, [], []))

    def test_too_far_apart_is_a_mismatch(self):
        r = compare.compare_detections([det("a", "10:00")], [det("a", "11:00")], DAY)
        self.assertEqual((len(r["missed_by_new"]), len(r["extra_in_new"])), (1, 1))

    def test_tier_mismatch(self):
        r = compare.compare_detections([det("a", "10:00", "A")], [det("a", "10:05", "B")], DAY)
        self.assertEqual(len(r["tier_mismatch"]), 1)

    def test_day_boundary_uses_neighbouring_rows(self):
        prev = DAY - dt.timedelta(days=1)
        r = compare.compare_detections([det("a", "00:05")], [det("a", "23:55", day=prev)], DAY)
        self.assertEqual((r["matched"], r["extra_in_new"]), (1, []))

    def test_partial_first_day(self):
        since = dt.datetime.combine(DAY, dt.time(12, 0), dt.timezone.utc)
        old = [det("early", "09:00"), det("late", "15:00")]
        r = compare.compare_detections(old, [det("late", "15:05")], DAY, since)
        self.assertEqual((r["old"], r["matched"], r["missed_by_new"]), (1, 1, []))

    def test_open_roles(self):
        old = roles(("https://x.com/1", "A", "2026-12-06T10:00:00Z"), ("https://x.com/2", "B", "2026-12-06T10:00:00Z"))
        new = roles(("https://x.com/1/", "A", "2026-12-06T10:15:00Z"), ("https://x.com/2", "A", "2026-12-06T10:00:00Z"),
                    ("https://x.com/3", "B", "2026-12-06T10:00:00Z"))
        r = compare.compare_open_roles(old, new)
        self.assertEqual(r["only_new"], ["x.com/3"])
        self.assertEqual([(k, d) for k, d, _, _ in r["field_diff"]], [("x.com/2", ["tier"])])

    def test_newer_tracks_and_hardware_are_not_mismatches(self):
        old = {"generated_at": "x", "roles": [
            {"url": "https://x.com/1", "tier": "B", "track": "swe", "first_seen": "2026-12-06T10:00:00Z"},
            {"url": "https://x.com/2", "tier": "B", "track": "swe", "first_seen": "2026-12-06T10:00:00Z"},
            {"url": "https://x.com/3", "tier": "B", "track": "pm", "first_seen": "2026-12-06T10:00:00Z"}]}
        new = {"generated_at": "x", "roles": [
            {"url": "https://x.com/1", "tier": "B", "track": "data", "first_seen": "2026-12-06T10:00:00Z"},
            {"url": "https://x.com/2", "tier": "B", "track": "quant", "first_seen": "2026-12-06T10:00:00Z"},
            {"url": "https://x.com/3", "tier": "B", "track": "swe", "first_seen": "2026-12-06T10:00:00Z"},
            {"url": "https://x.com/hw", "tier": "B", "track": "hardware", "first_seen": "2026-11-06T10:00:00Z"},
            {"url": "https://x.com/new", "tier": "B", "track": "data", "first_seen": "2026-12-06T10:00:00Z"}]}
        r = compare.compare_open_roles(old, new)
        self.assertEqual(r["only_new"], ["x.com/new"])  # hardware is expected; a new data role still counts
        self.assertEqual([(k, d) for k, d, _, _ in r["field_diff"]], [("x.com/3", ["track"])])  # pm -> swe is real
        d = compare.compare_detections([], [{**det("hw", "10:00"), "track": "hardware"}, {**det("sw", "11:00"), "track": "data"}], DAY)
        self.assertEqual([x["url_key"] for x in d["extra_in_new"]], ["sw"])

    def test_verdict(self):
        clean = compare.compare_detections([det("a", "10:00")], [det("a", "10:00")], DAY)
        health = {"runs": 96, "ok": 96, "failed": 0, "aborted": 0}
        self.assertEqual(compare.verdict(clean, None, health), [])
        self.assertTrue(compare.verdict(clean, None, {**health, "failed": 1}))


class SourceHealthTest(unittest.TestCase):
    def test_problems(self):
        p = ops.source_health({"a": 0, "b": 40, "c": 100}, {"a": 50, "b": 100, "c": 100}, {"d": "timeout"})
        self.assertEqual(p, ["d failed: timeout", "a returned 0 postings", "b dropped from 100 to 40 postings"])

    def test_first_run_has_no_baseline(self):
        self.assertEqual(ops.source_health({"a": 10}, None, {}), [])

    def test_muted(self):
        import os
        from unittest import mock
        with mock.patch.dict(os.environ, {"OPS_MUTE_UNTIL": "2026-12-23"}):
            self.assertTrue(ops.muted(dt.date(2026, 12, 22)))
            self.assertFalse(ops.muted(dt.date(2026, 12, 23)))


if __name__ == "__main__":
    unittest.main()
