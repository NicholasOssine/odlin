from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

from .chesscom import ChessCom, SourceError, normalize_username
from .features import snapshot
from .ml import active_scorer
from .reports import build_report
from .storage import DATA, write_json


def names(path):
    return list(
        dict.fromkeys(
            normalize_username(v)
            for v in Path(path).read_text(encoding="utf-8-sig").splitlines()
            if v.strip() and not v.startswith("#")
        )
    )


def main():
    parser = argparse.ArgumentParser(
        description="Fairplay Lab: local public-history research. All scores are experimental reference percentiles."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    inspect = sub.add_parser("inspect", help="Analyze one real account; abstain without a trained model")
    inspect.add_argument("username")
    inspect.add_argument("--pool", choices=["rapid", "blitz"], default="rapid")
    inspect.add_argument("--output", type=Path, default=DATA / "latest-report.json")
    recheck = sub.add_parser(
        "recheck", help="Refresh statuses for a known username cohort; preserve dated observations"
    )
    recheck.add_argument("--usernames", required=True, type=Path)
    recheck.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    try:
        if args.command == "inspect":
            snap = snapshot(ChessCom().history(args.username), args.pool)
            report = build_report(snap, active_scorer(args.pool))
            write_json(args.output, report)
            print(
                json.dumps(
                    {
                        "file": str(args.output),
                        "games": report["coverage"]["games"],
                        "scoring": report["scoring"],
                    },
                    indent=2,
                )
            )
        elif args.command == "recheck":
            for name in names(args.usernames)[: args.limit]:
                profile = ChessCom().get(f"/player/{name}", refresh=True)
                print(
                    json.dumps(
                        {"username": name, "status": profile.get("status"), "observed_at": time.time()}
                    ),
                    flush=True,
                )
    except (ValueError, SourceError, FileNotFoundError, TimeoutError, FileExistsError) as exc:
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
