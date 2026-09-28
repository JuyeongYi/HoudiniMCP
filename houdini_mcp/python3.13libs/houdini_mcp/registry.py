"""MCP 툴 레지스트리.

이 모듈은 `hou` 에도 `mcp` 에도 의존하지 않는 순수 파이썬이다. 덕분에 Houdini
없이 단위 테스트할 수 있고, 툴 패키지가 서버의 구현 세부를 몰라도 된다.

툴 패키지는 pythonrc.py 에서 여기에 등록만 하고, 서버 패키지는 uiready.py 에서
등록된 것을 읽어 MCP 툴로 노출한다. 두 단계 사이의 경계는 Houdini 가 보장하므로
(tests/package_order 참고) 패키지들의 로드 순서를 신경 쓸 필요가 없다.

조회 API: `pack_status()` 는 팩별 모듈·툴·로드 실패를, `tool_schema(name)` 은 툴 하나의
전체 description 과 inputSchema 를 준다. base 의 list_packs / describe_tool 툴이 이것을
읽는다(코어는 툴을 갖지 않는다). tool_schema 만 입력 스키마를 만들려고 pydantic/SDK 를
함수 안에서 읽는다(schema.py).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from . import docstrings

Affinity = str
"""툴이 어느 스레드에서 실행돼야 하는지.

"main" - Houdini 메인 스레드에서 실행해야 한다. `hou` 를 건드리면 전부 이쪽이다.
"any"  - 아무 스레드에서나 안전하다. 순수 계산이나 파일 I/O 정도.
"""

AFFINITY_MAIN: Affinity = "main"
AFFINITY_ANY: Affinity = "any"


@dataclass(frozen=True)
class ToolSpec:
    """등록된 툴 하나."""

    name: str
    fn: Callable[..., Any]
    description: str = ""
    affinity: Affinity = AFFINITY_MAIN
    title: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)

    package: str = ""
    """이 툴이 어느 툴 팩에서 왔는지. 로그를 팩별로 가르는 데 쓴다.

    데코레이터가 함수의 __module__ 최상위 이름으로 자동으로 채운다.
    """

    summary: str = ""
    """docstring 첫 문단. README 와 팩 목록 같은 짧은 표시용이다."""

    arg_docs: dict[str, str] = field(default_factory=dict)
    """인자 이름 -> docstring Args 절의 설명. adapter 가 inputSchema 에 싣는다."""

    undoable: bool = False
    """`@undoable` 로 감싼 툴인지(씬을 바꾸고, 호출 하나가 Undo 하나다)."""

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("툴 이름이 비어 있습니다.")
        if self.affinity not in (AFFINITY_MAIN, AFFINITY_ANY):
            raise ValueError(
                f"affinity 는 {AFFINITY_MAIN!r} 또는 {AFFINITY_ANY!r} 여야 합니다: "
                f"{self.affinity!r}"
            )


Listener = Callable[[], None]


class ToolRegistry:
    """툴 등록소. 변경을 구독할 수 있다.

    서버가 이미 떠 있는 뒤에 툴이 추가돼도 구독자가 반영할 수 있게 한다.
    로드 순서에 기대지 않기 위한 장치다.
    """

    def __init__(self) -> None:
        self._tools: dict[str, ToolSpec] = {}
        self._listeners: list[Listener] = []

    # ---- 등록 --------------------------------------------------------

    def register(self, spec: ToolSpec, *, replace: bool = False) -> None:
        if spec.name in self._tools and not replace:
            raise ValueError(
                f"이미 등록된 툴입니다: {spec.name!r}. "
                f"의도한 교체라면 replace=True 를 쓰세요."
            )
        self._tools[spec.name] = spec
        self._notify()

    def unregister(self, name: str) -> bool:
        """등록을 해제한다. 실제로 지워졌으면 True."""
        if self._tools.pop(name, None) is None:
            return False
        self._notify()
        return True

    # ---- 조회 --------------------------------------------------------

    def get(self, name: str) -> ToolSpec | None:
        return self._tools.get(name)

    def all(self) -> list[ToolSpec]:
        """등록된 툴을 이름 순으로. 반환 리스트는 스냅샷이다."""
        return [self._tools[name] for name in sorted(self._tools)]

    def names(self) -> list[str]:
        return sorted(self._tools)

    def __len__(self) -> int:
        return len(self._tools)

    def __contains__(self, name: object) -> bool:
        return name in self._tools

    def __iter__(self) -> Iterator[ToolSpec]:
        return iter(self.all())

    # ---- 변경 구독 ---------------------------------------------------

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """변경 알림을 구독한다. 구독 해제 함수를 돌려준다."""
        self._listeners.append(listener)

        def unsubscribe() -> None:
            try:
                self._listeners.remove(listener)
            except ValueError:
                pass

        return unsubscribe

    def _notify(self) -> None:
        # 구독자 하나가 실패해도 나머지는 알림을 받아야 한다.
        for listener in list(self._listeners):
            try:
                listener()
            except Exception:  # noqa: BLE001 - 구독자 오류가 등록을 깨면 안 된다
                import traceback

                traceback.print_exc()


_REGISTRY = ToolRegistry()


def get_registry() -> ToolRegistry:
    """프로세스 전역 레지스트리."""
    return _REGISTRY


def tool(
    name: str | None = None,
    *,
    description: str | None = None,
    affinity: Affinity = AFFINITY_MAIN,
    title: str | None = None,
    replace: bool = False,
) -> Callable[[Callable[..., Any]], Callable[..., Any]]:
    """함수를 툴로 등록하는 데코레이터.

    이름은 기본적으로 함수 이름이다. docstring 은 docstrings.parse 로 나눠서
    **Args 절을 뺀 전체**가 MCP 툴 description 이 되고, Args 절의 인자별 설명은
    inputSchema 의 각 인자 description 이 된다(adapter 가 싣는다). 첫 문단은
    한 줄 요약으로 README 와 팩 목록에 쓰이므로 짧게 유지한다.

        from houdini_mcp.registry import tool

        @tool()
        def scene_path() -> str:
            "현재 씬 경로를 돌려준다."
            import hou
            return hou.hipFile.path()

    `hou` 를 건드리는 툴은 affinity 를 건드리지 마라 - 기본값이 "main" 이라
    서버가 알아서 메인 스레드로 넘긴다.

    Args:
        name: 툴 이름. 생략하면 함수 이름.
        description: docstring 대신 쓸 설명. 거의 쓸 일이 없다 - docstring 을 고친다.
        affinity: "main"(기본) 또는 "any".
        title: 사람이 읽는 제목. 생략 가능.
        replace: 같은 이름이 이미 있으면 교체한다(핫 리로드용).
    """

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        parsed = docstrings.parse(fn.__doc__)
        get_registry().register(
            ToolSpec(
                name=name or fn.__name__,
                fn=fn,
                description=description if description is not None else parsed.description,
                affinity=affinity,
                title=title,
                package=infer_package(fn),
                summary=parsed.summary,
                arg_docs=dict(parsed.args),
                undoable=is_undoable(fn),
            ),
            replace=replace,
        )
        return fn

    return decorate


UNDO_MARKER = "__houdini_mcp_undo__"
"""`undo.undoable` 이 감싼 함수에 남기는 표식(값은 Undo 레이블)."""


def is_undoable(fn: Callable[..., Any]) -> bool:
    return getattr(fn, UNDO_MARKER, None) is not None


def infer_package(fn: Callable[..., Any]) -> str:
    """함수가 속한 툴 팩 이름을 추론한다.

    `houdini_mcp_tools_demo.scene` 같은 모듈 이름에서 최상위 `houdini_mcp_tools_demo`
    를 뽑는다. 로그를 툴 팩별로 가를 때 쓴다.
    """
    module = getattr(fn, "__module__", "") or ""
    return module.split(".", 1)[0] if module else "unknown"


# ---- 팩 상태 조회 (base 의 list_packs / describe_tool 이 읽는다) ---------------


@dataclass
class PackRecord:
    """register_pack 이 남기는 팩 하나의 등록 결과."""

    pack: str
    modules: list[str] = field(default_factory=list)
    failed: list[dict[str, str]] = field(default_factory=list)
    """[{"module": 짧은 모듈 이름, "error": "예외클래스: 메시지"}]"""

    enabled: bool = True
    """HOUDINI_MCP_PACKS 로 걸러져 등록하지 않았으면 False."""

    doc: str = ""
    """팩 __init__.py 의 docstring 첫 문단."""


_PACKS: dict[str, PackRecord] = {}


def record_pack(record: PackRecord) -> None:
    """register_pack 이 부른다. 같은 팩을 다시 등록하면(핫 리로드) 덮어쓴다."""
    _PACKS[record.pack] = record


def pack_status() -> list[dict[str, Any]]:
    """팩별 등록 상태. 이름 순.

    register_pack 을 거친 팩과, 거치지 않았어도 툴이 등록된 패키지를 모두 낸다.
    `tools` 는 지금 레지스트리에 있는 것을 읽으므로 핫 리로드 뒤에도 맞다.

    Returns:
        [{"pack", "modules", "tools", "failed", "enabled", "summary"}]
        앞의 넷은 base 와 맞춘 계약이다. 뒤의 둘은 덧붙인 정보다.
    """
    tools: dict[str, list[str]] = {}
    for spec in get_registry().all():
        tools.setdefault(spec.package, []).append(spec.name)
    names = sorted(set(_PACKS) | set(tools))
    out = []
    for pack in names:
        record = _PACKS.get(pack) or PackRecord(pack)
        out.append(
            {
                "pack": pack,
                "modules": list(record.modules),
                "tools": sorted(tools.get(pack, [])),
                "failed": [dict(item) for item in record.failed],
                "enabled": record.enabled,
                "summary": record.doc,
            }
        )
    return out


def tool_schema(name: str) -> dict[str, Any]:
    """툴 하나의 전체 설명과 입력 스키마. MCP tools/list 가 주는 것과 같다.

    Raises:
        KeyError: 등록되지 않은 이름. 메시지에 비슷한 이름을 싣는다.
    """
    spec = get_registry().get(name)
    if spec is None:
        import difflib

        close = difflib.get_close_matches(name, get_registry().names(), n=5)
        hint = f" 비슷한 이름: {', '.join(close)}" if close else ""
        raise KeyError(
            f"등록되지 않은 툴입니다: {name!r}.{hint} "
            f"팩이 로드되지 않았을 수 있으니 list_packs 로 확인하세요."
        )
    # schema 는 pydantic/mcp 를 쓰므로 여기서만 읽는다. 이 모듈은 순수 파이썬으로 남긴다.
    from .schema import input_schema

    return {
        "name": spec.name,
        "description": spec.description,
        "input_schema": input_schema(spec),
        "pack": spec.package,
        "summary": spec.summary,
        "undoable": spec.undoable,
        "affinity": spec.affinity,
    }
