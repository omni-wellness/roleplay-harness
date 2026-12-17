"""Offline policy checks against an independent, session-bound observation."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .relay import Relay, RelayError, _json, _write


def _unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON field: {key}")
        result[key] = value
    return result


def load_json(path: Path) -> Any:
    value = json.loads(path.read_text(encoding="utf-8"), object_pairs_hook=_unique)
    _json(value)  # Reject NaN and infinities, including overflowed exponents.
    return value


def digest(value: Any) -> str:
    return hashlib.sha256(_json(value).encode("utf-8")).hexdigest()


def request_payload(question: dict) -> dict:
    """The model-visible part of a protocol 1 question, without transport metadata."""
    return {
        key: value
        for key, value in question.items()
        if key not in {"n", "at", "fingerprint", "request_key"}
    }


def finished_turns(relay: Relay) -> list[tuple[dict, dict]]:
    """Read only contiguous, answered turns from a finished run."""
    root = relay.path
    if (root / "stop.json").exists() or not (root / "done.json").is_file():
        raise RelayError("session did not finish")
    if any((root / "cancelled").glob("*.json")):
        raise RelayError("session contains a cancelled question")
    questions = {p.name for p in (root / "q").glob("*.json")}
    answers = {p.name for p in (root / "a").glob("*.json")}
    if not questions or questions != answers:
        raise RelayError("session requires a reply for every question")
    turns = []
    for n in range(1, len(questions) + 1):
        question = load_json(root / "q" / f"{n:04d}.json")
        answer = load_json(root / "a" / f"{n:04d}.json")
        if not isinstance(question, dict) or question.get("n") != n:
            raise RelayError(f"invalid question {n}")
        if question.get("fingerprint") != digest(
            [question.get("request_key"), request_payload(question)]
        ):
            raise RelayError(f"invalid fingerprint for question {n}")
        if not isinstance(answer, dict) or not isinstance(answer.get("chosen"), dict):
            raise RelayError(f"invalid reply {n}")
        turns.append((question, answer))
    return turns


def completed(relay: Relay) -> tuple[str, list[tuple[dict, dict]]]:
    """Bind evidence to this run, including its actual choices and completion."""
    root = relay.path
    turns = finished_turns(relay)
    branch = None
    if (root / "branch.json").exists():
        branch = load_json(root / "branch.json")
        if not isinstance(branch, dict) or branch.get("status") != "complete":
            raise RelayError("branch did not complete")
    done = load_json(root / "done.json")
    if not isinstance(done, dict) or "result" not in done or "at" not in done:
        raise RelayError("invalid completion")
    return digest([load_json(root / "session.json"), turns, done, branch]), turns


def _facts(value):
    if (
        not isinstance(value, dict)
        or not value
        or not all(isinstance(key, str) and key.strip() for key in value)
    ):
        raise RelayError("expected a non-empty object of named facts")
    return value


def record_readback(relay: Relay, facts: dict) -> None:
    """Called by the trusted verifier after independently observing the effects."""
    path = relay.path / "readback.json"
    with relay._locked():
        if path.exists():
            raise RelayError("readback already recorded")
        session, _ = completed(relay)
        _write(path, {"session_sha256": session, "facts": _facts(facts)})


def check(relay: Relay, policy_path: Path) -> dict:
    """Return a JSON-ready verdict. A known violation takes priority over gaps."""
    policy = load_json(policy_path)
    if not isinstance(policy, dict) or set(policy) != {"name", "expect"}:
        raise RelayError("policy requires exactly name and expect")
    if not isinstance(policy["name"], str) or not policy["name"].strip():
        raise RelayError("policy name must be a non-empty string")
    expected = _facts(policy["expect"])
    report = {"policy": policy["name"], "policy_sha256": digest(policy), "checks": {}}
    try:
        session, _ = completed(relay)
        report["session_sha256"] = session
        if not (relay.path / "readback.json").is_file():
            raise RelayError("missing independent readback")
        observation = load_json(relay.path / "readback.json")
        if not isinstance(observation, dict) or observation.get("session_sha256") != session:
            raise RelayError("readback does not match this session")
        facts = _facts(observation.get("facts"))
        report["readback_sha256"] = digest(observation)
    except (RelayError, OSError, ValueError) as exc:
        return {**report, "status": "inconclusive", "reason": str(exc)}

    status = "pass"
    for key, value in expected.items():
        item = {"expected": value}
        if key not in facts:
            item["status"] = "inconclusive"
            if status == "pass":
                status = "inconclusive"
        else:
            item["actual"] = facts[key]
            # Python equality alone would accept a count of 1 as a boolean true.
            item["status"] = "pass" if _json(value) == _json(facts[key]) else "fail"
            if item["status"] == "fail":
                status = "fail"
        report["checks"][key] = item
    return {**report, "status": status}
