# roleplay-harness

<p align="center">
  <img src="docs/project.jpg" width="280" alt="A black geometric character with blue eyes against a bright pink background.">
</p>

**Debug your agent harness without spending on model API calls.**

When an agent gets stuck, take the model's place and step through the real
application. Read the instructions, conversation, and available tools, choose a
tool call or text answer, and inspect what happens next. The application keeps
executing its own tools and returning their actual output.

Use it to investigate missing context, confusing instructions, broken tool
results, and failures in the execution loop without paying for repeated model
calls. Each request and reply is retained so you can follow where the task went
wrong.

Supply the replies yourself for zero model API spend. You can also use a coding
agent as the roleplayer; an AI roleplayer or paid tools still have their own costs.

```text
your application → model request → relay → roleplayer
       ↑                                     │
       └──── chosen tool call or answer ──────┘
       │
       └── executes its tool → next model request
```

Python 3.10+ on Linux or macOS. No runtime dependencies, API key, Docker, or paid
model call is needed for the included demo.

## Try it

Install from a checkout:

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install .
```

In one terminal, start the example application:

```sh
roleplay --session runs/demo demo
```

In another terminal, using the same environment and working directory:

```sh
roleplay --session runs/demo next
printf '%s\n' '{}' | roleplay --session runs/demo reply --question 1 --tool read_inventory
roleplay --session runs/demo reply --question 2 --answer 'There are 12 blue notebooks in stock.'
```

The tool reads an inventory file. The final quantity is checked against that file
and the result is saved to `runs/demo/result.json`. This check only establishes
that the answer mentions the expected number; it is not a general answer judge.
Use a fresh directory for another run. `Ctrl-C` or `roleplay --session runs/demo stop`
stops waiting callers. Artifacts remain available for inspection.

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

## Working as the roleplayer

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

Give a coding agent the [roleplayer brief](docs/roleplayer-brief.md) and the CLI,
without giving it the evaluator's expected answers. Keep fixture truth and independent
verification separate from the model-visible conversation.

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
