"""Drive a fresh application session from a recorded prefix and new decisions."""

from __future__ import annotations

from .relay import Relay, RelayError, Stopped, _json, _write, seconds
from .safety import completed, digest, finished_turns, request_payload


def branch(target: Relay, source: Relay, question: int, replies: list, *, timeout=60) -> dict:
    """Act as the sole roleplayer. The application owns fixture reset and all effects."""
    timeout = seconds(timeout)
    source_hash, turns = completed(source)
    if type(question) is not int or not 1 <= question <= len(turns):
        raise RelayError("branch question must exist in the source session")
    if (
        not isinstance(replies, list)
        or not replies
        or not all(isinstance(r, dict) for r in replies)
    ):
        raise RelayError("replies must be a non-empty JSON array of choices")
    choices = [answer["chosen"] for _, answer in turns[: question - 1]] + replies
    record = {
        "source_sha256": source_hash,
        "question": question,
        "replies_sha256": digest(replies),
        "status": "running",
    }
    path = target.path / "branch.json"
    claimed = succeeded = False
    try:
        with target._locked():
            if any(
                (target.path / name).exists() for name in ("branch.json", "done.json", "stop.json")
            ):
                raise RelayError("branch requires a fresh target session")
            if any((target.path / "a").glob("*.json")) or any(
                (target.path / "cancelled").glob("*.json")
            ):
                raise RelayError("branch requires an unanswered target session")
            claimed = True
            _write(path, record)
        for n, chosen in enumerate(choices, 1):
            current = target.next(timeout=timeout)
            if current["n"] != n:
                raise RelayError(f"expected question {n} in the target session")
            if n <= question and _json(request_payload(current)) != _json(
                request_payload(turns[n - 1][0])
            ):
                raise RelayError(f"request changed at question {n}; no reply sent")
            target.reply(n, chosen, actor="replay" if n < question else "branch")
        try:
            extra = target.next(timeout=timeout)
        except Stopped:
            actual = [reply["chosen"] for _, reply in finished_turns(target)]
            if _json(actual) != _json(choices):
                raise RelayError("target session contains unexpected replies") from None
        else:
            raise RelayError(f"missing alternative reply for question {extra['n']}")
        result = {**record, "status": "complete"}
        _write(path, result)
        succeeded = True
        return result
    except Stopped as exc:
        raise RelayError("application ended before all replies were sent") from exc
    finally:
        if claimed and not succeeded:
            target.stop()
            _write(path, {**record, "status": "incomplete"})
