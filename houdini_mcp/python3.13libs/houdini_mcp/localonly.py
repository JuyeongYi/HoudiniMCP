"""Block external calls. The server is used only on this computer (user decision 2026-10-07).

Blocked in three layers.

1. Binding: open only on 127.0.0.1 (HOST). There is no setting to change it - for local only there is no reason to change it.
   The OS does not accept packets from other machines. It is a number rather than a name (localhost) because client settings
   (plugin, .mcp.json) connect to http://127.0.0.1, and to avoid relying on name resolution (IPv6 ::1, etc.).
2. Connection address: requests from non-loopback addresses are rejected with 403 (LocalOnlyGate). This backs up
   layer 1 in case it is breached for any reason.
3. Host/Origin: the mcp SDK turns on DNS rebinding protection when binding to a loopback name (127.0.0.1, localhost, ::1)
   (measured on mcp 2.2.0: another Host gets 421, another Origin gets 403). This closes the path where a web page
   calls this server through the browser.

No token authentication. For local only, a token blocks only other OS accounts on the same machine, and a program of the same account
can read the token file anyway, so it cannot block that (the OS security boundary is the account). On a machine used by
several people, do not turn the server on. If it must be used from another machine, connect to this machine's loopback through an SSH tunnel.
"""

from __future__ import annotations

import ipaddress
import json
from typing import Any

HOST = "127.0.0.1"
"""The address the server listens on. One of the loopback names for which the mcp SDK turns on DNS rebinding protection."""


def is_loopback_client(address: str | None) -> bool:
    """Whether the address that sent the request is this machine. IPv6 embedding IPv4 (::ffff:127.0.0.1) also counts as loopback."""
    if not address:
        return False
    try:
        ip = ipaddress.ip_address(address)
    except ValueError:
        return False
    mapped = getattr(ip, "ipv4_mapped", None)
    return ip.is_loopback or (mapped is not None and mapped.is_loopback)


class LocalOnlyGate:
    """ASGI middleware that passes only HTTP requests from loopback to the app.

    Non-HTTP scopes such as lifespan are passed through as is - the streamable HTTP session manager comes up via lifespan.
    """

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope.get("type") not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        client = scope.get("client")
        if is_loopback_client(client[0] if client else None):
            await self.app(scope, receive, send)
            return
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})  # 1008: policy violation
            return
        body = json.dumps({
            "error": "This MCP server only accepts connections from this computer.",
        }).encode()
        await send({
            "type": "http.response.start",
            "status": 403,
            "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())],
        })
        await send({"type": "http.response.body", "body": body})
