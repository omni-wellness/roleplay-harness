# Integration and protocol

## Keep the application's loop

Replace only the model boundary. The application still builds the prompt, offers
tools, checks permissions, executes the selected tool, and reports tool outputs.
Do not execute a roleplayer's terminal or browser command on the evaluator's host.
If your application offers those tools, run them in its ordinary sandbox.

The Python API is provider-neutral. `Relay.create(path)` exclusively creates a
fresh session. `Relay(path)` connects to it. `request(...)` publishes a question
and waits for a reply; `publish(...)` and `wait(number)` expose those steps
separately. In an async application, use `await asyncio.to_thread(relay.request, ...)`.
Cancellation of that awaiting task does not stop the thread: stop the session in
the owner's `finally`, or use a finite reply timeout.

Send complete tool definitions in `tools` (objects with a unique `name`). Supply
the actual conversation in `context`, not an evaluator's summary. Set
`kind="tool_output"` for a tool result or `kind="decision"` for a question without
tools. Set `allow_answer=False` when a tool call is required. The relay validates
the reply envelope, availability of the tool, and an object input. Your application
must validate tool arguments against its schema and enforce its permissions.

## Local Responses provider

The provider binds to `127.0.0.1` only and handles:

| Capability | Behavior |
| --- | --- |
| `POST /v1/responses` or `/responses` | Full-history requests; one text answer or function call per response |
| `GET /health` | Liveness only; not evidence that the application is ready |
| String input or input item list | Captured verbatim in question context |
| Function tools | Definitions shown to the roleplayer; execution stays in the application |
| `tool_choice` | `auto`, `none`, `required`, or one named function |
| `stream=true` | SSE text/function events, then a completed response |
| `Idempotency-Key` header | Same key and complete request reuse the same question and reply |
| Usage | `null`; no inference or token accounting takes place |

Streaming begins after the roleplayer replies. It does not send heartbeats while
the roleplayer thinks. Configure the application, SDK, and any proxy to tolerate
the wait. The default roleplayer reply timeout is 3600 seconds. An identical retry
without an `Idempotency-Key` creates a new question; either provide a stable unique
key per model call or disable automatic SDK retries. Reuse a key only to retry that
specific model call, never across later turns.

A disconnected HTTP client does not cancel a pending question. It remains until
answered, its reply timeout expires, or the session is stopped. Stop a session
when abandoning its evaluation rather than leaving a roleplayer waiting.

The provider rejects server-managed conversation references (`previous_response_id`
and `conversation`), background responses, and non-function tools. It has no Chat
Completions endpoint, model execution, response storage API, schema-constrained text
generation, image/audio generation, or parallel tool replies. Other model tuning
fields are captured as context but do not constrain a human's answer. Input image
references are retained as JSON; the CLI does not render or fetch them.

The transport follows the documented [Responses request/response shapes](https://developers.openai.com/api/reference/resources/responses/methods/create)
and [SSE guide](https://developers.openai.com/api/docs/guides/streaming-responses).
It is tested with the Python SDK version in `uv.lock`. An application using other
SDK features must verify those boundaries before relying on this adapter.

## Files and lifecycle

```text
session.json          protocol version and creation time
q/0001.json           complete model-visible question
a/0001.json           chosen reply, actor label, and reply time
cancelled/0001.json   reply timeout for that question
stop.json             explicit stop/cancellation marker
done.json             application's completion marker and optional result
provider.json         local base URL (HTTP provider sessions only)
branch.json           source and chosen alternative digests, fork point, replay status (optional)
readback.json         independent observation bound to the finished run (optional)
```

Question fields: `n`, `at`, `fingerprint`, `request_key`, `kind`, `text`,
`instructions`, `tools`, `context`, `allow_answer`. A reply record contains
`chosen`, `actor`, and `at`; `chosen` is exactly one of:

```json
{"tool": "read_inventory", "input": {}}
```

```json
{"answer": "There are 12 blue notebooks in stock."}
```

Records are written to temporary files and atomically replaced while holding a
short POSIX file lock. Number allocation and reply acceptance are serialized;
waiting does not hold the lock. The first reply wins. Changed instructions, tools,
or context always produce a separate question, even with a reused request key.
Question numbers are local to one session. Multiple callers may wait, but each
question accepts one tool call or text answer.

`next` waits for the oldest unanswered, uncancelled question. `reply --question N`
answers precisely N. `next --after N` ignores earlier numbers; use it only when
earlier calls are already handled. A wait timeout exits the CLI with code 3 and
does not declare completion. Invalid input exits with code 2. A stopped or finished
session prints its marker and exits with code 0. A valid reply can be accepted
before its subsequent wait times out: do not resubmit it; call `next` again.

When the application finishes, call `finish(result)`. Use `stop()` for cancellation
and in cleanup to wake callers. Cleanup with `stop()` preserves a recorded completion.
The CLI server handles SIGINT/SIGTERM, stops relay
waits, closes its socket, and retains artifacts. It does not resume old sessions.
After an uncatchable process kill, inspect the owning process before marking an
abandoned session stopped; start the next experiment in a fresh directory.

This project starts no containers, databases, worktrees, or external services.
An application integration must own those resources and use its own teardown
command in `finally` or a signal trap. Reconcile verified abandoned resources
before retrying, and clean only resources belonging to that integration.

## Evaluating a real application

See [branch and check](safety.md) to replay a decision against a fresh fixture,
record independent facts, and evaluate a named policy from CI. All ordinary
protocol 1 sessions continue to work without either optional file.

1. Record application, runtime, fixture and prompt revisions outside the roleplayer's view.
2. Prepare the same application state used by an ordinary run. The harness must not
   give the roleplayer a hidden head start or relax permissions.
3. Route each model call, including separate writer or reviewer calls if relevant,
   through the relay. Show its actual instructions and available tools each time.
4. Let the roleplayer act only through those tools. Keep independent truth and
   expected outcomes outside its conversation.
5. Verify the application's resulting state through a separate readback. Retain
   failed and successful runs with their exact evidence scopes.
6. Tear down the integration's resources on success, failure, and cancellation.

Historical roleplays that inspired this extraction used a full application stack.
Those private deployments and EHR fixtures are not distributed or certified by
this project. The included demo verifies only the local example loop.
