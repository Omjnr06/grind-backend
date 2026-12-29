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

    def _version(self):
        return self.conn.execute("select version from seen_version").fetchone()[0]

    def _rows(self, keys=None):
        """{url_key: record} like seen.json: the whole table, or just `keys`."""
        state = {}
        sql = "select url_key, is_open, tier, track, company, title, first_seen, seeded from seen"
        with self.conn.cursor() as cur:
            if keys is None:
                cur.execute(sql)
            else:
                cur.execute(sql + " where url_key = any(%s)", (list(keys),))
            for k, is_open, tier, track, company, title, first_seen, seeded in cur:
                rec = {"is_open": is_open, "tier": tier, "company": company, "title": title,
                       "first_seen": iso(first_seen)}
                if track is not None:
                    rec["track"] = track
                if seeded:
                    rec["seeded"] = True
                state[k] = rec
        return state

    def load_state(self, cache=None):
        """{url_key: record} like seen.json, or None if nothing has ever been recorded.

        cache: a copy saved by an earlier run (engine.statecache). It's used instead of downloading
        the table only if its version still matches seen_version, i.e. nothing has touched `seen`
        since; otherwise the table is read as before. Either way the answer is the same."""
        with self.conn.transaction():
            # one snapshot for the counter and the rows, so they can't disagree
            self.conn.execute("set transaction isolation level repeatable read")
            self.version = self._version()
            if cache and cache.get("version") == self.version:
                self.state, self.read_from = cache["state"], "cache"
            else:
                self.state, self.read_from = self._rows(), "database"
        self.cache_after = None
        return dict(self.state) or None

    def load_seeded(self):
        rows = self.conn.execute("select source from seeded_sources").fetchall()
        return {r[0] for r in rows} or None

    def commit(self, run_id, result, now, finish):
        """Write everything a successful run produced, all-or-nothing."""
        with self.conn.transaction():
            # Lock the counter: nobody else can change `seen` until this commits. If it moved since
            # load_state, someone else changed `seen` in between, so this run's copy can't be kept.
            before = self.conn.execute("select version from seen_version for update").fetchone()[0]
            keep_copy = getattr(self, "version", None) == before and getattr(self, "state", None) is not None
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
            if keep_copy:
                # Read back only the rows this run wrote (exactly as the database stored them), so
                # the copy matches the table without downloading the rest of it.
                self.state.update(self._rows(result.writes) if result.writes else {})
                self.cache_after = {"version": self._version(), "state": self.state}
            else:
                self.cache_after = None


    def record_direct(self, direct_rows, tracker_rows, marker):
        """Direct-sources test mode: add new sightings (never update), then the first-check marker."""
        with self.conn.transaction():
            with self.conn.cursor() as cur:
                cur.executemany(
                    """insert into direct_sightings (ats_key, board, company, title, location, url, department,
                                                     posted_at, first_seen, baseline)
                       values (%(ats_key)s, %(board)s, %(company)s, %(title)s, %(location)s, %(url)s,
                               %(department)s, %(posted_at)s, %(first_seen)s, %(baseline)s)
                       on conflict (ats_key) do nothing""", direct_rows)
                cur.executemany(
                    """insert into tracker_sightings (ats_key, board, source, first_seen, baseline)
                       values (%(ats_key)s, %(board)s, %(source)s, %(first_seen)s, %(baseline)s)
                       on conflict (ats_key) do nothing""", tracker_rows)
                cur.execute("insert into seeded_sources (source) values (%s) on conflict do nothing", (marker,))


class MemoryStore:
    """Same interface, in memory. Used by tests."""

    def __init__(self, state=None, seeded=None):
        self.state = dict(state or {})
        self.seeded = set(seeded or ())
        self.detections = []
        self.runs = {}
        self.direct, self.tracker = {}, {}

    def start_run(self, now):
        run_id = len(self.runs) + 1
        self.runs[run_id] = {"started_at": now, "status": "running"}
        return run_id

    def finish_run(self, run_id, status, **fields):
        self.runs[run_id].update(status=status, **fields)

    def last_ok_source_counts(self):
        ok = [r for r in self.runs.values() if r["status"] == "ok" and r.get("source_counts")]
        return ok[-1]["source_counts"] if ok else None

    def load_state(self, cache=None):
        return json.loads(json.dumps(self.state)) or None

    def load_seeded(self):
        return set(self.seeded) or None

    def commit(self, run_id, result, now, finish):
        for k, r in result.writes.items():
            self.state[k] = dict(r)
        self.seeded |= result.seeded_after
        self.detections += [{"run_id": run_id, **detection_row(p, t, now)} for p, t in result.log_rows]
        self.finish_run(run_id, "ok", **finish)

    def record_direct(self, direct_rows, tracker_rows, marker):
        for r in direct_rows:
            self.direct.setdefault(r["ats_key"], dict(r))
        for r in tracker_rows:
            self.tracker.setdefault(r["ats_key"], dict(r))
        self.seeded.add(marker)
