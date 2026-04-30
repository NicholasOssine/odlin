from __future__ import annotations

import pickle
import sys
import warnings
from pathlib import Path

import numpy as np
import torch
from torch import nn

from research.build_dataset import MOVE_FIELDS, OUT

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")

GAMES, MOVES, TOP = 50, 64, 5
CHANNELS, GAME_INPUTS = 11, 5
EPOCHS = 24
torch.set_num_threads(6)


def tensors(rows, name):
    with open(OUT / f"{name}.pkl", "rb") as handle:
        raw = {r["account_id"]: r for r in pickle.load(handle)}
    owners, crossing = {}, set()
    for row in raw.values():
        for game in row["game_ids"]:
            if owners.setdefault(game, row["account_id"]) != row["account_id"]:
                crossing.add(game)
    column = {field: i + 1 for i, field in enumerate(MOVE_FIELDS)}
    n = len(rows)
    moves = np.zeros((n, GAMES, CHANNELS, MOVES), dtype=np.float16)
    lengths = np.zeros((n, GAMES), dtype=np.int16)
    games = np.zeros((n, GAMES, GAME_INPUTS), dtype=np.float32)
    present = np.zeros((n, GAMES), dtype=bool)
    for a, row in enumerate(rows):
        own = raw[row["account_id"]]
        kept = [i for i, g in enumerate(own["game_ids"]) if g not in crossing][-GAMES:]
        table = np.nan_to_num(own["moves"])
        for slot, index in enumerate(kept):
            m = table[table[:, 0] == index][:MOVES]
            rating, opponent, score, _, _, _, total = own["games"][index]
            expected = 1 / (1 + 10 ** (np.clip(opponent - rating, -1500, 1500) / 400))
            games[a, slot] = [
                score,
                score - expected,
                (opponent - rating) / 400,
                np.log1p(total) / 4,
                rating / 2000,
            ]
            present[a, slot] = True
            lengths[a, slot] = len(m)
            if not len(m):
                continue
            seconds = np.log1p(np.maximum(m[:, column["seconds"]], 0))
            moves[a, slot, :, : len(m)] = np.stack(
                [
                    seconds / 2,
                    (seconds - np.median(seconds)) / 2,
                    m[:, column["clock_fraction"]],
                    np.log1p(m[:, column["branching"]]) / 4,
                    m[:, column["ply"]] / 80,
                    m[:, column["eligible"]],
                    m[:, column["forced"]],
                    m[:, column["recapture"]],
                    m[:, column["capture"]],
                    m[:, column["check"]],
                    m[:, column["material"]] / 80,
                ]
            )
    return (
        torch.from_numpy(moves),
        torch.from_numpy(lengths.astype(np.int64)),
        torch.from_numpy(games),
        torch.from_numpy(present),
    )


class MoveNet(nn.Module):
    def __init__(self, flat, width=24):
        super().__init__()
        self.moves = nn.Sequential(
            nn.Conv1d(CHANNELS, width, 5, padding=2),
            nn.GELU(),
            nn.Conv1d(width, width, 5, padding=4, dilation=2),
            nn.GELU(),
        )
        self.game = nn.Sequential(nn.Linear(2 * width + GAME_INPUTS, width), nn.GELU(), nn.Dropout(0.2))
        self.account = nn.Sequential(
            nn.Linear(2 * width + flat, 32), nn.GELU(), nn.Dropout(0.4), nn.Linear(32, 1)
        )

    def forward(self, moves, lengths, games, present, flat):
        kept = moves[present].float()
        mask = (torch.arange(MOVES)[None] < lengths[present][:, None]).unsqueeze(1)
        h = self.moves(kept) * mask
        pooled = torch.cat(
            [h.sum(2) / mask.sum(2).clamp(min=1), h.masked_fill(~mask, -1e4).amax(2).clamp(min=-10)], 1
        )
        embedded = self.game(torch.cat([pooled, games[present]], 1))
        boxed = embedded.new_zeros(*present.shape, embedded.shape[1])
        boxed[present] = embedded
        count = present.sum(1, keepdim=True).clamp(min=1)
        strongest = boxed.masked_fill(~present[..., None], -1e4).topk(TOP, dim=1).values
        real = strongest > -1e3
        top = (strongest * real).sum(1) / real.sum(1).clamp(min=1)
        return self.account(torch.cat([boxed.sum(1) / count, top, flat], 1)).squeeze(1)
