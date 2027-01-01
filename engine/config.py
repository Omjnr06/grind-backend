import os

# Only ever from the NTFY_TOPIC secret: anyone who knows the name can read the alerts, so it is
# never written in this public repo.
NTFY_TOPIC = (os.environ.get("NTFY_TOPIC") or "").strip()
NTFY_SERVER = "https://ntfy.sh"

TIER_A_TARGETS = {
    "google", "spotify", "apple", "meta", "microsoft", "databricks", "intuit",
    "disney", "tesla", "tiktok", "visa", "amazon", "waymo",
    "wealthsimple", "shopify", "bloomberg", "ramp", "datadog", "plaid",
    "cockroach labs", "unitedmasters", "ibm",
}

COMPANY_ALIASES = {
    "google": ["alphabet", "youtube", "deepmind", "google llc"],
    "meta": ["facebook", "instagram", "meta platforms"],
    "amazon": ["aws", "amazon web services", "amazon.com"],
    "microsoft": ["msft"],
    "tiktok": ["bytedance"],
    "disney": ["walt disney", "hulu", "disney streaming"],
    "cockroach labs": ["cockroachdb", "cockroach"],
    "unitedmasters": ["united masters"],
    "waymo": ["waymo llc"],
    "databricks": [],
    "ibm": ["international business machines"],
}

LOCATION_PHRASES = [
    "new york", "nyc", "manhattan", "brooklyn", "jersey city", "hoboken",
    "san francisco", "bay area", "silicon valley", "palo alto", "mountain view",
    "sunnyvale", "san jose", "menlo park", "cupertino", "redwood city",
    "santa clara", "san mateo", "foster city", "oakland", "berkeley",
    "emeryville", "san bruno", "south san francisco", "fremont", "milpitas",
    "seattle", "bellevue", "redmond", "kirkland",
    "austin", "chicago",
    "montreal", "montréal",
    "toronto", "vancouver", "mississauga", "brampton", "markham", "vaughan",
    "north york", "scarborough", "etobicoke", "gta", "greater toronto",
    "dubai", "united arab emirates", "uae",
    "remote",
]
LOCATION_TOKENS = {"sf", "ny", "on", "bc"}

UK_LOCATION_PHRASES = [
    "united kingdom", "england", "scotland", "wales", "northern ireland",
    "london", "manchester", "edinburgh", "glasgow", "cambridge", "oxford",
    "bristol", "leeds", "birmingham", "sheffield", "nottingham", "reading",
    "cardiff", "belfast", "newcastle", "liverpool", "brighton", "milton keynes",
]
UK_COUNTRY_MARKERS = ["united kingdom", "england", "scotland", "wales", "northern ireland"]
UK_TOKENS = {"uk", "gb"}
NON_UK_LONDON_MARKERS = ["ontario", "canada", "on,", ", on", " on "]

UK_TARGETS = {
    "revolut", "monzo", "wise", "deliveroo", "deepmind", "arm", "darktrace",
    "improbable", "checkout.com", "starling bank", "ocado", "skyscanner",
    "graphcore", "cloudflare", "palantir", "bloomberg", "google", "meta",
    "amazon", "microsoft", "apple", "spotify", "tiktok", "databricks", "datadog",
}
UK_COMPANY_ALIASES = {
    "checkout.com": ["checkout"],
    "starling bank": ["starling"],
    "ocado": ["ocado technology", "ocado group"],
    "wise": ["transferwise"],
    "arm": ["arm holdings", "arm ltd"],
}

ROLE_INCLUDE = [
    "intern", "internship", "co-op", "coop", "co op",
    "new grad", "new-grad", "newgrad", "graduate", "university grad", "campus", "student",
]
ROLE_EXCLUDE = [
    "senior", "staff", "principal", "sr.", "sr ", "manager", "director",
    "phd", "ph.d", "doctoral", "mba", "vice president",
]

RESTRICTED_MARKERS = [
    "clearance", "secret", "ts/sci", "polygraph",
    "u.s. citizen", "us citizen", "citizenship is required",
    "citizenship required", "must be a citizen",
]

SOURCES = {
    "vanshb03": {
        "type": "simplify_json",
        "url": "https://raw.githubusercontent.com/vanshb03/Summer2027-Internships/dev/.github/scripts/listings.json",
        "fallback_url": "https://raw.githubusercontent.com/vanshb03/Summer2027-Internships/main/.github/scripts/listings.json",
    },
    "zshah101": {
        "type": "zshah_json",
        "url": "https://raw.githubusercontent.com/zshah101/Automated-List-Of-Summer-2027-and-Fall-2026-Tech-Internships/main/data/jobs.json",
        "fallback_url": "https://raw.githubusercontent.com/zshah101/Automated-List-Of-Summer-2027-and-Fall-2026-Tech-Internships/master/data/jobs.json",
    },
    "sndsh404": {
        "type": "readme_table",
        "url": "https://raw.githubusercontent.com/sndsh404/summer-2027-internships/main/README.md",
        "fallback_url": "https://raw.githubusercontent.com/sndsh404/summer-2027-internships/master/README.md",
    },
    "simplify": {
        "type": "simplify_json",
        "url": "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/dev/.github/scripts/listings.json",
        "fallback_url": "https://raw.githubusercontent.com/SimplifyJobs/Summer2027-Internships/main/.github/scripts/listings.json",
        "active_only": True, 
        "intern_list": True, 
    },
    "speedyapply": {
        "type": "readme_table",
        "url": "https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/README.md",
        "fallback_url": "https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/master/README.md",
    },
    "speedyapply_intl": {
        "type": "readme_table",
        "url": "https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/main/INTERN_INTL.md",
        "fallback_url": "https://raw.githubusercontent.com/speedyapply/2027-SWE-College-Jobs/master/INTERN_INTL.md",
    },
    "earlycareers_eu": {
        "type": "readme_table",
        "url": "https://raw.githubusercontent.com/LorenzoLaCorte/european-tech-internships-2026/main/README.md",
        "fallback_url": "https://raw.githubusercontent.com/LorenzoLaCorte/european-tech-internships-2026/master/README.md",
    },
}

# Hardware used to be dropped. It's kept now; LEGACY_SKIP_CATEGORIES marks what the old bot dropped, so
# those roles can be added quietly the first time (see QUIET_SEED) instead of all arriving as "new".
SKIP_CATEGORIES = set()
LEGACY_SKIP_CATEGORIES = {"hardware", "hardware engineering"}
QUIET_SEED = "category:hardware"  # goes in seeded_sources once those roles have been recorded once

# Dec 2026: role keys started keeping the job id from the query string (sources.norm_url). Roles that
# were recorded under their old key get a new one, so the first clean run after the switch records them
# quietly instead of announcing hundreds of known roles as new. Goes in seeded_sources after that run.
KEYS_SEED = "keys:v2"

# Direct sources (engine/direct.py), test mode only. Boards are found from the trackers' links; these are
# read too because they're target companies, even when no tracker links to their board yet.
DIRECT_PINNED = {
    "greenhouse/databricks": "Databricks",
    "greenhouse/datadog": "Datadog",
    "greenhouse/waymo": "Waymo",
    "greenhouse/cloudflare": "Cloudflare",
    "greenhouse/deliveroo": "Deliveroo",
    "ashby/ramp": "Ramp",
    "lever/palantir": "Palantir",
}

TRACKS = ("swe", "pm", "data", "quant", "hardware")
PM_CATEGORIES = {"product", "product management"}
# Category names as the sources spell them (lowercased). Simplify/vanshb03 and zshah differ.
DATA_CATEGORIES = {"ai/ml/data", "data science, ai & machine learning", "data & ml/ai", "data science"}
QUANT_CATEGORIES = {"quant", "quantitative finance"}
HARDWARE_CATEGORIES = {"hardware", "hardware engineering"}
# Titles. QUANT and DATA apply whatever the category says; HARDWARE and TRADING only when the source
# gave no useful category. ML *engineering* stays SWE; data science/analysis/engineering and ML research are data.
QUANT_TITLE = r"\bquant(itative|s)?\b"
TRADING_TITLE = r"\btrad(er|ers|ing)\b"
DATA_TITLE = r"data scien|data analy|data engineer|analytics|business intelligence|\bbi (analyst|developer)|(machine learning|\bml|\bai) research"
HARDWARE_TITLE = r"hardware|embedded|firmware|\bfpga\b|\basic\b|\bvlsi\b|electrical|silicon|circuit|\bpcb\b|\banalog\b|\brf\b|chip design|semiconductor|mechatronic"
SOFTWARE_TITLE = r"software|developer|\bswe\b|back[- ]?end|front[- ]?end|full[- ]?stack"
ML_ENGINEERING_TITLE = SOFTWARE_TITLE + r"|machine learning engineer|\b(ml|ai) engineer|\bml ?ops\b|\bml infra|\bplatform"
PM_TITLE_EXPLICIT = r"product manag|product owner|program manag|\btpm\b|\bapm\b"
PM_TITLE_LOOSE = r"\bproduct\b"  # product analyst/designer/engineer/ops/marketing/intern...
SWE_TITLE_WORDS = r"software|developer|\bswe\b|back[- ]?end|front[- ]?end|full[- ]?stack|machine learning|\bml\b|data scien|research"
# "manager" is in ROLE_EXCLUDE; these phrases are allowed through anyway.
ROLE_EXCLUDE_EXCEPTIONS = r"(product|program)\s+manag\w*"

SEEDED_FILE = "seeded_sources.json"
FLOOD_LIMIT = 80  
NTFY_FRIENDS_TOPIC = os.environ.get("NTFY_FRIENDS_TOPIC") or "Omjnr-06-internship-grind-friends"
NTFY_FRIENDS_PM_TOPIC = os.environ.get("NTFY_FRIENDS_PM_TOPIC") or "Omjnr-06-internship-grind-friends-pm"
FRIENDS_MAX_PUSHES = 20
FRIENDS_DIGEST_HOURS = 48
FRIENDS_EMAIL_MAX = 150 
DASHBOARD_URL = "https://www.magbadelojr.com/grind/board"
NA_SOURCES = {"vanshb03", "zshah101", "sndsh404", "simplify", "speedyapply"}  
NA_LOCATION_MARKERS = ["united states", "u.s.", "canada"]
NA_LOCATION_TOKENS = {"usa", "us", "ca"}  

STATE_FILE = "seen.json"
LOG_FILE = "log.csv"