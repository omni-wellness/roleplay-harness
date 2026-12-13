"""Local process/HTTP ownership shared by integration flows."""

from __future__ import annotations

import json
import subprocess
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from roleplay_harness import Relay
from roleplay_harness.provider import make_server


def cli(session: Path, *args: str, stdin: str | None = None):
    return subprocess.run(
        [sys.executable, "-m", "roleplay_harness", "--session", str(session), *args],
        input=stdin,
        text=True,
        capture_output=True,
        timeout=15,
    )


def wait_file(path: Path, process: subprocess.Popen, timeout=10):
    deadline = time.monotonic() + timeout
    while not path.exists():
        if process.poll() is not None:
            raise AssertionError(f"process ended before {path.name}: {process.communicate()}")
        if time.monotonic() > deadline:
            raise AssertionError(f"process did not write {path.name}")
        time.sleep(0.02)
    return json.loads(path.read_text(encoding="utf-8"))


def close_process(process):
    if process.poll() is None:
        process.terminate()
    try:
        process.communicate(timeout=10)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate(timeout=5)


@contextmanager
def provider(path: Path, timeout=10):
    relay = Relay.create(path)
    server = make_server(relay, timeout=timeout)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield relay, f"http://127.0.0.1:{server.server_port}/v1"
    finally:
        relay.stop()
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def post(url: str, body: dict, key: str | None = None):
    headers = {"Content-Type": "application/json"}
    if key is not None:
        headers["Idempotency-Key"] = key
    request = Request(url + "/responses", json.dumps(body).encode(), headers)
    try:
        with urlopen(request, timeout=15) as response:
            return response.status, json.load(response)
    except HTTPError as exc:
        with exc:
            return exc.code, json.load(exc)
