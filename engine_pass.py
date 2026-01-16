from __future__ import annotations

import io
import random
import shutil
import sys

import chess
import chess.engine
import chess.pgn
import config
import joblib
import numpy as np
import pandas as pd
import store

ENGINE_DIR = config.FEATURES_DIR / "engine"
MATCH_MODEL_PATH = config.MODEL_DIR / "match_expectation.joblib"
MATCH_FEATURES = ["own_rating", "gap", "legal_count", "phase", "material_np", "clk_frac"]

EN_KEYS = [
    "en_match_rate",
    "en_mean_z",
    "en_game_z_p95",
    "en_frac_game_z2",
    "en_acpl_med",
    "en_acpl_q90",
    "en_gap_med",
    "en_n_pos",
]


def find_stockfish():
    return config.STOCKFISH_PATH or shutil.which("stockfish")


def _cp(info, turn):
    s = info.get("score")
    if s is None:
        return None
    return float(np.clip(s.pov(turn).score(mate_score=1500), -1500, 1500))


def sample_positions(username: str):
    u = username.lower()
    rng = random.Random(hash(u) & 0xFFFF)
    metas = []
    seen = set()
    for month in store.load_stored_months(u):
        for g in month.get("games", []):
            if not store.roughly_usable(g):
                continue
            uid = g.get("uuid") or g.get("url")
            if uid in seen:
                continue
            seen.add(uid)
            metas.append(g)
    metas.sort(key=lambda g: g.get("end_time") or 0)
    metas = metas[-config.ENGINE_MAX_GAMES :]

    out = []
    for g in metas:
        w = (g.get("white") or {}).get("username", "").lower()
        i_am_white = w == u
        me = g["white"] if i_am_white else g["black"]
        my_color = chess.WHITE if i_am_white else chess.BLACK
        try:
            game = chess.pgn.read_game(io.StringIO(g["pgn"]))
        except Exception:
            continue
        if game is None:
            continue
        board = game.board()
        cands = []
        ply = 0
        base, _ = (None, None)
        try:
            from timeparse import parse_time_control

            base, _ = parse_time_control(g.get("time_control", ""))
        except Exception:
            pass
        for node in game.mainline():
            mv = node.move
            if mv is None:
                break
            ply += 1
            if board.turn == my_color and ply > 16:
                legal = board.legal_moves.count()
                if legal >= 6:
                    clk = node.clock()
                    npm = sum(
                        {chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}.get(p.piece_type, 0)
                        for p in board.piece_map().values()
                        if p.piece_type != chess.PAWN
                    )
                    cands.append(
                        {
                            "game_uid": g.get("uuid") or g.get("url"),
                            "fen": board.fen(),
                            "played": mv.uci(),
                            "ply": ply,
                            "legal_count": legal,
                            "phase": 2 if npm <= 12 else 1,
                            "material_np": npm,
                            "clk_frac": (clk / base) if (clk is not None and base) else np.nan,
                            "own_rating": me.get("rating"),
                        }
                    )
            try:
                board.push(mv)
            except Exception:
                break
        if cands:
            out += rng.sample(cands, min(config.ENGINE_POSITIONS_PER_GAME, len(cands)))
    return out


def analyse_positions(positions, engine):
    rows = []
    for pos in positions:
        board = chess.Board(pos["fen"])
        try:
            infos = engine.analyse(
                board, chess.engine.Limit(nodes=config.ENGINE_NODES), multipv=config.ENGINE_MULTIPV
            )
        except chess.engine.EngineError:
            continue
        if not isinstance(infos, list):
            infos = [infos]
        if not infos or "pv" not in infos[0] or not infos[0]["pv"]:
            continue
        top1 = infos[0]["pv"][0].uci()
        cp1 = _cp(infos[0], board.turn)
        cp2 = _cp(infos[1], board.turn) if len(infos) > 1 else None
        if cp1 is None:
            continue
        gap = (cp1 - cp2) if cp2 is not None else np.nan
        match = int(pos["played"] == top1)
        if match:
            cpl = 0.0
        elif (
            cp2 is not None
            and len(infos) > 1
            and infos[1].get("pv")
            and infos[1]["pv"][0].uci() == pos["played"]
        ):
            cpl = max(0.0, cp1 - cp2)
        else:
            try:
                info_p = engine.analyse(
                    board,
                    chess.engine.Limit(nodes=config.ENGINE_NODES // 2),
                    root_moves=[chess.Move.from_uci(pos["played"])],
                )
                cpp = _cp(info_p, board.turn)
                cpl = max(0.0, cp1 - cpp) if cpp is not None else np.nan
            except Exception:
                cpl = np.nan
        r = {k: v for k, v in pos.items() if k != "fen" and k != "played"}
        r.update({"match": match, "cpl": cpl, "gap": gap})
        rows.append(r)
    return rows


def run_batch():
    sf = find_stockfish()
    if not sf:
        sys.exit("stockfish not found — install it (e.g. `sudo apt install stockfish`) or set STOCKFISH_PATH")
    labels = pd.read_csv(config.DATA_DIR / "labels.csv")
    ENGINE_DIR.mkdir(parents=True, exist_ok=True)
    todo = [u for u in labels["username"].str.lower() if not (ENGINE_DIR / f"{u}.csv").exists()]
    lab = dict(zip(labels["username"].str.lower(), labels["label"]))
    todo.sort(key=lambda u: -lab.get(u, 0))
    print(
        f"engine pass: {len(todo)} players to analyse "
        f"(~{config.ENGINE_POSITIONS_PER_GAME * config.ENGINE_MAX_GAMES} "
        f"positions each at {config.ENGINE_NODES} nodes)"
    )
    engine = chess.engine.SimpleEngine.popen_uci(sf)
    engine.configure({"Threads": 1, "Hash": 128})
    try:
        for n, u in enumerate(todo):
            positions = sample_positions(u)
            rows = analyse_positions(positions, engine)
            pd.DataFrame(rows or [{}]).to_csv(ENGINE_DIR / f"{u}.csv", index=False)
            print(f"  [{n + 1}/{len(todo)}] {u}: {len(rows)} positions", flush=True)
    finally:
        engine.quit()


def aggregate():
    labels = pd.read_csv(config.DATA_DIR / "labels.csv")
    lab = dict(zip(labels["username"].str.lower(), labels["label"]))
    frames = []
    for f in ENGINE_DIR.glob("*.csv"):
        df = pd.read_csv(f)
        if df.empty or "match" not in df.columns:
            continue
        df["username"] = f.stem
        df["label"] = lab.get(f.stem, 0)
        frames.append(df)
    if not frames:
        sys.exit("no engine rows found — run the batch first")
    allrows = pd.concat(frames, ignore_index=True)
    allrows["clk_frac"] = allrows["clk_frac"].fillna(0.5)
    allrows["gap"] = allrows["gap"].fillna(allrows["gap"].median())

    ctrl = allrows[allrows["label"] == 0]
    from lightgbm import LGBMClassifier

    m = LGBMClassifier(
        n_estimators=300, learning_rate=0.07, num_leaves=31, min_child_samples=50, random_state=7, verbose=-1
    )
    m.fit(ctrl[MATCH_FEATURES].astype(float), ctrl["match"])
    joblib.dump({"model": m, "features": MATCH_FEATURES}, MATCH_MODEL_PATH)

    out = []
    for u, df in allrows.groupby("username"):
        out.append({"username": u, **_aggregate_one(df, m)})
    pd.DataFrame(out).to_csv(config.FEATURES_DIR / "engine_players.csv", index=False)
    print(
        f"wrote {config.FEATURES_DIR}/engine_players.csv ({len(out)} players); "
        f"match-expectation model -> {MATCH_MODEL_PATH}"
    )


def _aggregate_one(df: pd.DataFrame, match_model) -> dict:
    out = {k: np.nan for k in EN_KEYS}
    out["en_n_pos"] = float(len(df))
    if len(df) < 30:
        return out
    p = np.clip(match_model.predict_proba(df[MATCH_FEATURES].astype(float))[:, 1], 0.02, 0.98)
    z = (df["match"].to_numpy(float) - p) / np.sqrt(p * (1 - p))
    df = df.assign(z=z)
    out["en_match_rate"] = float(df["match"].mean())
    out["en_mean_z"] = float(z.mean())
    gz = df.groupby("game_uid")["z"].agg(["mean", "count"])
    gz = gz[gz["count"] >= 5]["mean"]
    if len(gz) >= 5:
        out["en_game_z_p95"] = float(np.percentile(gz, 95))
        out["en_frac_game_z2"] = float((gz > 1.0).mean())
    cpl = df["cpl"].dropna()
    if len(cpl) >= 20:
        out["en_acpl_med"] = float(cpl.median())
        out["en_acpl_q90"] = float(cpl.quantile(0.9))
    out["en_gap_med"] = float(df["gap"].median())
    return out


def live_features(username: str, fetch: bool = False) -> dict:
    sf = find_stockfish()
    if not sf:
        raise RuntimeError("stockfish not found (set STOCKFISH_PATH)")
    if not MATCH_MODEL_PATH.exists():
        raise RuntimeError("match_expectation.joblib missing — run engine_pass.py first")
    bundle = joblib.load(MATCH_MODEL_PATH)
    positions = sample_positions(username)
    engine = chess.engine.SimpleEngine.popen_uci(sf)
    engine.configure({"Threads": 1, "Hash": 128})
    try:
        rows = analyse_positions(positions, engine)
    finally:
        engine.quit()
    if not rows:
        return {k: np.nan for k in EN_KEYS}
    df = pd.DataFrame(rows)
    df["clk_frac"] = df["clk_frac"].fillna(0.5)
    df["gap"] = df["gap"].fillna(df["gap"].median())
    return _aggregate_one(df, bundle["model"])


if __name__ == "__main__":
    run_batch()
    aggregate()
