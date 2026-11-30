"""Regression scenario for the core (houdini_mcp). Runs inside hython.

Registers every pack in the repository (`packages/*.json` and the optional packs `*.json.example`) with register_pack,
extracts the tool list through the **real MCP SDK path** (MCPServer + ToolSync + list_tools), and
emits the description and inputSchema the model receives as is, as one JSON line. The test
checks that (same approach as tests/package_order - the system python launches this file with hython).

All tools of the core-owned pack (houdini_mcp_example) are called.
"""

from __future__ import annotations

import json
import sys
import traceback
from pathlib import Path

MARKER = "CORETEST_JSON:"


def _packs(repo: Path) -> list[str]:
    names = set()
    for path in (repo / "packages").glob("houdini_mcp_*.json*"):
        name = path.name.removesuffix(".example").removesuffix(".json")
        if "." not in name and (repo / name).is_dir():
            names.add(name)
    return sorted(names)


def _http_checks(server) -> dict[str, int]:
    """Send requests to the real HTTP app (build_app) and check two of the three layers that block external calls (localonly.py).

    TestClient creates a loop separately with anyio, but Houdini's event loop policy (haio) rejects loops outside the main thread
    (measured). Switch to the standard policy only for that time.
    """
    import asyncio

    from starlette.testclient import TestClient

    from houdini_mcp.localonly import HOST
    from houdini_mcp.server import build_app

    body = {"jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json"}
    cases = {
        "loopback": ("127.0.0.1", {}),
        "remote_client": ("192.168.0.10", {}),
        "evil_host": ("127.0.0.1", {"Host": "evil.example:22926"}),
        "evil_origin": ("127.0.0.1", {"Origin": "https://evil.example"}),
    }
    saved = asyncio.get_event_loop_policy()
    asyncio.set_event_loop_policy(asyncio.DefaultEventLoopPolicy())
    status: dict[str, int] = {}
    try:
        for key, (client, extra) in cases.items():
            app = build_app(server, "/mcp", HOST)
            with TestClient(app, base_url="http://127.0.0.1:22926", client=(client, 50000)) as http:
                status[key] = http.post("/mcp", json=body, headers={**headers, **extra}).status_code
    finally:
        asyncio.set_event_loop_policy(saved)
    return status


def _modern_checks(server) -> dict[str, object]:
    """The same app on protocol 2026-07-28 (no initialize, version and capabilities in every request's _meta).

    Claude Code CLI connects this way. Pins that the Host/Origin checks apply here too, that server/discover
    carries the instructions (there is no initialize to carry them any more) and tools.listChanged, and that a
    registry change reaches the subscription bus that feeds subscriptions/listen streams.
    """
    import asyncio

    from starlette.testclient import TestClient

    from houdini_mcp.localonly import HOST
    from houdini_mcp.server import ListChangedNotifier, _new_standard_loop, build_app

    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientCapabilities": {},
            "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"}}
    headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
               "MCP-Protocol-Version": "2026-07-28"}
    cases = {
        "discover": ("server/discover", {}),
        "tools_list": ("tools/list", {}),
        "evil_host": ("server/discover", {"Host": "evil.example:22926"}),
        "evil_origin": ("server/discover", {"Origin": "https://evil.example"}),
    }
    out: dict[str, object] = {}
    saved = asyncio.get_event_loop_policy()
    asyncio.set_event_loop_policy(asyncio.DefaultEventLoopPolicy())
    try:
        for key, (method, extra) in cases.items():
            body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {"_meta": meta}}
            with TestClient(build_app(server, "/mcp", HOST), base_url="http://127.0.0.1:22926",
                            client=("127.0.0.1", 50000)) as http:
                response = http.post("/mcp", json=body, headers={**headers, "Mcp-Method": method, **extra})
            out[key] = response.status_code
            if key == "discover" and response.status_code == 200:
                result = response.json().get("result", {})
                out["discover_instructions"] = result.get("instructions") == server.instructions
                out["discover_tools_list_changed"] = result.get("capabilities", {}).get("tools", {}).get("listChanged")
            if key == "tools_list" and response.status_code == 200:
                out["tools_list_count"] = len(response.json().get("result", {}).get("tools", []))
    finally:
        asyncio.set_event_loop_policy(saved)

    events: list[str] = []
    bus = getattr(server, "_subscriptions", None)
    unsubscribe = bus.subscribe(lambda event: events.append(type(event).__name__)) if bus is not None else None
    loop = _new_standard_loop()
    try:
        notifier = ListChangedNotifier()
        notifier.bind(loop, server)
        loop.run_until_complete(notifier._flush())
    finally:
        loop.close()
        if unsubscribe is not None:
            unsubscribe()
    out["bus_events"] = events
    return out


def _skill_checks(server) -> dict[str, object]:
    """The Skills extension over the real app, the way a client uses it: discover, list, get, then read every file.

    Every file a manifest names is read and compared with its digest and size, because a client refuses a skill that
    fails that comparison.
    """
    import asyncio
    import base64
    import hashlib

    from starlette.testclient import TestClient

    from houdini_mcp.localonly import HOST
    from houdini_mcp.server import build_app

    meta = {"io.modelcontextprotocol/protocolVersion": "2026-07-28",
            "io.modelcontextprotocol/clientCapabilities": {},
            "io.modelcontextprotocol/clientInfo": {"name": "t", "version": "1"}}
    out: dict[str, object] = {}
    saved = asyncio.get_event_loop_policy()
    asyncio.set_event_loop_policy(asyncio.DefaultEventLoopPolicy())
    try:
        with TestClient(build_app(server, "/mcp", HOST), base_url="http://127.0.0.1:22926",
                        client=("127.0.0.1", 50000)) as http:

            def rpc(method: str, **params) -> dict:
                headers = {"Accept": "application/json, text/event-stream", "Content-Type": "application/json",
                           "MCP-Protocol-Version": "2026-07-28", "Mcp-Method": method}
                if "uri" in params:
                    headers["Mcp-Name"] = params["uri"]
                body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": {**params, "_meta": meta}}
                return http.post("/mcp", json=body, headers=headers).json()

            out["capabilities"] = rpc("server/discover")["result"]["capabilities"]
            listing = rpc("skills/list")["result"]
            out["envelope"] = {key: listing.get(key) for key in ("resultType", "ttlMs", "cacheScope")}
            out["skills"] = [entry["uri"] for entry in listing["skills"]]
            got = [rpc("skills/get", uri=entry["uri"])["result"] for entry in listing["skills"]]
            out["get_equals_list"] = [item["skill"] for item in got] == listing["skills"]
            out["get_envelope"] = {key: got[0].get(key) for key in ("resultType", "ttlMs", "cacheScope")}
            bad, mime_types = [], {}
            for entry in listing["skills"]:
                for item in entry["resources"]:
                    contents = rpc("resources/read", uri=item["uri"])["result"]["contents"][0]
                    data = contents["text"].encode("utf-8") if "text" in contents else base64.b64decode(contents["blob"])
                    mime_types[item["uri"]] = contents["mimeType"]
                    if len(data) != item["size"] or "sha256:" + hashlib.sha256(data).hexdigest() != item["digest"]:
                        bad.append(item["uri"])
            out["mismatched_files"], out["mime_types"] = bad, mime_types
            out["listed_resources"] = sorted(r["uri"] for r in rpc("resources/list")["result"]["resources"])
            missing = "skill://core/no-such-skill/SKILL.md"
            out["unknown_codes"] = [rpc(method, uri=missing)["error"]["code"] for method in ("skills/get", "resources/read")]
            # A file of a skill is not itself a skill, and a path may not climb out of the skill directory.
            out["not_a_skill_code"] = rpc(
                "skills/get", uri="skill://dop/dop-simulation-setup/vellum-cloth.md")["error"]["code"]
            out["escape_code"] = rpc("resources/read", uri="skill://core/houdini-mcp-workflow/../../server.py")["error"]["code"]
    finally:
        asyncio.set_event_loop_policy(saved)
    return out


def main() -> int:
    import hou

    from houdini_mcp import get_registry, docstrings
    from houdini_mcp.adapter import ToolSync
    from houdini_mcp.pack import register_pack
    from houdini_mcp.registry import pack_status, tool_schema
    from houdini_mcp.server import INSTRUCTIONS, _new_standard_loop, create_mcp_server

    repo = Path(sys.argv[1])
    out: dict[str, object] = {"errors": {}}
    for pack in _packs(repo):
        register_pack(pack, load=True)

    server = create_mcp_server(INSTRUCTIONS)
    ToolSync(server, get_registry()).start()
    loop = _new_standard_loop()
    try:
        listed = loop.run_until_complete(server.list_tools())
        # Unknown arguments are rejected instead of silently discarded (H3: disconnect_input(input=4) disconnected input 0).
        try:
            loop.run_until_complete(server.call_tool("describe_tool", {"name": "create_node", "nmae": "x"}))
            out["unknown_argument_error"] = ""
        except Exception as exc:  # noqa: BLE001
            out["unknown_argument_error"] = str(exc)
    finally:
        loop.close()

    out["http"] = _http_checks(server)
    out["modern"] = _modern_checks(server)
    out["skills"] = _skill_checks(server)

    tools = {}
    for item in listed:
        spec = get_registry().get(item.name)
        doc = docstrings.clean(spec.fn.__doc__)
        tools[item.name] = {
            "pack": spec.package,
            "description": item.description,
            "expected_description": docstrings.strip_args(doc),
            "input_schema": item.input_schema,
            "undoable": spec.undoable,
        }
    out["tools"] = tools
    out["packs"] = pack_status()

    # tool_schema must equal what the server emits (base's describe_tool uses it).
    out["tool_schema_matches"] = {
        name: tool_schema(name)["input_schema"] == data["input_schema"]
        for name, data in tools.items()
    }
    try:
        tool_schema("no_such_tool_xyz")
    except KeyError as exc:
        out["unknown_tool_message"] = str(exc)

    # Example pack tool call. hython has no UI, so it must fail while telling what to do
    # (the dialog itself can be checked only in a GUI session).
    called = []
    hello = get_registry().get("hello_houdini").fn
    try:
        out["hello"] = hello(message="Core regression")
    except Exception as exc:  # noqa: BLE001
        out["hello_error"] = str(exc)
    called.append("hello_houdini")
    try:
        hello(message="   ")
    except Exception as exc:  # noqa: BLE001
        out["hello_empty_error"] = str(exc)
    out["ui_available"] = hou.isUIAvailable()
    example = [name for name, data in tools.items() if data["pack"] == "houdini_mcp_example"]
    out["example_uncalled"] = sorted(set(example) - set(called))
    print(MARKER + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
