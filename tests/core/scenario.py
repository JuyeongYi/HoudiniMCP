"""코어(houdini_mcp) 회귀 시나리오. hython 안에서 돈다.

저장소의 모든 팩(`packages/*.json` 과 선택 팩 `*.json.example`)을 register_pack 으로
등록하고, **실제 MCP SDK 경로**(MCPServer + ToolSync + list_tools)로 툴 목록을 뽑아
모델이 받는 description 과 inputSchema 를 그대로 JSON 한 줄로 낸다. 테스트는 그것을
검사한다(tests/package_order 와 같은 방식 - 시스템 python 이 이 파일을 hython 으로 띄운다).

코어 소유 팩(houdini_mcp_example)의 툴은 전부 호출한다.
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


def main() -> int:
    import hou

    from houdini_mcp import get_registry, docstrings
    from houdini_mcp.adapter import ToolSync
    from houdini_mcp.pack import register_pack
    from houdini_mcp.registry import pack_status, tool_schema
    from houdini_mcp.server import INSTRUCTIONS, _new_standard_loop

    repo = Path(sys.argv[1])
    out: dict[str, object] = {"errors": {}}
    for pack in _packs(repo):
        register_pack(pack, load=True)

    from mcp.server.mcpserver import MCPServer

    server = MCPServer(name="core-test", instructions=INSTRUCTIONS)
    ToolSync(server, get_registry()).start()
    loop = _new_standard_loop()
    try:
        listed = loop.run_until_complete(server.list_tools())
    finally:
        loop.close()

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

    # tool_schema 는 서버가 내보내는 것과 같아야 한다(base 의 describe_tool 이 쓴다).
    out["tool_schema_matches"] = {
        name: tool_schema(name)["input_schema"] == data["input_schema"]
        for name, data in tools.items()
    }
    try:
        tool_schema("no_such_tool_xyz")
    except KeyError as exc:
        out["unknown_tool_message"] = str(exc)

    # 예시 팩 툴 호출. hython 에는 UI 가 없으므로 무엇을 하면 되는지 알려 주며 실패해야 한다
    # (다이얼로그 자체는 GUI 세션에서만 확인할 수 있다).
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
