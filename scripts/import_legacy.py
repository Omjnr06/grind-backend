"""One-time import of the old bot's state (a checkout of Omjnr06/Grind@bot-state).

    python -m scripts.import_legacy <path-to-bot-state-checkout>

Copies seen.json -> seen, seeded_sources.json -> seeded_sources, log.csv -> detections.
Refuses to run if any of those tables already has rows, so it can't double-import.
"""
import csv
import json
import os
import sys

from engine import db
from engine.sources import norm_url


def load(path):
    with open(os.path.join(path, "seen.json"), encoding="utf-8") as f:
        seen = json.load(f)
    with open(os.path.join(path, "seeded_sources.json"), encoding="utf-8") as f:
        seeded = json.load(f)
    with open(os.path.join(path, "log.csv"), encoding="utf-8", newline="") as f:
        log = list(csv.DictReader(f))
    return seen, seeded, log


def import_into(conn, seen, seeded, log):
    for table in ("seen", "seeded_sources", "detections"):
        n = conn.execute(f"select count(*) from {table}").fetchone()[0]
        if n:
            raise SystemExit(f"[import] refusing: {table} already has {n} rows")
    with conn.transaction():
        with conn.cursor() as cur:
            with cur.copy("copy seen (url_key, is_open, tier, track, company, title, first_seen, "
                          "last_changed, seeded) from stdin") as cp:
                for k, r in seen.items():
                    cp.write_row((k, r["is_open"], r["tier"], r.get("track"), r["company"], r["title"],
                                  r["first_seen"], r.get("last_seen") or r["first_seen"], bool(r.get("seeded"))))
            cur.executemany("insert into seeded_sources (source) values (%s)", [(s,) for s in seeded])
            with cur.copy("copy detections (ts, url_key, tier, company, title, location, season, "
                          "sponsorship, source, url) from stdin") as cp:
                for r in log:
                    cp.write_row((r["ts"], norm_url(r["url"]), r["tier"], r["company"], r["title"],
                                  r["location"], r["season"], r["sponsorship"], r["source"], r["url"]))
    counts = {t: conn.execute(f"select count(*) from {t}").fetchone()[0]
              for t in ("seen", "seeded_sources", "detections")}
    expected = {"seen": len(seen), "seeded_sources": len(seeded), "detections": len(log)}
    print(f"[import] imported {counts} (expected {expected})")
    if counts != expected:
        raise SystemExit("[import] counts don't match the files")
    return counts


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    seen, seeded, log = load(sys.argv[1])
    with db.connect() as conn:
        db.migrate(conn)
        import_into(conn, seen, seeded, log)


if __name__ == "__main__":
    main()
