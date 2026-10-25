"""Unit tests for blocking external calls (localonly.py). Runs with the system python, without Houdini or the mcp SDK.

What is pinned here:

  - The server opens only on 127.0.0.1, and there is no setting to change the address (HOUDINI_MCP_HOST is ignored even if set).
  - The gate (LocalOnlyGate) passes only requests from loopback addresses (including IPv6 embedding IPv4), and rejects the rest and requests
    with no address with 403. lifespan is passed through as is.

The SDK's Host/Origin checks are covered by the Houdini scenario in tests/core against the real app.

Run:
    python -m pytest tests/core -q
"""

from __future__ import annotations

import asyncio
import os
import sys
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(sorted(REPO.glob("houdini_mcp/python3.*libs"))[-1]))

from houdini_mcp import localonly  # noqa: E402


async def _call(scope: dict) -> tuple[list[dict], bool]:
    sent: list[dict] = []
    reached = False

    async def app(scope, receive, send):
        nonlocal reached
        reached = True

    async def receive():
        return {"type": "http.request"}

    async def send(message):
        sent.append(message)

    await localonly.LocalOnlyGate(app)(scope, receive, send)
    return sent, reached


class HostTest(unittest.TestCase):
    def test_bind_address_is_fixed_to_loopback(self) -> None:
        from houdini_mcp import server

        saved = os.environ.get("HOUDINI_MCP_HOST")
        os.environ["HOUDINI_MCP_HOST"] = "0.0.0.0"
        try:
            self.assertEqual(server.HoudiniMCPServer().host, "127.0.0.1")
        finally:
            if saved is None:
                os.environ.pop("HOUDINI_MCP_HOST", None)
            else:
                os.environ["HOUDINI_MCP_HOST"] = saved
        self.assertTrue(localonly.is_loopback_client(localonly.HOST))


class GateTest(unittest.TestCase):
    def test_loopback_clients_pass(self) -> None:
        for address in ("127.0.0.1", "127.5.6.7", "::1", "::ffff:127.0.0.1"):
            sent, reached = asyncio.run(_call({"type": "http", "client": (address, 50000)}))
            self.assertTrue(reached, address)
            self.assertEqual(sent, [])

    def test_other_clients_are_refused(self) -> None:
        for client in (("192.168.0.10", 50000), ("10.0.0.1", 1), ("::ffff:10.0.0.1", 1), ("testclient", 1), None):
            sent, reached = asyncio.run(_call({"type": "http", "client": client}))
            self.assertFalse(reached, client)
            self.assertEqual(sent[0]["status"], 403)
            self.assertIn(b"this computer", sent[1]["body"])

    def test_lifespan_passes_through(self) -> None:
        _, reached = asyncio.run(_call({"type": "lifespan"}))
        self.assertTrue(reached)


if __name__ == "__main__":
    unittest.main()
