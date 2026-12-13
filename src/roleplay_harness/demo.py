"""A small agent application with an actual file read and independent result check."""

from __future__ import annotations

import json
import re
import signal

from .relay import Relay, RelayError, _write, seconds

INSTRUCTIONS = (
    "You are helping a shop check its inventory. Use read_inventory to inspect the current "
    "inventory. Then answer the customer's question. Do not guess quantities."
)
REQUEST = "How many blue notebooks are in stock?"
TOOLS = [
    {
        "type": "function",
        "name": "read_inventory",
        "description": "Read the shop's current inventory.",
        "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
    }
]


def run(relay: Relay, *, timeout: float = 3600) -> None:
    timeout = seconds(timeout)
    inventory = [{"item": "blue notebook", "quantity": 12}, {"item": "red pen", "quantity": 7}]
    _write(relay.path / "inventory.json", inventory)
    history = [{"role": "user", "content": REQUEST}]

    def stop(_signum, _frame):
        raise KeyboardInterrupt

    previous = {s: signal.signal(s, stop) for s in (signal.SIGINT, signal.SIGTERM)}
    print(f"Demo waiting for a roleplayer. Session: {relay.path}", flush=True)
    try:
        chosen = relay.request(
            REQUEST, instructions=INSTRUCTIONS, tools=TOOLS, context=history, timeout=timeout
        )
        if chosen != {"tool": "read_inventory", "input": {}}:
            raise RelayError("demo needs read_inventory with {} before an answer")
        # This is the application's tool. The relay only carried the choice.
        actual = json.loads((relay.path / "inventory.json").read_text(encoding="utf-8"))
        history.append({"type": "function_call_output", "output": actual})
        chosen = relay.request(
            json.dumps(actual),
            instructions=INSTRUCTIONS,
            kind="tool_output",
            tools=[],
            context=history,
            timeout=timeout,
        )
        if "answer" not in chosen:
            raise RelayError("demo expected a final text answer")
        answer = chosen["answer"]
        # Compare the final response to the file the tool actually read.
        expected = next(row["quantity"] for row in actual if row["item"] == "blue notebook")
        verified = str(expected) in re.findall(r"\d+", answer)
        result = {"answer": answer, "expected_quantity": expected, "quantity_mentioned": verified}
        _write(relay.path / "result.json", result)
        if not verified:
            raise RelayError("answer did not mention the inventory quantity; see result.json")
        relay.finish(result)
        print(answer, flush=True)
    finally:
        if not (relay.path / "done.json").exists():
            relay.stop()
        for sig, handler in previous.items():
            signal.signal(sig, handler)
