"""Record a trimmed, real copy of every source into tests/fixtures/sources/.

The full sources are ~20 MB, so this keeps a deterministic sample of companies
(the same companies across every source, so cross-source duplicates still
happen) plus a few target companies so tier A is covered.

    python -m scripts.record_fixtures
"""
import json
import os
import re
import urllib.request
import zlib

from engine import config

OUT = os.path.join(os.path.dirname(__file__), "..", "tests", "fixtures", "sources")
ALWAYS = {"tesla", "shopify", "datadog", "google", "ramp"}
BUCKETS = 12  # keep roughly 1 in 12 companies


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def keep_company(name):
    n = _norm(name)
    return bool(n) and (n in ALWAYS or zlib.crc32(n.encode()) % BUCKETS == 0)


def trim_json(raw, company_field):
    data = json.loads(raw)
    if isinstance(data, dict):
        return json.dumps({k: v for k, v in data.items() if keep_company(v.get(company_field))}, indent=0)
    return json.dumps([e for e in data if keep_company(e.get(company_field))], indent=0)


def trim_readme(raw):
    out, last, keep_last = [], "", False
    for line in raw.splitlines():
        s = line.strip()
        if not s.startswith("|"):
            continue
        cells = [c.strip() for c in s.strip("|").split("|")]
        first = re.sub(r"<[^>]+>|\*|\[|\]\([^)]*\)", "", cells[0]).strip() if cells else ""
        if first in ("↳", "->", "") or cells[0].strip() == "↳":
            if keep_last:
                out.append(line)
            continue
        if set(" ".join(cells).replace(" ", "")) <= set("-:") or ("company" in s.lower() and "role" in s.lower()):
            out.append(line)
            continue
        last, keep_last = first, keep_company(first)
        if keep_last:
            out.append(line)
    return "\n".join(out) + "\n"


def main():
    os.makedirs(OUT, exist_ok=True)
    for name, src in config.SOURCES.items():
        req = urllib.request.Request(src["url"], headers={"User-Agent": "grind-backend/1.0"})
        raw = urllib.request.urlopen(req, timeout=60).read().decode("utf-8", "replace")
        if src["type"] == "simplify_json":
            text = trim_json(raw, "company_name")
        elif src["type"] == "zshah_json":
            text = trim_json(raw, "company")
        else:
            text = trim_readme(raw)
        with open(os.path.join(OUT, f"{name}.txt"), "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        print(f"{name}: {len(raw):,} -> {len(text):,} bytes")


if __name__ == "__main__":
    main()
