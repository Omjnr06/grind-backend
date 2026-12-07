"""One engine run: fetch -> decide -> commit to the database -> write out/open_roles.json.

    python -m engine.run
"""
import collections
import json
import os

from . import companies, config, notify, ops, pipeline, sources

OUT_DIR = os.path.join(os.path.dirname(__file__), "..", "out")


def write_feed(open_roles, now, out_dir=OUT_DIR):
    os.makedirs(out_dir, exist_ok=True)
    path = os.path.join(out_dir, "open_roles.json")
    with open(path, "w", encoding="utf-8") as f:
        json.dump(pipeline.open_roles_payload(open_roles, now), f, indent=1)
    with open(os.path.join(out_dir, "companies.json"), "w", encoding="utf-8") as f:
        json.dump(companies.payload(now), f, indent=1)
    return path


def run(store, fetch_text=None, now=None, out_dir=OUT_DIR):
    """Returns the pipeline Result, or None if nothing could be fetched."""
    notify_mode = notify.mode()  # refuse an unsupported mode before touching anything
    now = now or pipeline.now_iso()
    run_id = store.start_run(now)
    try:
        raw, errors = sources.fetch_all(fetch_text)
        for k, v in errors.items():
            print(f"[warn] source {k} failed: {v}")
        per_source = collections.Counter(p["source"] for p in raw)
        counts = {s: per_source.get(s, 0) for s in config.SOURCES if s not in errors}
        if not raw:
            print("[abort] no postings fetched from any source; leaving state untouched")
            store.finish_run(run_id, "aborted", errors=errors, source_counts=counts)
            ops.alert("every source failed; run aborted, state untouched")
            return None

        previous = store.last_ok_source_counts()
        result = pipeline.decide(raw, errors, store.load_state(), store.load_seeded(), now)
        store.commit(run_id, result, now, finish={
            "source_counts": counts, "errors": errors, "postings": result.postings,
            "new_a": len(result.a_new), "new_b": len(result.b_new),
            "new_total": len(result.log_rows), "flood": result.flood,
        })
    except BaseException as e:
        try:
            store.finish_run(run_id, "failed", note=f"{type(e).__name__}: {e}"[:500])
        except Exception:
            pass
        raise

    print(f"[info] wrote {len(result.writes)} changed keys; "
          f"new: {len(result.a_new)} target(A), {len(result.b_new)} relevant(B), {len(result.log_rows)} total")
    path = write_feed(result.open_roles, now, out_dir)
    print(f"[info] wrote {path} ({sum(r['tier'] == 'A' for r in result.open_roles)} target, "
          f"{sum(r['tier'] == 'B' for r in result.open_roles)} relevant)")
    notify.deliver(result, notify_mode)

    problems = ops.source_health(counts, previous, errors)
    if problems:
        ops.alert("; ".join(problems), title="source problem")
    return result


def main():
    from . import db
    from .store import PgStore
    with db.connect() as conn:
        # Never start from an empty database by accident: the old bot's history has to be
        # imported first (import-legacy workflow), or every role would be re-seeded from now.
        empty = conn.execute("select not exists (select 1 from seen)").fetchone()[0]
        if empty and os.environ.get("ALLOW_EMPTY_START") != "1":
            print("[wait] database is empty: run the import-legacy workflow first. Skipping this run.")
            return
        run(PgStore(conn))


if __name__ == "__main__":
    main()
