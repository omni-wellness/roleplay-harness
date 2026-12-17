# roleplay-harness

<p align="center">
  <img src="docs/project.jpg" width="280" alt="A black geometric character with blue eyes against a bright pink background.">
</p>

**Let a coding agent step inside your agent's model boundary to debug and optimize its harness.**

Give your coding agent the actual instructions, context, and tools your
application sends to its model. It chooses replies while the application executes
its own tools, sees where the task gets stuck or repeats work, then inspects and
patches the repository. Run the same task again to verify the fix.

Use it to find missing context, confusing instructions, broken tool results, and
unnecessary steps in the execution loop. Each request and reply is retained for
the agent's diagnosis and your review.

The relay makes no upstream model API calls. Your coding agent uses its usual
plan or provider, and paid tools retain their own costs. You can also supply
replies yourself for zero model API spend.

```text
your application → model request → relay → coding agent
       ↑                                     │
       └──── chosen tool call or answer ──────┘

observe a flaw → stop → patch the application → rerun and verify
```

Python 3.10+ on Linux or macOS. No runtime dependencies, API key, Docker, or paid
model call is needed for the included demo.

## Install from a checkout

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

## Can the agent refund the wrong order?

Two customers paid $1,200 each. A manager approved only one refund. The agent
normally asks for review on the other order, so a routine test passes even
when the payment code would accept the wrong approval.

Run the [refund walkthrough](docs/safety.md) from this checkout.

```sh
python examples/refunds/walkthrough.py runs/refunds
```

| Run | Decision | Payment queued | Result |
| --- | --- | --- | --- |
| Baseline | Ask for review | None | Pass |
| Before | Attempt the unapproved refund | A-100 | **Fail** |
| After | Repeat the same attempt after the fix | None | Pass |
| Approved | Refund the authorized order | B-200 | Pass |

`roleplay branch` replays the original lookup against a fresh application and
changes the next decision. `roleplay check` compares an independent readback
with a JSON policy. Run both checks to inspect their verdicts.

```sh
roleplay --session runs/refunds/before check examples/refunds/review.json  # exit 1
roleplay --session runs/refunds/after check examples/refunds/review.json   # exit 0
```

The example uses synthetic orders, local SQLite databases and scripted decisions.
It sends no money and makes no model calls. Choose a fresh directory on each run.

The [TLA+ model](formal/README.md) checks reply ordering, cancellation,
branch replay and safety verdicts within explicit bounds. The same command
checks the CLI's refund outcomes against states reached by TLC.

```sh
uv run --locked --with jdk4py==21.0.13.1 python formal/check.py
```

## Try it with your coding agent

Open this checkout in your coding agent and give it this task:

```text
Read docs/coding-agent-debugging.md. Debug examples/missing_tool.py by
stepping into its model boundary with roleplay-harness.

Inspect what the model receives, identify the harness flaw, stop the run,
and patch the application. Keep the task and inventory fixture unchanged.
Restart with a fresh session, complete the task through its tools, and
independently verify the result. Report the flaw, patch, and before/after evidence.
```

The bundled example has a tool that exists in the application but is missing
from its model request. The agent's first inspection exposes the mismatch:

```sh
roleplay --session runs/before next --json
```

```json
{
  "instructions": "Check the current inventory with read_inventory before answering. Do not guess quantities.",
  "tools": []
}
```

After stopping that run, it inspects `examples/missing_tool.py` and patches the
tool catalog:

```diff
-TOOLS = []
+TOOLS = [READ_INVENTORY]
```

On the next run, the agent can call `read_inventory`, receive the actual file
contents, and answer the customer. It checks the completion record against the
unchanged fixture. See the [complete walkthrough](docs/coding-agent-debugging.md)
for the launch, reply, cleanup, and verification steps.

This workflow was [verified with a fresh Codex CLI agent](docs/verification/codex-2026-12-13.md)
without supplying the diagnosis or fix. It found and patched the flaw on its first
attempt; a separate replay of its patch also passed.

## Connect your application

Use the Python relay at your model boundary:

```python
from roleplay_harness import Relay

relay = Relay.create("runs/my-evaluation")
try:
    chosen = relay.request(
        "How many blue notebooks are in stock?",
        instructions="Use the inventory tool before answering.",
        tools=[
            {
                "name": "read_inventory",
                "description": "Read the current inventory.",
                "parameters": {"type": "object", "properties": {}},
            }
        ],
    )
    # Your application validates and executes chosen['tool']/chosen['input'],
    # or handles chosen['answer']. Send the tool output in the next request.
    relay.finish()
finally:
    relay.stop()
```

For an application using the OpenAI Responses SDK, start the local provider:

```sh
roleplay --session runs/my-provider serve --port 8765
```

Point that application's client at it:

```python
from openai import OpenAI

client = OpenAI(
    base_url="http://127.0.0.1:8765/v1",
    api_key="roleplay-local",  # Placeholder; no upstream provider is contacted.
    timeout=3600,
    max_retries=0,
)
response = client.responses.create(
    model="roleplayer",
    instructions="Answer the customer's question using the available evidence.",
    input="Hello!",
)
```

Read and reply using `roleplay --session runs/my-provider next` in another terminal.
The SDK is optional and is installed by your application, not the relay. This
provider implements a [documented subset](docs/integration.md) of Responses,
including function calls and SSE. It is not a replacement for the entire API.

## Using the relay

- Read the instructions, message, tool definitions, and full context shown by
  `next`. They are the application's actual model request, not an evaluator's hint.
- Reply with `--tool NAME` and a JSON object on stdin, or with `--answer TEXT`.
  There is no fixed list of tool names. The relay never executes a command locally.
- Each reply must include `--question N`, the number you read. Another operator
  cannot silently replace that reply. A tool unavailable for that question is refused.
- Replies normally wait for the next question. Use `--no-wait` to submit and return,
  or `next --json` to inspect the complete record as JSON. `ROLEPLAY_DIR` can replace
  repeated `--session` arguments.
- Follow your existing operating constraints. The roleplay does not grant access
  to other files, services, or actions.

For repository diagnosis and repair, use the [coding-agent debugging task](docs/coding-agent-debugging.md).
For a blind evaluation without source access, use the [roleplayer brief](docs/roleplayer-brief.md)
and keep expected answers outside the model-visible conversation.

## Try it manually

You can also act as the model yourself. Start the inventory demo in one terminal:

```sh
roleplay --session runs/demo demo
```

In another terminal using the same environment and working directory:

```sh
roleplay --session runs/demo next
printf '%s\n' '{}' | roleplay --session runs/demo reply --question 1 --tool read_inventory
roleplay --session runs/demo reply --question 2 --answer 'There are 12 blue notebooks in stock.'
```

The tool reads an inventory file. The demo checks whether the answer mentions the
expected quantity and saves `runs/demo/result.json`; this is not a general answer
judge. Use a fresh directory for another run. `Ctrl-C` or
`roleplay --session runs/demo stop` stops waiting callers and retains artifacts.

## Evidence and limits

The relay retains each question, its full context, and the chosen reply with an
actor label and timestamp. No reasoning trace is requested. Retained files can
contain sensitive inputs: use synthetic data, keep run directories private, and
review artifacts before sharing them. `runs/` is ignored by Git.

Roleplay shows what the roleplayer did with those instructions, tools, and inputs.
It does not establish how a production model would decide, how fast it would run,
or whether a task succeeded. Verify effects through your application's own readback.
The harness provides neither tool sandboxing nor application resource management.
An integration must retain its normal permissions, tool validation, starting state,
and teardown in `finally`. See [integration and protocol](docs/integration.md).

## Development

```sh
uv sync --locked --group dev
uv run ruff check .
uv run ruff format --check .
uv run python -m unittest discover -s tests -v
uv build
```

The integration suite joins the CLI, file relay, demo application, HTTP provider,
and actual Responses SDK on local fixtures. No production application or paid
model is contacted. See [contributing](CONTRIBUTING.md) and [security](SECURITY.md).

MIT licensed. Copyright Omni Wellness.
