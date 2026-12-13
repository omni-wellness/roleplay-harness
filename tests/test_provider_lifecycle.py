"""Provider/CLI regressions against the extracted file helper's failure boundaries.

The original helper could replace an answer and inferred completion after an idle
wait. Its retry fingerprint omitted instructions/tools. These flows cross actual
HTTP, persistence and CLI boundaries to verify the extraction's public behavior.
"""

import json
import signal
import socket
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from support import cli, close_process, post, provider, wait_file


class ProviderLifecycle(unittest.TestCase):
    def test_retries_preserve_reply_and_changed_instructions_get_a_new_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "retry"
            with provider(session) as (relay, url), ThreadPoolExecutor() as pool:
                wire = {
                    "model": "roleplayer",
                    "input": "Which shelf?",
                    "instructions": "Read shelf A.",
                }
                first = pool.submit(post, url, wire, "model-call-1")
                same = pool.submit(post, url, wire, "model-call-1")
                q1 = json.loads(cli(session, "next", "--json", "--timeout", "5").stdout)
                self.assertEqual(q1["n"], 1)
                sent = cli(session, "reply", "--question", "1", "--answer", "Shelf A.", "--no-wait")
                self.assertEqual(sent.returncode, 0, sent.stderr)
                self.assertEqual(
                    first.result(timeout=5)[1]["output"], same.result(timeout=5)[1]["output"]
                )
                overwrite = cli(
                    session, "reply", "--question", "1", "--answer", "Shelf B.", "--no-wait"
                )
                self.assertEqual(overwrite.returncode, 2)
                self.assertEqual(relay.read("a/0001.json")["chosen"], {"answer": "Shelf A."})
                changed = pool.submit(
                    post, url, {**wire, "instructions": "Read shelf B."}, "model-call-1"
                )
                q2 = json.loads(cli(session, "next", "--json", "--timeout", "5").stdout)
                self.assertEqual(q2["n"], 2)
                self.assertEqual(q2["instructions"], "Read shelf B.")
                # An idle CLI wait must be a timeout, not a finished application.
                idle = cli(session, "next", "--after", "2", "--timeout", "0.1")
                self.assertEqual(idle.returncode, 3)
                self.assertEqual(json.loads(cli(session, "status").stdout)["state"], "open")
                cli(session, "stop")
                self.assertEqual(changed.result(timeout=5)[0], 409)

    def test_provider_timeout_refuses_a_late_reply(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "timeout"
            with provider(session, timeout=0.3) as (_relay, url), ThreadPoolExecutor() as pool:
                response = pool.submit(post, url, {"model": "roleplayer", "input": "Wait for me."})
                self.assertEqual(response.result(timeout=5)[0], 504)
                late = cli(
                    session, "reply", "--question", "1", "--answer", "Too late.", "--no-wait"
                )
                self.assertEqual(late.returncode, 2)
                self.assertFalse((session / "a" / "0001.json").exists())
                self.assertEqual(json.loads(cli(session, "status").stdout)["pending"], [])

    def test_sigterm_wakes_a_pending_call_and_releases_the_socket(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "server"
            process = subprocess.Popen(
                [sys.executable, "-m", "roleplay_harness", "--session", str(session), "serve"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
            try:
                ready = wait_file(session / "provider.json", process)
                with ThreadPoolExecutor() as pool:
                    response = pool.submit(
                        post, ready["base_url"], {"model": "roleplayer", "input": "Hello"}
                    )
                    wait_file(session / "q" / "0001.json", process)
                    process.send_signal(signal.SIGTERM)
                    self.assertEqual(response.result(timeout=10)[0], 409)
                    _, stderr = process.communicate(timeout=10)
                    self.assertEqual(process.returncode, 0, stderr)
                self.assertTrue((session / "stop.json").exists())
                port = int(ready["base_url"].split(":")[-1].split("/")[0])
                with socket.socket() as sock:
                    self.assertNotEqual(sock.connect_ex(("127.0.0.1", port)), 0)
            finally:
                close_process(process)
