"""Local HTTP servers that speak the Anthropic Messages (streaming) and OpenAI Chat
Completions protocols, backed by a ScriptedScientist. Every request is recorded."""

from __future__ import annotations

import hashlib
import json
import math
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

from tests.fixtures.scripted import Reply, ScriptedScientist

EMBED_DIM = 16


def embed_text(text: str) -> list[float]:
    """A deterministic unit vector per text.

    Distinct texts must land in distinct directions: an embedding derived from length alone
    makes every hypothesis a near-duplicate of every other, which silently empties the
    tournament because a duplicate pair is never matched.
    """
    digest = hashlib.sha256(text.encode()).digest()
    raw = [digest[i] - 127.5 for i in range(EMBED_DIM)]
    norm = math.sqrt(sum(v * v for v in raw)) or 1.0
    return [v / norm for v in raw]


class StubServer:
    def __init__(self, scientist: ScriptedScientist, protocol: str) -> None:
        self.scientist = scientist
        self.protocol = protocol
        self.requests: list[dict[str, Any]] = []
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host!s}:{port}"

    def start(self) -> StubServer:
        self._thread.start()
        return self

    def stop(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        server = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def do_POST(self) -> None:  # noqa: N802
                length = int(self.headers.get("content-length", 0))
                body = json.loads(self.rfile.read(length) or b"{}")
                server.requests.append(
                    {"path": self.path, "body": body, "headers": dict(self.headers)}
                )
                if self.path.endswith("/messages"):
                    self._anthropic(body)
                elif self.path.endswith((":streamRawPredict", ":rawPredict")):
                    # Claude on Vertex: the model is named in the path, not the body.
                    model = self.path.rsplit("/models/", 1)[-1].split(":", 1)[0]
                    self._anthropic({**body, "model": model})
                elif self.path.endswith("/chat/completions"):
                    self._openai(body)
                elif self.path.endswith("/embeddings"):
                    data = [
                        {"object": "embedding", "index": i, "embedding": embed_text(t)}
                        for i, t in enumerate(body["input"])
                    ]
                    self._json(
                        {
                            "object": "list",
                            "data": data,
                            "model": body["model"],
                            "usage": {"prompt_tokens": 1, "total_tokens": 1},
                        }
                    )
                else:
                    self.send_error(404)

            def _json(self, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("content-type", "application/json")
                self.send_header("content-length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            # Anthropic ------------------------------------------------------
            def _anthropic(self, body: dict[str, Any]) -> None:
                system = body.get("system", "")
                if isinstance(system, list):
                    system = "\n".join(b.get("text", "") for b in system)
                tool_names = [t.get("name", "") for t in body.get("tools", [])]
                results: list[str] = []
                last_user = ""
                for message in body.get("messages", []):
                    content = message["content"]
                    if isinstance(content, str):
                        last_user = content
                        continue
                    for block in content:
                        if block.get("type") == "tool_result":
                            c = block.get("content")
                            results.append(c if isinstance(c, str) else json.dumps(c))
                        elif block.get("type") == "text" and message["role"] == "user":
                            last_user = block["text"]
                reply = server.scientist.reply(system, tool_names, results, last_user)
                self._sse(body["model"], reply)

            def _sse(self, model: str, reply: Reply) -> None:
                events: list[dict[str, Any]] = [
                    {
                        "type": "message_start",
                        "message": {
                            "id": "msg_stub",
                            "type": "message",
                            "role": "assistant",
                            "model": model,
                            "content": [],
                            "stop_reason": None,
                            "stop_sequence": None,
                            "usage": {"input_tokens": 50, "output_tokens": 1},
                        },
                    }
                ]
                index = 0
                if reply.text:
                    events += [
                        {
                            "type": "content_block_start",
                            "index": index,
                            "content_block": {"type": "text", "text": ""},
                        },
                        {
                            "type": "content_block_delta",
                            "index": index,
                            "delta": {"type": "text_delta", "text": reply.text},
                        },
                        {"type": "content_block_stop", "index": index},
                    ]
                    index += 1
                for call in reply.tool_calls:
                    events += [
                        {
                            "type": "content_block_start",
                            "index": index,
                            "content_block": {
                                "type": "tool_use",
                                "id": call["id"],
                                "name": call["name"],
                                "input": {},
                            },
                        },
                        {
                            "type": "content_block_delta",
                            "index": index,
                            "delta": {
                                "type": "input_json_delta",
                                "partial_json": json.dumps(call["arguments"]),
                            },
                        },
                        {"type": "content_block_stop", "index": index},
                    ]
                    index += 1
                stop = {
                    "end": "end_turn",
                    "tool_use": "tool_use",
                    "refusal": "refusal",
                    "max_tokens": "max_tokens",
                }[reply.stop]
                events += [
                    {
                        "type": "message_delta",
                        "delta": {"stop_reason": stop, "stop_sequence": None},
                        "usage": {"output_tokens": 80},
                    },
                    {"type": "message_stop"},
                ]
                self.send_response(200)
                self.send_header("content-type", "text/event-stream")
                self.end_headers()
                for event in events:
                    self.wfile.write(
                        f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode()
                    )
                self.wfile.flush()

            # OpenAI ---------------------------------------------------------
            def _openai(self, body: dict[str, Any]) -> None:
                messages = body.get("messages", [])
                system = "\n".join(m["content"] for m in messages if m["role"] == "system")
                tool_names = [t["function"]["name"] for t in body.get("tools", [])]
                results = [m["content"] for m in messages if m["role"] == "tool"]
                users = [m["content"] for m in messages if m["role"] == "user"]
                reply = server.scientist.reply(
                    system, tool_names, results, users[-1] if users else ""
                )
                message: dict[str, Any] = {"role": "assistant", "content": reply.text or None}
                finish = "stop"
                if reply.tool_calls:
                    message["tool_calls"] = [
                        {
                            "id": c["id"],
                            "type": "function",
                            "function": {
                                "name": c["name"],
                                "arguments": json.dumps(c["arguments"]),
                            },
                        }
                        for c in reply.tool_calls
                    ]
                    finish = "tool_calls"
                if reply.stop == "refusal":
                    finish = "content_filter"
                self._json(
                    {
                        "id": "chatcmpl-stub",
                        "object": "chat.completion",
                        "created": 0,
                        "model": body["model"],
                        "choices": [{"index": 0, "message": message, "finish_reason": finish}],
                        "usage": {
                            "prompt_tokens": 40,
                            "completion_tokens": 60,
                            "total_tokens": 100,
                        },
                    }
                )

        return Handler


@contextmanager
def stub_server(scientist: ScriptedScientist, protocol: str) -> Iterator[StubServer]:
    server = StubServer(scientist, protocol).start()
    try:
        yield server
    finally:
        server.stop()
