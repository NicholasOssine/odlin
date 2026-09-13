from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import httpx

from .source import USER_AGENT

HEADERS = {"User-Agent": USER_AGENT, "Accept": "application/json"}
NEARBY_KEYS = {
    "q": "wa",
    "w": "qase",
    "e": "wsdr",
    "r": "edft",
    "t": "rfgy",
    "y": "tghu",
    "u": "yhji",
    "i": "ujko",
    "o": "iklp",
    "p": "ol",
    "a": "qwsz",
    "s": "awedxz",
    "d": "serfcx",
    "f": "drtgvc",
    "g": "ftyhbv",
    "h": "gyujbn",
    "j": "huikmn",
    "k": "jiolm",
    "l": "kop",
    "z": "asx",
    "x": "zsdc",
    "c": "xdfv",
    "v": "cfgb",
    "b": "vghn",
    "n": "bhjm",
    "m": "njk",
}
OFTEN_MISSED = "aeiou0123456789_-"
ALPHABET = "abcdefghijklmnopqrstuvwxyz0123456789_-"


def edit_distance(left, right):
    before, previous = None, list(range(len(right) + 1))
    for i, a in enumerate(left, 1):
        current = [i]
        for j, b in enumerate(right, 1):
            value = min(current[j - 1] + 1, previous[j] + 1, previous[j - 1] + (a != b))
            if before and j > 1 and a == right[j - 2] and left[i - 2] == b:
                value = min(value, before[j - 2] + 1)
            current.append(value)
        before, previous = previous, current
    return previous[-1]


def typo_candidates(username, limit=120):
    size = len(username)

    def replaced(i, char):
        return username[:i] + char + username[i + 1 :]

    values = [replaced(i, "") for i in range(size)]
    values += [username[:i] + username[i + 1] + username[i] + username[i + 2 :] for i in range(size - 1)]
    values += [replaced(i, near) for i, char in enumerate(username) for near in NEARBY_KEYS.get(char, "")]
    values += [username[:i] + char + username[i:] for i in range(size + 1) for char in OFTEN_MISSED]
    values += [replaced(i, char) for char in ALPHABET for i in range(size)]
    unique = [value for value in dict.fromkeys(values) if value != username and 2 <= len(value) <= 50]
    return unique[:limit]


def lichess_suggestions(username):
    params = {"term": username, "object": "true"}
    response = httpx.get(
        "https://lichess.org/api/player/autocomplete", params=params, headers=HEADERS, timeout=8
    )
    names = [row["name"].lower() for row in response.raise_for_status().json()["result"]]
    ranked = sorted((edit_distance(username, name), name) for name in names if name != username)
    return [name for distance, name in ranked if distance <= max(2, len(username) // 4)]


def chesscom_profile(username):
    try:
        response = httpx.get(f"https://api.chess.com/pub/player/{username}", headers=HEADERS, timeout=5)
        return response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        return None


def chesscom_suggestions(username):
    with ThreadPoolExecutor(max_workers=8) as executor:
        profiles = [found for found in executor.map(chesscom_profile, typo_candidates(username)) if found]

    def closeness(profile):
        known = bool(profile.get("verified")), bool(profile.get("title")), profile.get("followers") or 0
        return edit_distance(username, profile["username"].lower()), *(-value for value in known)

    return [profile["username"].lower() for profile in sorted(profiles, key=closeness)]


def username_suggestions(username, platform, limit=3):
    try:
        found = lichess_suggestions(username) if platform == "lichess" else chesscom_suggestions(username)
    except (httpx.HTTPError, ValueError, KeyError, TypeError):
        return []
    return list(dict.fromkeys(found))[:limit]
