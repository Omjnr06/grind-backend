"""Shadow comparison: did the new engine do exactly what the old bot did on a given UTC day?

    python -m scripts.compare --old <Grind bot-state checkout> --feed <feed/open_roles.json> [--day YYYY-MM-DD]

Checks
  1. detections: every role the old bot logged that day, the new engine detected within
     +/-45 min with the same tier (and vice versa). The bots fetch at slightly different
     moments, hence the tolerance.
  2. open roles: the latest old open_roles.json vs the latest new one (same URLs, tier,
     track, first_seen within tolerance). Both are "now" snapshots, taken minutes apart.
  3. health: the new engine's runs that day.

Since tracks, the new engine does more than the old bot on purpose: tracks beyond swe/pm read as
"swe" here, and hardware roles only the new engine has (the old bot drops them) aren't mismatches.

Writes a markdown report (stdout + the Actions run summary), stores it in shadow_reports,
and sends an [ops] alert if anything didn't match.
"""
import argparse
import csv
import datetime as dt
import json
import os

from psycopg.types.json import Jsonb

from engine import db, ops
from engine.sources import norm_url

TOL = dt.timedelta(minutes=45)
OPEN_ROLES_DIFF_OK = 0.005   # snapshots are minutes apart, so allow 0.5% churn
SAMPLE = 15


def legacy_track(t):
    """The old bot only knows swe and pm."""
    return t if t in (None, "pm") else "swe"


def only_new_engine(r):
    """Roles the old bot never sees: it drops hardware."""
    return r.get("track") == "hardware"


def parse_ts(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def day_bounds(day):
    start = dt.datetime.combine(day, dt.time(), dt.timezone.utc)
    return start, start + dt.timedelta(days=1)


def compare_detections(old_rows, new_rows, day, since=None):
    """old_rows/new_rows: dicts with url_key, ts (datetime), tier, company, title.
    since: the new engine's first run; earlier old detections can't be expected of it."""
    start, end = day_bounds(day)
    if since and since > start:
        start = since + TOL
    in_day = lambda r: start <= r["ts"] < end  # noqa: E731

    def index(rows):
        out = {}
        for r in rows:
            out.setdefault(r["url_key"], []).append(r)
        return out

    old_by, new_by = index(old_rows), index(new_rows)

    def partner(r, other):
        cands = [o for o in other.get(r["url_key"], []) if abs(o["ts"] - r["ts"]) <= TOL]
        return min(cands, key=lambda o: abs(o["ts"] - r["ts"])) if cands else None

    missed, extra, tier_diff, matched = [], [], [], 0
    for r in filter(in_day, old_rows):
        m = partner(r, new_by)
        if m is None:
            missed.append(r)
        else:
            matched += 1
            if m["tier"] != r["tier"]:
                tier_diff.append((r, m))
    for r in filter(in_day, new_rows):
        if partner(r, old_by) is None and not only_new_engine(r):
            extra.append(r)
    return {"old": sum(map(in_day, old_rows)), "new": sum(map(in_day, new_rows)), "matched": matched,
            "missed_by_new": missed, "extra_in_new": extra, "tier_mismatch": tier_diff}


def compare_open_roles(old_payload, new_payload):
    old = {norm_url(r["url"]): r for r in old_payload["roles"]}
    new = {norm_url(r["url"]): r for r in new_payload["roles"]}
    only_old = sorted(set(old) - set(new))
    only_new = sorted(k for k in set(new) - set(old) if not only_new_engine(new[k]))
    field_diff = []
    for k in sorted(set(old) & set(new)):
        o, n = old[k], new[k]
        diffs = ["tier"] if o.get("tier") != n.get("tier") else []
        if legacy_track(o.get("track")) != legacy_track(n.get("track")):
            diffs.append("track")
        if abs(parse_ts(o["first_seen"]) - parse_ts(n["first_seen"])) > TOL:
            diffs.append("first_seen")
        if diffs:
            field_diff.append((k, diffs, o, n))
    churn = (len(only_old) + len(only_new)) / max(1, len(old))
    return {"old": len(old), "new": len(new), "only_old": only_old, "only_new": only_new,
            "field_diff": field_diff, "churn": churn,
            "old_generated_at": old_payload.get("generated_at"),
            "new_generated_at": new_payload.get("generated_at")}


def verdict(det, roles, health):
    problems = []
    if det["missed_by_new"]:
        problems.append(f"{len(det['missed_by_new'])} detections missed by new")
    if det["extra_in_new"]:
        problems.append(f"{len(det['extra_in_new'])} extra detections in new")
    if det["tier_mismatch"]:
        problems.append(f"{len(det['tier_mismatch'])} tier mismatches")
    if roles is not None:
        if roles["field_diff"]:
            problems.append(f"{len(roles['field_diff'])} open roles with different fields")
        if roles["churn"] > OPEN_ROLES_DIFF_OK:
            problems.append(f"open roles differ by {roles['churn']:.1%}")
    if health["failed"] or health["aborted"]:
        problems.append(f"{health['failed']} failed / {health['aborted']} aborted runs")
    return problems


def render(day, det, roles, health, problems):
    line = lambda r: f"- {r['ts']:%H:%M} {r['tier']} {r['company']} | {r['title']} | {r['url_key']}"  # noqa: E731
    out = [f"# Shadow comparison {day}: {'PASS' if not problems else 'MISMATCH'}", ""]
    out += [f"- {p}" for p in problems] or ["- everything matched"]
    if det.get("since"):
        out += ["", f"(partial day: the new engine started at {det['since']}; compared from 45 min after that)"]
    out += ["", "## Detections",
            f"old {det['old']} / new {det['new']} / matched {det['matched']}"]
    for name in ("missed_by_new", "extra_in_new"):
        if det[name]:
            out += ["", f"### {name} ({len(det[name])})"] + [line(r) for r in det[name][:SAMPLE]]
    if det["tier_mismatch"]:
        out += ["", "### tier_mismatch"] + [f"- {o['url_key']}: old {o['tier']} new {n['tier']}"
                                            for o, n in det["tier_mismatch"][:SAMPLE]]
    if roles is not None:
        out += ["", "## Open roles",
                f"old {roles['old']} @ {roles['old_generated_at']} / new {roles['new']} @ {roles['new_generated_at']}",
                f"only in old {len(roles['only_old'])}, only in new {len(roles['only_new'])}, "
                f"field differences {len(roles['field_diff'])}"]
        out += [f"- only old: {k}" for k in roles["only_old"][:SAMPLE]]
        out += [f"- only new: {k}" for k in roles["only_new"][:SAMPLE]]
        out += [f"- {k}: {', '.join(d)}" for k, d, _, _ in roles["field_diff"][:SAMPLE]]
    out += ["", "## New engine health",
            f"runs {health['runs']} (ok {health['ok']}, failed {health['failed']}, aborted {health['aborted']})"]
    return "\n".join(out) + "\n"


def load_old_log(path, start, end):
    rows = []
    with open(os.path.join(path, "log.csv"), encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            ts = parse_ts(r["ts"])
            if start - TOL <= ts < end + TOL:
                rows.append({"url_key": norm_url(r["url"]), "ts": ts, "tier": r["tier"],
                             "company": r["company"], "title": r["title"]})
    return rows


def load_new_detections(conn, start, end):
    cur = conn.execute(
        "select url_key, ts, tier, company, title, track from detections "
        "where run_id is not null and ts >= %s and ts < %s", (start - TOL, end + TOL))
    return [dict(zip(("url_key", "ts", "tier", "company", "title", "track"), r)) for r in cur]


def first_run(conn):
    return conn.execute("select min(started_at) from runs where status = 'ok'").fetchone()[0]


def load_health(conn, start, end):
    rows = conn.execute("select status, count(*) from runs where started_at >= %s and started_at < %s "
                        "group by status", (start, end)).fetchall()
    c = dict(rows)
    return {"runs": sum(c.values()), "ok": c.get("ok", 0), "failed": c.get("failed", 0),
            "aborted": c.get("aborted", 0)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--old", required=True)
    ap.add_argument("--feed")
    ap.add_argument("--day")
    a = ap.parse_args()
    day = (dt.date.fromisoformat(a.day) if a.day
           else dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1))
    start, end = day_bounds(day)

    roles = None
    if a.feed and os.path.exists(a.feed):
        with open(os.path.join(a.old, "open_roles.json"), encoding="utf-8") as f:
            old_payload = json.load(f)
        with open(a.feed, encoding="utf-8") as f:
            new_payload = json.load(f)
        roles = compare_open_roles(old_payload, new_payload)

    with db.connect() as conn:
        since = first_run(conn)
        if since is None or since >= end:
            raise SystemExit(f"[compare] the new engine has no successful run before the end of {day}")
        det = compare_detections(load_old_log(a.old, start, end), load_new_detections(conn, start, end), day, since)
        det["since"] = since.isoformat() if since > start else None
        health = load_health(conn, start, end)
        problems = verdict(det, roles, health)
        report = render(day, det, roles, health, problems)
        summary = {"problems": problems, "detections": {k: v if isinstance(v, (int, str)) or v is None
                                                        else len(v) for k, v in det.items()},
                   "health": health, "report": report}
        conn.execute("insert into shadow_reports (day, ok, summary) values (%s, %s, %s) "
                     "on conflict (day) do update set ok = excluded.ok, summary = excluded.summary, "
                     "created_at = now()", (day, not problems, Jsonb(summary)))

    print(report)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a", encoding="utf-8") as f:
            f.write(report)
    if problems:
        ops.alert(f"shadow {day}: " + "; ".join(problems), title="shadow mismatch")


if __name__ == "__main__":
    main()
