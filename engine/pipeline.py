"""The decision logic of internship-alerts/main.py, ported 1:1 but without any I/O.

decide() takes what the old bot read from seen.json / seeded_sources.json and
returns what it would have written, logged and alerted. tests/test_parity.py runs
the old main.py and this on the same inputs and requires identical results.

Deliberate differences: records carry no per-run `last_seen` (nothing ever read it), and only keys
whose record actually changed are returned in `writes`. Since tracks: roles the old bot dropped
(hardware) are kept, and the first time they're seen they're recorded quietly, dated when the source
says they were posted, rather than arriving all at once as new; test_parity compares with those set aside.
"""
import datetime
import re
from dataclasses import dataclass, field

from . import classify, config

RECORD_FIELDS = ("is_open", "tier", "track", "company", "title", "first_seen", "seeded")


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _content_key(p):
    def n(s):
        return re.sub(r"[^a-z0-9]", "", (s or "").lower())
    return (n(p["company"]), n(p["title"]), n(p["location"]))


def dedupe(postings):
    merged = {}
    for p in postings:
        k = p["url_key"]
        if not k:
            continue
        cur = merged.get(k)
        if cur is None:
            p["keys"], p["sources"] = {k}, {p["source"]}
            p["legacy_keys"] = {p["legacy_key"]} if p.get("legacy_key") else set()
            p["open_sources"] = {p["source"]} if p["is_open"] else set()
            merged[k] = p
        else:
            cur["sources"].add(p["source"])
            if p.get("legacy_key"):
                cur["legacy_keys"].add(p["legacy_key"])
            if p["is_open"]:
                cur["open_sources"].add(p["source"])
            cur["is_open"] = cur["is_open"] or p["is_open"]
            cur["quiet_new"] = cur.get("quiet_new", False) and p.get("quiet_new", False)
            cur["posted"] = cur.get("posted") or p.get("posted")
            if len(p["location"]) > len(cur["location"]):
                cur["location"] = p["location"]
            if not cur.get("season") and p.get("season"):
                cur["season"] = p["season"]
    by_content = {}
    for p in merged.values():
        ck = _content_key(p)
        if not (ck[0] and ck[1]):
            ck = ("url", p["url_key"])
        cur = by_content.get(ck)
        if cur is None:
            by_content[ck] = p
        else:
            rep = cur if cur["url_key"] <= p["url_key"] else p
            rep["keys"] = cur["keys"] | p["keys"]
            rep["legacy_keys"] = cur["legacy_keys"] | p["legacy_keys"]
            rep["sources"] = cur["sources"] | p["sources"]
            rep["open_sources"] = cur["open_sources"] | p["open_sources"]
            rep["category"] = cur.get("category") or p.get("category") or ""
            rep["is_open"] = cur["is_open"] or p["is_open"]
            rep["quiet_new"] = cur.get("quiet_new", False) and p.get("quiet_new", False)
            rep["posted"] = cur.get("posted") or p.get("posted")
            if not rep.get("season") and p.get("season"):
                rep["season"] = p["season"]
            by_content[ck] = rep
    return list(by_content.values())


def bootstrap_seeded(raw, state):
    known, total = {}, {}
    for p in raw:
        if not p["url_key"]:
            continue
        s = p["source"]
        total[s] = total.get(s, 0) + 1
        known[s] = known.get(s, 0) + (p["url_key"] in state)
    seeded = {s for s in total if known[s] / total[s] >= 0.9}
    for s in sorted(total):
        print(f"[seed] bootstrap {s}: {known[s]}/{total[s]} known -> {'seeded' if s in seeded else 'NEW (silent first run)'}")
    return seeded


def same_record(a, b):
    """True if two seen-records agree on every field that matters (last_seen ignored)."""
    for f in RECORD_FIELDS:
        x, y = a.get(f), b.get(f)
        if f == "seeded":
            x, y = bool(x), bool(y)
        if x != y:
            return False
    return True


@dataclass
class Result:
    seeding: bool
    postings: int
    seeded_after: set
    writes: dict = field(default_factory=dict)      # url_key -> record
    log_rows: list = field(default_factory=list)    # (posting, tier)
    a_new: list = field(default_factory=list)
    b_new: list = field(default_factory=list)
    open_roles: list = field(default_factory=list)
    flood: bool = False

    @property
    def should_notify(self):
        return not self.seeding and bool(self.a_new or self.b_new or self.log_rows)


def decide(raw, errors, state, seeded, now):
    """raw/errors: sources.fetch_all() output. state: {url_key: record} or None on the very
    first run. seeded: set of seeded sources, or None if never recorded. now: ISO 'Z' string."""
    postings = dedupe(raw)
    print(f"[info] {len(postings)} unique postings after dedupe")

    seeding = state is None
    if seeding:
        state = {}
        print("[seed] first run: recording current postings WITHOUT notifying")
    state = dict(state)  # working copy; the old bot mutated its dict as it went

    if seeded is None:
        seeded = set() if seeding else bootstrap_seeded(raw, state)
    seeded = set(seeded)
    fetched = {p["source"] for p in raw}
    for s in sorted(fetched - seeded):
        print(f"[seed] source {s} is new: recording its postings WITHOUT notifying")

    res = Result(seeding=seeding, postings=len(postings), seeded_after=seeded | (fetched - set(errors)))
    quiet = config.QUIET_SEED not in seeded  # hardware hasn't been recorded yet: add it without alerting
    if any(p.get("quiet_new") for p in postings):
        if quiet:
            print("[seed] hardware roles are new to the engine: recording them WITHOUT notifying")
        res.seeded_after.add(config.QUIET_SEED)
    # New role keys (sources.norm_url): a role known under its old key is recorded quietly, once.
    # The marker is only set after a run where every source answered, so a source that was down
    # during the switch still gets its known roles recorded quietly when it comes back.
    rekeying = not seeding and config.KEYS_SEED not in seeded
    if config.KEYS_SEED not in seeded and not errors:
        res.seeded_after.add(config.KEYS_SEED)

    for p in postings:
        key = p["url_key"]
        if not key:
            continue
        tier = classify.tier_for(p)
        p["track"] = classify.track_for(p)
        prev = next((state[k] for k in sorted(p["keys"]) if k in state), None)
        hush = quiet and p.get("quiet_new", False)
        # Known under its old key: same role, new key. Recorded quietly, keeping the old date.
        old = None
        if prev is None and rekeying:
            old = next((state[k] for k in sorted(p.get("legacy_keys", ())) if k in state), None)
            hush = hush or old is not None
        # A quietly-added role is dated when its source says it was posted, so it doesn't top "newest".
        # A re-keyed role keeps the date it was first seen under its old key.
        first = ((prev or {}).get("first_seen") or (old or {}).get("first_seen")
                 or (p.get("posted") if hush and p.get("posted") else None) or now)
        if p["is_open"] and tier in ("A", "B"):
            res.open_roles.append({
                "tier": tier,
                "track": p["track"],
                "company": p["company"],
                "title": p["title"],
                "location": p["location"],
                "season": p.get("season") or "",
                "sponsorship": p.get("sponsorship") or "",
                "source": p["source"],
                "url": p["url"],
                "first_seen": first,
            })
        reopened = (bool(prev) and not prev.get("is_open", True) and p["is_open"]
                    and bool(p["open_sources"] & seeded))
        is_new = prev is None or reopened
        alert = is_new and not seeding and bool(p["sources"] & seeded) and not hush

        record = {
            "is_open": p["is_open"],
            "tier": tier,
            "track": p["track"],
            "company": p["company"],
            "title": p["title"],
            "first_seen": first,
        }
        if (prev or {}).get("seeded") or (prev is None and not alert):
            record["seeded"] = True
        for k in p["keys"]:
            old = state.get(k)
            if old is None or not same_record(old, record):
                res.writes[k] = record
            state[k] = record

        if alert:
            res.log_rows.append((p, tier))
            if tier == "A":
                res.a_new.append(p)
            elif tier == "B":
                res.b_new.append(p)

    res.open_roles.sort(key=lambda r: (r["tier"], r["company"].lower(), r["location"].lower()))
    res.flood = len(res.a_new) + len(res.b_new) > config.FLOOD_LIMIT
    return res


def open_roles_payload(open_roles, now):
    return {
        "generated_at": now,
        "counts": {
            "target": sum(1 for r in open_roles if r["tier"] == "A"),
            "relevant": sum(1 for r in open_roles if r["tier"] == "B"),
        },
        "roles": open_roles,
    }
