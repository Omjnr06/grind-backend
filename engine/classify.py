import re
import difflib
from . import config

_STRIP = re.compile(r"\b(inc|inc\.|llc|corp|corporation|co|ltd|the|company)\b")


def norm_company(name):
    n = name.lower()
    n = re.sub(r"[^a-z0-9 ]", " ", n)
    n = _STRIP.sub(" ", n)
    return re.sub(r"\s+", " ", n).strip()


def _target_canon():
    canon = {}
    for t in config.TIER_A_TARGETS:
        canon[norm_company(t)] = t
        for a in config.COMPANY_ALIASES.get(t, []):
            canon[norm_company(a)] = t
    return canon


_CANON = _target_canon()


def _uk_target_canon():
    canon = {}
    for t in config.UK_TARGETS:
        canon[norm_company(t)] = t
        for a in config.UK_COMPANY_ALIASES.get(t, []):
            canon[norm_company(a)] = t
    return canon


_UK_CANON = _uk_target_canon()


def is_target(company):
    n = norm_company(company)
    if not n:
        return None
    if n in _CANON:
        return _CANON[n]
    tokens = n.split()
    tokenset = set(tokens)
    for canon_norm, canon in _CANON.items():
        cwords = canon_norm.split()
        if len(cwords) == 1:
            if cwords[0] in tokenset:
                return canon
        else:
            if canon_norm in n:
                return canon
    best = difflib.get_close_matches(n, list(_CANON.keys()), n=1, cutoff=0.92)
    if best:
        return _CANON[best[0]]
    return None


def location_relevant(location):
    if not location:
        return False
    n = location.lower()
    for p in config.LOCATION_PHRASES:
        if p in n:
            return True
    tokens = set(re.split(r"[^a-z]+", n))
    return bool(tokens & config.LOCATION_TOKENS)


def is_uk_location(location):
    if not location:
        return False
    n = location.lower()
    if any(m in n for m in config.UK_COUNTRY_MARKERS):
        return True
    tokens = set(re.split(r"[^a-z]+", n))
    if tokens & config.UK_TOKENS:
        return True
    if "london" in n and not any(m in n for m in config.NON_UK_LONDON_MARKERS):
        return True
    for p in config.UK_LOCATION_PHRASES:
        if p == "london":
            continue
        if p in n:
            return True
    return False


def region_for(posting):
    return "UK" if is_uk_location(posting.get("location", "")) else "US"


def is_uk_target(company):
    n = norm_company(company)
    if not n:
        return None
    if n in _UK_CANON:
        return _UK_CANON[n]
    tokenset = set(n.split())
    for canon_norm, canon in _UK_CANON.items():
        cwords = canon_norm.split()
        if len(cwords) == 1:
            if cwords[0] in tokenset:
                return canon
        elif canon_norm in n:
            return canon
    return None


_PM_EXPLICIT = re.compile(config.PM_TITLE_EXPLICIT)
_PM_LOOSE = re.compile(config.PM_TITLE_LOOSE)
_SWE_WORDS = re.compile(config.SWE_TITLE_WORDS)
_EXCLUDE_OK = re.compile(config.ROLE_EXCLUDE_EXCEPTIONS)


def is_intern_role(title, intern_list=False):
    t = title.lower()
    if not intern_list and not any(k in t for k in config.ROLE_INCLUDE):
        return False
    t = _EXCLUDE_OK.sub(" ", t)  # "Product Manager Intern" isn't a manager role
    if any(k in t for k in config.ROLE_EXCLUDE):
        return False
    return True


_QUANT = re.compile(config.QUANT_TITLE)
_TRADING = re.compile(config.TRADING_TITLE)
_DATA = re.compile(config.DATA_TITLE)
_HARDWARE = re.compile(config.HARDWARE_TITLE)
_SOFTWARE = re.compile(config.SOFTWARE_TITLE)
_ML_ENG = re.compile(config.ML_ENGINEERING_TITLE)


def track_for(posting):
    """swe | pm | data | quant | hardware. The source's category decides first; titles fill the gaps."""
    cat = posting.get("category") or ""
    if cat in config.PM_CATEGORIES:
        return "pm"
    t = posting.get("title", "").lower()
    if _PM_EXPLICIT.search(t):
        return "pm"
    # "Software Engineer - Digital Product" is SWE; "Product Design Engineer" is PM.
    if _PM_LOOSE.search(t) and not _SWE_WORDS.search(t):
        return "pm"
    if cat in config.HARDWARE_CATEGORIES:
        return "hardware"
    if cat in config.QUANT_CATEGORIES or _QUANT.search(t):  # "Quant Developer" is quant
        return "quant"
    if cat in config.DATA_CATEGORIES:
        return "swe" if _ML_ENG.search(t) else "data"  # "ML Engineer" stays SWE
    if _DATA.search(t) and not _SOFTWARE.search(t):  # "Software Engineer, Data Platform" stays SWE
        return "data"
    if cat in ("", "other"):
        if _HARDWARE.search(t) and not _SOFTWARE.search(t):  # "Embedded Software Engineer" stays SWE
            return "hardware"
        if _TRADING.search(t) and not _SOFTWARE.search(t):
            return "quant"
    return "swe"


def is_restricted(posting):
    blob = f"{posting.get('title','')} {posting.get('sponsorship','')} {posting.get('location','')}".lower()
    return any(m in blob for m in config.RESTRICTED_MARKERS)


def is_friend_role(posting):
    loc = posting.get("location", "")
    if not is_intern_role(posting["title"], posting.get("intern_list")) or is_uk_location(loc) or is_restricted(posting):
        return False
    if posting.get("source") in config.NA_SOURCES:
        return True
    n = loc.lower()
    if any(m in n for m in config.NA_LOCATION_MARKERS):
        return True
    return bool(set(re.split(r"[^a-z]+", n)) & config.NA_LOCATION_TOKENS)


def tier_for(posting):
    if not is_intern_role(posting["title"], posting.get("intern_list")):
        return "C"
    if is_uk_location(posting.get("location", "")):
        return "A" if is_uk_target(posting["company"]) else "B"
    if is_restricted(posting):
        return "C"
    target = is_target(posting["company"])
    loc_ok = location_relevant(posting["location"])
    if loc_ok:
        return "A" if target else "B"
    if target:
        return "B"
    return "C"