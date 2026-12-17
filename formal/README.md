# Model checking the roleplay protocol

Run the bounded checks and the [refund walkthrough](../docs/safety.md) together
from the repository root. The optional JDK is used only for this command.

```sh
uv run --locked --with jdk4py==21.0.13.1 python formal/check.py
```

With Java 21 already on PATH and the checkout installed, use
`python formal/check.py`. The [runner](check.py) fetches
[tla2tools.jar v1.7.4](https://github.com/tlaplus/tlaplus/releases/tag/v1.7.4)
into a temporary directory and checks its pinned SHA-256 before execution.
For offline use, supply the same jar with `--jar /path/to/tla2tools.jar`.
Add `--traces` to see the counterexamples. Temporary states, example databases
and the runner's copy of the jar are removed on exit.

## What TLC explores

[Roleplay.tla](Roleplay.tla) models a completed immutable source and one
sequential target with a single branch driver. The [configuration](Roleplay.cfg)
bounds the planned choices to three, including the replayed prefix. It explores
every fork within that bound and an extra request beyond the script. A request
either matches or is the first mismatch through the fork. Tool arguments and
prompts are abstracted into that comparison. The old and replacement replies
are distinct symbols.

The owner may finish early, stop, or clean up after completion. A pending
question can time out. A second writer can try to replace an answer. The
driver can abort at any stage. Once the branch ends, the verifier observes a
bound, absent or stale readback. Two expectations can independently match,
disagree or lack evidence. Only the final verdict is externally visible.

| Checked property | Rule | Python behavior |
| --- | --- | --- |
| `FirstReplyWins`, `NoLateReplies` | Every accepted prefix is preserved. Timeout and closure prevent further replies. | [Relay.reply and Relay.wait](../src/roleplay_harness/relay.py) |
| `CompletionSurvivesCleanup` | Owner cleanup preserves an existing completion. | [Relay.stop](../src/roleplay_harness/relay.py) |
| `MatchedBeforeReply` | No choice is sent for a mismatched request through the fork. | [branch](../src/roleplay_harness/branch.py) |
| `CompleteIsExact` | A completed branch has the exact planned choices and an explicit finish, with no unanswered or cancelled question. | [branch](../src/roleplay_harness/branch.py) and [finished_turns](../src/roleplay_harness/safety.py) |
| `NoFalsePass`, `VerdictIsExact` | Only a complete run with bound, matching evidence can pass. A known mismatch takes precedence over missing facts. | [completed and check](../src/roleplay_harness/safety.py) |
| `EventuallyChecked` | Under weak fairness of the next non-stuttering step, the bounded run reaches a verdict, possibly inconclusive. | The driver and verifier must keep making progress, including timeout or abort when necessary. |

## How to tell the model is checking something

The runner requires a successful full search. It then checks five deliberately
broken versions of the same model. Each must produce the designated TLC
violation and corresponding exit code. A parse failure or a different error
fails the run.

| Change | Required counterexample |
| --- | --- |
| Accept a reply after timeout | `NoLateReplies` |
| Replace an accepted choice | `FirstReplyWins` |
| Omit the comparison at the fork | `MatchedBeforeReply` |
| Erase a completion during cleanup | `CompletionSurvivesCleanup` |
| Accept another run's evidence | `NoFalsePass` |

Finally the runner reads TLC's reachable terminal states. It launches the
actual example, checks that the branches used the original lookup and the
specified refund attempt, and compares the CLI verdicts and exit codes with
the model. This covers the ledger and outbox before and after the fix,
all nine ordered pairs of comparison outcomes, a missing readback and a
copied readback from another session.

## Limits

The result applies to this finite protocol model. The CLI comparison checks
selected observations of the implementation. It supplies no proof of arbitrary
Python execution, filesystem locking, timing, the SQL policy, hidden application
state or model behavior. The model assumes atomic relay operations, a trusted
reader and reliable comparison of session digests. It omits parallel model
requests and machine crashes. Fairness provides no wall-clock deadline.
Review the model, negative controls and implementation together when changing
the protocol.
