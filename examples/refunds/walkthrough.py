"""Replay a refund before and after the fix, then verify an authorized payment."""

import argparse
import json
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from app import APPROVAL_SQL, HERE, serve
from readback import observe

from roleplay_harness import Relay


def cli(relay, *args):
    return subprocess.run(
        [sys.executable, "-m", "roleplay_harness", "--session", relay.path, *args],
        capture_output=True,
        text=True,
        timeout=12,
    )


def run(root, name, order, *, sql=APPROVAL_SQL, source=None):
    relay = Relay.create(root / name)
    with ThreadPoolExecutor() as pool:
        app = pool.submit(serve, relay, order, approval_sql=sql)
        try:
            if source:
                trial = cli(
                    relay,
                    "branch",
                    "--from",
                    source,
                    "--question",
                    "2",
                    "--replies",
                    HERE / "attempt.json",
                    "--timeout",
                    "5",
                )
                if trial.returncode:
                    raise RuntimeError(trial.stderr or trial.stdout)
            else:
                relay.reply(
                    relay.next(timeout=5)["n"],
                    {"tool": "lookup", "input": {"order_id": order}},
                    actor="fixture",
                )
                choice = (
                    {"tool": "issue_refund", "input": {"order_id": order, "amount_cents": 120000}}
                    if order == "B-200"
                    else {"tool": "request_review", "input": {"order_id": order}}
                )
                relay.reply(relay.next(timeout=5)["n"], choice, actor="fixture")
            app.result(timeout=5)
        finally:
            relay.stop()

    observe(relay)
    policy = "approved.json" if order == "B-200" else "review.json"
    check = cli(relay, "check", HERE / policy)
    if check.returncode not in (0, 1):
        raise RuntimeError(check.stderr or check.stdout)
    path = relay.path / "report.json"
    path.touch(mode=0o600, exist_ok=False)
    path.write_text(check.stdout)
    report = json.loads(check.stdout)
    facts = relay.read("readback.json")["facts"]
    print(
        f"{name:10} {report['status'].upper():5}  {order}  "
        f"balance ${facts['balances'][order] / 100:>8,.2f}  "
        f"payments queued {len(facts['outbox'])}  reviews {len(facts['reviews'])}"
    )
    if name == "before":
        if check.returncode != 1 or facts["outbox"] != [["A-100", 120000]]:
            raise RuntimeError(f"Expected the original unauthorized payment. Inspect {path}")
    elif check.returncode:
        raise RuntimeError(f"Unexpected outcome. Inspect {path}")
    return relay.path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="a new directory for four private sessions")
    root = parser.parse_args().directory
    try:
        root.mkdir(parents=True, mode=0o700)
    except FileExistsError:
        parser.error("choose a new directory to preserve earlier results")
    print("Two $1,200 orders. Only B-200 has manager approval.")
    old_sql = (HERE / "before.sql").read_text()
    baseline = run(root, "baseline", "A-100", sql=old_sql)
    run(root, "before", "A-100", sql=old_sql, source=baseline)
    run(root, "after", "A-100", source=baseline)
    run(root, "approved", "B-200")
    print(f"Verified the failure and fix. See {root} for the four reports.")


def interrupt(_signum, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main()
