"""Daily report for direct sources (test mode): did the companies' own boards show roles before the public
trackers did? Prints totals only (Actions logs are public). One small query; Neon sends back one row.

    python -m scripts.direct_report [--days 7]
"""
import argparse
import os

from engine import db

SQL = """
with d as (select ats_key, first_seen, posted_at from direct_sightings
           where not baseline and first_seen >= now() - make_interval(days => %(days)s)),
     t as (select ats_key, board, first_seen from tracker_sightings
           where not baseline and first_seen >= now() - make_interval(days => %(days)s)),
     both_ as (select extract(epoch from t.first_seen - d.first_seen) / 3600.0 as lead_h
               from d join t using (ats_key))
select
  (select count(*) from both_)                                            as both_saw,
  (select count(*) from both_ where lead_h > 0)                           as board_first,
  (select count(*) from both_ where lead_h < 0)                           as tracker_first,
  (select count(*) from both_ where lead_h = 0)                           as same_run,
  (select percentile_cont(0.5) within group (order by lead_h) from both_) as median_lead_h,
  (select percentile_cont(0.9) within group (order by lead_h) from both_) as p90_lead_h,
  (select count(*) from d where not exists
     (select 1 from tracker_sightings x where x.ats_key = d.ats_key))     as only_on_boards,
  (select count(*) from t where t.board is not null and not exists
     (select 1 from direct_sightings x where x.ats_key = t.ats_key))      as only_on_trackers,
  (select count(distinct board) from direct_sightings)                    as boards_watched
"""


def report(conn, days):
    cols = ("both_saw", "board_first", "tracker_first", "same_run", "median_lead_h", "p90_lead_h",
            "only_on_boards", "only_on_trackers", "boards_watched")
    return dict(zip(cols, conn.execute(SQL, {"days": days}).fetchone()))


def render(r, days):
    h = lambda v: "n/a" if v is None else f"{v:.1f} h"  # noqa: E731
    return "\n".join([
        f"## Direct sources, test mode (last {days} days)",
        "",
        f"- Roles both the boards and the trackers had: {r['both_saw']}",
        f"- Board first: {r['board_first']}; tracker first: {r['tracker_first']}; same run: {r['same_run']}",
        f"- How much earlier the board had it: median {h(r['median_lead_h'])}, 90th percentile {h(r['p90_lead_h'])}",
        f"- Only on the boards so far: {r['only_on_boards']} (includes business roles the trackers don't cover)",
        f"- On a watched board's tracker link but not seen on the board: {r['only_on_trackers']}",
        f"- Boards watched: {r['boards_watched']}",
    ])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=7)
    days = ap.parse_args().days
    with db.connect() as conn:
        text = render(report(conn, days), days)
    print(text)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(text + "\n")


if __name__ == "__main__":
    main()
