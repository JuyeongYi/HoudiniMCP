"""툴 팩 등록과 올리기·내리기.

툴 팩의 pythonrc.py 는 register_pack 만 부르면 된다. 팩마다 같은 try/except 와 로깅을
반복하지 않도록 여기 모았다.

    # houdini_mcp_sop/python3.13libs/pythonrc.py
    PACKAGE = "houdini_mcp_sop"
    try:
        from houdini_mcp.pack import register_pack
    except Exception:
        ...
    else:
        register_pack(PACKAGE)

**등록은 엔트리만 남긴다.** 팩의 키(houdini_mcp_sop -> sop), 설명(__init__ docstring 첫
문단), 툴 이름과 요약(소스를 import 없이 ast 로 읽은 것)을 기록하고 툴은 올리지 않는다.
모델은 get_entries 로 무엇이 있는지 보고 load_package 로 필요한 팩만 올린다. 툴이 한꺼번에
수백 개 떠서 컨텍스트를 먹고 비슷한 이름끼리 헷갈리는 것을 막기 위해서다.

시작할 때 올라가는 것:
  - ALWAYS_LOADED(base) - 어떤 작업에도 쓰이는 토대. 내릴 수 없고 상한에 세지 않는다.
  - HOUDINI_MCP_PRELOAD 에 쉼표로 적은 팩(houdini_mcp_ 접두사 생략 가능). 상한 안에서.

동시에 올릴 수 있는 팩 수는 HOUDINI_MCP_MAX_PACKAGES(기본 3, 상시 로드 제외)다. 넘으면
load_package 가 거절하고 무엇을 내릴지 알려 준다.

모듈 import 는 모듈 단위로 격리한다. 팩의 모듈 하나가 깨져도 나머지 툴은 올라간다.
어느 모듈이 왜 실패했는지는 그 팩의 로거와 엔트리의 failed 에 남는다.

팩의 __init__.py 는 툴 모듈을 이렇게 선언한다.

    TOOL_MODULES = ("info", "edit")

선언하지 않으면 패키지를 통째로 import 한다(모듈 격리 없음, 툴 목록은 import 뒤에 안다).
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import os
from pathlib import Path
from typing import Any, Sequence

from . import docstrings
from .logs import get_tool_logger
from .registry import PackRecord, get_pack, get_registry, pack_records, record_pack

PACK_PREFIX = "houdini_mcp_"
ALWAYS_LOADED = ("houdini_mcp_base",)
PRELOAD_ENV = "HOUDINI_MCP_PRELOAD"
MAX_ENV = "HOUDINI_MCP_MAX_PACKAGES"
DEFAULT_MAX = 3

MODULES_ATTR = "TOOL_MODULES"


def short_key(package: str) -> str:
    return package[len(PACK_PREFIX):] if package.startswith(PACK_PREFIX) else package


def max_packages() -> int:
    raw = os.environ.get(MAX_ENV, "").strip()
    try:
        value = int(raw) if raw else DEFAULT_MAX
    except ValueError:
        value = DEFAULT_MAX
    return max(value, 0)


def _preload() -> set[str]:
    raw = os.environ.get(PRELOAD_ENV, "")
    return {item.strip() for item in raw.split(",") if item.strip()}


def loaded_optional() -> list[PackRecord]:
    """상한에 세는(상시 로드가 아닌) 올라간 팩."""
    return [r for r in pack_records() if r.loaded and not r.always]


def register_pack(
    package: str, modules: Sequence[str] | None = None, *, load: bool | None = None
) -> list[str]:
    """팩을 엔트리로 등록하고, 정책상 시작할 때 올릴 팩이면 올린다. 올라간 툴 이름을 돌려준다.

    무엇이 실패하든 예외를 밖으로 내보내지 않는다. 툴 팩 하나 때문에 Houdini 기동이
    막히거나 다른 팩이 등록되지 못하는 일이 없어야 한다.

    Args:
        package: 팩의 Python 패키지 이름.
        modules: 올릴 모듈 이름들. 생략하면 팩의 TOOL_MODULES 를 읽는다.
        load: None 이면 정책(상시 로드·HOUDINI_MCP_PRELOAD)을 따른다. True 면 상한과
            무관하게 바로 올린다(테스트·핫 리로드용). False 면 엔트리만 남긴다.
    """
    log = get_tool_logger(package)
    previous = get_pack(package)
    record = PackRecord(package, key=short_key(package), always=package in ALWAYS_LOADED)
    record_pack(record)

    targets = _resolve_modules(package, modules, log, record)
    if targets is None:
        return []
    record.targets = targets
    record.modules = [target.rsplit(".", 1)[-1] for target in targets]
    record.tools = _static_index(targets)

    if load is None:
        # 핫 리로드로 다시 등록돼도 올라가 있던 팩은 올라간 채로 둔다.
        wanted = record.always or bool(previous and previous.loaded) or (
            package in _preload() or record.key in _preload()
        )
        if wanted and not record.always and not (previous and previous.loaded):
            if len(loaded_optional()) >= max_packages():
                log.warning("%s 상한(%d)에 걸려 미리 올리지 않습니다: %s", MAX_ENV, max_packages(), package)
                wanted = False
        load = wanted
    if not load:
        log.info("엔트리 등록(툴은 load_package 때 올린다): %s, 툴 %d개", package, len(record.tools))
        return []
    return _import_and_register(record, log)


def _import_and_register(record: PackRecord, log: Any) -> list[str]:
    registry = get_registry()
    with registry.batch():
        if record.imported and record.cached:
            # 내렸다 다시 올린다. 모듈은 이미 import 돼 있으므로 빼 둔 스펙을 되돌린다.
            for spec in record.cached:
                registry.register(spec, replace=True)
            record.cached = []
        else:
            for target in record.targets:
                try:
                    module = importlib.import_module(target)
                    if record.imported:
                        importlib.reload(module)
                except Exception as exc:
                    log.exception("모듈을 읽지 못했습니다: %s", target)
                    record.failed.append(
                        {"module": target.rsplit(".", 1)[-1], "error": f"{type(exc).__name__}: {exc}"}
                    )
            record.imported = True
    record.loaded = True
    names = [spec.name for spec in registry.all() if spec.package == record.pack]
    if not record.tools and names:
        # TOOL_MODULES 를 선언하지 않은 팩은 import 뒤에야 툴 목록을 안다.
        record.tools = [{"name": spec.name, "summary": spec.summary} for spec in registry.all()
                        if spec.package == record.pack]
    if names:
        log.info("툴 %d개 올림: %s", len(names), ", ".join(names))
    elif not record.failed:
        log.warning("올라간 툴이 없습니다. @tool 데코레이터를 붙였는지 확인하세요.")
    return names


def load(name: str) -> dict[str, Any]:
    """팩을 올린다. 이미 올라가 있으면 그대로 둔다. 상한을 넘으면 ValueError."""
    record = _require(name)
    log = get_tool_logger(record.pack)
    if record.loaded:
        return _load_result(record, already=True)
    others = loaded_optional()
    if not record.always and len(others) >= max_packages():
        keys = ", ".join(r.key for r in others)
        raise ValueError(
            f"Cannot load {record.key!r}: {len(others)} packages are loaded and the limit is "
            f"{max_packages()} ({MAX_ENV}). Loaded: {keys}. Call unload_package with one you no "
            f"longer need, then load {record.key!r} again."
        )
    _import_and_register(record, log)
    return _load_result(record, already=False)


def unload(name: str) -> dict[str, Any]:
    """팩을 내린다. 툴을 레지스트리에서 빼고 다시 올릴 수 있게 보관한다."""
    record = _require(name)
    if record.always:
        raise ValueError(
            f"{record.key!r} is always loaded and cannot be unloaded. "
            f"Unload one of: {', '.join(r.key for r in loaded_optional()) or '(none loaded)'}."
        )
    if not record.loaded:
        return {"package": record.key, "unloaded": [], "note": "Already unloaded."}
    registry = get_registry()
    specs = [spec for spec in registry.all() if spec.package == record.pack]
    with registry.batch():
        for spec in specs:
            registry.unregister(spec.name)
    record.cached = specs
    record.loaded = False
    get_tool_logger(record.pack).info("툴 %d개 내림", len(specs))
    return {
        "package": record.key,
        "unloaded": [spec.name for spec in specs],
        "loaded_packages": [r.key for r in loaded_optional()],
        "slots_left": max_packages() - len(loaded_optional()),
    }


def _load_result(record: PackRecord, already: bool) -> dict[str, Any]:
    registry = get_registry()
    tools = [
        {"name": spec.name, "summary": spec.summary}
        for spec in registry.all() if spec.package == record.pack
    ]
    result: dict[str, Any] = {
        "package": record.key,
        "already_loaded": already,
        "tools": tools,
        "loaded_packages": [r.key for r in loaded_optional()],
        "slots_left": max_packages() - len(loaded_optional()),
    }
    if record.failed:
        result["failed"] = [dict(item) for item in record.failed]
    if not already:
        result["note"] = (
            "The tool list changed. If these tools do not appear in your tool list yet, "
            "the client did not refresh it - reconnect the MCP server."
        )
    return result


def _require(name: str) -> PackRecord:
    record = get_pack(name) or get_pack(PACK_PREFIX + name)
    if record is None:
        import difflib

        keys = [r.key for r in pack_records()]
        close = difflib.get_close_matches(name, keys, n=3)
        raise ValueError(
            f"Unknown package: {name!r}."
            + (f" Did you mean: {', '.join(close)}?" if close else "")
            + f" Packages: {', '.join(keys)}. Call get_entries for descriptions."
        )
    return record


def _resolve_modules(
    package: str, modules: Sequence[str] | None, log, record: PackRecord
) -> list[str] | None:
    """올릴 모듈 경로들을 정한다. 팩의 __init__ 만 import 한다. 팩을 못 읽으면 None."""
    try:
        pkg = importlib.import_module(package)
    except Exception as exc:
        log.exception("팩을 읽지 못했습니다: %s", package)
        record.failed.append({"module": "__init__", "error": f"{type(exc).__name__}: {exc}"})
        return None
    record.doc = docstrings.summary(pkg.__doc__ or "")

    if modules is not None:
        return [f"{package}.{name}" for name in modules]

    declared = getattr(pkg, MODULES_ATTR, None)
    if not declared:
        # 모듈을 선언하지 않은 팩은 __init__.py 가 알아서 다 끌어온 것으로 본다.
        return []
    return [f"{package}.{name}" for name in declared]


def _static_index(targets: Sequence[str]) -> list[dict[str, str]]:
    """모듈 소스를 import 없이 읽어 @tool 함수의 이름과 docstring 요약을 모은다."""
    tools: list[dict[str, str]] = []
    for target in targets:
        try:
            spec = importlib.util.find_spec(target)
        except Exception:  # noqa: BLE001 - 목록을 못 만들어도 등록은 된다
            continue
        if spec is None or not spec.origin:
            continue
        try:
            tree = ast.parse(Path(spec.origin).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        for node in tree.body:
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            name = _tool_name(node)
            if name:
                tools.append({"name": name, "summary": docstrings.summary(ast.get_docstring(node) or "")})
    return tools


def _tool_name(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """@tool() / @tool(name="x") 로 꾸민 함수면 등록될 이름."""
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        label = target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)
        if label != "tool":
            continue
        if isinstance(dec, ast.Call):
            for kw in dec.keywords:
                if kw.arg == "name" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                    return kw.value.value
            if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
                return dec.args[0].value
        return node.name
    return None
