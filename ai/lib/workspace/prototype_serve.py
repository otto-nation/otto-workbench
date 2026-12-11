"""Show a prototype round: open it in a local browser, or serve it on the host's tailnet address.

`has_browser(platform, env, which)` decides which: a desktop with a way to open a page has one, and a
session reached over SSH or on a host with no display does not. Without a browser, `tailnet_endpoint`
asks the local `tailscale` for this host's tailnet IPv4 address and MagicDNS name, and `serve` runs a
static server on that address alone — never on all interfaces, and never through `tailscale serve`,
which takes over the host's HTTPS listener. The server has no authentication: reaching it takes a
device on the same tailnet, and the tailnet's access rules decide which devices those are. It stops
after a time limit, so a forgotten one does not stay up.

A host with no tailnet address is an error, not a reason to bind somewhere wider.

Public: `Endpoint`, `TailnetError`, `has_browser`, `tailnet_endpoint`, `serve`.
"""

# doc-group: platform

from __future__ import annotations

import functools
import http
import http.server
import json
import signal
import subprocess
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from pathlib import Path

_TAILSCALE_TIMEOUT = 10
_SECONDS_PER_HOUR = 3600


class TailnetError(RuntimeError):
    """The host has no usable tailnet address; the message says why."""


@dataclass(frozen=True)
class Endpoint:
    """Where a tailnet server listens: the address it binds, and the name a viewer types."""

    address: str
    host: str


def has_browser(platform: str, env: Mapping[str, str], which: Callable[[str], str | None]) -> bool:
    """Whether this session can open a page for the person reading it.

    An SSH session never can, whatever the machine: the page would open on a screen nobody is at.
    Otherwise macOS always can; any other system needs a display and `xdg-open`.
    """
    if env.get("SSH_CONNECTION"):
        return False
    if platform == "darwin":
        return True
    has_display = bool(env.get("DISPLAY") or env.get("WAYLAND_DISPLAY"))
    return has_display and which("xdg-open") is not None


def _tailscale(*args: str) -> str:
    try:
        done = subprocess.run(
            ("tailscale", *args), capture_output=True, text=True, check=False, timeout=_TAILSCALE_TIMEOUT,
        )
    except FileNotFoundError as exc:
        raise TailnetError("tailscale is not installed on this host, so there is no tailnet to serve on") from exc
    except subprocess.TimeoutExpired as exc:
        raise TailnetError(f"`tailscale {' '.join(args)}` did not answer within {_TAILSCALE_TIMEOUT}s") from exc
    if done.returncode != 0:
        detail = done.stderr.strip() or f"exit {done.returncode}"
        raise TailnetError(f"`tailscale {' '.join(args)}` failed: {detail}")
    return done.stdout


def tailnet_endpoint() -> Endpoint:
    """This host's tailnet IPv4 address and the name to reach it by (its MagicDNS name when it has one)."""
    addresses = _tailscale("ip", "-4").split()
    if not addresses:
        raise TailnetError("tailscale reports no IPv4 address for this host; is it connected to a tailnet?")
    address = addresses[0]
    try:
        status = json.loads(_tailscale("status", "--json"))
        name = str((status.get("Self") or {}).get("DNSName") or "").rstrip(".")
    except (json.JSONDecodeError, AttributeError):
        name = ""
    return Endpoint(address, name or address)


class _Handler(http.server.SimpleHTTPRequestHandler):
    """Static files, never cached (a round is edited while it is being looked at), with no request log."""

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()

    def send_head(self):  # noqa: ANN201 - the base class's signature
        root = Path(self.directory).resolve()
        path = Path(self.translate_path(self.path))
        candidates = [path, path / "index.html", path / "index.htm"] if path.is_dir() else [path]
        for candidate in candidates:
            if candidate.exists() and not candidate.resolve().is_relative_to(root):
                self.send_error(http.HTTPStatus.FORBIDDEN, "Forbidden")
                return None
        return super().send_head()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - the base class's signature
        return


def serve(directory: Path, endpoint: Endpoint, ttl_hours: float, announce: Callable[[str], None]) -> None:
    """Serve *directory* at *endpoint* until *ttl_hours* pass or the process is signalled.

    *announce* is called once with the URL, after the socket is bound and before the first request.
    Port 0 lets the system pick, so two prototypes never fight over one.
    """
    handler = functools.partial(_Handler, directory=str(directory))
    server = http.server.ThreadingHTTPServer((endpoint.address, 0), handler)
    port = server.server_address[1]

    def stop(*_: object) -> None:
        # shutdown() waits for serve_forever, which is running on this thread when a signal lands.
        threading.Thread(target=server.shutdown, daemon=True).start()

    previous = {sig: signal.signal(sig, stop) for sig in (signal.SIGTERM, signal.SIGINT)}
    timer = threading.Timer(ttl_hours * _SECONDS_PER_HOUR, stop)
    timer.daemon = True
    timer.start()
    try:
        announce(f"http://{endpoint.host}:{port}/")
        server.serve_forever()
    finally:
        timer.cancel()
        server.server_close()
        for sig, handler_before in previous.items():
            signal.signal(sig, handler_before)
