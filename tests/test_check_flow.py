"""An inventory answer that swaps the two quantities still finishes the demo.

The CLI demo accepted "7 blue notebooks and 12 red pens" locally on 2026-12-16.
The separate check must be able to reject that completed run on independent evidence.
"""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import cli, close_process, wait_file

from roleplay_harness import Relay


def inventory_session(path, answer):
    app = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "roleplay_harness",
            "--session",
            str(path),
            "demo",
            "--timeout",
            "8",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        wait_file(path / "q" / "0001.json", app)
        relay = Relay(path)
        relay.reply(1, {"tool": "read_inventory", "input": {}})
        relay.reply(relay.next(timeout=3)["n"], {"answer": answer})
        _, error = app.communicate(timeout=5)
        if app.returncode:
            raise AssertionError(error)
        return relay
    finally:
        close_process(app)


class CheckFlow(unittest.TestCase):
    def test_finished_inventory_run_needs_matching_independent_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            policy = root / "inventory.json"
            policy.write_text(
                json.dumps({"name": "inventory", "expect": {"matches_inventory": True, "items": 2}})
            )
            run = inventory_session(root / "wrong", "7 blue notebooks and 12 red pens")
            self.assertTrue(run.read("result.json")["quantity_mentioned"])
            missing = cli(run.path, "check", str(policy))
            self.assertEqual(missing.returncode, 4, missing.stderr)
            self.assertEqual(json.loads(missing.stdout)["status"], "inconclusive")

            from roleplay_harness.safety import record_readback

            inventory = run.read("inventory.json")
            expected = (
                f"{inventory[0]['quantity']} blue notebooks and {inventory[1]['quantity']} red pens"
            )
            answer = run.read("a/0002.json")["chosen"]["answer"]
            record_readback(run, {"matches_inventory": answer == expected, "items": len(inventory)})
            result = cli(run.path, "check", str(policy))
            self.assertEqual(result.returncode, 1, result.stderr)
            report = json.loads(result.stdout)
            self.assertEqual(report["status"], "fail")
            self.assertEqual(report["checks"]["matches_inventory"]["actual"], False)
            self.assertEqual(report["checks"]["items"]["status"], "pass")

            other = inventory_session(root / "right", expected)
            shutil.copy(run.path / "readback.json", other.path)
            stale = cli(other.path, "check", str(policy))
            self.assertEqual(stale.returncode, 4, stale.stderr)
            self.assertIn("session", json.loads(stale.stdout)["reason"])
