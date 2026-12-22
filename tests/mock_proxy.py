"""A tiny local HTTP proxy for offline tests.

It answers plain-HTTP proxy requests itself (it never connects anywhere),
asks for credentials with a 407 when they're missing, and echoes what it
received as JSON so tests can check the client's proxy settings.

Tests can queue canned responses (status, content type, body, headers). The
proxy sends those first, in order, then goes back to echoing. Browsers also
ask for /favicon.ico; those requests get a 404 and don't use up the queue.
"""

from __future__ import annotations

import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


class _Handler(BaseHTTPRequestHandler):
    server_version = "MockProxy/1.0"
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # keep test output quiet
        pass

    def do_GET(self):
        if self.path.endswith("/favicon.ico"):
            self._send(404, "text/plain", b"", {})
            return
        auth = self.headers.get("Proxy-Authorization")
        if not auth:
            with self.server.lock:
                self.server.challenges += 1
            self.send_response(407)
            self.send_header("Proxy-Authenticate", 'Basic realm="mock"')
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        scheme, _, encoded = auth.partition(" ")
        decoded = base64.b64decode(encoded).decode("utf-8") if scheme == "Basic" else ""
        username, _, password = decoded.partition(":")
        record = {
            "url": self.path,
            "username": username,
            "password": password,
            "user_agent": self.headers.get("User-Agent"),
            "cookie": self.headers.get("Cookie"),
        }
        with self.server.lock:
            self.server.seen.append(record)
            queued = self.server.queued.pop(0) if self.server.queued else None

        if queued:
            status, content_type, payload, headers = queued
        else:
            status, content_type, payload, headers = 200, "application/json", json.dumps(record).encode(), {}
        self._send(status, content_type, payload, headers)

    def _send(self, status, content_type, payload, headers):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        for name, value in headers.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(payload)


class MockProxy:
    def __init__(self) -> None:
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), _Handler)
        self.server.daemon_threads = True
        self.server.seen = []
        self.server.queued = []
        self.server.challenges = 0
        self.server.lock = threading.Lock()
        self.port = self.server.server_address[1]
        self._thread = threading.Thread(target=self.server.serve_forever, daemon=True)

    @property
    def seen(self) -> list:
        return self.server.seen

    @property
    def challenges(self) -> int:
        """How many requests got a 407 because they had no credentials."""
        return self.server.challenges

    def queue(self, status: int, body: bytes, content_type: str = "text/html", headers: dict | None = None) -> None:
        """Send this response to the next request instead of the echo."""
        self.server.queued.append((status, content_type, body, headers or {}))

    def url(self, username: str, password: str) -> str:
        return f"http://{username}:{password}@127.0.0.1:{self.port}"

    def __enter__(self) -> "MockProxy":
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.server.shutdown()
        self.server.server_close()
