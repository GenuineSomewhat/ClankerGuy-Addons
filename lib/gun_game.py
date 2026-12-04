"""
Gun Game Module - Handles all gun identification game logic
"""
import re
import os
import logging
import random
import time
import requests
import urllib.parse
from typing import Dict, Any, Optional, Set, Tuple, List
from threading import RLock
from lib.game_utils import format_scores, is_guess_correct

# This will be injected from app.py
logger = logging.getLogger(__name__)
_wheel_random = random.Random(os.urandom(32))

# =====================================================================
# GUN GAME CONSTANTS AND STATE
# =====================================================================

GUN_MANUFACTURERS = [
    "glock", "beretta", "sig", "sauer", "walther", "luger", "colt",
    "smith", "wesson", "heckler", "koch", "steyr", "famas", "imi",
    "sa80", "remington", "mossberg", "spas", "saiga", "winchester",
    "browning", "lewis", "m203", "rpg", "m79", "mp5", "uzi",
    "thompson", "mac", "ppsh", "ak", "m16", "m4", "ar", "fn", "scar",
    "aug", "galil", "tavor", "dragunov", "barrett", "l96", "chey",
    "tac", "m60", "m249", "pkm", "mg",
]

PRESET_GUNS: List[str] = [
    # Pistols
    "Glock 17", "M1911 pistol", "Beretta M9", "SIG Sauer P226",
    "Desert Eagle", "Walther P38", "Luger pistol", "Colt Python",
    "Smith & Wesson Model 29",
    # Submachine guns
    "MP5", "Uzi", "Thompson submachine gun", "MAC-10", "PPSh-41",
    "Heckler & Koch MP7",
    # Assault rifles
    "AK-47", "M16 rifle", "M4 carbine", "AR-15", "Heckler & Koch G36",
    "FN SCAR", "Steyr AUG", "FAMAS", "Galil", "IMI Tavor", "SA80",
    "Heckler & Koch HK416",
    # Battle rifles / DMRs
    "M14 rifle", "FN FAL", "Heckler & Koch G3", "M1 Garand",
    "SVD Dragunov", "Barrett M82",
    # Sniper rifles
    "Remington Model 700", "L96 sniper rifle", "CheyTac Intervention",
    # Shotguns
    "Mossberg 500", "Remington Model 870", "SPAS-12", "Saiga-12",
    "Winchester Model 1897",
    # Machine guns
    "M60 machine gun", "M249 light machine gun", "M2 Browning",
    "PKM machine gun", "Browning M1919", "MG 42", "Lewis gun",
    # Grenade launchers / special
    "M203 grenade launcher", "RPG-7", "M79 grenade launcher",
]

# Game state (memory-only, same pattern as plane game)
gun_game_lock = RLock()
gun_game_state: Dict[str, Any] = {"active": False}
gun_game_winners: Dict[str, Dict[str, Any]] = {}
gun_game_pool: List[Dict[str, Any]] = []

# =====================================================================
# GUN GAME FUNCTIONS
# =====================================================================

def normalize_gun_guess(text: str) -> str:
    """Normalize a gun name guess to a compact alphanum key, stripping manufacturer names."""
    if not text:
        return ""
    s = text.lower()
    for m in GUN_MANUFACTURERS:
        s = s.replace(m, "")
    s = re.sub(r'[^a-z0-9]', '', s)
    return s.strip()

def _extract_gun_answer_candidates(display_name: str) -> Set[str]:
    """
    Build the set of normalized strings that should count as correct guesses
    for a given gun. Very similar to _extract_plane_model_candidates.
    """
    candidates: Set[str] = set()
    if not display_name:
        return candidates

    clean = re.sub(r'\s*\(.*?\)', '', display_name).strip()

    # Full normalized name
    full = normalize_gun_guess(display_name)
    if full:
        candidates.add(full)
    full_clean = normalize_gun_guess(clean)
    if full_clean:
        candidates.add(full_clean)

    # Individual meaningful words / tokens
    for part in re.split(r'[^a-zA-Z0-9]', clean):
        if len(part) >= 2:
            norm = normalize_gun_guess(part)
            if norm and len(norm) >= 2:
                candidates.add(norm)

    # Model number tokens  (e.g. "m16", "mp5", "ak47")
    for token in re.findall(r'[a-z]{0,4}-?\d+[a-z]{0,4}', clean.lower()):
        norm = re.sub(r'[^a-z0-9]', '', token)
        if norm and len(norm) >= 2:
            candidates.add(norm)

    junk = {"the", "and", "mk", "gun", "rifle", "pistol", "carbine",
            "model", "submachine", "light", "heavy"}
    return {c for c in candidates if len(c) >= 2 and c not in junk}

def is_gun_guess_correct(text: str, valid_answers: Set[str]) -> bool:
    return is_guess_correct(text, valid_answers, normalize_gun_guess, min_word_length=3)

def _format_gun_scores(scores: Dict[str, Dict[str, Any]], title: str, top_n: int = 5) -> List[str]:
    return format_scores(scores, title, top_n)

def _pick_gun_round_locked(exclude_keys: Optional[Set[Tuple[str, str]]] = None) -> Optional[Dict[str, Any]]:
    """Pick a random gun round from the pool."""
    with gun_game_lock:
        pool = gun_game_pool if isinstance(gun_game_pool, list) else []
        if not pool:
            return None
        if not exclude_keys:
            return pool[_wheel_random.randrange(len(pool))]
        candidates = [
            item for item in pool
            if (item.get("image_url"), item.get("answer_display")) not in exclude_keys
        ]
        if not candidates:
            return None
        return candidates[_wheel_random.randrange(len(candidates))]


def _build_gun_game_pool(min_items: int = 10) -> List[Dict[str, Any]]:
    """
    Build a pool of gun rounds using Wikipedia lead images.
    Same approach as _build_preset_plane_rounds.
    """
    # Import here to avoid circular dependency
    from lib.plane_game import _fetch_wikimedia_image_for_article
    
    gun_names = list(PRESET_GUNS)
    _wheel_random.shuffle(gun_names)

    rounds: List[Dict[str, Any]] = []
    seen_images: set = set()

    for name in gun_names:
        if len(rounds) >= min_items * 3:
            break
        image_url = _fetch_wikimedia_image_for_article(name)
        if not image_url or image_url in seen_images:
            logger.info(f"[GunGame] No image for '{name}', skipping.")
            continue
        seen_images.add(image_url)

        clean_name = re.sub(r'\s*\(.*?\)', '', name).strip()
        answers = _extract_gun_answer_candidates(clean_name)
        if not answers:
            continue

        rounds.append({
            "image_url": image_url,
            "answer_display": clean_name,
            "answers": sorted(list(answers)),
        })
        logger.info(f"[GunGame] Added '{clean_name}' → {image_url[:60]}...")

    _wheel_random.shuffle(rounds)
    logger.info(f"[GunGame] Built {len(rounds)} rounds.")
    return rounds

def ensure_gun_game_pool(min_items: int = 10) -> bool:
    """Ensure the gun game pool has at least min_items entries."""
    global gun_game_pool
    with gun_game_lock:
        if isinstance(gun_game_pool, list) and len(gun_game_pool) >= min_items:
            return True

    fetched = _build_gun_game_pool(min_items)

    with gun_game_lock:
        gun_game_pool = fetched
        return len(gun_game_pool) >= min_items
