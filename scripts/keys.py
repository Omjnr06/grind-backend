"""Prints the engine's normalised keys for the URLs / company names given on stdin as JSON
({"urls": [...], "companies": [...]}). The website's tests compare its JavaScript ports to this."""
import json
import sys

from engine import classify, sources


def main():
    data = json.load(sys.stdin)
    json.dump({
        "urls": {u: sources.norm_url(u) for u in data.get("urls", [])},
        "companies": {c: classify.norm_company(c) for c in data.get("companies", [])},
    }, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
