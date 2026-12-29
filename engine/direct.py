"""Direct sources, in test mode: read companies' own job boards on Greenhouse, Lever and Ashby and record
when each early-career role first appeared there, next to when the public trackers first listed it.

Nothing here alerts or changes the board. scripts/direct_report.py compares the two once a day, so we
can see whether going to the source is actually faster before switching anything on.

Which boards: every Greenhouse/Lever/Ashby board the trackers' own links point to, plus
config.DIRECT_PINNED for target companies. Boards are remembered, so the list only grows (capped).

How a run goes, so test mode never delays alerts and never wakes the database on its own:
  1. engine.run (its usual database visit): writes the roles the previous board check found, plus the
     roles the trackers list for the first time, and saves the board list for step 2.
  2. the feed is published.
  3. python -m engine.direct (no database access at all): reads the boards and keeps what it found in
     the saved state for step 1 of the next run. Each role keeps the time of the run that saw it.

Cost (see the efficiency rule): requests ask for gzip and send the board's ETag from the last run, so an
unchanged board answers 304 with no body. Only roles not recorded before are written to Neon, during a
visit the engine makes anyway. DIRECT_MODE=off turns all of it off.
"""
import concurrent.futures
import gzip
import io
import json
import os
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from . import classify, config

API = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{slug}/jobs",
    "lever": "https://api.lever.co/v0/postings/{slug}?mode=json",
    "lever_eu": "https://api.eu.lever.co/v0/postings/{slug}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{slug}",
}
USER_AGENT = "grind-backend/1.0 (job board reader; https://www.magbadelojr.com/grind)"
MAX_BOARDS = 1000         # a hard cap, whatever the trackers link to (598 boards in Dec 2026)
MAX_BYTES = 30_000_000    # per board, after decompression
DEADLINE_S = 90           # the whole check; boards not reached in time are tried next run
WORKERS = 4               # gentle: at most 4 requests in flight across all three services
DEAD_AFTER = 5            # failures in a row before a board is only retried once a day
DEAD_RETRY_S = 24 * 3600
MARKER = "direct:v1"      # in seeded_sources once the first run has recorded what already existed
MAX_PENDING = 20_000      # roles waiting for the next run to write; a cap, never reached in practice

_BOARD_PATTERNS = (
    ("greenhouse", re.compile(r"^https?://(?:boards|job-boards)\.greenhouse\.io/(?!embed(?:/|$))([a-z0-9_-]+)", re.I)),
    ("greenhouse", re.compile(r"^https?://(?:boards|job-boards)\.greenhouse\.io/embed/job_(?:app|board)\?(?:[^#]*&)?for=([a-z0-9_-]+)", re.I)),
    ("lever", re.compile(r"^https?://jobs\.lever\.co/([a-z0-9_.-]+)", re.I)),
    ("lever_eu", re.compile(r"^https?://jobs\.eu\.lever\.co/([a-z0-9_.-]+)", re.I)),
    ("ashby", re.compile(r"^https?://jobs\.ashbyhq\.com/([^/?#]+)", re.I)),
)
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"
_KEY_PATTERNS = (
    ("greenhouse", re.compile(r"[?&]gh_jid=(\d+)")),
    ("greenhouse", re.compile(r"greenhouse\.io/[a-z0-9_-]+/jobs/(\d+)")),
    ("greenhouse", re.compile(r"greenhouse\.io/embed/job_app\?[^#]*\btoken=(\d+)")),
    ("lever", re.compile(r"jobs\.(?:eu\.)?lever\.co/[a-z0-9_.-]+/(" + _UUID + ")")),
    ("ashby", re.compile(r"jobs\.ashbyhq\.com/[^/?#]+/(" + _UUID + ")")),
)
# Whole words only: "intern" must not match "International" or "Internal" on a company's full board.
_EARLY = re.compile(r"\b(interns?|internships?|co-?op|new[- ]?grad(?:uate)?s?|graduate|university grad|campus"
                    r"|students?|apprentices?(?:hip)?|early[- ]career|summer (?:analyst|associate))\b")


def enabled():
    return (os.environ.get("DIRECT_MODE") or "shadow").lower() != "off"


def board_of(url):
    """'greenhouse/stripe' for a link on a board we can read, else None. The board name keeps its letter
    case and is decoded once: Lever names are case-sensitive (jobs.lever.co/Wayground works, /wayground
    is a 404), and Ashby names can contain spaces (%20), which _fetch encodes again."""
    u = (url or "").strip()
    for ats, rx in _BOARD_PATTERNS:
        m = rx.search(u)
        if m:
            return f"{ats}/{urllib.parse.unquote(m.group(1))}"
    return None


def ats_key(url):
    """The role's id in its hiring tool ('greenhouse:8128745'), the same whichever site links to it.
    stripe.com/jobs/search?gh_jid=8128745 and boards.greenhouse.io/stripe/jobs/8128745 are one role."""
    u = (url or "").strip().lower()
    for ats, rx in _KEY_PATTERNS:
        m = rx.search(u)
        if m:
            return f"{ats}:{m.group(1)}"
    return None


def is_early_career(title, kind=""):
    t = (title or "").lower()
    if not (_EARLY.search(t) or "intern" in (kind or "").lower()):
        return False
    return classify.is_intern_role(title, intern_list=True)  # still drops senior / manager / PhD roles


def discover(raw, known=None):
    """{board: company name}. The list only grows: pinned target boards first, then boards with open roles
    on the trackers, then the rest of the trackers' boards, then every board found on an earlier run
    (known), so a company stays watched after its roles leave the trackers. The cap cuts the end."""
    found = {}
    for p in sorted(raw, key=lambda p: not p.get("is_open")):
        b = board_of(p.get("url"))
        if b and b not in found:
            found[b] = p.get("company") or b.split("/", 1)[1]
    boards, same = {}, set()  # one entry per board, whatever letter case the links used
    for b, company in [*config.DIRECT_PINNED.items(), *found.items(), *sorted((known or {}).items())]:
        if len(boards) >= MAX_BOARDS:
            break
        if b.lower() not in same:
            same.add(b.lower())
            boards[b] = company
    return boards


class TooManyRequests(Exception):
    pass


def _iso(v):
    if v in (None, ""):
        return None
    if isinstance(v, (int, float)):  # Lever: milliseconds
        return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(v / 1000))
    return str(v)


def parse(board, company, data):
    """Early-career roles on one board, as rows for direct_sightings."""
    ats = board.split("/", 1)[0]
    out = []
    if ats == "greenhouse":
        for j in data.get("jobs", []):
            out.append((j.get("id"), j.get("title"), (j.get("location") or {}).get("name"),
                        j.get("absolute_url"), None, j.get("first_published") or j.get("updated_at"), ""))
    elif ats in ("lever", "lever_eu"):
        for j in data if isinstance(data, list) else []:
            c = j.get("categories") or {}
            out.append((j.get("id"), j.get("text"), c.get("location"), j.get("hostedUrl"),
                        c.get("department") or c.get("team"), j.get("createdAt"), c.get("commitment") or ""))
    elif ats == "ashby":
        for j in data.get("jobs", []):
            if j.get("isListed") is False:
                continue
            out.append((j.get("id"), j.get("title"), j.get("location"), j.get("jobUrl"),
                        j.get("department"), j.get("publishedAt"), j.get("employmentType") or ""))
    key_ats = "lever" if ats == "lever_eu" else ats
    rows = []
    for job_id, title, location, url, department, posted, kind in out:
        if not job_id or not title or not is_early_career(title, kind):
            continue
        rows.append({"ats_key": f"{key_ats}:{str(job_id).lower()}", "board": board, "company": company,
                     "title": title.strip(), "location": (location or "").strip(), "url": url or "",
                     "department": (department or "").strip() or None, "posted_at": _iso(posted)})
    return rows


def _fetch(board, etag):
    ats, slug = board.split("/", 1)
    headers = {"User-Agent": USER_AGENT, "Accept-Encoding": "gzip", "Accept": "application/json"}
    if etag:
        headers["If-None-Match"] = etag
    req = urllib.request.Request(API[ats].format(slug=urllib.parse.quote(slug)), headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(MAX_BYTES + 1)
            if r.headers.get("Content-Encoding") == "gzip":
                body = gzip.GzipFile(fileobj=io.BytesIO(body)).read(MAX_BYTES + 1)
            if len(body) > MAX_BYTES:
                raise ValueError("board too large")
            return "ok", r.headers.get("ETag"), json.loads(body), len(body)
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return "same", etag, None, 0
        if e.code in (429, 503):
            raise TooManyRequests(e.code)
        raise


def check(raw, previous, fetch=None, deadline_s=DEADLINE_S, clock=time.time):
    """Read every board once. previous: the direct part of the last run's saved state.
    Returns {"rows", "etags", "boards_ok" (read in full), "known", "fails", "stats"}; never raises."""
    fetch = fetch or _fetch
    prev = previous or {}
    boards = discover(raw, prev.get("known"))
    etags = dict(prev.get("etags") or {})
    fails = {b: list(v) for b, v in (prev.get("fails") or {}).items()}  # board -> [failures in a row, retry at]
    now = clock()
    due = [b for b in boards if not (b in fails and fails[b][0] >= DEAD_AFTER and fails[b][1] > now)]
    stats = {"boards": len(boards), "changed": 0, "unchanged": 0, "failed": 0, "late": 0, "resting": len(boards) - len(due),
             "throttled": 0, "bytes": 0}
    rows, ok = [], []
    backoff = {s: threading.Event() for s in {b.split("/", 1)[0] for b in due}}  # set on "too many requests"

    def guarded(board):
        service = board.split("/", 1)[0]
        if backoff[service].is_set():
            return "skipped", None, None, 0
        try:
            return fetch(board, etags.get(board))
        except TooManyRequests:
            backoff[service].set()
            return "throttled", None, None, 0

    def failed(board):
        n = fails.get(board, [0, 0])[0] + 1
        fails[board] = [n, now + DEAD_RETRY_S if n >= DEAD_AFTER else 0]
        stats["failed"] += 1

    pool = concurrent.futures.ThreadPoolExecutor(max_workers=WORKERS)
    futures = {pool.submit(guarded, b): b for b in due}
    try:
        for fut in concurrent.futures.as_completed(futures, timeout=deadline_s):
            b = futures[fut]
            try:
                status, etag, data, size = fut.result()
            except Exception:
                failed(b)
                continue
            if status in ("skipped", "throttled"):  # not the board's fault: tried again next run
                stats["throttled"] += 1
                continue
            fails.pop(b, None)
            if status == "same":  # nothing new; only a board read in full counts as seen
                stats["unchanged"] += 1
                continue
            try:
                rows.extend(parse(b, boards[b], data))
            except Exception:
                failed(b)
                continue
            stats["changed"] += 1
            stats["bytes"] += size
            ok.append(b)
            if etag:
                etags[b] = etag
            else:
                etags.pop(b, None)
    except concurrent.futures.TimeoutError:
        stats["late"] = len(due) - stats["changed"] - stats["unchanged"] - stats["failed"] - stats["throttled"]
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
    return {"rows": rows, "etags": etags, "boards_ok": ok, "known": boards, "fails": fails, "stats": stats}


def plan_trackers(raw, previous, now):
    """Engine step: roles the trackers list for the first time (by ats_key). The very first time, all of
    them are baseline: they were already listed before we started watching."""
    prev = previous or {}
    known = set(prev.get("known_tracker") or ())
    first = not prev.get("started")
    rows = []
    for p in raw:
        k = ats_key(p.get("url"))
        if not k or k in known:
            continue
        known.add(k)
        rows.append({"ats_key": k, "board": board_of(p.get("url")), "source": p.get("source") or "",
                     "first_seen": now, "baseline": first})
    return rows, sorted(known)


def plan_direct(result, previous, run_at):
    """Board-check step: roles not seen on the boards before, queued for the next engine step to write.
    Roles on a board read in full for the first time are baseline (they existed before we watched)."""
    prev = previous or {}
    known = set(prev.get("known_direct") or ())
    boards_seen = set(prev.get("boards_seen") or ())
    new = []
    for r in result["rows"]:
        if r["ats_key"] in known:
            continue
        known.add(r["ats_key"])
        new.append({**r, "first_seen": run_at, "baseline": r["board"] not in boards_seen})
    after = {**prev, "etags": result["etags"], "known": result.get("known") or prev.get("known") or {},
             "fails": result.get("fails") or {}, "known_direct": sorted(known),
             "boards_seen": sorted(boards_seen | set(result["boards_ok"])),
             "pending": (list(prev.get("pending") or []) + new)[-MAX_PENDING:]}
    return new, after


def main():
    """The board-check step (run.yml, after the feed is published). Never touches the database."""
    from . import statecache
    path = os.environ.get("GRIND_STATE_CACHE")
    if not enabled():
        print("[direct] off (DIRECT_MODE=off)")
        return
    data = statecache.load(path) if path else None
    prev = (data or {}).get("direct") or {}
    if not prev.get("known") or not prev.get("run_at"):
        print("[direct] no board list from the engine step yet; nothing to check this run")
        return
    result = check([], prev)
    new, after = plan_direct(result, prev, prev["run_at"])
    statecache.save(path, {**data, "direct": after})
    st = result["stats"]
    print(f"[direct] test mode: {st['boards']} boards ({st['changed']} changed, {st['unchanged']} unchanged, "
          f"{st['failed']} failed, {st['resting']} resting, {st['throttled']} held back, {st['late']} not reached, "
          f"{st['bytes'] // 1024} KB); new roles on boards {len(new)} "
          f"({sum(not r['baseline'] for r in new)} measured), written next run")


if __name__ == "__main__":
    main()
