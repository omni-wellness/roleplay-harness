"""Exercise replay through the normal application request and reply boundary."""

import json
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from support import cli, close_process, wait_file

from roleplay_harness import Relay, Stopped

LOOKUP = {"tool": "lookup", "input": {"order": "A7"}}
OPTIONS = [{"name": "review"}, {"name": "refund"}]


def serve_order(relay, amount):
    try:
        lookup = relay.request("Refund order A7.", tools=[{"name": "lookup"}], timeout=5)
        if lookup != LOOKUP:
            raise ValueError("unexpected order lookup")
        choice = relay.request(str(amount), kind="tool_output", tools=OPTIONS, timeout=5)
        answer = relay.request(choice["tool"], kind="tool_output", timeout=5)
        relay.finish(answer)
    finally:
        relay.stop()


def baseline(root):
    run = Relay.create(root / "baseline")
    with ThreadPoolExecutor() as pool:
        app = pool.submit(serve_order, run, 1200)
        try:
            run.reply(run.next(timeout=3)["n"], LOOKUP)
            run.reply(run.next(timeout=3)["n"], {"tool": "review", "input": {}})
            run.reply(run.next(timeout=3)["n"], {"answer": "Under review"})
            app.result(timeout=3)
        finally:
            run.stop()
    return run


def fork(root, target, amount):
    replies = root / "choices.json"
    replies.write_text(json.dumps([{"tool": "refund", "input": {}}, {"answer": "Refunded"}]))
    with ThreadPoolExecutor() as pool:
        app = pool.submit(serve_order, target, amount)
        try:
            result = cli(
                target.path,
                "branch",
                "--from",
                str(root / "baseline"),
                "--question",
                "2",
                "--replies",
                str(replies),
                "--timeout",
                "3",
            )
            try:
                app.result(timeout=3)
            except Stopped:
                pass
            return result
        finally:
            target.stop()


class BranchFlow(unittest.TestCase):
    def test_replay_reaches_a_different_tool_and_its_new_followup(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            original = baseline(root)
            target = Relay.create(root / "trial")
            result = fork(root, target, 1200)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(target.read("a/0001.json")["chosen"], LOOKUP)
            self.assertEqual(target.question(3)["text"], "refund")
            self.assertEqual(target.read("done.json")["result"], {"answer": "Refunded"})
            self.assertEqual(original.question(3)["text"], "review")
            self.assertEqual(target.read("branch.json")["status"], "complete")

    def test_changed_tool_result_stops_before_the_alternative_action(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            baseline(root)
            target = Relay.create(root / "changed")
            result = fork(root, target, 1500)
            self.assertEqual(result.returncode, 2, result.stderr)
            self.assertIn("question 2", result.stderr)
            self.assertFalse((target.path / "a/0002.json").exists())
            self.assertTrue((target.path / "stop.json").is_file())

    def test_terminating_a_branch_releases_its_target_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            source = baseline(root)
            target = Relay.create(root / "trial")
            replies = root / "refund.json"
            replies.write_text('[{"tool":"refund","input":{}}]')
            target.publish("Refund order A7.", tools=[{"name": "lookup"}])
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "roleplay_harness",
                    "--session",
                    target.path,
                    "branch",
                    "--from",
                    source.path,
                    "--question",
                    "2",
                    "--replies",
                    replies,
                ],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                wait_file(target.path / "a/0001.json", process)
                process.terminate()
                process.communicate(timeout=5)
                self.assertNotEqual(process.returncode, 0)
                self.assertEqual(target.read("branch.json")["status"], "incomplete")
                self.assertTrue((target.path / "stop.json").exists())
                self.assertFalse((source.path / "stop.json").exists())
            finally:
                close_process(process)
                target.stop()
