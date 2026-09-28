"""어댑터에 닿지 못한 툴 호출을 기록하는 MCP 미들웨어.

adapter.bind 는 툴 함수가 실제로 불렸을 때만 로그를 남긴다. 그런데 모델이 인자
이름을 틀리면(`attribute` 를 보냈는데 스키마는 `name`) MCP SDK 가 pydantic 검증에서
거부해 어댑터까지 오지 않고, 등록되지 않은 툴 이름도 마찬가지다. 이 호출들이
통계에서 빠지면 "쓰려고 했지만 스키마를 못 맞춘 툴" - 인자 이름과 설명을 고칠
가장 직접적인 근거 - 가 보이지 않는다.

그래서 SDK 의 컨텍스트 미들웨어(`MCPServer.middleware`)에 하나를 끼운다. 이것은
스키마 검증보다 바깥에서 모든 인바운드 메시지를 감싸므로 거부된 호출도 본다.

거부를 가르는 기준은 SDK 가 돌려주는 오류 텍스트의 형식이다(`tools/base.py`):
    "Error executing tool <이름>: <N> validation error(s) for <Model>\n<필드>\n  ..."
    "Unknown tool: <이름>"
어댑터가 올린 ToolError 는 "Error executing tool <이름>: <예외클래스>: ..." 라
이 둘과 겹치지 않는다. 형식에 기대는 것이라 SDK 를 2.x 로 고정한 requirements 와
함께 간다. 형식이 바뀌면 tests/logging 이 먼저 깨진다.

이 모듈은 `mcp` 를 import 하지 않는다. 결과 객체는 덕 타이핑으로 읽어, SDK 없는
단위 테스트에서도 돈다.
"""

from __future__ import annotations

import re
from typing import Any, Awaitable, Callable

from .logs import fields, get_logger, get_tool_logger
from .registry import ToolRegistry

_log = get_logger("adapter")

_SCHEMA = re.compile(r"^Error executing tool (\S+): (\d+) validation errors? for \S+\s*$", re.M)
_UNKNOWN = re.compile(r"^Unknown tool: (\S+)")
_PYDANTIC_FOOTER = "For further information visit"

REASON_SCHEMA = "schema"
REASON_UNKNOWN = "unknown"


def classify(text: str) -> tuple[str, list[str]] | None:
    """오류 텍스트가 '어댑터에 닿지 못한 거부' 인지 가른다.

    Returns:
        (reason, missing) - reason 은 REASON_SCHEMA / REASON_UNKNOWN, missing 은
        스키마 거부에서 pydantic 이 지목한 필드 이름들. 거부가 아니면 None.
    """
    if _UNKNOWN.match(text):
        return REASON_UNKNOWN, []
    header = _SCHEMA.search(text)
    if header is None:
        return None
    # pydantic 은 헤더 아래에 필드 이름 한 줄, 들여쓴 설명 한 줄을 번갈아 낸다.
    missing = []
    for line in text[header.end():].splitlines():
        if not line.strip() or line[0].isspace() or line.startswith(_PYDANTIC_FOOTER):
            continue
        missing.append(line.strip())
    return REASON_SCHEMA, missing


def _error_text(result: Any) -> str | None:
    """CallToolResult(모델 또는 dict)가 오류면 그 텍스트를, 아니면 None."""
    if result is None:
        return None
    if isinstance(result, dict):
        is_error = result.get("isError") or result.get("is_error")
        content = result.get("content") or []
    else:
        is_error = getattr(result, "is_error", None) or getattr(result, "isError", None)
        content = getattr(result, "content", None) or []
    if not is_error:
        return None
    parts = []
    for item in content:
        text = item.get("text") if isinstance(item, dict) else getattr(item, "text", None)
        if text:
            parts.append(str(text))
    return "\n".join(parts)


class ToolCallObserver:
    """`tools/call` 중 거부된 것을 `rejected` 이벤트로 남긴다.

    성공·실패는 어댑터가 이미 남기므로 여기서는 건드리지 않는다. 등록된 툴이면
    그 팩의 로거로, 모르는 이름이면 adapter 로거로 남겨 통계가 팩별로 모인다.
    """

    def __init__(self, registry: ToolRegistry) -> None:
        self._registry = registry

    async def __call__(self, ctx: Any, call_next: Callable[[Any], Awaitable[Any]]) -> Any:
        if getattr(ctx, "method", None) != "tools/call":
            return await call_next(ctx)
        params = getattr(ctx, "params", None) or {}
        name = params.get("name") if isinstance(params, dict) else None
        arguments = params.get("arguments") if isinstance(params, dict) else None
        sent = sorted(arguments) if isinstance(arguments, dict) else []
        try:
            result = await call_next(ctx)
        except Exception as exc:
            # 요청 자체가 깨진 경우(params 검증 실패). SDK 가 MCPError 로 올린다.
            self._record(name, sent, REASON_SCHEMA, [], str(exc))
            raise
        text = _error_text(result)
        if text is not None:
            verdict = classify(text)
            if verdict is not None:
                reason, missing = verdict
                self._record(name, sent, reason, missing, text)
        return result

    def _record(self, name: str | None, sent: list[str], reason: str, missing: list[str], text: str) -> None:
        spec = self._registry.get(name) if name else None
        logger = get_tool_logger(spec.package) if spec is not None else _log
        logger.warning(
            "rejected %s", name or "?",
            extra=fields(
                event="rejected", tool=name or "?", reason=reason, args=sent, missing=missing,
                detail=text.splitlines()[0][:200] if text else "",
            ),
        )
