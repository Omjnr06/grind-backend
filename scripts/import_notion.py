"""Copies Junior's Notion applications database into his Grind account (the one `owner` user).

    python -m scripts.import_notion            # dry run: reads Notion, writes nothing, shows what would change
    APPLY=true python -m scripts.import_notion # writes

Safe to run again and again until the website stops writing to Notion (phase 2.5): each row is
tied to its Notion page, so re-runs add new pages, update changed ones and remove deleted ones.

PRIVACY: this repo's Actions logs are public. Print counts and status names only, never a
company, role, location, link or note.
"""
import datetime
import json
import os
import re
import time
import urllib.error
import urllib.request

import psycopg

from engine import db
from engine.classify import norm_company
from engine.sources import norm_url

NOTION_VERSION = "2022-06-28"
STATUSES = ("Applied", "Interviewing", "Offer", "Interview and Rejected", "Rejected")
RANK = {s: i for i, s in enumerate(("Offer", "Interviewing", "Applied", "Interview and Rejected", "Rejected"))}
LIMITS = {"company": 200, "role": 300, "location": 300, "source": 100, "notes": 10000}
CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def notion_fetch(token):
    """POSTs to the Notion API; retries politely on rate limits and server errors."""
    def fetch(path, body):
        data = json.dumps(body).encode()
        for attempt in range(6):
            req = urllib.request.Request(
                f"https://api.notion.com/v1/{path}", data=data, method="POST",
                headers={"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION,
                         "Content-Type": "application/json", "User-Agent": "grind-import/1.0"})
            try:
                with urllib.request.urlopen(req, timeout=30) as r:
                    return json.load(r)
            except urllib.error.HTTPError as e:
                if e.code in (429, 500, 502, 503, 504) and attempt < 5:
                    time.sleep(float(e.headers.get("Retry-After") or 2 ** attempt))
                    continue
                raise SystemExit(f"[notion] Notion refused the request (HTTP {e.code}). "
                                 "Check NOTION_TOKEN and that the database is shared with the integration.")
        raise SystemExit("[notion] gave up after repeated rate limits")
    return fetch


def read_pages(fetch, database_id):
    pages, cursor = [], None
    while True:
        body = {"page_size": 100, **({"start_cursor": cursor} if cursor else {})}
        res = fetch(f"databases/{database_id}/query", body)
        pages += res.get("results", [])
        if not res.get("has_more"):
            return pages
        cursor = res["next_cursor"]


def _text(prop):
    if not prop:
        return ""
    t = prop.get("type")
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in prop.get(t) or [])
    if t == "url":
        return prop.get("url") or ""
    if t in ("select", "status"):
        return (prop.get(t) or {}).get("name") or ""
    if t == "date":
        return (prop.get("date") or {}).get("start") or ""
    return ""


def _clean(s, limit):
    s = CONTROL.sub("", s or "").strip()
    return s[:limit] or None


def to_row(page, status_map):
    """Returns (row, problem). problem is a short machine label, never page content."""
    p = page.get("properties") or {}
    company = _clean(_text(p.get("Company")), LIMITS["company"])
    if not company:
        return None, "no_company"
    raw_status = _text(p.get("Status")).strip()
    status = next((s for s in STATUSES if s.lower() == raw_status.lower()), None)
    status = status or status_map.get(raw_status) or status_map.get(raw_status.lower())
    if status not in STATUSES:
        return None, f"status:{raw_status[:40] or '(blank)'}"
    link = _text(p.get("Link")).strip()
    bad_link = bool(link) and (not re.match(r"^https?://\S+$", link, re.I) or len(link) > 2000)
    if bad_link:
        link = ""
    date = _text(p.get("Date Applied"))[:10] or (page.get("created_time") or "")[:10]
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date):
        date = datetime.date.today().isoformat()
    return {
        "notion_page_id": page["id"],
        "company": company,
        "role": _clean(_text(p.get("Role")), LIMITS["role"]),
        "location": _clean(_text(p.get("Location")), LIMITS["location"]),
        "source": _clean(_text(p.get("Source")), LIMITS["source"]),
        "link": link or None,
        "url_key": norm_url(link) or None,
        "status": status,
        "date_applied": date,
    }, ("bad_link" if bad_link else None)


def plan(pages, status_map):
    """Notion pages -> rows to import + counts of everything that was skipped or adjusted."""
    rows, notes = [], {}
    for page in pages:
        if page.get("archived") or page.get("in_trash"):
            continue
        row, problem = to_row(page, status_map)
        if problem:
            notes[problem] = notes.get(problem, 0) + 1
        if row:
            rows.append(row)
    # Same link + same company + same role = the same application entered twice: keep the
    # furthest-along status, then the latest date. Same link but a different company or role
    # (a generic careers page) = different applications: keep both; only one can carry the
    # link's match key, the others keep their link but won't match a board row.
    groups = {}
    for r in rows:
        if r["url_key"]:
            groups.setdefault(r["url_key"], []).append(r)
    keep = [r for r in rows if not r["url_key"]]
    for same_link in groups.values():
        apps = {}
        for r in same_link:
            apps.setdefault((norm_company(r["company"]), (r["role"] or "").lower().strip()), []).append(r)
        winners = [min(g, key=lambda r: (RANK[r["status"]], -_day(r))) for g in apps.values()]
        if len(same_link) > len(winners):
            notes["duplicate_page"] = notes.get("duplicate_page", 0) + len(same_link) - len(winners)
        winners.sort(key=lambda r: (RANK[r["status"]], -_day(r)))
        for extra in winners[1:]:
            extra["url_key"] = None
            notes["shared_link"] = notes.get("shared_link", 0) + 1
        keep += winners
    return keep, notes


def _day(r):
    return int(r["date_applied"].replace("-", ""))


COLS = ("company", "role", "location", "source", "link", "url_key", "status", "date_applied")


def apply(conn, owner, rows):
    """Brings the owner's Notion-imported rows in line with `rows`. Returns change counts."""
    ids = [r["notion_page_id"] for r in rows]
    counts = {"added": 0, "updated": 0, "unchanged": 0, "removed": 0, "already_on_site": 0}
    counts["removed"] = conn.execute(
        """update applications set archived_at = now()
           where user_id = %s and notion_page_id is not null and archived_at is null
             and not (notion_page_id = any(%s))""", (owner, ids)).rowcount
    for r in rows:
        if r["url_key"]:
            clash = conn.execute(
                """select 1 from applications where user_id = %s and url_key = %s and archived_at is null
                   and notion_page_id is distinct from %s""", (owner, r["url_key"], r["notion_page_id"])).fetchone()
            if clash:
                counts["already_on_site"] += 1
                continue
        existing = conn.execute(
            f"select user_id, archived_at, {', '.join(COLS)} from applications where notion_page_id = %s",
            (r["notion_page_id"],)).fetchone()
        values = tuple(r[c] for c in COLS)
        if existing is None:
            conn.execute(
                f"""insert into applications (user_id, notion_page_id, {', '.join(COLS)})
                    values (%s, %s, {', '.join(['%s'] * len(COLS))})""",
                (owner, r["notion_page_id"], *values))
            counts["added"] += 1
            continue
        if existing[0] != owner:
            raise SystemExit("[import] refusing: a Notion page is linked to another account")
        same = existing[1] is None and tuple(str(v) if v is not None else None for v in existing[2:]) == \
            tuple(str(v) if v is not None else None for v in values)
        if same:
            counts["unchanged"] += 1
            continue
        conn.execute(
            f"""update applications set {', '.join(f'{c} = %s' for c in COLS)}, archived_at = null
                where notion_page_id = %s and user_id = %s""",
            (*values, r["notion_page_id"], owner))
        counts["updated"] += 1
    return counts


def status_counts(conn, owner):
    rows = conn.execute(
        """select status, count(*) from applications
           where user_id = %s and notion_page_id is not null and archived_at is null group by 1""",
        (owner,)).fetchall()
    return dict(rows)


def owner_id(conn):
    rows = conn.execute("""select id from "user" where role = 'owner'""").fetchall()
    if len(rows) != 1:
        raise SystemExit(f"[import] refusing: expected exactly one owner account, found {len(rows)}. "
                         "Sign in to Grind with OWNER_EMAIL first.")
    return rows[0][0]


def run(conn, pages, status_map, write, out=print):
    owner = owner_id(conn)
    rows, notes = plan(pages, status_map)
    expected = {}
    for r in rows:
        expected[r["status"]] = expected.get(r["status"], 0) + 1
    with conn.transaction():
        counts = apply(conn, owner, rows)
        got = status_counts(conn, owner)
        if not write:
            report = _report(out, len(pages), notes, counts, expected, got, write)
            raise psycopg.Rollback()
    if write:
        return _report(out, len(pages), notes, counts, expected, got, write)
    return report


def _report(out, n_pages, notes, counts, expected, got, write):
    out(f"[import] {'APPLIED' if write else 'DRY RUN (nothing written)'}: {n_pages} Notion pages read")
    out(f"[import] changes: {json.dumps(counts)}")
    unknown = {k[7:]: v for k, v in notes.items() if k.startswith("status:")}
    other = {k: v for k, v in notes.items() if not k.startswith("status:")}
    if other:
        out(f"[import] adjusted or skipped: {json.dumps(other)}")
    if unknown:
        out("[import] NOT imported, status isn't one of the five (map them with STATUS_MAP):")
        for name, n in sorted(unknown.items()):
            out(f"           {json.dumps(name)}: {n}")
    out(f"[import] {'status':<24}{'notion':>8}{'grind':>8}")
    for s in STATUSES:
        e, g = expected.get(s, 0), got.get(s, 0)
        out(f"[import] {s:<24}{e:>8}{g:>8}{'' if e == g else '   <- differs'}")
    out(f"[import] {'total':<24}{sum(expected.values()):>8}{sum(got.values()):>8}")
    return {"counts": counts, "notes": notes, "expected": expected, "got": got, "match": expected == got}


def main():
    token, database_id = os.environ.get("NOTION_TOKEN"), os.environ.get("NOTION_DB_ID")
    if not token or not database_id:
        raise SystemExit("[import] NOTION_TOKEN and NOTION_DB_ID must be set")
    try:
        status_map = json.loads(os.environ.get("STATUS_MAP") or "{}")
    except ValueError:
        raise SystemExit("[import] STATUS_MAP must be JSON, like {\"OA\": \"Applied\"}")
    bad = {v for v in status_map.values() if v not in STATUSES}
    if not isinstance(status_map, dict) or bad:
        raise SystemExit(f"[import] STATUS_MAP values must be one of {list(STATUSES)}")
    write = (os.environ.get("APPLY") or "").lower() == "true"
    pages = read_pages(notion_fetch(token), database_id.replace("-", ""))
    with db.connect() as conn:
        result = run(conn, pages, status_map, write)
    if write and not result["match"]:
        raise SystemExit("[import] the per-status totals don't match; see above")


if __name__ == "__main__":
    main()
