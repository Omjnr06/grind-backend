"""One-off, Dec 2026: give saved applications the new role key (engine.sources.norm_url), which keeps
the job id from links like careers.ibm.com/.../JobDetail?jobId=128497. Under the old key, two different
roles at such a company looked like one link, so the second couldn't be saved ("already tracking").

Dry run unless APPLY=true. Prints counts only (Actions logs are public). Safe to re-run: rows that
already have the right key are left alone. Runs as the database owner, like the cleanup job.
"""
import collections
import os

from engine import db
from engine.sources import norm_url


def plan(conn):
    """(rows checked, [(new_key, id)] to change, rows skipped because the new key is taken)."""
    rows = conn.execute(
        "select id, user_id, link, url_key, archived_at is null from applications where link is not null"
    ).fetchall()
    target = {r[0]: (norm_url(r[2]) or None) for r in rows}
    # An active row's new key must stay unique per person (applications_one_per_link).
    taken = collections.Counter((r[1], target[r[0]]) for r in rows if r[4] and target[r[0]])
    changes, skipped = [], 0
    for app_id, user_id, _link, key, active in rows:
        new = target[app_id]
        if new == key:
            continue
        if active and new and taken[(user_id, new)] > 1:
            skipped += 1  # two active rows would end up on one key: leave both for a person to sort out
            continue
        changes.append((new, app_id))
    return len(rows), changes, skipped


def rekey(conn, apply):
    checked, changes, skipped = plan(conn)
    if apply and changes:
        with conn.transaction():
            # Not a user's edit: don't bump updated_at (it feeds "last active" in the usage stats).
            conn.execute("alter table applications disable trigger applications_touch")
            with conn.cursor() as cur:
                cur.executemany("update applications set url_key = %s where id = %s", changes)
            conn.execute("alter table applications enable trigger applications_touch")
    return {"checked": checked, "changed": len(changes) if apply else 0,
            "would_change": len(changes), "skipped": skipped}


def main():
    apply = os.environ.get("APPLY", "").lower() == "true"
    with db.connect() as conn:
        out = rekey(conn, apply)
    print(f"[rekey] {'APPLIED' if apply else 'dry run'}: {out}")


if __name__ == "__main__":
    main()
