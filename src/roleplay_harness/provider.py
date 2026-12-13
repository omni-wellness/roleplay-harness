"""A local Responses-style transport. The application still executes every tool."""

from __future__ import annotations

import json
import signal
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from socketserver import TCPServer

from .relay import Relay, RelayError, Stopped, WaitTimeout, _write, seconds


def _text(item: dict) -> str:
    if item.get("type") == "function_call_output":
        output = item.get("output", "")
        return output if isinstance(output, str) else json.dumps(output, ensure_ascii=False)
    content = item.get("content", "")
    if isinstance(content, str):
        return content
    return "\n".join(p["text"] for p in content if isinstance(p, dict) and "text" in p)


def model_question(wire: dict) -> dict:
    """Capture the complete stateless request, including all parallel tool outputs."""
    if not isinstance(wire, dict):
        raise RelayError("request must be a JSON object")
    if not isinstance(wire.get("model"), str) or not wire["model"]:
        raise RelayError("model must be a nonempty string")
    if wire.get("previous_response_id") or wire.get("conversation"):
        raise RelayError("send full input history; server-managed conversations are not supported")
    if wire.get("background"):
        raise RelayError("background responses are not supported")
    if not isinstance(wire.get("stream", False), bool):
        raise RelayError("stream must be a boolean")
    inputs = wire.get("input")
    if isinstance(inputs, str):
        inputs = [{"role": "user", "content": inputs}]
    if not isinstance(inputs, list) or any(not isinstance(row, dict) for row in inputs):
        raise RelayError("input must be a string or a list of message/function items")
    tools = wire.get("tools", [])
    if not isinstance(tools, list) or any(
        not isinstance(t, dict) or t.get("type") != "function" for t in tools
    ):
        raise RelayError("only function tools are supported")
    choice = wire.get("tool_choice", "auto")
    if choice == "none":
        tools = []
    elif isinstance(choice, dict) and choice.get("type") == "function":
        tools = [t for t in tools if t.get("name") == choice.get("name")]
        if not tools:
            raise RelayError("tool_choice names an unavailable tool")
    elif choice not in ("auto", "required"):
        raise RelayError("unsupported tool_choice")
    # The whole request is available in context. The summary is just the newest
    # contiguous user/tool block, not a lossy substitute for the conversation.
    tail = []
    for item in reversed(inputs):
        if item.get("type") == "function_call_output" or item.get("role") == "user":
            tail.append(_text(item))
        else:
            break
    kind = (
        "tool_output" if inputs and inputs[-1].get("type") == "function_call_output" else "message"
    )
    return dict(
        text="\n".join(reversed(tail)) or "Read the full request context.",
        instructions=wire.get("instructions") or "",
        kind=kind if tools else "decision",
        tools=tools,
        context=wire,
        allow_answer=choice not in ("required",) and not isinstance(choice, dict),
    )


def model_response(wire: dict, chosen: dict, *, response_id: str, number: int) -> dict:
    if "answer" in chosen:
        choice = wire.get("tool_choice", "auto")
        if choice == "required" or isinstance(choice, dict):
            raise RelayError("this request requires a tool call")
        output = {
            "type": "message",
            "id": f"msg_roleplay_{number}",
            "role": "assistant",
            "status": "completed",
            "content": [{"type": "output_text", "text": chosen["answer"], "annotations": []}],
        }
    else:
        output = {
            "type": "function_call",
            "id": f"fc_roleplay_{number}",
            "call_id": f"call_roleplay_{number}",
            "name": chosen["tool"],
            "arguments": json.dumps(chosen["input"], ensure_ascii=False),
            "status": "completed",
        }
    return {
        "id": response_id,
        "object": "response",
        "created_at": int(time.time()),
        "model": wire["model"],
        "status": "completed",
        "error": None,
        "incomplete_details": None,
        "output": [output],
        # There is no model inference and no token meter in this relay.
        "usage": None,
    }


def stream_events(response: dict):
    """Emit a completed answer as SSE, with incremental events for SDK assemblers."""
    initial = {**response, "status": "in_progress", "output": []}
    yield {"type": "response.created", "response": initial}
    yield {"type": "response.in_progress", "response": initial}
    for index, item in enumerate(response["output"]):
        added = {**item, "status": "in_progress"}
        if item["type"] == "message":
            added["content"] = []
        else:
            added["arguments"] = ""
        fields = {"item_id": item["id"], "output_index": index}
        yield {"type": "response.output_item.added", "output_index": index, "item": added}
        if item["type"] == "message":
            content = item["content"][0]
            cf = {**fields, "content_index": 0}
            yield {
                "type": "response.content_part.added",
                **cf,
                "part": {**content, "text": ""},
            }
            yield {"type": "response.output_text.delta", **cf, "delta": content["text"]}
            yield {"type": "response.output_text.done", **cf, "text": content["text"]}
            yield {"type": "response.content_part.done", **cf, "part": content}
        else:
            yield {
                "type": "response.function_call_arguments.delta",
                **fields,
                "delta": item["arguments"],
            }
            yield {
                "type": "response.function_call_arguments.done",
                **fields,
                "arguments": item["arguments"],
            }
        yield {"type": "response.output_item.done", "output_index": index, "item": item}
    yield {"type": "response.completed", "response": response}


def make_server(relay: Relay, *, port: int = 0, timeout: float = 3600) -> ThreadingHTTPServer:
    """Bind only loopback. Call shutdown/server_close in the owning application's finally."""
    timeout = seconds(timeout)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass  # Do not copy prompts, headers, or credentials to server logs.

        def send_json(self, status, value):
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path != "/health":
                self.send_json(404, {"error": {"message": "not found"}})
                return
            self.send_json(200, {"status": "ok"})

        def do_POST(self):
            if self.path not in ("/v1/responses", "/responses"):
                self.send_json(404, {"error": {"message": "only POST /v1/responses is supported"}})
                return
            try:
                self.connection.settimeout(10)
                length = int(self.headers.get("Content-Length", "0"))
                if not 0 < length <= 8 * 1024 * 1024:
                    raise RelayError("request body must be between 1 byte and 8 MiB")
                wire = json.loads(self.rfile.read(length))
                question = relay.publish(
                    **model_question(wire), request_key=self.headers.get("Idempotency-Key")
                )
                chosen = relay.wait(question["n"], timeout=timeout)
                response = model_response(
                    wire, chosen, response_id=f"resp_roleplay_{question['n']}", number=question["n"]
                )
                if not wire.get("stream"):
                    self.send_json(200, response)
                    return
                # The wait above is the human's think time. Streaming begins once
                # they reply. Clients need a timeout long enough for that wait.
                chunks = []
                for seq, event in enumerate(stream_events(response)):
                    event["sequence_number"] = seq
                    chunks.append(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n")
                data = "".join(chunks).encode()
                self.send_response(200)
                self.send_header("Content-Type", "text/event-stream")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError):
                return
            except (RelayError, ValueError, TypeError) as exc:
                status = (
                    504
                    if isinstance(exc, WaitTimeout)
                    else 409
                    if isinstance(exc, Stopped)
                    else 400
                )
                self.send_json(status, {"error": {"message": str(exc), "type": "roleplay_error"}})

    class LoopbackServer(ThreadingHTTPServer):
        def server_bind(self):
            # HTTPServer resolves its own name during bind. The first macOS CI
            # run stalled before provider.json; local evaluation needs no DNS.
            TCPServer.server_bind(self)
            self.server_name = "127.0.0.1"
            self.server_port = self.server_address[1]

    server = LoopbackServer(("127.0.0.1", port), Handler)
    server.daemon_threads = True
    return server


def serve(relay: Relay, *, port: int = 0, timeout: float = 3600) -> None:
    server = make_server(relay, port=port, timeout=timeout)
    base_url = f"http://127.0.0.1:{server.server_port}/v1"
    _write(relay.path / "provider.json", {"base_url": base_url})
    print(f"Provider: {base_url}\nSession: {relay.path}", flush=True)
    stopping = threading.Event()

    def stop(_signum, _frame):
        # A signal can arrive while another operation owns the file lock.
        # Perform filesystem cleanup in finally, never in a reentrant handler.
        stopping.set()

    previous = {s: signal.signal(s, stop) for s in (signal.SIGINT, signal.SIGTERM)}
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    try:
        while (
            not stopping.is_set()
            and not (relay.path / "stop.json").exists()
            and not (relay.path / "done.json").exists()
        ):
            time.sleep(0.1)
    finally:
        relay.stop()
        server.shutdown()
        server.server_close()
        worker.join(timeout=5)
        for sig, handler in previous.items():
            signal.signal(sig, handler)
