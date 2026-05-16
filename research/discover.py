from __future__ import annotations

from collections import defaultdict

from fairplay.chesscom import ChessCom
from fairplay.lichess import Lichess
from fairplay.ml import band

SOURCES = {"chess.com": ChessCom, "lichess": Lichess}


def opponents(client, seed, pool):
    found = {}
    for game in client.history(seed, target_pool=pool, target_games=150)["games"]:
        if not game.get("rated") or game.get("rules") != "chess" or game.get("time_class") != pool:
            continue
        for side in ("white", "black"):
            name = game[side]["username"].lower()
            if name != seed.lower():
                found[name] = band(game[side]["rating"])
    return found


def balanced(candidates, limit):
    by_band = defaultdict(list)
    for name in sorted(candidates):
        by_band[candidates[name]].append(name)
    order = []
    while len(order) < limit and any(by_band.values()):
        order += [names.pop(0) for _, names in sorted(by_band.items()) if names]
    return order[:limit]
