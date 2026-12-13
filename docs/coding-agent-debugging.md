# Debug a harness with your coding agent

Give your coding agent access to this checkout, the `roleplay` command, and your
application's repository. It can take the model's place, observe where the
application makes progress or gets stuck, then fix the code that caused it.

The relay exposes the actual instructions, context, tools, and tool results.
Your coding agent uses its usual plan or provider. The relay itself makes no
upstream model calls; tools that call paid services retain their costs.

## A task to give the agent

```text
Debug examples/missing_tool.py using roleplay-harness.

Start the application with a fresh session under runs/. Use roleplay next to
inspect what its model receives. While playing the model, use only the tools
offered by that request and the evidence returned by the application.

If the harness prevents progress, record the failing request, stop the session,
and inspect the application's source. You may edit this repository to fix the
cause. Do not change the customer request, inventory fixture, or result to make
the task pass.

Restart the application with a fresh session and repeat the same task. Finish
through the application's tools, then independently check its completion record
and inventory fixture. Report the observed flaw, patch, and before/after evidence.
Own the application process: stop and wait for it on success, failure, or cancellation.
```

## What the agent does

The included example deliberately omits a tool from the model request. The tool's
definition and implementation are present; its inventory fixture is a local JSON
file. This is a runnable debugging exercise, not a report about a production run.

### 1. Inspect the blocked request

The agent launches the application in a terminal process it can manage:

```sh
python examples/missing_tool.py --session runs/before
```

While that process waits, the agent uses another terminal command:

```sh
roleplay --session runs/before next --json
```

The relevant fields are:

```json
{
  "n": 1,
  "instructions": "Check the current inventory with read_inventory before answering. Do not guess quantities.",
  "tools": []
}
```

The instructions require `read_inventory`, but the application has offered no
tools. A tool reply would be refused. The agent has a concrete harness flaw to
investigate before spending another application model call.

### 2. Stop, inspect, and patch the application

```sh
roleplay --session runs/before stop
```

The agent waits for the original process to exit, inspects
`examples/missing_tool.py`, and finds that the tool was left out of `TOOLS`.
It makes this change:

```diff
-TOOLS = []
+TOOLS = [READ_INVENTORY]
```

Application changes happen after ending the roleplay run. During the next model
turn, the agent again uses the offered tools to obtain task evidence. Source
access for debugging does not turn a source-code guess into a verified tool result.

### 3. Run the same task after the fix

The agent starts the application again, using the same request and fixture:

```sh
python examples/missing_tool.py --session runs/after
```

It inspects the new request:

```sh
roleplay --session runs/after next --json
```

This time `tools` contains `read_inventory`. The agent chooses it:

```sh
roleplay --session runs/after reply --question 1 --tool read_inventory <<'JSON'
{}
JSON
```

The application reads the inventory file and returns its actual contents as
question 2. The agent answers from that output:

```sh
roleplay --session runs/after reply --question 2 \
  --answer 'There are 12 blue notebooks in stock.'
```

The application finishes and records the answer and the executed tool in
`runs/after/done.json`. The agent waits for the process to exit, then independently
compares that record with `examples/inventory.json`. The original request could
not offer the required tool; the patched request offers it, executes it, and
finishes using its output. The relay did not make an upstream model API call.

The exercise changes the example source. Keep the patch to inspect it, or restore
that one file when finished. Use fresh session directories for subsequent runs.

## Apply it to your application

Connect your model boundary using the [Python relay or local Responses provider](../README.md#connect-your-application).
Give the coding agent your real task and repository, then use the same loop:

1. Inspect the request and choose replies through the relay.
2. Record a concrete failure or repeated work visible in the application.
3. Stop the run, inspect the responsible source, and make a targeted patch.
4. Repeat the same task from the same starting state in a fresh session.
5. Verify the application's effects independently and retain before/after evidence.

For optimization, compare observable work such as tool calls or repeated context,
while verifying the result still matches. Roleplayer timing is not a model-speed
measurement. To measure production model decisions or latency, follow up with a
separate run using that model.

The [roleplayer brief](roleplayer-brief.md) is for a blind evaluation in which the
agent must not inspect source or expected answers. Use that brief when measuring
behavior under those restrictions; use this debugging task when repository
inspection and repair are the goal.
