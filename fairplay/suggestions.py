from __future__ import annotations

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
