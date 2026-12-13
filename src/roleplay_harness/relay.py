"""Durable questions and one-shot answers. Waiting never holds the publication lock."""

from __future__ import annotations

import fcntl
import hashlib
import json
import math
import os
import tempfile
import time
from contextlib import contextmanager
from pathlib import Path
from typing import Any


class RelayError(Exception):
    """An invalid request, reply, or session operation."""


class Stopped(RelayError):
    """The session was explicitly stopped or finished."""


class WaitTimeout(RelayError):
    """The wait expired; this does not mean the application finished."""


def seconds(value: float) -> float:
    value = float(value)
    if not math.isfinite(value) or value <= 0:
        raise RelayError("timeout must be a finite number greater than zero")
    return value


def _json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False)


def _write(path: Path, value: Any) -> None:
    """Readers see the whole record or no record; callers serialize replacements."""
    fd, name = tempfile.mkstemp(prefix=".staged-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            out.write(_json(value) + "\n")
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        Path(name).unlink(missing_ok=True)


class Relay:
    """Open a session created by :meth:`create`. Supported on Linux and macOS.

    Session files contain the full prompts, tools, and replies. Use a fresh directory
    per experiment. They are evaluation artifacts, not a security sandbox.
    """

    def __init__(self, path: str | Path):
        self.path = Path(path).resolve()
        try:
            manifest = self.read("session.json")
        except FileNotFoundError as exc:
            raise RelayError(f"no session at {self.path}") from exc
        if manifest.get("protocol") != 1:
            raise RelayError("unsupported session protocol")

    @classmethod
    def create(cls, path: str | Path) -> Relay:
        root = Path(path).resolve()
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=False)
        except FileExistsError as exc:
            raise RelayError("session directory already exists; choose a fresh directory") from exc
        for name in ("q", "a", "cancelled"):
            (root / name).mkdir(mode=0o700)
        _write(root / "session.json", {"protocol": 1, "created_at": time.time()})
        return cls(root)

    def read(self, relative: str) -> Any:
        return json.loads((self.path / relative).read_text(encoding="utf-8"))

    @contextmanager
    def _locked(self):
        fd = os.open(self.path / ".lock", os.O_CREAT | os.O_RDWR, 0o600)
        with os.fdopen(fd, "a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            yield

    def _check_open(self) -> None:
        if (self.path / "stop.json").exists():
            raise Stopped("session stopped")
        if (self.path / "done.json").exists():
            raise Stopped("session finished")

    @staticmethod
    def _number(number: int) -> str:
        if isinstance(number, bool) or not isinstance(number, int) or number < 1:
            raise RelayError("question number must be a positive integer")
        return f"{number:04d}.json"

    def question(self, number: int) -> dict:
        try:
            return self.read(f"q/{self._number(number)}")
        except FileNotFoundError as exc:
            raise RelayError(f"question {number} does not exist") from exc

    def publish(
        self,
        text: str,
        *,
        instructions: str = "",
        tools: list[dict] | None = None,
        kind: str = "message",
        context: Any = None,
        request_key: str | None = None,
        allow_answer: bool = True,
    ) -> dict:
        """Publish a model call. Reuse request_key only for retries of that call.

        The key AND complete payload identify a retry; changed prompts or tools are
        always separate questions. Without a key, even identical calls are distinct.
        """
        tools = [] if tools is None else tools
        if kind not in {"message", "tool_output", "decision"}:
            raise RelayError("kind must be message, tool_output, or decision")
        if not isinstance(text, str) or not isinstance(instructions, str):
            raise RelayError("text and instructions must be strings")
        if not isinstance(tools, list) or any(
            not isinstance(t, dict) or not isinstance(t.get("name"), str) or not t["name"]
            for t in tools
        ):
            raise RelayError("tools must be a list of objects with nonempty names")
        names = [t["name"] for t in tools]
        if len(set(names)) != len(names) or (kind == "decision" and tools):
            raise RelayError("tool names must be unique; a decision cannot offer tools")
        if request_key is not None and (not isinstance(request_key, str) or not request_key):
            raise RelayError("request_key must be a nonempty string")
        if not isinstance(allow_answer, bool) or (not allow_answer and not tools):
            raise RelayError("a question must allow an answer or offer a tool")
        payload = dict(
            kind=kind,
            text=text,
            instructions=instructions,
            tools=tools,
            context=context,
            allow_answer=allow_answer,
        )
        digest = hashlib.sha256(_json([request_key, payload]).encode()).hexdigest()
        with self._locked():
            self._check_open()
            paths = list((self.path / "q").glob("*.json"))
            if request_key is not None:
                for path in paths:
                    record = json.loads(path.read_text(encoding="utf-8"))
                    if record["fingerprint"] == digest and record["request_key"] == request_key:
                        return record
            number = max((int(p.stem) for p in paths), default=0) + 1
            record = dict(
                n=number, at=time.time(), fingerprint=digest, request_key=request_key, **payload
            )
            _write(self.path / "q" / self._number(number), record)
            return record

    def pending(self, *, after: int = 0) -> list[dict]:
        result = []
        for path in sorted((self.path / "q").glob("*.json"), key=lambda p: int(p.stem)):
            if int(path.stem) <= after:
                continue
            if (self.path / "a" / path.name).exists():
                continue
            if (self.path / "cancelled" / path.name).exists():
                continue
            result.append(json.loads(path.read_text(encoding="utf-8")))
        return result

    def next(self, *, after: int = 0, timeout: float = 60) -> dict:
        deadline = time.monotonic() + seconds(timeout)
        while True:
            self._check_open()
            pending = self.pending(after=after)
            if pending:
                return pending[0]
            if time.monotonic() >= deadline:
                raise WaitTimeout(
                    "no question arrived before timeout; session may still be running"
                )
            time.sleep(0.05)

    def reply(self, number: int, chosen: dict, *, actor: str = "roleplayer") -> None:
        """Accept exactly one reply to this question, never to a moving 'current' one."""
        name = self._number(number)
        with self._locked():
            self._check_open()
            asked = self.question(number)
            if (self.path / "a" / name).exists():
                raise RelayError(f"question {number} already has an answer")
            if (self.path / "cancelled" / name).exists():
                raise RelayError(f"question {number} was cancelled or timed out")
            if not isinstance(chosen, dict):
                raise RelayError("reply must be a JSON object")
            if set(chosen) == {"answer"}:
                if not asked["allow_answer"]:
                    raise RelayError("this question requires a tool call")
                if not isinstance(chosen["answer"], str):
                    raise RelayError("answer must be a string")
            elif set(chosen) == {"tool", "input"}:
                if chosen["tool"] not in [t["name"] for t in asked["tools"]]:
                    raise RelayError("tool is not available for this question")
                if not isinstance(chosen["input"], dict):
                    raise RelayError("tool input must be a JSON object")
            else:
                raise RelayError('reply needs {"answer": "..."} or {"tool": "...", "input": {...}}')
            _write(self.path / "a" / name, dict(chosen=chosen, actor=actor, at=time.time()))

    def wait(self, number: int, *, timeout: float = 3600) -> dict:
        name = self._number(number)
        self.question(number)
        deadline = time.monotonic() + seconds(timeout)
        while True:
            self._check_open()
            if (self.path / "cancelled" / name).exists():
                raise WaitTimeout(f"question {number} was cancelled or timed out")
            if (self.path / "a" / name).exists():
                return self.read(f"a/{name}")["chosen"]
            if time.monotonic() >= deadline:
                with self._locked():
                    if (self.path / "a" / name).exists():
                        return self.read(f"a/{name}")["chosen"]
                    _write(self.path / "cancelled" / name, {"reason": "timeout", "at": time.time()})
                raise WaitTimeout(f"question {number} timed out waiting for the roleplayer")
            time.sleep(0.05)

    def request(self, text: str, *, timeout: float = 3600, **kwargs) -> dict:
        timeout = seconds(timeout)
        return self.wait(self.publish(text, **kwargs)["n"], timeout=timeout)

    def stop(self) -> None:
        with self._locked():
            # Owner cleanup runs on success too; preserve an explicit completion.
            if not (self.path / "done.json").exists():
                _write(self.path / "stop.json", {"at": time.time()})

    def finish(self, result: Any = None) -> None:
        with self._locked():
            _write(self.path / "done.json", {"at": time.time(), "result": result})
