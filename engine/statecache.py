"""The engine's copy of the `seen` table, kept between runs in the GitHub Actions cache.

Neon's free plan allows 5 GB a month of data sent out of the database. Downloading the whole `seen`
table every 15 minutes used all of it, and that table only grows. With this copy, a run asks Neon for
one number (seen_version) and only downloads rows when the copy is missing or out of date, so a
normal run sends out a few KB however big the history gets.

The copy is a convenience, never the source of truth: PgStore uses it only when its version matches
the database, and anything wrong with the file (missing, corrupt, old format) just means "no copy".
"""
import gzip
import json
import os

FORMAT = 2  # 2 added "direct" (engine/direct.py); a format-1 file is still read


def load(path):
    """{"version": int or None, "state": {...}, "direct": {...}} or None. version None = the seen copy
    can't be trusted (PgStore then reads the table); "direct" is usable either way."""
    if not path or not os.path.exists(path):
        return None
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError, EOFError):
        return None
    if (not isinstance(data, dict) or data.get("format") not in (1, FORMAT)
            or not isinstance(data.get("state"), dict)
            or not (data.get("version") is None or isinstance(data.get("version"), int))):
        return None
    if not isinstance(data.get("direct"), dict):
        data["direct"] = {}
    return data


def save(path, cache):
    """Write atomically, so a cut-off run can't leave half a file behind."""
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump({"format": FORMAT, "version": cache.get("version"), "state": cache.get("state") or {},
                   "direct": cache.get("direct") or {}}, f,
                  separators=(",", ":"), sort_keys=True)
    os.replace(tmp, path)


def drop(path):
    if path and os.path.exists(path):
        os.remove(path)
