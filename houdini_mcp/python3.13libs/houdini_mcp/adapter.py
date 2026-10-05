"""레지스트리의 ToolSpec 을 MCP 툴로 바꿔 서버에 붙인다.

UE 의 FToolsetRegistryToolAdapter 와 같은 자리다. 레지스트리는 MCP 를 모르고,
MCP 서버는 개별 툴을 모른다. 둘을 아는 것은 이 모듈뿐이다.
"""

from __future__ import annotations

import functools
import json
import time
from typing import Any, Callable

from .envflag import env_flag
from .logs import ENABLED, LOG_VALUES, fields, get_logger, get_tool_logger
from .mainthread import run_in_main_thread
from .registry import AFFINITY_MAIN, ToolRegistry, ToolSpec
from .schema import attach as attach_arg_docs

_log = get_logger("adapter")

ACTIVITY_ENV = "HOUDINI_MCP_SHOW_ACTIVITY"
SHOW_ACTIVITY = env_flag(ACTIVITY_ENV)
"""켜져 있으면 메인 스레드 툴이 끝날 때마다 Houdini 상태바에 무엇을 했는지 띄운다.

사용자가 보고 있는 씬을 모델이 바꾸는 중이라는 것을 알리기 위해서다. 툴이 도는 동안은
메인 스레드가 붙잡혀 UI 가 다시 그려지지 않으므로, 끝난 뒤의 한 줄만 보인다.
"""

VALUE_CHARS = 200
"""HOUDINI_MCP_LOG_VALUES 로 남기는 인자 값 하나의 최대 길이."""


def bind(spec: ToolSpec) -> Callable[..., Any]:
    """ToolSpec 을 MCP 가 호출할 함수로 감싼다.

    `hou` 를 만지는 툴(affinity "main")은 메인 스레드로 넘기고, 로깅이 켜져 있으면
    호출을 기록하고, 예외는 ToolError 로 바꿔 메시지가 모델에 닿게 한다.
    functools.wraps 로 원래 시그니처를 보존한다 - MCPServer 가 그것으로 입력 스키마를 만든다.
    그 위에 docstring Args 절의 인자 설명을 실은 `__signature__` 를 건다(schema.py).
    """
    fn = spec.fn
    if spec.affinity == AFFINITY_MAIN:
        body = _with_activity(spec) if SHOW_ACTIVITY else spec.fn
        fn = functools.wraps(spec.fn)(functools.partial(run_in_main_thread, body))
    call = logged(spec, fn)

    @functools.wraps(spec.fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return call(*args, **kwargs)
        except Exception as exc:
            raise _as_tool_error(exc) from exc

    return attach_arg_docs(wrapper, spec)


def _with_activity(spec: ToolSpec) -> Callable[..., Any]:
    """메인 스레드에서 툴을 돌리고 상태바에 결과 한 줄을 띄운다. 상태바 실패는 무시한다."""
    fn = spec.fn

    def run(*args: Any, **kwargs: Any) -> Any:
        started = time.perf_counter()
        try:
            result = fn(*args, **kwargs)
        except Exception:
            _status(f"Houdini MCP: {spec.name} failed", warning=True)
            raise
        _status(f"Houdini MCP: {spec.name} ({_ms(started)} ms)")
        return result

    return functools.wraps(fn)(run)


def _status(message: str, warning: bool = False) -> None:
    try:
        import hou

        if hou.isUIAvailable():
            severity = hou.severityType.Warning if warning else hou.severityType.Message
            hou.ui.setStatusMessage(message, severity=severity)
    except Exception:  # noqa: BLE001 - 알림 실패가 툴 결과를 바꾸면 안 된다
        pass


def _brief(value: Any) -> Any:
    """로그에 남길 인자 값. 문자열과 JSON 은 앞부분만 남기고 원래 길이를 붙인다."""
    if isinstance(value, (bool, int, float)) or value is None:
        return value
    text = value if isinstance(value, str) else json.dumps(value, ensure_ascii=False, default=str)
    if len(text) <= VALUE_CHARS:
        return text
    return f"{text[:VALUE_CHARS]}... ({len(text)} chars)"


def _logged(spec: ToolSpec, fn: Callable[..., Any]) -> Callable[..., Any]:
    """call / done / failed 를 그 팩의 로거에 남긴다. scripts/tool_stats.py 가 이 필드를 집계한다.

    `call` 을 실행 전에 따로 남기는 이유: Houdini 가 잠기면 `done` 없는 마지막 `call` 이 범인이다.
    스키마 검증에서 거부된 호출은 여기까지 오지 않는다 - observe.py 가 잡는다.
    """
    logger = get_tool_logger(spec.package or "unknown")
    name = spec.name

    def wrapper(*args: Any, **kwargs: Any) -> Any:
        sent = sorted(kwargs)   # 기본은 인자 이름만. 값은 씬 경로·코드 조각이라 켰을 때만 남긴다
        extra: dict[str, Any] = {"event": "call", "tool": name, "args": sent}
        if LOG_VALUES:
            extra["values"] = {key: _brief(value) for key, value in kwargs.items()}
        logger.info("call %s", name, extra=fields(**extra))
        started = time.perf_counter()
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:
            logger.exception("failed %s", name, extra=fields(
                event="failed", tool=name, args=sent, elapsed_ms=_ms(started), error=type(exc).__name__))
            raise
        logger.info("done %s", name, extra=fields(event="done", tool=name, args=sent, elapsed_ms=_ms(started)))
        return result

    return wrapper


def _unlogged(spec: ToolSpec, fn: Callable[..., Any]) -> Callable[..., Any]:
    return fn


logged = _logged if ENABLED else _unlogged
"""import 때 한 번 고른다. 꺼져 있으면 툴 호출에 로깅 비용이 없다."""


def _ms(started: float) -> int:
    return int((time.perf_counter() - started) * 1000)


def _as_tool_error(exc: Exception) -> Exception:
    """예외를 ToolError 로 바꿔 메시지가 모델에 닿게 한다.

    MCP SDK 는 ToolError 만 메시지를 클라이언트에 실어 보낸다. 다른 예외는
    크래시로 보고 `Error executing tool <name>` 만 돌려주므로, 모델이 무엇이
    잘못됐는지 알 수 없어 스스로 고칠 기회를 잃는다.

    원본 예외와 스택은 (로깅이 켜져 있으면) 이미 로그에 ERROR 로 남아 있으므로
    진단 정보는 잃지 않는다.
    """
    try:
        from mcp.server.mcpserver.exceptions import ToolError
    except ImportError:
        # SDK 가 없으면 그대로 올린다. 단위 테스트 경로다.
        return exc
    if isinstance(exc, ToolError):
        return exc
    return ToolError(f"{type(exc).__name__}: {exc}")


class ToolSync:
    """레지스트리 내용을 MCP 서버에 반영하고, 이후 변경도 따라간다.

    서버가 뜨기 전에 등록된 툴은 첫 sync() 에서 붙고, 뜬 뒤에 등록된 툴은
    구독 콜백으로 붙는다. 덕분에 패키지 로드 순서를 신경 쓸 필요가 없다.
    """

    def __init__(
        self, server: Any, registry: ToolRegistry, on_change: Callable[[], None] | None = None
    ) -> None:
        self._server = server
        self._registry = registry
        self._on_change = on_change
        """툴이 붙거나 빠진 뒤 부른다. 서버가 클라이언트에 목록 변경을 알리는 데 쓴다."""
        self._bound: set[str] = set()
        self._unsubscribe: Callable[[], None] | None = None

    def sync(self) -> tuple[list[str], list[str]]:
        """레지스트리와 서버를 맞춘다. (추가된 이름, 제거된 이름)을 돌려준다."""
        current = {spec.name: spec for spec in self._registry.all()}

        removed = sorted(self._bound - set(current))
        for name in removed:
            try:
                self._server.remove_tool(name)
            except Exception:  # noqa: BLE001 - 이미 없으면 그만이다
                pass
            self._bound.discard(name)

        added = []
        for name in sorted(current):
            if name in self._bound:
                continue
            spec = current[name]
            self._server.add_tool(
                bind(spec),
                name=spec.name,
                title=spec.title,
                description=spec.description or None,
                meta=spec.meta or None,
            )
            self._bound.add(name)
            added.append(name)

        return added, removed

    def start(self) -> None:
        """첫 동기화를 하고 이후 변경을 구독한다."""
        if self._unsubscribe is None:
            self._unsubscribe = self._registry.subscribe(self._on_registry_changed)
        self.sync()

    def stop(self) -> None:
        if self._unsubscribe is not None:
            self._unsubscribe()
            self._unsubscribe = None

    def _on_registry_changed(self) -> None:
        added, removed = self.sync()
        if added or removed:
            _log.info(
                "툴 갱신 +%d -%d (추가: %s)", len(added), len(removed), ", ".join(added)
            )
            if self._on_change is not None:
                self._on_change()
