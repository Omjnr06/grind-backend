"""Daily cleanup: removed applications after 30 days, expired sign-in links and sessions,
stale rate-limit counters. Runs as the database owner (row-level security doesn't apply)."""
import time

from engine import db

KEEP_REMOVED_DAYS = 30


def cleanup(conn):
    stale_ms = int(time.time() * 1000) - 24 * 3600 * 1000
    counts = {}
    with conn.transaction():
        counts["applications"] = conn.execute(
            "delete from applications where archived_at < now() - make_interval(days => %s)",
            (KEEP_REMOVED_DAYS,)).rowcount
        counts["verification"] = conn.execute(
            """delete from "verification" where "expiresAt" < now() - interval '1 day'""").rowcount
        counts["session"] = conn.execute("""delete from "session" where "expiresAt" < now()""").rowcount
        counts["rateLimit"] = conn.execute(
            """delete from "rateLimit" where "lastRequest" < %s""", (stale_ms,)).rowcount
    return counts


def main():
    with db.connect() as conn:
        print(f"[cleanup] removed {cleanup(conn)}")


if __name__ == "__main__":
    main()
