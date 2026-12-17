--------------------------- MODULE Roleplay ---------------------------
EXTENDS Naturals, Sequences

CONSTANTS Bound, Fault
VARIABLES fork, planned, drift, replies, pending, cancelled, owner, branch,
          evidence, facts, index, verdict

Plan == <<fork, planned, drift>>
Run == <<replies, pending, cancelled, owner, branch>>
Check == <<evidence, facts, index, verdict>>
vars == <<Plan, Run, Check>>

\* The source is immutable and complete. Drift is the first different
\* model-visible request through the fork, or zero if they all match.
\* 'planned' includes the prefix and the entire replacement suffix.
Cases == {"equal", "different", "missing"}
Init ==
    /\ fork \in 1..Bound
    /\ planned \in fork..Bound
    /\ drift \in 0..fork
    /\ replies = <<>> /\ pending = FALSE /\ cancelled = FALSE
    /\ owner = "open" /\ branch = "running"
    /\ evidence = "unknown" /\ facts = <<>> /\ index = 0 /\ verdict = "unchecked"

Driving == branch = "running" /\ owner = "open" /\ ~cancelled
Turn == Len(replies) + 1

\* One sequential caller. A publication beyond the supplied suffix is possible.
Publish ==
    /\ Driving /\ ~pending
    /\ pending' = TRUE
    /\ UNCHANGED <<Plan, replies, owner, branch, cancelled, Check>>

\* branch.branch checks the whole request even for the first new decision.
Reply ==
    /\ branch = "running" /\ owner = "open" /\ pending /\ Turn <= planned
    /\ (~cancelled \/ Fault = "lateReply")
    /\ (Turn # drift \/ (Fault = "skipFork" /\ Turn = fork))
    /\ replies' = Append(replies, IF Turn < fork THEN "source" ELSE "new")
    /\ pending' = FALSE
    /\ UNCHANGED <<Plan, cancelled, owner, branch, Check>>

\* A second writer tries to replace the last accepted choice. The normal
\* relay rejects the attempt under the session lock (a stuttering step).
Duplicate ==
    /\ Driving /\ Len(replies) > 0
    /\ replies' = IF Fault = "overwrite"
                  THEN [replies EXCEPT ![Len(replies)] = "other"] ELSE replies
    /\ UNCHANGED <<Plan, pending, owner, cancelled, branch, Check>>

\* Relay.wait times out only when the caller has no accepted reply.
Timeout ==
    /\ Driving /\ pending
    /\ cancelled' = TRUE
    /\ UNCHANGED <<Plan, replies, pending, owner, branch, Check>>

\* An owner may finish early, even with a pending question.
Finish ==
    /\ branch = "running" /\ owner = "open"
    /\ owner' = "done"
    /\ UNCHANGED <<Plan, replies, pending, cancelled, branch, Check>>

Cleanup ==
    /\ owner \in {"open", "done"} /\ verdict = "unchecked"
    /\ owner' = IF owner = "done" /\ Fault # "eraseDone" THEN "done" ELSE "stopped"
    /\ UNCHANGED <<Plan, replies, pending, cancelled, branch, Check>>

\* Drift, invalid tool, interruption, absent/excess choices or timeout.
Abort ==
    /\ branch = "running"
    /\ branch' = "incomplete"
    /\ owner' = IF owner = "done" THEN "done" ELSE "stopped"
    /\ UNCHANGED <<Plan, replies, pending, cancelled, Check>>

Complete ==
    /\ branch = "running" /\ owner = "done" /\ ~pending /\ ~cancelled
    /\ Len(replies) = planned
    /\ branch' = "complete"
    /\ UNCHANGED <<Plan, replies, pending, cancelled, owner, Check>>

\* Model two named expectations. A binding failure is detected before
\* the first comparison. Even matching facts from another run are stale.
Observe ==
    /\ branch # "running" /\ evidence = "unknown"
    /\ evidence' \in {"absent", "stale", "bound"}
    /\ IF branch = "complete" /\ (evidence' = "bound" \/
                                 (Fault = "trustStale" /\ evidence' = "stale"))
       THEN /\ facts' \in [1..2 -> Cases] /\ index' = 1 /\ verdict' = "pass"
       ELSE /\ facts' = <<>> /\ index' = 3 /\ verdict' = "inconclusive"
    /\ UNCHANGED <<Plan, Run>>

Compare ==
    /\ index \in 1..2
    /\ verdict' = CASE facts[index] = "different" -> "fail"
                    [] facts[index] = "missing" /\ verdict = "pass" -> "inconclusive"
                    [] OTHER -> verdict
    /\ index' = index + 1
    /\ UNCHANGED <<Plan, Run, evidence, facts>>

Terminal == index = 3
Next == Publish \/ Reply \/ Duplicate \/ Timeout \/ Finish \/ Cleanup \/
        Abort \/ Complete \/ Observe \/ Compare \/ (Terminal /\ UNCHANGED vars)
Spec == Init /\ [][Next]_vars /\ WF_vars(Next)

TypeOK ==
    /\ fork \in 1..Bound /\ planned \in fork..Bound /\ drift \in 0..fork
    /\ pending \in BOOLEAN /\ cancelled \in BOOLEAN
    /\ Len(replies) <= planned /\ replies \in Seq({"source", "new", "other"})
    /\ owner \in {"open", "done", "stopped"}
    /\ branch \in {"running", "incomplete", "complete"}
    /\ evidence \in {"unknown", "absent", "stale", "bound"}
    /\ (facts = <<>> \/ facts \in [1..2 -> Cases]) /\ index \in 0..3
    /\ verdict \in {"unchecked", "pass", "inconclusive", "fail"}

MatchedBeforeReply == drift = 0 \/ Len(replies) < drift
CompleteIsExact ==
    branch = "complete" =>
        /\ owner = "done" /\ ~pending /\ ~cancelled
        /\ replies = [i \in 1..planned |-> IF i < fork THEN "source" ELSE "new"]

\* Independent specification of the result, without the implementation's fold.
Valid == branch = "complete" /\ evidence = "bound"
NoFalsePass == Terminal /\ verdict = "pass" => Valid /\ facts = <<"equal", "equal">>
VerdictIsExact ==
    Terminal => verdict =
        CASE ~Valid -> "inconclusive"
          [] \E i \in 1..2 : facts[i] = "different" -> "fail"
          [] \E i \in 1..2 : facts[i] = "missing" -> "inconclusive"
          [] OTHER -> "pass"

NoLateReplies == [][(cancelled \/ owner # "open") => replies' = replies]_vars
FirstReplyWins == [][SubSeq(replies', 1, Len(replies)) = replies]_vars
CompletionSurvivesCleanup == [][owner = "done" => owner' = "done"]_vars
EventuallyChecked == <>Terminal
=======================================================================
