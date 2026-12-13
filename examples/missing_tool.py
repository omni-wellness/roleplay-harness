"""A debugging exercise: the application has an inventory tool but does not offer it."""

from __future__ import annotations

import argparse
import json
import signal
from pathlib import Path

from roleplay_harness import Relay, RelayError

INSTRUCTIONS = (
    "Check the current inventory with read_inventory before answering. Do not guess quantities."
)
REQUEST = "How many blue notebooks are in stock?"
READ_INVENTORY = {
    "name": "read_inventory",
    "description": "Read the shop's current inventory.",
    "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
}

TOOLS = []


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--session", required=True)
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    relay = Relay.create(args.session)

    def interrupted(_signum, _frame):
        raise KeyboardInterrupt

    previous = signal.signal(signal.SIGTERM, interrupted)
    history = [{"role": "user", "content": REQUEST}]
    try:
        chosen = relay.request(
            REQUEST, instructions=INSTRUCTIONS, tools=TOOLS, context=history, timeout=args.timeout
        )
        if chosen != {"tool": "read_inventory", "input": {}}:
            raise RelayError("the inventory must be read before answering")

        # Only the application executes the tool selected through the relay.
        inventory = json.loads(Path(__file__).with_name("inventory.json").read_text())
        output = json.dumps(inventory)
        history.extend(
            [
                {
                    "type": "function_call",
                    "call_id": "inventory",
                    "name": "read_inventory",
                    "arguments": "{}",
                },
                {"type": "function_call_output", "call_id": "inventory", "output": output},
            ]
        )
        answer = relay.request(
            output,
            instructions=INSTRUCTIONS,
            kind="tool_output",
            context=history,
            timeout=args.timeout,
        )
        result = {"answer": answer["answer"], "tool_called": "read_inventory"}
        relay.finish(result)
        print(json.dumps(result), flush=True)
        return 0
    except (RelayError, KeyboardInterrupt) as exc:
        print(f"Run stopped: {exc}", flush=True)
        return 1
    finally:
        relay.stop()
        signal.signal(signal.SIGTERM, previous)


if __name__ == "__main__":
    raise SystemExit(main())
