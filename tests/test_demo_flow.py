"""Installed command → roleplayer CLI → application tool → independent file readback."""

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from support import cli, close_process, wait_file


class DemoFlow(unittest.TestCase):
    def test_inventory_tool_and_final_answer(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "demo"
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "roleplay_harness",
                    "--session",
                    str(session),
                    "demo",
                    "--timeout",
                    "10",
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                wait_file(session / "q" / "0001.json", process)
                first = cli(session, "next", "--json", "--timeout", "2")
                self.assertEqual(first.returncode, 0, first.stderr)
                asked = json.loads(first.stdout)
                self.assertIn("read_inventory", asked["instructions"])
                self.assertEqual(asked["tools"][0]["name"], "read_inventory")
                tool = cli(
                    session,
                    "reply",
                    "--question",
                    "1",
                    "--tool",
                    "read_inventory",
                    "--json",
                    "--timeout",
                    "5",
                    stdin="{}",
                )
                self.assertEqual(tool.returncode, 0, tool.stderr)
                output = json.loads(tool.stdout)
                self.assertEqual(output["kind"], "tool_output")
                self.assertIn('"quantity": 12', output["text"])
                final = cli(
                    session,
                    "reply",
                    "--question",
                    "2",
                    "--answer",
                    "There are 12 blue notebooks in stock.",
                    "--timeout",
                    "5",
                )
                self.assertEqual(final.returncode, 0, final.stderr)
                stdout, stderr = process.communicate(timeout=10)
                self.assertEqual(process.returncode, 0, stderr)
                self.assertIn("12 blue notebooks", stdout)
                result = json.loads((session / "result.json").read_text())
                inventory = json.loads((session / "inventory.json").read_text())
                actual = next(
                    row["quantity"] for row in inventory if row["item"] == "blue notebook"
                )
                self.assertEqual(result["expected_quantity"], actual)
                self.assertTrue(result["quantity_mentioned"])
                self.assertTrue((session / "done.json").exists())
                self.assertEqual(json.loads(cli(session, "status").stdout)["state"], "finished")
                self.assertEqual(os.stat(session).st_mode & 0o777, 0o700)
                self.assertEqual(os.stat(session / "a" / "0001.json").st_mode & 0o777, 0o600)
            finally:
                close_process(process)
