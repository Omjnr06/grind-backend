import os

NTFY_TOPIC = os.environ.get("NTFY_TOPIC") or "Omjnr-06-internship-grind"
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

SKIP_CATEGORIES = {"hardware", "hardware engineering"}
PM_CATEGORIES = {"product", "product management"}
PM_TITLE_EXPLICIT = r"product manag|product owner|program manag|\btpm\b|\bapm\b"
PM_TITLE_LOOSE = r"\bproduct\b"  # product analyst/designer/engineer/ops/marketing/intern...
SWE_TITLE_WORDS = r"software|developer|\bswe\b|back[- ]?end|front[- ]?end|full[- ]?stack|machine learning|\bml\b|data scien|research"
# "manager" is in ROLE_EXCLUDE; these phrases are allowed through anyway.
ROLE_EXCLUDE_EXCEPTIONS = r"(product|program)\s+manag\w*"

SEEDED_FILE = "seeded_sources.json"
# Dec 2026: role keys started keeping the job id from the query string (sources.norm_url). Roles known
# under their old key are recorded quietly on the first clean run after the switch, then this marker
# goes in seeded_sources.json.
KEYS_SEED = "keys:v2"

FLOOD_LIMIT = 80  
NTFY_FRIENDS_TOPIC = os.environ.get("NTFY_FRIENDS_TOPIC") or "Omjnr-06-internship-grind-friends"
NTFY_FRIENDS_PM_TOPIC = os.environ.get("NTFY_FRIENDS_PM_TOPIC") or "Omjnr-06-internship-grind-friends-pm"
FRIENDS_MAX_PUSHES = 20
FRIENDS_DIGEST_HOURS = 48
FRIENDS_EMAIL_MAX = 150 
DASHBOARD_URL = "https://www.magbadelojr.com/grind"
NA_SOURCES = {"vanshb03", "zshah101", "sndsh404", "simplify", "speedyapply"}  
NA_LOCATION_MARKERS = ["united states", "u.s.", "canada"]
NA_LOCATION_TOKENS = {"usa", "us", "ca"}  

STATE_FILE = "seen.json"
LOG_FILE = "log.csv"