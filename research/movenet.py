from __future__ import annotations

import json
import pickle
import sys
import time
import warnings
from pathlib import Path

import numpy as np
import torch
from torch import nn

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
warnings.filterwarnings("ignore")

from sklearn.impute import SimpleImputer
from sklearn.metrics import average_precision_score
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import QuantileTransformer

from fairplay import accountmodel as am
from research import experiments as ex
from research.archetypes import attach
from research.build_dataset import MOVE_FIELDS, OUT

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


def margins(model, data, flat, ix):
    model.eval()
    with torch.no_grad():
        return np.concatenate(
            [
                model(*(t[chunk] for t in data), flat[chunk]).numpy()
                for chunk in np.array_split(ix, max(1, len(ix) // 32))
            ]
        )


def fit(data, flat, y, train, seed):
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    closed, unmarked = rng.permutation(train[y[train] == 1]), rng.permutation(train[y[train] == 0])
    check = np.r_[closed[: len(closed) // 8], unmarked[: len(unmarked) // 8]]
    closed, unmarked = closed[len(closed) // 8 :], unmarked[len(unmarked) // 8 :]
    model = MoveNet(flat.shape[1])
    optimiser = torch.optim.AdamW(model.parameters(), lr=3e-3, weight_decay=5e-2)
    best, state, since = -1.0, None, 0
    for _ in range(EPOCHS):
        model.train()
        ix = rng.permutation(
            np.r_[closed, rng.choice(unmarked, min(len(unmarked), 3 * len(closed)), replace=False)]
        )
        for chunk in np.array_split(ix, max(1, len(ix) // 24)):
            optimiser.zero_grad()
            logit = model(*(t[chunk] for t in data), flat[chunk])
            loss = nn.functional.binary_cross_entropy_with_logits(
                logit, torch.from_numpy(y[chunk]).float(), pos_weight=torch.tensor(3.0)
            )
            loss.backward()
            optimiser.step()
        score = average_precision_score(y[check], margins(model, data, flat, check))
        if score > best:
            best, state, since = score, {k: v.clone() for k, v in model.state_dict().items()}, 0
        else:
            since += 1
            if since >= 6:
                break
    model.load_state_dict(state)
    return model


def run(name):
    started = time.time()
    rows, _ = ex.load(name)
    attach(rows, name)
    development, reference, _, titled, _ = ex.split(rows)
    everyone = development + reference + titled
    data = tensors(everyone, name)
    y = np.array([r["label"] for r in everyone], dtype=np.int64)
    dev = np.arange(len(development))
    ref = np.arange(len(development), len(development) + len(reference))
    tit = np.arange(len(development) + len(reference), len(everyone))
    table = am.table([r["features"] for r in everyone])
    print(
        name,
        "tensors",
        round(time.time() - started),
        "s; development",
        len(dev),
        "closed",
        int(y[dev].sum()),
        flush=True,
    )
    results = {}

    def measure(label, held, margin_held, margin_ref, margin_titled):
        peers = ex.peers(reference, margin_ref)
        found = ex.measure(
            [everyone[i] for i in held],
            ex.calibrated_scores([everyone[i] for i in held], margin_held, peers, minimum=ex.MIN_REFERENCE),
            titled,
            ex.calibrated_scores(titled, margin_titled, peers, minimum=ex.MIN_REFERENCE),
        )
        results.setdefault(label, []).append(found)

    for fold, (train_index, held_index) in enumerate(
        ex.StratifiedKFold(5, shuffle=True, random_state=0).split(dev, y[dev])
    ):
        blend = am.fit_blend(table[train_index], y[train_index])
        parts = {"blend": [blend.margin(table[ix]) for ix in [train_index, held_index, ref, tit]]}
        prepare = make_pipeline(
            SimpleImputer(strategy="median", keep_empty_features=True),
            QuantileTransformer(n_quantiles=200, output_distribution="normal"),
        ).fit(table[train_index])
        inputs = torch.from_numpy(prepare.transform(table).astype(np.float32) / 2)
        for label, flat in [("moves only", inputs[:, :0]), ("moves + inputs", inputs)]:
            models = [fit(data, flat, y, train_index, 100 * fold + seed) for seed in range(2)]
            parts[label] = [
                np.mean([margins(m, data, flat, ix) for m in models], axis=0)
                for ix in [train_index, held_index, ref, tit]
            ]

        def scaled(label, position):
            return (parts[label][position] - parts[label][0].mean()) / (parts[label][0].std() + 1e-9)

        for label in ["blend", "moves only", "moves + inputs"]:
            measure(label, held_index, *parts[label][1:])
        for label, other in [
            ("blend + moves only", "moves only"),
            ("blend + moves + inputs", "moves + inputs"),
        ]:
            measure(label, held_index, *[(scaled("blend", p) + scaled(other, p)) / 2 for p in [1, 2, 3]])
        print(
            name,
            "fold",
            fold,
            round(time.time() - started),
            "s",
            {k: round(v[-1]["ap"], 3) for k, v in results.items()},
            flush=True,
        )

    summary = {
        label: {
            key: float(np.mean([f[key] for f in folds]))
            for key in ["ap", "auc", "recall_at_2pct_fpr", "recall_at_10pct_fpr"]
        }
        | {"ap_by_fold": [f["ap"] for f in folds]}
        for label, folds in results.items()
    }
    (OUT / f"movenet-{name}.json").write_text(json.dumps(summary, indent=1))
    for label, r in summary.items():
        better = sum(a > b for a, b in zip(r["ap_by_fold"], summary["blend"]["ap_by_fold"]))
        print(
            f"{name} {label:24s} ap {r['ap']:.3f} auc {r['auc']:.3f} caught at 2% {r['recall_at_2pct_fpr']:.3f} at 10% {r['recall_at_10pct_fpr']:.3f}  beats blend in {better}/5 folds",
            flush=True,
        )


if __name__ == "__main__":
    for name in sys.argv[1:]:
        run(name)
