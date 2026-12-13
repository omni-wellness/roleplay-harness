"""The documented owner's finally cleanup must preserve a completed request.

Before the fix, the README's finish()/finally stop() sequence changed the CLI's
status from finished to stopped. This flow follows that public integration path.
"""

import json
import tempfile
import unittest
from pathlib import Path

from support import cli

from roleplay_harness import Relay


class CompletionFlow(unittest.TestCase):
    def test_completion_survives_owner_cleanup(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "completion"
            initialized = cli(session, "init")
            self.assertEqual(initialized.returncode, 0, initialized.stderr)
            application = Relay(session)
            try:
                question = application.publish("Say hello.", kind="decision")
                sent = cli(
                    session,
                    "reply",
                    "--question",
                    str(question["n"]),
                    "--answer",
                    "Hello!",
                    "--no-wait",
                )
                self.assertEqual(sent.returncode, 0, sent.stderr)
                answer = application.wait(question["n"], timeout=1)
                application.finish(answer)
            finally:
                application.stop()
            state = cli(session, "status")
            self.assertEqual(state.returncode, 0, state.stderr)
            self.assertEqual(json.loads(state.stdout)["state"], "finished")
            self.assertEqual(application.read("done.json")["result"], {"answer": "Hello!"})
