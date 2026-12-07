"""companies.json: the target companies and every name they go by, published next to the feed.
The website suggests these as targets and matches board rows with the same normalisation."""
from . import classify, config

# Display names only; the engine's matching keys stay exactly as in config (parity with the old bot).
DISPLAY = {"ibm": "IBM", "tiktok": "TikTok", "unitedmasters": "UnitedMasters"}


def payload(now):
    targets = []
    for key in sorted(config.TIER_A_TARGETS):
        names = {classify.norm_company(key)}
        names |= {classify.norm_company(a) for a in config.COMPANY_ALIASES.get(key, [])}
        targets.append({"key": key, "name": DISPLAY.get(key, key.title()), "match": sorted(n for n in names if n)})
    return {"version": 1, "generated_at": now, "targets": targets}
