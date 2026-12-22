"""Post one message to Slack with ``chat.postMessage``.

``post`` makes exactly one request and never retries: a message that landed
must not be sent twice, and only the caller knows whether to look at the
channel before running it again. Every way the request can end is one
``Outcome``, named so a caller can tell "nothing was sent" from "it may have
been":

* ``ok`` — Slack accepted the message.
* ``rejected`` — Slack answered and refused: ``ok: false`` with its ``error``
  string (``channel_not_found``, ``invalid_auth``), another 4xx, or a token that
  cannot be sent as a header. Nothing was posted.
* ``rate_limited`` — HTTP 429; ``retry_after`` carries Slack's ``Retry-After``
  seconds. Nothing was posted.
* ``server_error`` — a 5xx. Nothing was posted.
* ``unreachable`` — the connection or the send failed before a response could
  exist. Nothing was posted.
* ``no_answer`` — the request was sent and the answer never arrived or could
  not be read (a timeout, a reset, a truncated or unparseable body). The
  message may have been posted.

The token reaches the request's ``Authorization`` header and nothing else: no
result field, ``repr`` or message built here carries it.
"""

# doc-group: platform

from __future__ import annotations

import http.client
import json
import urllib.error
import urllib.request
from dataclasses import dataclass
from enum import StrEnum

import core.timeouts

ENDPOINT = "https://slack.com/api/chat.postMessage"

_OK_STATUS = 200
_RATE_LIMITED_STATUS = 429
_SERVER_ERROR_FLOOR = 500


class Outcome(StrEnum):
    """How a post ended. The string values are stable: callers print them."""

    OK = "ok"
    REJECTED = "rejected"
    RATE_LIMITED = "rate_limited"
    SERVER_ERROR = "server_error"
    UNREACHABLE = "unreachable"
    NO_ANSWER = "no_answer"


@dataclass(frozen=True)
class PostResult:
    """What one ``post`` came to. *detail* is Slack's error string, an HTTP status or a class name."""

    outcome: Outcome
    detail: str = ""
    retry_after: int | None = None

    @property
    def ok(self) -> bool:
        return self.outcome is Outcome.OK


def _header_safe(token: str) -> bool:
    """Whether *token* can be sent as a header value: printable ASCII, no spaces or controls."""
    return bool(token) and all(0x21 <= ord(char) <= 0x7E for char in token)


def _retry_after(headers: object) -> int | None:
    value = getattr(headers, "get", lambda _name: None)("Retry-After")
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _http_error(exc: urllib.error.HTTPError) -> PostResult:
    status = exc.code
    retry = _retry_after(exc.headers)
    exc.close()
    if status == _RATE_LIMITED_STATUS:
        return PostResult(Outcome.RATE_LIMITED, str(status), retry)
    if status >= _SERVER_ERROR_FLOOR:
        return PostResult(Outcome.SERVER_ERROR, str(status))
    return PostResult(Outcome.REJECTED, str(status))


def _answer(body: bytes) -> PostResult:
    try:
        data = json.loads(body)
    except ValueError:
        return PostResult(Outcome.NO_ANSWER, "unreadable response")
    if not isinstance(data, dict) or "ok" not in data:
        return PostResult(Outcome.NO_ANSWER, "unreadable response")
    if data["ok"] is True:
        return PostResult(Outcome.OK)
    return PostResult(Outcome.REJECTED, str(data.get("error") or "unknown_error"))


def post(channel: str, text: str, token: str, *, endpoint: str | None = None) -> PostResult:
    """Post *text* to *channel* with *token* as a bot token. One request, no retry.

    *endpoint* defaults to ``ENDPOINT``, looked up when the call is made, so a
    caller that never passes it still reaches a patched ``slack.post.ENDPOINT``.
    The request is bounded by ``core.timeouts.NETWORK``, also read at call time.
    """
    if not _header_safe(token):
        return PostResult(Outcome.REJECTED, "token is not a valid header value")
    request = urllib.request.Request(
        endpoint or ENDPOINT,
        data=json.dumps({"channel": channel, "text": text}).encode("utf-8"),
        headers={
            "Content-Type": "application/json; charset=utf-8",
            "Authorization": f"Bearer {token}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=core.timeouts.NETWORK) as response:
            status = response.status
            body = response.read()
    except urllib.error.HTTPError as exc:
        return _http_error(exc)
    except urllib.error.URLError as exc:
        # urllib wraps an error raised while connecting or sending, never one
        # raised while reading the answer, so this is "nothing was sent".
        return PostResult(Outcome.UNREACHABLE, type(exc.reason).__name__)
    except (OSError, http.client.HTTPException) as exc:
        return PostResult(Outcome.NO_ANSWER, type(exc).__name__)
    if status != _OK_STATUS:
        return PostResult(Outcome.REJECTED, str(status))
    return _answer(body)
