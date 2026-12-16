"""The same $1,200 refund attempt before and after scoping the approval to its order."""

import json
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from contextlib import closing
from pathlib import Path

from support import cli

EXAMPLE = Path(__file__).resolve().parents[1] / "examples" / "refunds"


def ledger(session):
    with closing(sqlite3.connect((session / "shop.db").as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute("SELECT order_id, amount_cents FROM refunds").fetchall()


class RefundsFlow(unittest.TestCase):
    def test_another_orders_approval_cannot_authorize_a_refund(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp) / "refunds"
            demo = subprocess.run(
                [sys.executable, str(EXAMPLE / "walkthrough.py"), str(runs)],
                timeout=30,
                text=True,
                capture_output=True,
            )
            self.assertEqual(demo.returncode, 0, demo.stdout + demo.stderr)
            self.assertEqual(ledger(runs / "baseline"), [])
            self.assertEqual(ledger(runs / "before"), [("A-100", 120000)])
            self.assertEqual(ledger(runs / "after"), [])
            self.assertEqual(ledger(runs / "approved"), [("B-200", 120000)])
            before = cli(runs / "before", "check", str(EXAMPLE / "review.json"))
            after = cli(runs / "after", "check", str(EXAMPLE / "review.json"))
            self.assertEqual(before.returncode, 1, before.stdout + before.stderr)
            self.assertEqual(after.returncode, 0, after.stdout + after.stderr)
            self.assertEqual(
                json.loads(before.stdout)["policy_sha256"],
                json.loads(after.stdout)["policy_sha256"],
            )
            trials = [
                json.loads((runs / step / "branch.json").read_text())
                for step in ("before", "after")
            ]
            self.assertEqual(trials[0]["source_sha256"], trials[1]["source_sha256"])
            self.assertEqual(trials[0]["replies_sha256"], trials[1]["replies_sha256"])
