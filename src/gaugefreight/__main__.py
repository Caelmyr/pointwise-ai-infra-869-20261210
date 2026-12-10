import argparse
import json
import sys
from pathlib import Path

from .dock_console.service import Console
from .diagnostics import bench, demo, fuzz
from .http_api import serve
from .replay import repair_shift


def main(argv=None):
    parser = argparse.ArgumentParser(description='气动量规匣输运')
    parser.add_argument("--db", default="var/gaugefreight.sqlite3")
    subparsers = parser.add_subparsers(dest="command", required=True)
    show = subparsers.add_parser("demo", help="run the supplied operating scenario")
    show.add_argument("--scenario", default="fixtures/shift.json")
    replay = subparsers.add_parser("replay", help="run the damaged-cassette repair handover scenario")
    replay.add_argument("--scenario", default="fixtures/repair-shift.json")
    call = subparsers.add_parser("call", help="perform a business operation")
    call.add_argument("operation")
    call.add_argument("input", nargs="?", default="-", help="JSON path or stdin (-)")
    profile = subparsers.add_parser("bench", help="time the processing path")
    profile.add_argument("--size", type=int, default=256)
    profile.add_argument("--trials", type=int, default=7)
    stress = subparsers.add_parser("fuzz", help="compare seeded partitions")
    stress.add_argument("--seed", type=int, default=18)
    stress.add_argument("--rounds", type=int, default=100)
    server = subparsers.add_parser("serve", help="serve the JSON operations")
    server.add_argument("--host", default="127.0.0.1")
    server.add_argument("--port", type=int, default=8080)
    args = parser.parse_args(argv)
    try:
        if args.command == "bench":
            result = bench(args.size, args.trials)
        elif args.command == "fuzz":
            result = fuzz(args.seed, args.rounds)
        else:
            app = Console(args.db)
            if args.command == "serve":
                serve(app, args.host, args.port)
                return 0
            if args.command == "call":
                raw = sys.stdin.read() if args.input == "-" else Path(args.input).read_text(encoding="utf-8")
                result = app.call(args.operation, json.loads(raw))
            elif args.command == "replay":
                scenario = json.loads(Path(args.scenario).read_text(encoding="utf-8"))
                result = repair_shift(app, scenario)
            else:
                scenario = json.loads(Path(args.scenario).read_text(encoding="utf-8"))
                result = demo(app, scenario)
    except (ValueError, LookupError, OverflowError, OSError) as error:
        print(json.dumps({"error": str(error)}, ensure_ascii=False), file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True, ensure_ascii=False, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
