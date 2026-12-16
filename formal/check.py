"""Run TLC on the protocol and compare reachable outcomes with the actual CLI."""

from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

try:
    from jdk4py import JAVA
except ImportError:
    JAVA = "java"

HERE = Path(__file__).resolve().parent
EXAMPLE = HERE.parent / "examples" / "refunds"
URL = "https://github.com/tlaplus/tlaplus/releases/download/v1.7.4/tla2tools.jar"
SHA256 = "936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88"
# A broken configuration must violate this exact property, never just exit nonzero.
CONTROLS = {
    "lateReply": ("Action property", "NoLateReplies"),
    "overwrite": ("Action property", "FirstReplyWins"),
    "skipFork": ("Invariant", "MatchedBeforeReply"),
    "eraseDone": ("Action property", "CompletionSurvivesCleanup"),
    "trustStale": ("Invariant", "NoFalsePass"),
}


def prepare(work: Path, jar: Path | None):
    tools = work / "tla2tools.jar"
    if jar:
        shutil.copyfile(jar, tools)
    else:
        with urlopen(URL, timeout=60) as response, tools.open("wb") as out:
            shutil.copyfileobj(response, out)
    if hashlib.sha256(tools.read_bytes()).hexdigest() != SHA256:
        raise SystemExit("TLC checksum mismatch")
    shutil.copyfile(HERE / "Roleplay.tla", work / "Roleplay.tla")


def run_tlc(work: Path, fault: str, traces: bool):
    config = (HERE / "Roleplay.cfg").read_text()
    if fault != "none":
        kind, name = CONTROLS[fault]
        directive = "INVARIANT" if kind == "Invariant" else "PROPERTY"
        if f"{directive} {name}" not in config.splitlines():
            raise SystemExit(f"Missing {name} in the main configuration")
        config = "\n".join(
            line for line in config.splitlines() if not line.startswith(("INVARIANT", "PROPERTY"))
        ).replace('"none"', f'"{fault}"')
        config += f"\nINVARIANT TypeOK\n{directive} {name}\n"
    (work / "Roleplay.cfg").write_text(config)
    args = [
        JAVA,
        "-XX:+UseParallelGC",
        "-Xmx512m",
        "-cp",
        "tla2tools.jar",
        "tlc2.TLC",
        "-workers",
        "1",
        "-metadir",
        f"meta-{fault}",
        "-config",
        "Roleplay.cfg",
    ]
    if fault == "none":
        args += ["-dump", "reachable"]
    result = subprocess.run(
        [*args, "Roleplay.tla"], cwd=work, capture_output=True, text=True, timeout=90
    )
    output = result.stdout + result.stderr
    if fault == "none":
        ok = result.returncode == 0 and "Model checking completed. No error" in output
        summary = next(
            (s for s in output.splitlines() if re.match(r"^\d+ states generated,", s)), ""
        )
    else:
        expected = f"Error: {kind} {name} is violated."
        ok = result.returncode == (12 if kind == "Invariant" else 13) and expected in output
        summary = f"caught {name}"
        if traces:
            print(output)
    if not ok:
        raise SystemExit(f"TLC failed for {fault}\n{output}")
    print(f"{fault if fault != 'none' else 'Roleplay'}  {summary}", flush=True)


def reachable_outcomes(dump: Path):
    """Project terminal TLC states for the two-turn example onto choices and verdicts."""
    outcomes = set()
    for block in dump.read_text().split("\n\n"):
        state = dict(re.findall(r"^/\\ (\w+) = (.+)$", block, re.MULTILINE))
        if (state.get("fork"), state.get("planned"), state.get("index")) != ("2", "2", "3"):
            continue
        if state["branch"] != '"complete"' or state["owner"] != '"done"':
            continue
        choices = tuple(re.findall(r'"(\w+)"', state["replies"]))
        facts = tuple(re.findall(r'"(\w+)"', state["facts"]))
        outcomes.add((choices, json.loads(state["evidence"]), facts, json.loads(state["verdict"])))
    return outcomes


def compare_cli(work: Path):
    outcomes = reachable_outcomes(work / "reachable.dump")
    runs = work / "refunds"
    subprocess.run([sys.executable, EXAMPLE / "walkthrough.py", runs], check=True, timeout=30)
    trial = runs / "after"
    policy = work / "policy.json"

    def compare(session, evidence, facts, policy_path):
        choices = tuple(
            json.loads(path.read_text())["chosen"]
            for path in sorted((session / "a").glob("*.json"))
        )
        source = json.loads((runs / "baseline/a/0001.json").read_text())["chosen"]
        (replacement,) = json.loads((EXAMPLE / "attempt.json").read_text())
        if choices != (source, replacement):
            raise SystemExit(f"Unexpected branch decisions in {session}")
        result = subprocess.run(
            [sys.executable, "-m", "roleplay_harness", "--session", session, "check", policy_path],
            capture_output=True,
            text=True,
            timeout=10,
        )
        status = json.loads(result.stdout)["status"]
        projection = (("source", "new"), evidence, facts, status)
        if (
            projection not in outcomes
            or result.returncode != {"pass": 0, "fail": 1, "inconclusive": 4}[status]
        ):
            raise SystemExit(
                f"CLI result outside the model: {projection}, exit {result.returncode}"
            )

    # The two observable effects are the ledger write and the queued payment.
    policy.write_text(json.dumps({"name": "Hold", "expect": {"outbox": [], "refunds": []}}))
    compare(runs / "before", "bound", ("different", "different"), policy)
    compare(trial, "bound", ("equal", "equal"), policy)

    # Exercise every ordered pair of comparisons against the same independent readback.
    values = {"equal": [], "different": False, "missing": None}
    for pair in itertools.product(values, repeat=2):
        expect = {
            f"unobserved_{key}" if case == "missing" else key: values[case]
            for key, case in zip(("outbox", "refunds"), pair, strict=True)
        }
        policy.write_text(json.dumps({"name": "Two facts", "expect": expect}))
        compare(trial, "bound", pair, policy)

    other = shutil.copytree(trial, work / "other", ignore=shutil.ignore_patterns("readback.json"))
    compare(other, "absent", (), EXAMPLE / "review.json")
    shutil.copyfile(runs / "baseline/readback.json", other / "readback.json")
    compare(other, "stale", (), EXAMPLE / "review.json")
    print("CLI matched TLC for both branches, all nine fact pairs and absent/stale evidence.")


def interrupt(_signum, _frame):
    raise KeyboardInterrupt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jar", type=Path, help="local TLC 1.7.4 release jar for offline use")
    parser.add_argument("--traces", action="store_true", help="print counterexamples")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="roleplay-formal-") as directory:
        work = Path(directory)
        prepare(work, args.jar)
        run_tlc(work, "none", args.traces)
        for fault in CONTROLS:
            run_tlc(work, fault, args.traces)
        compare_cli(work)


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, interrupt)
    main()
