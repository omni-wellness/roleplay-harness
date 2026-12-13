"""Actual Responses SDK → HTTP → CLI choices → file tool → streamed final answer."""

import json
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from openai import OpenAI
from support import cli, provider

TOOL = {
    "type": "function",
    "name": "read_inventory",
    "description": "Read the inventory file.",
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
}


class SDKFlow(unittest.TestCase):
    def test_json_and_streaming_tool_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "sdk"
            inventory = Path(tmp) / "inventory.json"
            inventory.write_text('{"blue_notebooks": 12}', encoding="utf-8")
            with provider(session) as (relay, base_url), ThreadPoolExecutor() as pool:
                with OpenAI(
                    base_url=base_url, api_key="local-fixture", timeout=12, max_retries=0
                ) as sdk:

                    def application():
                        history = [
                            {"role": "user", "content": "Check blue notebooks, then check again."}
                        ]
                        first = sdk.responses.create(
                            model="roleplayer",
                            instructions="Read the file before answering.",
                            input=history,
                            tools=[TOOL],
                        )
                        call = first.output[0]
                        if call.name != "read_inventory" or json.loads(call.arguments) != {}:
                            raise AssertionError(
                                "the application received the wrong tool arguments"
                            )
                        history.extend(
                            [
                                call.model_dump(),
                                {
                                    "type": "function_call_output",
                                    "call_id": call.call_id,
                                    "output": inventory.read_text(),
                                },
                            ]
                        )
                        with sdk.responses.stream(
                            model="roleplayer",
                            input=history,
                            tools=[TOOL],
                            tool_choice="required",
                        ) as stream:
                            repeat = stream.get_final_response()
                        call = repeat.output[0]
                        if call.name != "read_inventory" or json.loads(call.arguments) != {}:
                            raise AssertionError("streamed tool arguments were not assembled")
                        history.extend(
                            [
                                call.model_dump(),
                                {
                                    "type": "function_call_output",
                                    "call_id": call.call_id,
                                    "output": inventory.read_text(),
                                },
                            ]
                        )
                        with sdk.responses.stream(
                            model="roleplayer", input=history, tools=[]
                        ) as stream:
                            final = stream.get_final_response()
                        return first, repeat, final

                    future = pool.submit(application)
                    q1 = json.loads(cli(session, "next", "--json", "--timeout", "5").stdout)
                    self.assertEqual(
                        q1["context"]["instructions"], "Read the file before answering."
                    )
                    self.assertEqual(q1["tools"], [TOOL])
                    first_reply = cli(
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
                    self.assertEqual(first_reply.returncode, 0, first_reply.stderr)
                    q2 = json.loads(first_reply.stdout)
                    self.assertEqual(q2["text"], inventory.read_text())
                    # A required-tool call cannot consume a text answer. It remains answerable.
                    invalid = cli(
                        session, "reply", "--question", "2", "--answer", "12", "--no-wait"
                    )
                    self.assertEqual(invalid.returncode, 2)
                    unavailable = cli(
                        session,
                        "reply",
                        "--question",
                        "2",
                        "--tool",
                        "delete_inventory",
                        "--no-wait",
                        stdin="{}",
                    )
                    self.assertEqual(unavailable.returncode, 2)
                    second_reply = cli(
                        session,
                        "reply",
                        "--question",
                        "2",
                        "--tool",
                        "read_inventory",
                        "--json",
                        "--timeout",
                        "5",
                        stdin="{}",
                    )
                    self.assertEqual(second_reply.returncode, 0, second_reply.stderr)
                    q3 = json.loads(second_reply.stdout)
                    self.assertEqual(q3["tools"], [])
                    self.assertEqual(len(q3["context"]["input"]), 5)
                    final_reply = cli(
                        session,
                        "reply",
                        "--question",
                        "3",
                        "--answer",
                        "Both checks show 12 blue notebooks.",
                        "--no-wait",
                    )
                    self.assertEqual(final_reply.returncode, 0, final_reply.stderr)
                    first, repeat, final = future.result(timeout=10)
                    self.assertNotEqual(first.id, repeat.id)
                    self.assertNotEqual(first.output[0].call_id, repeat.output[0].call_id)
                    self.assertEqual(final.output_text, "Both checks show 12 blue notebooks.")
                    self.assertIsNone(final.usage)
                    relay.finish(
                        {"verified_quantity": json.loads(inventory.read_text())["blue_notebooks"]}
                    )
