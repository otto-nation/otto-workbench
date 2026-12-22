"""A real HTTP server standing in for Slack's chat.postMessage, for the slack and workbench-slack tests.

The poster is tested against an actual socket, never a mocked ``urlopen``: the outcomes that
matter (a connection closed after the request, a stalled answer, a refused port) are properties
of the transport. A test sets ``slack_server.script`` to say how the next requests are answered.
"""

from __future__ import annotations

import json
import socket
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

LIB_DIR = Path(__file__).resolve().parent.parent / "ai" / "lib"
if str(LIB_DIR) not in sys.path:
    sys.path.insert(0, str(LIB_DIR))

import slack.post  # noqa: E402

TOKEN = "xoxb-test-token-value-9f3a"


class FakeSlack:
    """The server's recorded requests and the way it answers them."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        # ("ok",) | ("slack_error", name) | ("status", code, headers) | ("close",)
        # | ("sleep", seconds) | ("body", bytes)
        self.script: tuple = ("ok",)
        self.url = ""

    def posted(self) -> list[dict]:
        return self.requests


def _handler(fake: FakeSlack):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            return

        def _reply(self, status: int, body: bytes, headers: dict | None = None) -> None:
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            for name, value in (headers or {}).items():
                self.send_header(name, value)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - the http.server hook's name
            length = int(self.headers.get("Content-Length", "0"))
            payload = json.loads(self.rfile.read(length) or b"{}")
            fake.requests.append({"auth": self.headers.get("Authorization", ""), "body": payload})
            kind = fake.script[0]
            if kind == "close":
                self.connection.shutdown(socket.SHUT_RDWR)
                return
            if kind == "sleep":
                time.sleep(fake.script[1])
                self._reply(200, b'{"ok": true}')
            elif kind == "slack_error":
                self._reply(200, json.dumps({"ok": False, "error": fake.script[1]}).encode())
            elif kind == "status":
                self._reply(fake.script[1], b"{}", fake.script[2])
            elif kind == "body":
                self._reply(200, fake.script[1])
            else:
                self._reply(200, b'{"ok": true}')

    return Handler


@pytest.fixture
def slack_server(monkeypatch):
    """A running fake Slack; ``slack.post.ENDPOINT`` points at it for the test."""
    fake = FakeSlack()
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(fake))
    server.daemon_threads = True
    fake.url = f"http://127.0.0.1:{server.server_address[1]}/api/chat.postMessage"
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setattr(slack.post, "ENDPOINT", fake.url)
    try:
        yield fake
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


def raw_pr(**overlay) -> dict:
    """A raw `gh pr list` row, the shape `cli.standup.item_from_open` reads."""
    body = {
        "number": 1,
        "title": "Add widget",
        "url": "https://github.com/o/r/pull/1",
        "isDraft": False,
        "mergeable": "MERGEABLE",
        "reviewDecision": "REVIEW_REQUIRED",
        "additions": 10,
        "deletions": 2,
        "statusCheckRollup": [{"name": "Unit", "conclusion": "SUCCESS"}],
    }
    body.update(overlay)
    return body


def empty_payload() -> dict:
    """A `cli.standup.gather` payload with every bucket empty."""
    import cli.standup

    return {"org": "o", "author": "me", "days": 7,
            "buckets": {name: [] for name in cli.standup.BUCKETS}}


def sample_payload() -> dict:
    """A gather payload built the way production builds it: raw PR dicts through the row builders."""
    import cli.standup

    payload = empty_payload()
    buckets = payload["buckets"]
    for pull in (
        raw_pr(),
        raw_pr(number=2, title="Fix flake", url="https://github.com/o/r/pull/2",
               additions=3, deletions=1,
               statusCheckRollup=[{"name": "Lint", "conclusion": "FAILURE"},
                                  {"name": "Unit", "conclusion": "FAILURE"}]),
    ):
        row = cli.standup.item_from_open(pull, "o/r")
        buckets[row["bucket"]].append(row)
    landed = cli.standup.item_from_merged({
        "number": 9, "title": "Done", "url": "https://github.com/o/r/pull/9",
        "repository": {"nameWithOwner": "o/r"}, "closedAt": "2026-12-20T00:00:00Z",
    })
    buckets[landed["bucket"]].append(landed)
    return payload


def closed_port_url() -> str:
    """A localhost URL nothing is listening on."""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    return f"http://127.0.0.1:{port}/api/chat.postMessage"
