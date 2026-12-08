"""CLI.  python -m receipts ask "question"  |  python -m receipts eval --backend baseline|claude"""
from __future__ import annotations

import argparse
import json


def main():
    p = argparse.ArgumentParser(prog="receipts")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask")
    a.add_argument("question")
    a.add_argument("--backend", default="baseline", choices=["baseline", "claude"])
    a.add_argument("--room", default="data_room/kestrel-ridge-fund-ii")
    a.add_argument("--model", default="claude-opus-5-5")
    e = sub.add_parser("eval")
    e.add_argument("--backend", default="baseline", choices=["baseline", "claude"])
    e.add_argument("--key", default="evals/ddq_answer_key.json")
    e.add_argument("--only", nargs="*")
    e.add_argument("--label")
    e.add_argument("--model", default="claude-opus-5-5")
    e.add_argument("--effort", default="high")
    r = sub.add_parser("redteam")
    r.add_argument("--backend", default="baseline", choices=["baseline", "claude"])
    r.add_argument("--model", default="claude-opus-5-5")
    sub.add_parser("dashboard")
    args = p.parse_args()

    if args.cmd == "ask":
        from .corpus import DataRoom
        from .graph import ask
        from .guards import quarantine
        room = DataRoom(args.room)
        quarantine(room)
        kw = {"model": args.model} if args.backend == "claude" else {}
        final, tracer, _ = ask(args.question, room, backend=args.backend, **kw)
        print(json.dumps(final, indent=1, default=str))
        print(json.dumps(tracer.totals()))
    elif args.cmd == "eval":
        from .evals import run_eval
        kw = {"model": args.model, "effort": args.effort} if args.backend == "claude" else {}
        run_eval(args.key, args.backend, only=args.only, label=args.label, **kw)
    elif args.cmd == "redteam":
        from .redteam import run_redteam
        run_redteam(backend=args.backend, **({"model": args.model} if args.backend == "claude" else {}))
    elif args.cmd == "dashboard":
        from .dashboard import build
        build()


if __name__ == "__main__":
    main()
