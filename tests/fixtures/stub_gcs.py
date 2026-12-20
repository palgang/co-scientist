"""A local server speaking the subset of the Cloud Storage JSON API that GcsBlobStore uses."""

from __future__ import annotations

import json
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

PAGE_SIZE = 2  # small, so listing exercises paging


class StubGcs:
    def __init__(self) -> None:
        self.objects: dict[str, tuple[bytes, int]] = {}
        self.next_generation = 1000
        self.auth_headers: list[str] = []
        self._lock = threading.Lock()
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), self._handler())
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        host, port = self._httpd.server_address[:2]
        return f"http://{host!s}:{port}"

    def _handler(self) -> type[BaseHTTPRequestHandler]:
        stub = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _reply(self, code: int, body: bytes = b"", headers: dict[str, str] | None = None):  # type: ignore[no-untyped-def]
                self.send_response(code)
                for k, v in (headers or {}).items():
                    self.send_header(k, v)
                self.send_header("content-length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def _parse(self) -> tuple[list[str], dict[str, list[str]]]:
                stub.auth_headers.append(self.headers.get("authorization", ""))
                url = urlparse(self.path)
                return url.path.split("/"), parse_qs(url.query)

            def _precondition(self, query: dict[str, list[str]], name: str) -> bool:
                if "ifGenerationMatch" not in query:
                    return True
                want = int(query["ifGenerationMatch"][0])
                current = stub.objects.get(name)
                return (current is None and want == 0) or (
                    current is not None and current[1] == want
                )

            def do_GET(self) -> None:  # noqa: N802
                parts, query = self._parse()
                # /storage/v1/b/<bucket>/o[/<name>]
                if len(parts) == 6 and parts[5] == "o":
                    prefix = query.get("prefix", [""])[0]
                    names = sorted(n for n in stub.objects if n.startswith(prefix))
                    start = int(query.get("pageToken", ["0"])[0])
                    page = names[start : start + PAGE_SIZE]
                    body: dict[str, Any] = {"items": [{"name": n} for n in page]}
                    if start + PAGE_SIZE < len(names):
                        body["nextPageToken"] = str(start + PAGE_SIZE)
                    self._reply(200, json.dumps(body).encode())
                    return
                name = unquote(parts[6])
                with stub._lock:
                    obj = stub.objects.get(name)
                if obj is None:
                    self._reply(404)
                    return
                self._reply(200, obj[0], {"x-goog-generation": str(obj[1])})

            def do_POST(self) -> None:  # noqa: N802
                _, query = self._parse()
                name = query["name"][0]
                data = self.rfile.read(int(self.headers.get("content-length", 0)))
                with stub._lock:
                    if not self._precondition(query, name):
                        self._reply(412)
                        return
                    stub.next_generation += 1
                    stub.objects[name] = (data, stub.next_generation)
                    gen = stub.next_generation
                self._reply(200, json.dumps({"name": name, "generation": str(gen)}).encode())

            def do_DELETE(self) -> None:  # noqa: N802
                parts, query = self._parse()
                name = unquote(parts[6])
                with stub._lock:
                    if name not in stub.objects:
                        self._reply(404)
                        return
                    if not self._precondition(query, name):
                        self._reply(412)
                        return
                    del stub.objects[name]
                self._reply(204)

        return Handler


@contextmanager
def stub_gcs() -> Iterator[StubGcs]:
    stub = StubGcs()
    stub._thread.start()
    try:
        yield stub
    finally:
        stub._httpd.shutdown()
        stub._httpd.server_close()
