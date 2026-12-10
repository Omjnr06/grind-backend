import copy
import os
from unittest import mock

from engine import config, pipeline, sources

HERE = os.path.dirname(__file__)
FIXTURES = os.path.join(HERE, "fixtures", "sources")
NOW = "2026-12-05T18:00:00Z"
LATER = "2026-12-05T18:15:00Z"

_cache = {}


def fixture_text(name, src=None):
    if name not in _cache:
        with open(os.path.join(FIXTURES, f"{name}.txt"), encoding="utf-8") as f:
            _cache[name] = f.read()
    return _cache[name]


def fixture_postings(legacy=True):
    """The fixtures' postings. legacy=True drops what the old bot dropped (hardware), which is the
    world the parity scenarios are built in; legacy=False is what the engine reads now."""
    with mock.patch.object(config, "SKIP_CATEGORIES", config.LEGACY_SKIP_CATEGORIES if legacy else config.SKIP_CATEGORIES):
        raw, errors = sources.fetch_all(fixture_text)
    assert not errors, errors
    return raw


def scenario_state():
    """A realistic prior state built from the fixtures, with every edge case in it:
    known roles, brand-new roles, roles that reopened, a source that isn't seeded yet,
    old records without a track, and silently-seeded records."""
    seed = pipeline.decide(fixture_postings(), {}, None, None, "2026-11-01T12:00:00Z")
    state = copy.deepcopy(seed.writes)
    keys = sorted(state)
    for i, k in enumerate(keys):
        rec = state[k]
        if i % 9 == 0:
            if i % 18 == 0:
                del state[k]                   # -> new role (kept under the flood limit)
        elif i % 9 == 1 and rec["is_open"]:
            rec["is_open"] = False             # -> reopened
        elif i % 9 == 2:
            rec.pop("track", None)             # record from before tracks existed
        elif i % 9 == 3:
            rec.pop("seeded", None)            # alerted-on record (not silently seeded)
        elif i % 9 == 4:
            rec["tier"] = "C"                  # tier changed since
    seeded = {"vanshb03", "zshah101", "simplify", "speedyapply", "speedyapply_intl", "sndsh404"}
    # closed roles that only the not-yet-seeded source lists as open: must NOT count as reopened
    for p in pipeline.dedupe(fixture_postings()):
        if p["is_open"] and p["open_sources"] == {"earlycareers_eu"}:
            for k in p["keys"]:
                if k in state:
                    state[k]["is_open"] = False
    return state, seeded                       # earlycareers_eu not seeded yet
