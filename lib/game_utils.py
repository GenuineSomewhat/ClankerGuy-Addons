"""Shared scoring and free-text matching for identification games."""

import re
from typing import Any, Callable, Dict, List, Set


def is_guess_correct(
    text: str,
    valid_answers: Set[str],
    normalize: Callable[[str], str],
    *,
    min_word_length: int,
) -> bool:
    if not text or not valid_answers:
        return False

    full = normalize(text)
    if full and full in valid_answers:
        return True

    words = [word for word in re.split(r"[^a-zA-Z0-9]", text) if word.strip()]
    for word in words:
        if not re.search(r"\d", word) and len(word) < min_word_length:
            continue
        normalized = normalize(word)
        if normalized and normalized in valid_answers:
            return True

    for size in (2, 3):
        for index in range(len(words) - size + 1):
            normalized = normalize("".join(words[index:index + size]))
            if normalized and normalized in valid_answers:
                return True
    return False


def format_scores(
    scores: Dict[str, Dict[str, Any]], title: str, top_n: int = 5,
) -> List[str]:
    lines = [f"\n{title}"]
    if not scores:
        return lines + ["No winners yet."]
    sorted_rows = sorted(
        scores.items(),
        key=lambda item: (
            -int(item[1].get("wins", 0)),
            str(item[1].get("name", "")).lower(),
            item[0],
        ),
    )
    for rank, (_, row) in enumerate(sorted_rows[:top_n], 1):
        name = str(row.get("name") or "Unknown")
        wins = int(row.get("wins", 0))
        lines.append(f"{rank}. {name}: {wins}")
    return lines
