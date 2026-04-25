from __future__ import annotations

import numpy as np


class DeepSets:
    def __init__(
        self,
        window=0,
        hidden=24,
        epochs=18,
        rate=4e-3,
        decay=2e-2,
        dropout=0.3,
        batch=64,
        seed=0,
        members=3,
        top=1,
    ):
        self.top = top
        (
            self.window,
            self.hidden,
            self.epochs,
            self.rate,
            self.decay,
            self.dropout,
            self.batch,
            self.seed,
            self.members,
        ) = window, hidden, epochs, rate, decay, dropout, batch, seed, members

    def _context(self, games):
        if not self.window:
            return games
        return np.hstack([games, np.vstack([games[:1], games[:-1]]), np.vstack([games[1:], games[-1:]])])

    def _scale(self, sets, account):
        games = [
            self._context(np.nan_to_num(np.clip((g - self.game_mean) / self.game_std, -5, 5))) for g in sets
        ]
        return games, np.nan_to_num(np.clip((account - self.mean) / self.std, -5, 5))

    def _forward(self, weights, games, account, rng=None):
        sizes = np.array([len(g) for g in games])
        starts = np.r_[0, np.cumsum(sizes)[:-1]]
        flat = np.vstack(games)
        h1 = np.maximum(0, flat @ weights["w1"] + weights["b1"])
        h2 = np.maximum(0, h1 @ weights["w2"] + weights["b2"])
        mean = np.add.reduceat(h2, starts) / sizes[:, None]
        if self.top == 1:
            top = np.maximum.reduceat(h2, starts)
            winners = h2 == top[np.repeat(np.arange(len(sizes)), sizes)]
            share = winners.astype(float)
        else:
            top, share = np.empty((len(sizes), h2.shape[1])), np.zeros_like(h2)
            for i, (start, size) in enumerate(zip(starts, sizes)):
                part = h2[start : start + size]
                k = min(self.top, size)
                winners = part >= np.partition(part, size - k, axis=0)[size - k]
                share[start : start + size] = winners / winners.sum(axis=0)
                top[i] = (part * share[start : start + size]).sum(axis=0)
        joined = np.hstack([mean, top, account])
        h3 = np.maximum(0, joined @ weights["w3"] + weights["b3"])
        mask = 1 if rng is None else (rng.random(h3.shape) > self.dropout) / (1 - self.dropout)
        h3 = h3 * mask
        out = h3 @ weights["w4"] + weights["b4"]
        return out, (sizes, flat, h1, h2, share, joined, h3, mask)

    def _fit_one(self, games, account, y, seed):
        rng = np.random.default_rng(seed)
        d, a, h = games[0].shape[1], account.shape[1], self.hidden
        shapes = {"w1": (d, h), "w2": (h, h), "w3": (2 * h + a, h), "w4": (h,)}
        weights = {k: rng.normal(0, 1 / np.sqrt(s[0]), s) for k, s in shapes.items()}
        weights |= {"b1": np.zeros(h), "b2": np.zeros(h), "b3": np.zeros(h), "b4": np.zeros(())}
        first = {k: np.zeros_like(v) for k, v in weights.items()}
        second = {k: np.zeros_like(v) for k, v in weights.items()}
        positive = (len(y) - y.sum()) / max(1, y.sum())
        step = 0
        for _ in range(self.epochs):
            order = rng.permutation(len(y))
            for start in range(0, len(y), self.batch):
                ix = order[start : start + self.batch]
                out, (sizes, flat, h1, h2, share, joined, h3, mask) = self._forward(
                    weights, [games[i] for i in ix], account[ix], rng
                )
                sample = np.where(y[ix] == 1, positive, 1.0)
                d_out = sample * (1 / (1 + np.exp(-np.clip(out, -30, 30))) - y[ix]) / sample.sum()
                grads = {"w4": h3.T @ d_out, "b4": d_out.sum()}
                d3 = np.outer(d_out, weights["w4"]) * mask * (h3 > 0)
                grads["w3"], grads["b3"] = joined.T @ d3, d3.sum(0)
                d_joined = d3 @ weights["w3"].T
                d_mean, d_top = d_joined[:, :h], d_joined[:, h : 2 * h]
                owner = np.repeat(np.arange(len(ix)), sizes)
                d2 = (d_mean[owner] / sizes[owner, None] + share * d_top[owner]) * (h2 > 0)
                grads["w2"], grads["b2"] = h1.T @ d2, d2.sum(0)
                d1 = (d2 @ weights["w2"].T) * (h1 > 0)
                grads["w1"], grads["b1"] = flat.T @ d1, d1.sum(0)
                step += 1
                for key, grad in grads.items():
                    first[key] = 0.9 * first[key] + 0.1 * grad
                    second[key] = 0.999 * second[key] + 0.001 * grad * grad
                    update = first[key] / (1 - 0.9**step) / (np.sqrt(second[key] / (1 - 0.999**step)) + 1e-8)
                    decay = self.decay * weights[key] if key.startswith("w") else 0
                    weights[key] = weights[key] - self.rate * (update + decay)
        return weights

    def fit(self, sets, account, y):
        stacked = np.vstack(sets)
        self.game_mean, self.game_std = np.nanmean(stacked, 0), np.nanstd(stacked, 0) + 1e-6
        self.mean, self.std = np.nanmean(account, 0), np.nanstd(account, 0) + 1e-6
        games, inputs = self._scale(sets, account)
        self.weights = [
            self._fit_one(games, inputs, np.asarray(y, dtype=float), self.seed + i)
            for i in range(self.members)
        ]
        return self

    def margin(self, sets, account):
        games, inputs = self._scale(sets, account)
        return np.mean([self._forward(w, games, inputs)[0] for w in self.weights], axis=0)
