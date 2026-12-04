"""
Plane Game Module - Handles all plane identification game logic
"""
import re
import os
import logging
import time
import requests
import urllib.parse
from typing import Dict, Any, Optional, Tuple, List, Set
from threading import RLock
import random
from lib.game_utils import format_scores, is_guess_correct

# This will be injected from app.py
logger = logging.getLogger(__name__)
_wheel_random = random.Random(os.urandom(32))

# =====================================================================
# PLANE GAME CONSTANTS AND STATE
# =====================================================================

PLANE_MANUFACTURERS = [
    "boeing", "airbus", "lockheed", "martin", "mcdonnell", "douglas",
    "cessna", "piper", "beechcraft", "embraer", "bombardier", "antonov", "tupolev",
    "dassault", "sukhoi", "mig", "grumman", "northrop", "sikorsky", "bell",
    "de havilland", "dehavilland", "leonardo", "mil", "kamov",
]

PRESET_PLANES: Dict[str, List[str]] = {
    "mixed": [
        "F-16 Fighting Falcon", "F-15 Eagle", "F-22 Raptor", "F-35 Lightning II",
        "F-14 Tomcat", "F/A-18 Hornet", "F/A-18E/F Super Hornet", "A-10 Thunderbolt II",
        "F-117 Nighthawk", "F-4 Phantom II",
        "AC-130 gunship", "MQ-9 Reaper", "RQ-4 Global Hawk",
        "B-52 Stratofortress", "B-2 Spirit", "B-1 Lancer", "B-21 Raider",
        "C-130 Hercules", "C-17 Globemaster III", "E-3 Sentry",
        "UH-60 Black Hawk", "AH-64 Apache", "CH-47 Chinook",
        "Boeing 747", "Boeing 737", "Boeing 777", "Airbus A380", "Airbus A320",
        "Concorde",
        "Cessna 172", "Cirrus SR22",
        "P-51 Mustang", "Supermarine Spitfire", "B-17 Flying Fortress",
        "SR-71 Blackbird", "U-2 (aircraft)", "MiG-21",
        "Eurofighter Typhoon", "Dassault Rafale", "Sukhoi Su-27",
    ],
    "military": [
        "F-22 Raptor", "F-35 Lightning II", "F-35A Lightning II", "F-35B Lightning II", "F-35C Lightning II",
        "F-16 Fighting Falcon", "F-15 Eagle", "F-15E Strike Eagle", "F-15EX Eagle II",
        "F/A-18E/F Super Hornet", "F/A-18 Hornet", "EA-18G Growler",
        "F-14 Tomcat", "F-4 Phantom II",
        "A-10 Thunderbolt II", "AV-8B Harrier II",
        "AC-130 gunship", "MC-130 Combat Talon", "MQ-9 Reaper", "MQ-1 Predator",
        "RQ-4 Global Hawk", "X-47B",
        "F-117 Nighthawk", "B-2 Spirit", "B-21 Raider",
        "B-52 Stratofortress", "B-1 Lancer",
        "C-130 Hercules", "C-17 Globemaster III", "C-5 Galaxy", "KC-135 Stratotanker",
        "KC-46 Pegasus", "C-141 Starlifter",
        "U-2 (aircraft)", "SR-71 Blackbird", "E-3 Sentry", "E-8 Joint STARS",
        "P-8 Poseidon", "EP-3 Aries",
        "T-38 Talon", "T-45 Goshawk", "T-7 Red Hawk",
        "UH-60 Black Hawk", "AH-64 Apache", "CH-47 Chinook", "MH-6 Little Bird",
        "HH-60 Pave Hawk", "MH-53 Pave Low", "V-22 Osprey",
        "E-2 Hawkeye", "S-3 Viking", "A-6 Intruder",
        "F-86 Sabre", "F-105 Thunderchief", "A-7 Corsair II",
    ],
    "airliners": [
        "Boeing 737", "Boeing 737 MAX", "Boeing 727", "Boeing 717",
        "Boeing 747", "Boeing 757", "Boeing 767", "Boeing 777", "Boeing 787 Dreamliner",
        "Airbus A220", "Airbus A319", "Airbus A320", "Airbus A321",
        "Airbus A330", "Airbus A340", "Airbus A350", "Airbus A380",
        "McDonnell Douglas DC-9", "McDonnell Douglas DC-10", "McDonnell Douglas MD-11",
        "McDonnell Douglas MD-80",
        "Concorde", "de Havilland Comet", "Boeing 707",
        "Bombardier CRJ", "Embraer ERJ 145", "Embraer E-jet",
        "ATR 72", "de Havilland Canada Dash 8",
        "Tupolev Tu-154", "Ilyushin Il-62",
        "Tupolev Tu-144",
    ],
    "helicopters": [
        "UH-60 Black Hawk", "AH-64 Apache", "CH-47 Chinook", "CH-53E Super Stallion",
        "UH-1 Iroquois", "AH-1 Cobra", "OH-58 Kiowa", "MH-6 Little Bird",
        "HH-60 Pave Hawk", "MH-53 Pave Low", "RAH-66 Comanche",
        "V-22 Osprey",
        "Bell 206", "Bell 407", "Robinson R44",
        "Sikorsky S-76", "Sikorsky S-92",
        "Airbus H125", "Airbus H145", "Airbus H160",
        "Leonardo AW139", "Leonardo AW101",
        "Mil Mi-8", "Mil Mi-24", "Mil Mi-26", "Kamov Ka-52",
        "Boeing CH-46 Sea Knight",
    ],
    "ga": [
        "Cessna 172", "Cessna 182 Skylane", "Cessna 152", "Cessna 210 Centurion",
        "Cessna 206 Stationair",
        "Cessna 310", "Cessna 340", "Cessna Citation (aircraft)",
        "Cirrus SR20", "Cirrus SR22", "Cirrus Vision SF50",
        "Piper PA-28 Cherokee", "Piper PA-46 Malibu", "Piper Seneca",
        "Beechcraft Bonanza", "Beechcraft King Air", "Beechcraft Baron",
        "Diamond DA40", "Diamond DA42", "Mooney M20",
        "Pilatus PC-12", "Socata TBM 900",
        "De Havilland Canada DHC-2 Beaver", "Piper J-3 Cub",
    ],
    "iconic": [
        "SR-71 Blackbird", "U-2 (aircraft)", "A-12 (aircraft)",
        "Bell X-1", "North American X-15", "Concorde", "Tupolev Tu-144",
        "P-51 Mustang", "Supermarine Spitfire", "B-17 Flying Fortress",
        "Messerschmitt Bf 109", "Mitsubishi A6M Zero", "P-47 Thunderbolt",
        "Hawker Hurricane", "de Havilland Mosquito", "B-29 Superfortress",
        "F4U Corsair", "P-38 Lightning",
        "F-86 Sabre", "MiG-15", "MiG-21", "F-104 Starfighter",
        "F-4 Phantom II", "F-14 Tomcat",
        "F-117 Nighthawk", "B-2 Spirit",
        "Harrier Jump Jet", "Space Shuttle", "Lockheed Constellation",
        "F-22 Raptor", "F-35 Lightning II", "B-21 Raider",
        "AC-130 gunship",
        "MQ-9 Reaper", "MQ-1 Predator",
        "Boeing 747", "Airbus A380",
    ],
    "drones": [
        "MQ-9 Reaper", "MQ-1 Predator", "RQ-4 Global Hawk",
        "RQ-170 Sentinel", "X-47B", "MQ-25 Stingray",
        "RQ-7 Shadow", "MQ-8 Fire Scout",
        "Northrop Grumman X-47B", "Boeing X-45",
        "IAI Heron", "Elbit Hermes 450", "IAI Eitan",
        "DJI Phantom", "DJI Mavic", "DJI Inspire",
        "Bayraktar TB2", "MALE RPAS", "Dassault nEUROn",
        "Sukhoi S-70 Okhotnik",
        "AeroVironment Switchblade", "Shahed 136",
    ],
    "gunships": [
        "AC-130 gunship", "AC-130U Spooky", "AC-130J Ghostrider",
        "MC-130 Combat Talon", "MC-130J Commando II",
        "EC-130 Compass Call", "EC-130H Compass Call",
        "HC-130J Combat King II",
        "AC-47 Spooky", "AC-119 Shadow",
        "CV-22 Osprey", "HH-60G Pave Hawk",
        "Shaab 22 (Sudan)", "Basler BT-67",
    ],
    "international": [
        "Eurofighter Typhoon", "Dassault Rafale", "Saab JAS 39 Gripen",
        "Panavia Tornado", "SEPECAT Jaguar", "BAE Systems Hawk",
        "Dassault Mirage 2000", "Dassault Mirage III",
        "Sukhoi Su-27", "Sukhoi Su-35", "Sukhoi Su-57",
        "Mikoyan MiG-29", "Mikoyan MiG-31", "Sukhoi Su-25",
        "Sukhoi Su-24", "Sukhoi Su-34",
        "Chengdu J-20", "Shenyang J-16", "Chengdu J-10",
        "HAL Tejas", "Atlas Cheetah", "Kfir",
        "MiG-21", "MiG-15", "Sukhoi Su-17",
    ],
}

PLANE_GAME_CATEGORIES: Dict[str, Dict[str, Any]] = {
    "mixed": {
        "label": "Popular ✈️",
        "description": "Well-known aircraft everyone has heard of — no niche variants",
        "min_sitelinks": 20,
        "fetch_per_bucket": 30,
        "select_per_bucket": 6,
        "manufacturer_qids": [
            ("Q66", "Boeing"), ("Q67", "Airbus"), ("Q44202", "McDonnell Douglas"),
            ("Q105557", "Embraer"), ("Q891779", "Bombardier Aerospace"),
            ("Q170877", "Lockheed Martin"), ("Q329953", "Northrop Grumman"),
            ("Q502940", "General Dynamics"), ("Q463261", "Grumman"),
            ("Q308889", "Cessna"), ("Q460487", "Dassault Aviation"),
            ("Q193007", "Sukhoi"), ("Q188508", "Russian Aircraft Corporation MiG"),
            ("Q194009", "Tupolev"), ("Q212268", "Antonov"), ("Q283666", "de Havilland"),
        ],
    },
    "military": {
        "label": "Military 🪖",
        "description": "Modern-era military aircraft (F-4/A-10 and newer), all well-known",
        "min_sitelinks": 18,
        "fetch_per_bucket": 30,
        "select_per_bucket": 7,
        "min_service_year": 1958,
        "manufacturer_qids": [
            ("Q170877", "Lockheed Martin"), ("Q329953", "Northrop Grumman"),
            ("Q502940", "General Dynamics"), ("Q463261", "Grumman"),
            ("Q193007", "Sukhoi"), ("Q188508", "Russian Aircraft Corporation MiG"),
            ("Q460487", "Dassault Aviation"), ("Q44202", "McDonnell Douglas"),
            ("Q66", "Boeing"), ("Q283666", "de Havilland"), ("Q194009", "Tupolev"),
        ],
    },
    "airliners": {
        "label": "Airliners 🛫",
        "description": "Commercial passenger jets and turboprops",
        "min_sitelinks": 15,
        "fetch_per_bucket": 25,
        "select_per_bucket": 8,
        "manufacturer_qids": [
            ("Q66", "Boeing"), ("Q67", "Airbus"), ("Q44202", "McDonnell Douglas"),
            ("Q105557", "Embraer"), ("Q891779", "Bombardier Aerospace"),
            ("Q283666", "de Havilland"), ("Q194009", "Tupolev"), ("Q212268", "Antonov"),
        ],
    },
    "ga": {
        "label": "General Aviation 🛩️",
        "description": "Small prop planes, trainers, and light aircraft",
        "min_sitelinks": 8,
        "fetch_per_bucket": 20,
        "select_per_bucket": 6,
        "manufacturer_qids": [
            ("Q308889", "Cessna"), ("Q934012", "Piper Aircraft"),
            ("Q652494", "Beechcraft"), ("Q631306", "Mooney Aircraft"),
            ("Q647508", "Cirrus Aircraft"), ("Q680051", "Diamond Aircraft"),
            ("Q216450", "Socata"), ("Q653460", "Robin Aircraft"),
        ],
    },
    "ww2": {
        "label": "WWII Aircraft ⚔️",
        "description": "Famous fighters and bombers from World War II (1939–1945)",
        "min_sitelinks": 15,
        "fetch_per_bucket": 25,
        "select_per_bucket": 7,
        "min_service_year": 1939,
        "max_service_year": 1945,
        "manufacturer_qids": [
            ("Q463261", "Grumman"), ("Q283666", "de Havilland"),
            ("Q190635", "Vought"), ("Q185490", "Republic Aviation"),
            ("Q185453", "North American Aviation"), ("Q134301", "Consolidated Aircraft"),
            ("Q152361", "Douglas Aircraft Company"), ("Q66", "Boeing"), ("Q164113", "Curtiss"),
        ],
    },
    "russian": {
        "label": "Soviet & Russian ☭",
        "description": "Aircraft from Soviet and Russian manufacturers",
        "min_sitelinks": 10,
        "fetch_per_bucket": 25,
        "select_per_bucket": 7,
        "manufacturer_qids": [
            ("Q193007", "Sukhoi"), ("Q188508", "Russian Aircraft Corporation MiG"),
            ("Q194009", "Tupolev"), ("Q212268", "Antonov"),
            ("Q187078", "Ilyushin"), ("Q656263", "Yakovlev"),
            ("Q188514", "Mikoyan"), ("Q648447", "Beriev"),
        ],
    },
    "coldwar": {
        "label": "Cold War ☢️",
        "description": "Jets and bombers from the Cold War era (1947–1991)",
        "min_sitelinks": 15,
        "fetch_per_bucket": 25,
        "select_per_bucket": 7,
        "manufacturer_qids": [
            ("Q170877", "Lockheed Martin"), ("Q329953", "Northrop Grumman"),
            ("Q502940", "General Dynamics"), ("Q193007", "Sukhoi"),
            ("Q188508", "Russian Aircraft Corporation MiG"), ("Q194009", "Tupolev"),
            ("Q460487", "Dassault Aviation"), ("Q463261", "Grumman"),
            ("Q66", "Boeing"),
        ],
    },
    "helicopters": {
        "label": "Helicopters 🚁",
        "description": "Military and civilian rotorcraft",
        "min_sitelinks": 10,
        "fetch_per_bucket": 20,
        "select_per_bucket": 6,
        "manufacturer_qids": [
            ("Q66", "Boeing"), ("Q170877", "Lockheed Martin"),
            ("Q168128", "Sikorsky Aircraft"), ("Q67", "Airbus"),
            ("Q192014", "Bell Helicopter"), ("Q205457", "Mil Moscow Helicopter Plant"),
            ("Q210565", "Kamov"),
        ],
    },
}

PRESET_CATEGORY_LABELS: Dict[str, str] = {
    "mixed":         "Popular Mix ✈️",
    "military":      "US Military 🪖",
    "airliners":     "Airliners 🛫",
    "helicopters":   "Helicopters 🚁",
    "ga":            "General Aviation 🛩️",
    "iconic":        "Iconic Aircraft 🌟",
    "drones":        "Drones & UAVs 🤖",
    "gunships":      "Gunships & Special Ops 💀",
    "international": "International Fighters 🌍",
}

# Environment variable helpers
def _env_int(name: str, default: int, min_value: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return max(min_value, default)
    try:
        return max(min_value, int(raw))
    except ValueError:
        logger.warning(f"Invalid integer for {name}: {raw!r}; using default {default}.")
        return max(min_value, default)

WIKIDATA_SPARQL_ENDPOINT = os.getenv("WIKIDATA_SPARQL_ENDPOINT", "https://query.wikidata.org/sparql").strip()
PLANE_GAME_IMAGE_DOWNLOAD_CHUNK_SIZE = 64 * 1024
PLANE_GAME_WIKIDATA_CLASS_LIMIT = _env_int("PLANE_GAME_WIKIDATA_CLASS_LIMIT", 100, 5)
PLANE_GAME_WIKIDATA_ITEMS_PER_CLASS = _env_int("PLANE_GAME_WIKIDATA_ITEMS_PER_CLASS", 25, 5)
PLANE_GAME_WIKIDATA_MAX_POOL_SIZE = _env_int("PLANE_GAME_WIKIDATA_MAX_POOL_SIZE", 2500, 100)
PLANE_GAME_WIKIDATA_CLASS_MIN_SITELINKS = _env_int("PLANE_GAME_WIKIDATA_CLASS_MIN_SITELINKS", 2, 0)
PLANE_GAME_WIKIDATA_CLASS_MIN_AIRCRAFT_COUNT = _env_int("PLANE_GAME_WIKIDATA_CLASS_MIN_AIRCRAFT_COUNT", 5, 1)
PLANE_GAME_WIKIDATA_ROUND_MIN_SITELINKS = _env_int("PLANE_GAME_WIKIDATA_ROUND_MIN_SITELINKS", 3, 0)
PLANE_GAME_MIN_POOL_SIZE = _env_int("PLANE_GAME_MIN_POOL_SIZE", 20, 5)
PLANE_GAME_MIN_RECOGNIZABLE_SITELINKS = _env_int("PLANE_GAME_MIN_RECOGNIZABLE_SITELINKS", 10, 0)
PLANE_GAME_MILITARY_MIN_SERVICE_YEAR = _env_int("PLANE_GAME_MILITARY_MIN_SERVICE_YEAR", 1958, 1900)
PLANE_GAME_MIN_NORMALIZED_KEY_LEN = 3
PLANE_GAME_PLACEHOLDER_IMAGE_BASE = os.getenv("PLANE_GAME_PLACEHOLDER_IMAGE_BASE", "https://placehold.co/1280x720/png?text=")
PLANE_GAME_IMAGE_MAX_BYTES = 8 * 1024 * 1024
PLANE_GAME_GROUPME_IMAGE_MAX_DIMENSION = _env_int("PLANE_GAME_GROUPME_IMAGE_MAX_DIMENSION", 10240, 2560)
PLANE_GAME_IMAGE_MAX_REDIRECT_HOPS = 4
PLANE_GAME_ALLOWED_IMAGE_CONTENT_TYPES = {"image/jpeg", "image/png", "image/gif", "image/webp"}
WIKIMEDIA_IMAGE_HEADERS = {
    "Accept": "image/*,*/*;q=0.8",
    "User-Agent": os.getenv(
        "WIKIMEDIA_USER_AGENT",
        "ClankerBotPlaneGame/1.0 (https://github.com/granitemountainfilmco-pixel/bot)",
    ).strip(),
}
PLANE_GAME_IMAGE_WIDTH = 1920
PLANE_GAME_IMAGE_HEIGHT = 1080
PLANE_GAME_IMAGE_TEXT_MAX_LENGTH = 120
PLANE_GAME_IMAGE_TEXT_WRAP = 36
PLANE_GAME_IMAGE_MAX_LINES = 4
PLANE_GAME_IMAGE_TEXT_SPACING = 6
PLANE_GAME_IMAGE_PADDING = 20

# Game state (memory-only)
plane_game_lock = RLock()
plane_game_pools: Dict[str, List[Dict[str, Any]]] = {}
plane_game_pool_last_refresh: Dict[str, float] = {}
plane_game_pool: List[Dict[str, Any]] = []
airplane_game_state: Dict[str, Any] = {"active": False}
airplane_game_winners: Dict[str, Dict[str, Any]] = {}
groupme_image_url_cache: Dict[str, Optional[str]] = {}

# =====================================================================
# PLANE GAME FUNCTIONS
# =====================================================================

def _strip_manufacturers(s: str) -> str:
    """Remove known manufacturer names from a lowercase string."""
    for m in PLANE_MANUFACTURERS:
        s = s.replace(m, "")
    return s

def normalize_plane_guess(text: str) -> str:
    """
    Normalize a plane name/guess to a compact alphanum key.
    Strips manufacturer names, punctuation, and whitespace.
    """
    if not text:
        return ""
    s = text.lower()
    s = _strip_manufacturers(s)
    s = re.sub(r'[^a-z0-9]', '', s)
    return s.strip()

def _model_number_key(text: str) -> str:
    """Extract ONLY the model number portion."""
    s = text.lower()
    s = _strip_manufacturers(s)
    tokens = re.findall(r'\b[a-z]{0,6}-?\d+[a-z]{0,4}\b|\b\d{2,4}\b', s)
    if tokens:
        return re.sub(r'[^a-z0-9]', '', tokens[0])
    return re.sub(r'[^a-z0-9]', '', s).strip()

def _extract_plane_model_candidates(model_text: Optional[str], icao_type: Optional[str]) -> Set[str]:
    """Build the full set of normalized strings that should be accepted as correct answers."""
    candidates: Set[str] = set()
    if not model_text:
        return candidates

    clean_display = re.sub(r'\s+(family|series|variant|type|aircraft)\b', '', model_text, flags=re.IGNORECASE)
    clean_display = re.sub(r'\(.*?\)', '', clean_display).strip()

    full_norm = normalize_plane_guess(model_text)
    if full_norm:
        candidates.add(full_norm)
    full_norm_clean = normalize_plane_guess(clean_display)
    if full_norm_clean:
        candidates.add(full_norm_clean)

    if icao_type:
        icao_norm = normalize_plane_guess(icao_type)
        if icao_norm:
            candidates.add(icao_norm)

    combined = f"{clean_display} {icao_type or ''}".strip().lower()
    for token in re.findall(r'\b[a-z]{0,6}-?\d{1,4}[a-z]{0,4}\b', combined):
        norm = re.sub(r'[^a-z0-9]', '', token)
        if norm and len(norm) >= 2:
            candidates.add(norm)

    for part in re.split(r'[^a-zA-Z0-9]', clean_display):
        if len(part) >= 3:
            norm = normalize_plane_guess(part)
            if norm and len(norm) >= 3:
                candidates.add(norm)

    for part in re.split(r'[/(),]|\s+or\s+', clean_display):
        norm = normalize_plane_guess(part)
        if norm and len(norm) >= 2:
            candidates.add(norm)

    junk = {"ii", "iii", "iv", "the", "and", "mk", "jet", "air"}
    return {c for c in candidates if len(c) >= 2 and c not in junk}

def _extract_manufacturer_from_guess(text: str) -> Optional[str]:
    """Return the manufacturer name found in a guess, or None."""
    t = text.lower()
    for m in PLANE_MANUFACTURERS:
        if m in t:
            return m
    return None

def _wikidata_query_bindings(query: str) -> List[Dict[str, Any]]:
    """Execute a Wikidata SPARQL query and return results."""
    try:
        response = requests.get(
            WIKIDATA_SPARQL_ENDPOINT,
            params={"query": query, "format": "json"},
            headers={
                "Accept": "application/sparql-results+json",
                "User-Agent": "ClankerBotPlaneGame/1.0"
            },
            timeout=25,
        )
        if response.status_code != 200:
            logger.warning(f"Wikidata SPARQL query failed ({response.status_code}).")
            return []
        data = response.json()
        bindings = data.get("results", {}).get("bindings", [])
        if not isinstance(bindings, list):
            return []
        return [item for item in bindings if isinstance(item, dict)]
    except Exception as e:
        logger.warning(f"Wikidata SPARQL request error: {e}")
        return []

def _wikidata_qid_from_uri(uri: str) -> Optional[str]:
    match = re.search(r"/(Q\d+)", str(uri or ""))
    return match.group(1) if match else None

def _normalize_wikimedia_image_url(url: str) -> Optional[str]:
    raw = str(url or "").strip()
    if not raw:
        return None
    try:
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower()
        if host not in {"commons.wikimedia.org", "upload.wikimedia.org"}:
            return None
        if parsed.scheme not in {"http", "https"}:
            return None
        return urllib.parse.urlunparse(("https", parsed.netloc, parsed.path, parsed.params, parsed.query, parsed.fragment))
    except Exception:
        return None

def is_plane_guess_correct(text: str, valid_answers: Set[str]) -> bool:
    return is_guess_correct(text, valid_answers, normalize_plane_guess, min_word_length=5)

def _format_plane_scores(scores: Dict[str, Dict[str, Any]], title: str, top_n: int = 5) -> List[str]:
    return format_scores(scores, f"**{title}**", top_n)

def _pick_plane_round_locked(exclude_keys: Optional[Set[Tuple[str, str]]] = None, category_key: str = "mixed") -> Optional[Dict[str, Any]]:
    """Pick a random plane round from the given category pool."""
    with plane_game_lock:
        pool = plane_game_pools.get(category_key, [])
        if not pool:
            return None
        if not exclude_keys:
            return pool[_wheel_random.randrange(len(pool))]
        if len(exclude_keys) >= len(pool):
            return None
        pool_candidates = [
            item for item in pool
            if (item.get("image_url"), item.get("answer_display")) not in exclude_keys
        ]
        if not pool_candidates:
            return None
        return pool_candidates[_wheel_random.randrange(len(pool_candidates))]


def _fetch_wikimedia_image_for_article(title: str) -> Optional[str]:
    """
    Given a Wikipedia article title, return a Wikimedia Commons image URL
    for the lead image of that article (the one that would appear in the infobox).
    Uses the Wikipedia REST API which is reliable and fast.
    """
    try:
        # Use Wikipedia's page summary API — returns the main image thumbnail URL
        encoded = urllib.parse.quote(title.replace(" ", "_"), safe="")
        url = f"https://en.wikipedia.org/api/rest_v1/page/summary/{encoded}"
        resp = requests.get(url, headers={"User-Agent": "ClankerBotPlaneGame/1.0"}, timeout=10)
        if resp.status_code != 200:
            return None
        data = resp.json()
        # 'originalimage' gives the full-res image; 'thumbnail' is the smaller one.
        orig = data.get("originalimage") or data.get("thumbnail")
        if not orig:
            return None
        img_url = orig.get("source", "")
        # Validate it's a Wikimedia URL
        return _normalize_wikimedia_image_url(img_url) or img_url or None
    except Exception as e:
        logger.warning(f"[PresetPlanes] Failed to fetch image for '{title}': {e}")
        return None

def _fetch_wikidata_aircraft_rounds_for_manufacturer(
    manufacturer_qid: str,
    manufacturer_name: str,
    per_limit: int,
    min_sitelinks: int = 4,
    min_service_year: Optional[int] = None,
    max_service_year: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """
    Fetch aircraft families/models from a specific manufacturer.
    Uses wdt:P31 wd:Q15056993 (aircraft family) OR wd:Q15056995 (aircraft model).
    Results are sorted by sitelinks DESC so the most well-known aircraft come first.
    min_sitelinks filters out obscure variants — raise it to keep only famous planes.
    """
    limit = max(1, int(per_limit))
    safe_qid = str(manufacturer_qid or "").strip()
    if not re.fullmatch(r"Q\d+", safe_qid):
        return []
    safe_min = max(0, int(min_sitelinks))

    service_year_clause = ""
    if min_service_year is not None or max_service_year is not None:
        # P571=inception, P580=start time, P577=publication date; used as best-effort proxies for service entry/introduction.
        service_year_lines = ["?aircraft wdt:P571|wdt:P580|wdt:P577 ?serviceDate ."]
        if min_service_year is not None:
            service_year_lines.append(f"FILTER(YEAR(?serviceDate) >= {int(min_service_year)})")
        if max_service_year is not None:
            service_year_lines.append(f"FILTER(YEAR(?serviceDate) <= {int(max_service_year)})")
        service_year_clause = "  " + "\n  ".join(service_year_lines) + "\n"

    query = f"""
SELECT DISTINCT ?aircraft ?aircraftLabel ?image ?sitelinks ?icao WHERE {{
  VALUES ?type {{ wd:Q15056993 wd:Q15056995 }}
  ?aircraft wdt:P31 ?type ;
            wdt:P176 wd:{safe_qid} ;
            wdt:P18 ?image ;
            wikibase:sitelinks ?sitelinks .
{service_year_clause}  FILTER(?sitelinks >= {safe_min})
  OPTIONAL {{ ?aircraft wdt:P1996 ?icao . }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
}}
ORDER BY DESC(?sitelinks)
LIMIT {limit}
""".strip()

    rounds: List[Dict[str, Any]] = []
    for row in _wikidata_query_bindings(query):
        answer_display = str(row.get("aircraftLabel", {}).get("value") or "").strip()
        image_url = _normalize_wikimedia_image_url(str(row.get("image", {}).get("value") or ""))
        icao = row.get("icao", {}).get("value")

        if not answer_display or not image_url:
            continue

        clean_display = re.sub(r'\s+(family|series|variant|type|aircraft)\b', '', answer_display, flags=re.IGNORECASE)
        clean_display = re.sub(r'\(.*?\)', '', clean_display).strip()

        answers = _extract_plane_model_candidates(answer_display, icao)
        if not answers:
            continue

        rounds.append({
            "image_url": image_url,
            "answer_display": clean_display,
            "answers": sorted(list(answers)),
        })
    return rounds

def _fetch_wikidata_aircraft_classes(limit: int) -> List[Tuple[str, str]]:
    # Kept for legacy compatibility — no longer called by _build_wikidata_plane_rounds
    return []

def _build_preset_plane_rounds(preset_key: str, min_items: int = 10) -> List[Dict[str, Any]]:
    """
    Build rounds from the PRESET_PLANES list for the given key.
    Fetches a Wikipedia lead image for each plane name.
    Returns a shuffled list of round dicts (same format as Wikidata rounds).
    """
    plane_names = list(PRESET_PLANES.get(preset_key, PRESET_PLANES["mixed"]))
    _wheel_random.shuffle(plane_names)
    logger.info(f"[PresetPlanes/{preset_key}] Building pool from {len(plane_names)} planes...")
    
    # Safety limit: stop after checking 30 planes or getting 10 rounds
    max_planes_to_check = 30

    rounds: List[Dict[str, Any]] = []
    seen_images: set = set()

    for idx, name in enumerate(plane_names):
        if idx >= max_planes_to_check:
            logger.info(f"[PresetPlanes/{preset_key}] Reached max planes check limit ({max_planes_to_check})")
            break
        if len(rounds) >= min_items * 2:
            logger.info(f"[PresetPlanes/{preset_key}] Reached desired pool size ({len(rounds)} rounds)")
            break
        logger.info(f"[PresetPlanes/{preset_key}] [{idx+1}/{len(plane_names)}] Fetching {name}...")
        image_url = _fetch_wikimedia_image_for_article(name)
        logger.info(f"[PresetPlanes/{preset_key}] Image result: {image_url[:50] if image_url else 'NONE'}")
        if not image_url or image_url in seen_images:
            logger.info(f"[PresetPlanes/{preset_key}] Skipping '{name}' (no image or duplicate)")
            continue
        seen_images.add(image_url)

        # Clean the display name (strip Wikipedia disambiguation)
        clean_name = re.sub(r'\s*\(.*?\)', '', name).strip()

        try:
            answers = _extract_plane_model_candidates(clean_name, None)
            # Also add the bare model number/designation as a fallback answer.
            # e.g. for "Boeing 777" this adds "777"; for "F-16 Fighting Falcon" adds "f16".
            for part in clean_name.split():
                norm = normalize_plane_guess(part)
                # Only add if it contains a digit (model number) or is a long nickname word
                if norm and (re.search(r'\d', norm) or len(norm) >= 5):
                    answers.add(norm)
            if not answers:
                logger.info(f"[PresetPlanes/{preset_key}] No answers for '{clean_name}'")
                continue

            rounds.append({
                "image_url": image_url,
                "answer_display": clean_name,
                "answers": sorted(list(answers)),
            })
            logger.info(f"[PresetPlanes/{preset_key}] Added '{clean_name}' → {image_url[:60]}...")
        except Exception as e:
            logger.error(f"[PresetPlanes/{preset_key}] Error processing '{name}': {e}")
            continue

    _wheel_random.shuffle(rounds)
    logger.info(f"[PresetPlanes/{preset_key}] Built {len(rounds)} rounds from preset list.")
    return rounds

def _build_wikidata_plane_rounds_for_category(category_key: str, min_items: int) -> List[Dict[str, Any]]:
    """
    Build a fresh pool of plane rounds for the given category key.
    Uses per-category min_sitelinks to filter out obscure variants, and
    per-category fetch/select limits to control how many rounds come from
    each manufacturer.  Results are always re-shuffled so every game differs.
    """
    cat = PLANE_GAME_CATEGORIES.get(category_key) or PLANE_GAME_CATEGORIES["mixed"]

    buckets: List[Tuple[str, str]] = cat.get("manufacturer_qids", [])
    if not buckets:
        buckets = PLANE_GAME_CATEGORIES["mixed"]["manufacturer_qids"]

    # Enforce a global recognizability floor across all categories.
    min_sitelinks  = max(int(cat.get("min_sitelinks", 4)), PLANE_GAME_MIN_RECOGNIZABLE_SITELINKS)
    fetch_per_bucket  = int(cat.get("fetch_per_bucket",  30))
    select_per_bucket = int(cat.get("select_per_bucket", 8))
    min_service_year = cat.get("min_service_year")
    max_service_year = cat.get("max_service_year")

    seen: Set[Tuple[str, str]] = set()
    rounds: List[Dict[str, Any]] = []

    # Shuffle bucket order so different manufacturers lead each session
    shuffled_buckets = list(buckets)
    _wheel_random.shuffle(shuffled_buckets)

    for mfr_qid, mfr_name in shuffled_buckets:
        bucket = _fetch_wikidata_aircraft_rounds_for_manufacturer(
            mfr_qid,
            mfr_name,
            fetch_per_bucket,
            min_sitelinks=min_sitelinks,
            min_service_year=min_service_year,
            max_service_year=max_service_year,
        )
        if not bucket:
            logger.info(f"[PlaneGame/{category_key}] No results for {mfr_name} ({mfr_qid}) "
                        f"at min_sitelinks={min_sitelinks}.")
            continue

        unique = []
        for item in bucket:
            key = (str(item.get("image_url")), str(item.get("answer_display")))
            if key not in seen:
                seen.add(key)
                unique.append(item)

        # Random sample from the already-popularity-sorted list.
        # Because Wikidata returns them sorted DESC by sitelinks, and we only
        # fetched fetch_per_bucket, everything here already cleared the
        # min_sitelinks bar — so all candidates are "famous enough".
        selected = _wheel_random.sample(unique, min(select_per_bucket, len(unique)))
        rounds.extend(selected)
        logger.info(f"[PlaneGame/{category_key}] Sampled {len(selected)}/{len(unique)} "
                    f"from {mfr_name} (min_sitelinks={min_sitelinks}). Total: {len(rounds)}")

        if len(rounds) >= min_items * 2:
            break  # Enough — stop early to save Wikidata quota

    _wheel_random.shuffle(rounds)
    return rounds

def ensure_plane_game_pool(min_items: int = PLANE_GAME_MIN_POOL_SIZE, category_key: str = "mixed") -> bool:
    """Ensure the pool for category_key has at least min_items entries."""
    global plane_game_pools, plane_game_pool_last_refresh, plane_game_pool
    with plane_game_lock:
        current_pool = plane_game_pools.get(category_key, [])
        if len(current_pool) >= min_items:
            return True
        seen = {(item.get("image_url"), item.get("answer_display")) for item in current_pool}

    fetched = _build_wikidata_plane_rounds_for_category(category_key, min_items)

    with plane_game_lock:
        current_pool = plane_game_pools.setdefault(category_key, [])
        for item in fetched:
            key = (item.get("image_url"), item.get("answer_display"))
            if key in seen:
                continue
            seen.add(key)
            current_pool.append(item)
        plane_game_pool_last_refresh[category_key] = time.time()
        # Keep legacy alias pointing at the current pool
        plane_game_pool = current_pool
        return len(current_pool) >= min_items

def ensure_preset_plane_game_pool(min_items: int = 10, preset_key: str = "mixed") -> bool:
    """Ensure the preset pool for preset_key has at least min_items entries."""
    global plane_game_pools, plane_game_pool
    pool_key = f"preset_{preset_key}"
    with plane_game_lock:
        current_pool = plane_game_pools.get(pool_key, [])
        if len(current_pool) >= min_items:
            return True

    fetched = _build_preset_plane_rounds(preset_key, min_items)

    with plane_game_lock:
        plane_game_pools[pool_key] = fetched
        plane_game_pool_last_refresh[pool_key] = time.time()
        return len(fetched) >= min_items

