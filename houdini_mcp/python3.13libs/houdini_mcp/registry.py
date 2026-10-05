"""MCP 툴 레지스트리.

이 모듈은 `hou` 에도 `mcp` 에도 의존하지 않는 순수 파이썬이다. 덕분에 Houdini
없이 단위 테스트할 수 있고, 툴 패키지가 서버의 구현 세부를 몰라도 된다.

툴 패키지는 pythonrc.py 에서 여기에 등록만 하고, 서버 패키지는 uiready.py 에서
등록된 것을 읽어 MCP 툴로 노출한다. 두 단계 사이의 경계는 Houdini 가 보장하므로
(tests/package_order 참고) 패키지들의 로드 순서를 신경 쓸 필요가 없다.

조회 API: `pack_status()` 는 팩 엔트리(키·설명·로드 여부·툴·로드 실패)를, `tool_schema(name)`
은 툴 하나의 전체 description 과 inputSchema 를 준다. 코어 툴(entries.py 의 get_entries /
describe_tool)이 이것을 읽는다. tool_schema 만 입력 스키마를 만들려고 pydantic/SDK 를
함수 안에서 읽는다(schema.py).
"""

from __future__ import annotations

import contextlib
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator

from . import docstrings, policy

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

    writes: bool = False
    """Undo 로 되돌릴 수 없는 부작용이 있는 툴인지 - 파일 쓰기, 프로세스, 씬 열기·저장, 세션 상태.
    읽기 전용 세션(HOUDINI_MCP_READ_ONLY)에서 undoable 툴과 함께 빠진다."""

    def __post_init__(self) -> None:
        if not self.name:
            raise ValueError("Tool name must not be empty.")
        if self.affinity not in (AFFINITY_MAIN, AFFINITY_ANY):
            raise ValueError(
                f"affinity must be {AFFINITY_MAIN!r} or {AFFINITY_ANY!r}: "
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
        self._batch_depth = 0
        self._batch_dirty = False

    # ---- 등록 --------------------------------------------------------

    def register(self, spec: ToolSpec, *, replace: bool = False) -> None:
        if spec.name in self._tools and not replace:
            raise ValueError(
                f"Tool already registered: {spec.name!r}. "
                f"Pass replace=True to replace it intentionally."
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

    @contextlib.contextmanager
    def batch(self) -> Iterator[None]:
        """안에서 일어난 등록·해제를 모아 끝날 때 알림을 한 번만 보낸다.

        팩 하나를 올리거나 내리면 툴 수십 개가 바뀐다. 툴마다 알리면 서버 동기화와
        클라이언트 목록 변경 알림이 그만큼 반복된다.
        """
        self._batch_depth += 1
        try:
            yield
        finally:
            self._batch_depth -= 1
            if self._batch_depth == 0 and self._batch_dirty:
                self._batch_dirty = False
                self._notify()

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
        if self._batch_depth:
            self._batch_dirty = True
            return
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
    writes: bool = False,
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
        writes: Undo 로 되돌릴 수 없는 부작용이 있다(파일 쓰기, 프로세스, 씬 열기·저장,
            세션 상태). 씬만 바꾸는 툴은 `@undoable` 로 충분하다. 읽기 전용 세션에서 빠진다.
    """

    def decorate(fn: Callable[..., Any]) -> Callable[..., Any]:
        parsed = docstrings.parse(fn.__doc__)
        spec = ToolSpec(
            name=name or fn.__name__,
            fn=fn,
            description=description if description is not None else parsed.description,
            affinity=affinity,
            title=title,
            package=infer_package(fn),
            summary=parsed.summary,
            arg_docs=dict(parsed.args),
            undoable=is_undoable(fn),
            writes=writes,
        )
        # 정책으로 막힌 툴은 등록하지 않는다. 왜 없는지는 describe_tool·get_entries 가 알려 준다.
        reason = policy.tool_block_reason(
            spec.name, package=spec.package, undoable=spec.undoable, writes=spec.writes
        )
        if reason is not None:
            _BLOCKED[spec.name] = {"package": spec.package, "reason": reason}
            get_registry().unregister(spec.name)  # 핫 리로드로 막히게 된 경우
            return fn
        _BLOCKED.pop(spec.name, None)
        get_registry().register(spec, replace=replace)
        return fn

    return decorate


_BLOCKED: dict[str, dict[str, str]] = {}
"""정책으로 등록하지 않은 툴: 이름 -> {"package", "reason"}."""


def blocked_tools() -> dict[str, dict[str, str]]:
    return {name: dict(info) for name, info in _BLOCKED.items()}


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


# ---- 팩 엔트리 (houdini_mcp.entries 의 get_entries / load_package 가 읽는다) ----------


@dataclass
class PackRecord:
    """register_pack 이 남기는 팩 하나의 엔트리.

    팩은 등록될 때 툴을 바로 올리지 않는다. 키·설명·툴 목록(소스를 정적으로 읽은 것)만
    엔트리로 남기고, load_package 가 부를 때 모듈을 import 해 툴을 올린다. 상시 로드 팩
    (base)과 HOUDINI_MCP_PRELOAD 에 적은 팩만 시작할 때 올라간다.
    """

    pack: str
    key: str = ""
    """짧은 이름. houdini_mcp_sop -> sop. load_package 가 받는 값."""

    modules: list[str] = field(default_factory=list)
    failed: list[dict[str, str]] = field(default_factory=list)
    """[{"module": 짧은 모듈 이름, "error": "예외클래스: 메시지"}]"""

    doc: str = ""
    """팩 __init__.py 의 docstring 첫 문단."""

    tools: list[dict[str, str]] = field(default_factory=list)
    """[{"name", "summary"}] - import 없이 소스에서 읽은 툴 목록. 올리기 전에도 무엇이 있는지 보인다."""

    always: bool = False
    """상시 로드 팩(내릴 수 없다)."""

    loaded: bool = False
    targets: list[str] = field(default_factory=list, repr=False)
    """import 할 모듈 경로들."""

    imported: bool = False
    """모듈을 한 번이라도 import 했는지. 내렸다 다시 올릴 때는 cached 를 다시 등록한다."""

    cached: list[ToolSpec] = field(default_factory=list, repr=False)
    """내릴 때 레지스트리에서 뺀 툴. 다시 올릴 때 import 없이 되돌린다."""

    disabled: str = ""
    """HOUDINI_MCP_DISABLE_PACKAGES 로 거부된 이유. 비어 있으면 올릴 수 있다."""

    preload: str = ""
    """HOUDINI_MCP_PRELOAD 에서 이 팩에 맞은 패턴. pack.apply_preload 가 이름 순으로 올린다."""


_PACKS: dict[str, PackRecord] = {}


def record_pack(record: PackRecord) -> None:
    """register_pack 이 부른다. 같은 팩을 다시 등록하면(핫 리로드) 덮어쓴다."""
    _PACKS[record.pack] = record


def get_pack(name: str) -> PackRecord | None:
    """팩 이름이나 키로 엔트리를 찾는다. houdini_mcp_sop 과 sop 을 모두 받는다."""
    if name in _PACKS:
        return _PACKS[name]
    for record in _PACKS.values():
        if record.key == name:
            return record
    return None


def pack_records() -> list[PackRecord]:
    return [_PACKS[name] for name in sorted(_PACKS)]


def pack_status() -> list[dict[str, Any]]:
    """팩별 상태. 이름 순.

    register_pack 을 거친 팩과, 거치지 않았어도 툴이 등록된 패키지(코어 등)를 모두 낸다.
    `tools` 는 올라가 있으면 지금 레지스트리의 것, 아니면 소스에서 읽은 목록이다.
    """
    live: dict[str, list[str]] = {}
    for spec in get_registry().all():
        live.setdefault(spec.package, []).append(spec.name)
    blocked: dict[str, set[str]] = {}
    for name, info in _BLOCKED.items():
        blocked.setdefault(info["package"], set()).add(name)
    out = []
    for pack in sorted(set(_PACKS) | set(live)):
        record = _PACKS.get(pack)
        if record is None:
            # 엔트리 없이 툴만 있는 것은 코어(houdini_mcp)다. 늘 떠 있다.
            record = PackRecord(pack, key=pack, always=True, loaded=True)
        disabled_tools = set(blocked.get(pack, ()))
        if pack in live:
            tools = sorted(live[pack])
        else:
            # 아직 import 하지 않은 팩은 소스에서 읽은 목록에 같은 정책을 적용해 본다.
            tools = []
            for entry in record.tools:
                reason = policy.tool_block_reason(
                    entry["name"], package=pack,
                    undoable=bool(entry.get("undoable")), writes=bool(entry.get("writes")),
                )
                if reason:
                    disabled_tools.add(entry["name"])
                else:
                    tools.append(entry["name"])
            tools.sort()
        out.append(
            {
                "pack": pack,
                "key": record.key or pack,
                "summary": record.doc,
                "loaded": pack in live or record.loaded,
                "always": record.always,
                "modules": list(record.modules),
                "tools": tools,
                "failed": [dict(item) for item in record.failed],
                "disabled": record.disabled or None,
                "disabled_tools": sorted(disabled_tools),
            }
        )
    return out


def tool_schema(name: str) -> dict[str, Any]:
    """툴 하나의 전체 설명과 입력 스키마. MCP tools/list 가 주는 것과 같다.

    Raises:
        KeyError: 등록되지 않은 이름. 메시지에 비슷한 이름을 싣는다.
    """
    spec = get_registry().get(name)
    if spec is None and name in _BLOCKED:
        raise KeyError(f"Tool {name!r} is disabled in this session: {_BLOCKED[name]['reason']}.")
    if spec is None:
        import difflib

        close = difflib.get_close_matches(name, get_registry().names(), n=5)
        hint = f" Similar names: {', '.join(close)}." if close else ""
        owner = next(
            (r for r in _PACKS.values() if any(t["name"] == name for t in r.tools)), None
        )
        if owner is not None and not owner.loaded:
            raise KeyError(
                f"Tool {name!r} belongs to package {owner.key!r}, which is not loaded. "
                f"Call load_package({owner.key!r}) first."
            )
        raise KeyError(
            f"Unknown tool: {name!r}.{hint} Call get_entries to see every package and its tools."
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
        "writes": spec.writes,
        "affinity": spec.affinity,
    }
