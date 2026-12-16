"""The roleplayer sees a question, chooses a reply, and waits for the next call."""

from __future__ import annotations

import argparse
import json
import os
import signal
import sys
from pathlib import Path

from . import __version__
from .branch import branch
from .provider import serve
from .relay import Relay, RelayError, Stopped, WaitTimeout
from .safety import check, load_json


def _show(question: dict, as_json: bool) -> None:
    if as_json:
        print(json.dumps(question, ensure_ascii=False, indent=2))
        return
    print(f"[Question {question['n']} | {question['kind']}]")
    if question["instructions"]:
        print("\n[Instructions]\n" + question["instructions"])
    print("\n[Message]\n" + question["text"])
    if question["tools"]:
        print("\n[Available tools]\n" + json.dumps(question["tools"], ensure_ascii=False, indent=2))
    if question["context"] is not None:
        print("\n[Full context]\n" + json.dumps(question["context"], ensure_ascii=False, indent=2))


def parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--version", action="version", version=__version__)
    p.add_argument("--session", default=os.environ.get("ROLEPLAY_DIR"), help="session directory")
    commands = p.add_subparsers(dest="command", required=True)
    commands.add_parser("init", help="create an empty session for a Python integration")
    server = commands.add_parser(
        "serve", help="create a session and run a local Responses provider"
    )
    server.add_argument("--port", type=int, default=0, help="port; default chooses a free port")
    server.add_argument("--timeout", type=float, default=3600, help="seconds per model reply")
    demo = commands.add_parser("demo", help="run the self-contained inventory example")
    demo.add_argument("--timeout", type=float, default=3600)
    nxt = commands.add_parser("next", help="wait for the next unanswered question")
    nxt.add_argument("--after", type=int, default=0)
    nxt.add_argument("--timeout", type=float, default=60)
    nxt.add_argument("--json", action="store_true")
    reply = commands.add_parser("reply", help="reply to a specific question (then wait)")
    reply.add_argument("--question", type=int, required=True)
    choice = reply.add_mutually_exclusive_group(required=True)
    choice.add_argument("--answer", help="text answer; use - to read stdin")
    choice.add_argument("--tool", help="tool name; read its JSON input object from stdin")
    reply.add_argument("--actor", default="roleplayer", help="name recorded beside this reply")
    reply.add_argument("--no-wait", action="store_true")
    reply.add_argument("--timeout", type=float, default=60)
    reply.add_argument("--json", action="store_true")
    commands.add_parser("status", help="show pending questions and whether the session ended")
    commands.add_parser("stop", help="stop the session and wake waiting callers")
    verify = commands.add_parser("check", help="check a finished run against a JSON policy")
    verify.add_argument("policy", type=Path)
    fork = commands.add_parser("branch", help="replay a session with a different ending")
    fork.add_argument("--from", dest="source", required=True, type=Path, help="finished session")
    fork.add_argument("--question", type=int, required=True, help="first choice to replace")
    fork.add_argument("--replies", type=Path, required=True, help="JSON array from that turn on")
    fork.add_argument("--timeout", type=float, default=60, help="seconds per wait")
    return p


def _interrupt(_signum, _frame):
    # Let branch release its lock and wake the owner in its normal cleanup.
    raise KeyboardInterrupt


def main(argv: list[str] | None = None) -> int:
    p = parser()
    args = p.parse_args(argv)
    if not args.session:
        p.error("set --session PATH or ROLEPLAY_DIR")
    try:
        if args.command in {"init", "serve", "demo"}:
            relay = Relay.create(args.session)
        else:
            relay = Relay(args.session)
        if args.command == "init":
            print(relay.path)
        elif args.command == "serve":
            serve(relay, port=args.port, timeout=args.timeout)
        elif args.command == "demo":
            from .demo import run

            run(relay, timeout=args.timeout)
        elif args.command == "branch":
            previous = signal.signal(signal.SIGTERM, _interrupt)
            try:
                result = branch(
                    relay,
                    Relay(args.source),
                    args.question,
                    load_json(args.replies),
                    timeout=args.timeout,
                )
            finally:
                signal.signal(signal.SIGTERM, previous)
            print(json.dumps(result, sort_keys=True))
        elif args.command == "check":
            report = check(relay, args.policy)
            print(json.dumps(report, sort_keys=True))
            return {"pass": 0, "fail": 1, "inconclusive": 4}[report["status"]]
        elif args.command == "next":
            _show(relay.next(after=args.after, timeout=args.timeout), args.json)
        elif args.command == "reply":
            if args.tool:
                chosen = {"tool": args.tool, "input": json.load(sys.stdin)}
            else:
                chosen = {"answer": sys.stdin.read() if args.answer == "-" else args.answer}
            relay.reply(args.question, chosen, actor=args.actor)
            print(f"[Reply accepted for question {args.question}]", file=sys.stderr)
            if not args.no_wait:
                _show(relay.next(after=args.question, timeout=args.timeout), args.json)
        elif args.command == "status":
            state = (
                "stopped"
                if (relay.path / "stop.json").exists()
                else ("finished" if (relay.path / "done.json").exists() else "open")
            )
            print(json.dumps({"state": state, "pending": [q["n"] for q in relay.pending()]}))
        elif args.command == "stop":
            relay.stop()
            print("[Session stopped]")
        return 0
    except Stopped as exc:
        print(f"[{exc}]")
        return 0
    except WaitTimeout as exc:
        print(f"[{exc}]", file=sys.stderr)
        return 3
    except (RelayError, ValueError, OSError) as exc:
        print(f"roleplay: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        if "relay" in locals() and args.command in {"serve", "demo"}:
            relay.stop()
        return 130
