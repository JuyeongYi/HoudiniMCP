"""무슨 팩과 툴이 있는지 - 툴 카탈로그.

MCP `tools/list` 는 툴을 평평하게 준다. 어느 팩에서 왔는지, 로드에 실패한 모듈이
있는지, 툴 하나의 전체 설명과 인자 스키마가 무엇인지는 따로 물어야 한다.

코어(`houdini_mcp.registry`)가 `pack_status()` 와 `tool_schema(name)` 를 제공한다
(코어 인계서의 계약). 코어가 아직 그 함수를 갖지 않은 버전이면 레지스트리에서
직접 모은다 - 로드 실패 모듈 목록만 빠진다.
"""

from __future__ import annotations

import importlib
import inspect
from typing import Any

from houdini_mcp import AFFINITY_ANY, get_registry, tool
from houdini_mcp import registry as _registry

from ._common import suggest


def _pack_summary(package: str) -> str:
    try:
        module = importlib.import_module(package)
    except Exception:  # noqa: BLE001 - 요약이 없어도 목록은 줘야 한다
        return ""
    doc = (module.__doc__ or "").strip()
    return doc.split("\n\n", 1)[0].strip()


def _fallback_status() -> list[dict[str, Any]]:
    packs: dict[str, list[str]] = {}
    for spec in get_registry().all():
        packs.setdefault(spec.package, []).append(spec.name)
    out = []
    for package, tools in sorted(packs.items()):
        try:
            modules = list(getattr(importlib.import_module(package), "TOOL_MODULES", ()) or ())
        except Exception:  # noqa: BLE001
            modules = []
        out.append({"pack": package, "modules": modules, "tools": sorted(tools), "failed": []})
    return out


@tool(affinity=AFFINITY_ANY)
def list_packs(pack: str | None = None) -> dict[str, Any]:
    """로드된 툴 팩과 그 툴 이름, 로드에 실패한 모듈을 나열한다.

    어떤 기능이 있는지 모를 때, 또는 기대한 툴이 안 보일 때 먼저 부른다. 팩이
    설치돼 있지 않으면 목록에 없고, 설치됐는데 모듈이 깨졌으면 failed 에 이유가 있다.
    툴 하나의 전체 설명과 인자는 `describe_tool` 로 본다.

    Args:
        pack: 이 팩만 본다. 예: houdini_mcp_sop. 생략하면 전부.
    """
    getter = getattr(_registry, "pack_status", None)
    status = getter() if callable(getter) else _fallback_status()
    note = None if callable(getter) else (
        "코어가 pack_status() 를 제공하지 않는 버전이라 레지스트리에서 직접 모았습니다. "
        "로드 실패 모듈(failed)은 비어 있을 수 있습니다."
    )
    packs = []
    for entry in status:
        if pack and entry.get("pack") != pack:
            continue
        packs.append({**entry, "summary": _pack_summary(entry.get("pack", "")), "tool_count": len(entry.get("tools", []))})
    if pack and not packs:
        names = ", ".join(sorted(e.get("pack", "") for e in status))
        raise ValueError(f"그런 팩이 로드되지 않았습니다: {pack}. 로드된 팩: {names}")
    result: dict[str, Any] = {"count": len(packs), "packs": packs}
    if note:
        result["note"] = note
    return result


def _fallback_schema(name: str) -> dict[str, Any]:
    spec = get_registry().get(name)
    if spec is None:
        raise KeyError(name)
    signature = inspect.signature(spec.fn)
    properties = {}
    required = []
    for param in signature.parameters.values():
        entry: dict[str, Any] = {"annotation": str(param.annotation)}
        if param.default is inspect.Parameter.empty:
            required.append(param.name)
        else:
            entry["default"] = param.default
        properties[param.name] = entry
    return {
        "name": spec.name,
        "description": inspect.getdoc(spec.fn) or "",
        "input_schema": {"properties": properties, "required": required},
        "pack": spec.package,
    }


@tool(affinity=AFFINITY_ANY)
def describe_tool(name: str) -> dict[str, Any]:
    """툴 하나의 전체 설명, 인자 스키마, 소속 팩, Undo 여부를 본다.

    툴 목록에는 요약만 보일 때가 있다. 인자의 뜻과 허용값(enum), 쓰는 순서가
    필요하면 이것을 부른다.

    Args:
        name: 툴 이름. 예: create_node
    """
    getter = getattr(_registry, "tool_schema", None)
    try:
        schema = getter(name) if callable(getter) else _fallback_schema(name)
    except KeyError:
        close = suggest(name, get_registry().names())
        raise ValueError(
            f"그런 툴이 없습니다: {name}."
            + (f" 비슷한 것: {', '.join(close)}." if close else "")
            + " list_packs 로 로드된 툴을 보세요."
        ) from None
    spec = get_registry().get(name)
    if spec is not None:
        # undoable 은 코어가 UNDO_MARKER 로 판정한 값을 그대로 둔다. __wrapped__ 로
        # 판정하면 functools.wraps 를 쓰는 다른 데코레이터도 Undo 로 오인한다.
        extra: dict[str, Any] = {"affinity": spec.affinity}
        if "undoable" not in schema:
            is_undoable = getattr(_registry, "is_undoable", None)
            extra["undoable"] = bool(is_undoable(spec.fn)) if callable(is_undoable) else None
        schema = {**schema, **extra}
    if not callable(getter):
        schema["note"] = "코어가 tool_schema() 를 제공하지 않는 버전이라 시그니처에서 모았습니다."
    return schema
