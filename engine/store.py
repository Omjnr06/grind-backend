"""Where the engine keeps its state. PgStore = Neon/Postgres; MemoryStore = tests."""
import datetime
import json

from psycopg.types.json import Jsonb


def iso(ts):
    """timestamptz -> the old bot's 'YYYY-MM-DDTHH:MM:SSZ' format."""
    return ts.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def detection_row(p, tier, now):
    return {
        "ts": now, "url_key": p["url_key"], "tier": tier, "track": p.get("track"),
        "company": p["company"], "title": p["title"], "location": p["location"],
        "season": p.get("season", ""), "sponsorship": p.get("sponsorship", ""),
        "source": p["source"], "url": p["url"],
    }


class PgStore:
    def __init__(self, conn):
        self.conn = conn

    def start_run(self, now):
        return self.conn.execute(
            "insert into runs (started_at, status) values (%s, 'running') returning id", (now,)
        ).fetchone()[0]

    def finish_run(self, run_id, status, **fields):
        cols = ["finished_at = now()", "status = %s"]
        vals = [status]
        for k, v in fields.items():
            cols.append(f"{k} = %s")
            vals.append(Jsonb(v) if k in ("source_counts", "errors") else v)
        self.conn.execute(f"update runs set {', '.join(cols)} where id = %s", (*vals, run_id))

    def last_ok_source_counts(self):
        row = self.conn.execute(
            "select source_counts from runs where status = 'ok' and source_counts is not null "
            "order by started_at desc limit 1").fetchone()
        return row[0] if row else None

    def load_state(self):
        """{url_key: record} like seen.json, or None if nothing has ever been recorded."""
        state = {}
        with self.conn.cursor() as cur:
            cur.execute("select url_key, is_open, tier, track, company, title, first_seen, seeded from seen")
            for k, is_open, tier, track, company, title, first_seen, seeded in cur:
                rec = {"is_open": is_open, "tier": tier, "company": company, "title": title,
                       "first_seen": iso(first_seen)}
                if track is not None:
                    rec["track"] = track
                if seeded:
                    rec["seeded"] = True
                state[k] = rec
        return state or None

    def load_seeded(self):
        rows = self.conn.execute("select source from seeded_sources").fetchall()
        return {r[0] for r in rows} or None

    def commit(self, run_id, result, now, finish):
        """Write everything a successful run produced, all-or-nothing."""
        with self.conn.transaction():
            with self.conn.cursor() as cur:
                cur.executemany(
                    """insert into seen (url_key, is_open, tier, track, company, title, first_seen, last_changed, seeded)
                       values (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                       on conflict (url_key) do update set
                         is_open = excluded.is_open, tier = excluded.tier, track = excluded.track,
                         company = excluded.company, title = excluded.title, first_seen = excluded.first_seen,
                         last_changed = excluded.last_changed, seeded = excluded.seeded""",
                    [(k, r["is_open"], r["tier"], r.get("track"), r["company"], r["title"],
                      r["first_seen"], now, bool(r.get("seeded"))) for k, r in result.writes.items()])
                cur.executemany(
                    "insert into seeded_sources (source) values (%s) on conflict do nothing",
                    [(s,) for s in sorted(result.seeded_after)])
                cur.executemany(
                    """insert into detections (run_id, ts, url_key, tier, track, company, title, location,
                                               season, sponsorship, source, url)
                       values (%(run_id)s, %(ts)s, %(url_key)s, %(tier)s, %(track)s, %(company)s, %(title)s,
                               %(location)s, %(season)s, %(sponsorship)s, %(source)s, %(url)s)""",
                    [{"run_id": run_id, **detection_row(p, t, now)} for p, t in result.log_rows])
            self.finish_run(run_id, "ok", **finish)


class MemoryStore:
    """Same interface, in memory. Used by tests."""

    def __init__(self, state=None, seeded=None):
        self.state = dict(state or {})
        self.seeded = set(seeded or ())
        self.detections = []
        self.runs = {}

    def start_run(self, now):
        run_id = len(self.runs) + 1
        self.runs[run_id] = {"started_at": now, "status": "running"}
        return run_id

    def finish_run(self, run_id, status, **fields):
        self.runs[run_id].update(status=status, **fields)

    def last_ok_source_counts(self):
        ok = [r for r in self.runs.values() if r["status"] == "ok" and r.get("source_counts")]
        return ok[-1]["source_counts"] if ok else None

    def load_state(self):
        return json.loads(json.dumps(self.state)) or None

    def load_seeded(self):
        return set(self.seeded) or None

    def commit(self, run_id, result, now, finish):
        for k, r in result.writes.items():
            self.state[k] = dict(r)
        self.seeded |= result.seeded_after
        self.detections += [{"run_id": run_id, **detection_row(p, t, now)} for p, t in result.log_rows]
        self.finish_run(run_id, "ok", **finish)
