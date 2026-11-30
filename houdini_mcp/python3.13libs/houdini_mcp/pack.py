"""Tool pack registration, loading and unloading.

A tool pack's pythonrc.py only needs to call register_pack. The same try/except and logging
are gathered here so each pack does not repeat them.

    # houdini_mcp_sop/python3.13libs/pythonrc.py
    PACKAGE = "houdini_mcp_sop"
    try:
        from houdini_mcp.pack import register_pack
    except Exception:
        ...
    else:
        register_pack(PACKAGE)

**Registration leaves only an entry.** It records the pack key (houdini_mcp_sop -> sop), the description (first
paragraph of the __init__ docstring), and the tool names and summaries (source read with ast, without importing), and does not load the tools.
The model sees what exists with get_entries and loads only the packs it needs with load_package. This is to prevent hundreds of tools
from showing up at once, eating context and confusing similarly named ones.

What is loaded at startup:
  - ALWAYS_LOADED (base) - the foundation used by any work. It cannot be unloaded and is not counted toward the limit.
  - Packs matching a glob pattern in HOUDINI_MCP_PRELOAD (comma-separated, matched against both the full name and the short key).
    At the pythonrc stage they are only marked, and after all packs are registered (uiready) apply_preload loads them
    **in name order** within the limit. Registration order is Houdini's package order, so at that point it is not known how many will match.

Packs matching a pattern in HOUDINI_MCP_DISABLE_PACKAGES keep only their entry and cannot be loaded (denial takes
priority over preloading; always-loaded packs are the exception). The pattern rules are in policy.py.

The number of packs that can be loaded at once is HOUDINI_MCP_MAX_PACKAGES (default 3, excluding always-loaded). Beyond that,
load_package refuses and tells which to unload.

Module imports are isolated per module. Even if one module of a pack is broken, the remaining tools are loaded.
Which module failed and why is recorded in that pack's logger and in the entry's failed.

A pack's __init__.py declares its tool modules like this.

    TOOL_MODULES = ("info", "edit")

If it is not declared, the whole package is imported (no module isolation; the tool list is known only after the import).
"""

from __future__ import annotations

import ast
import importlib
import importlib.util
import os
from pathlib import Path
from typing import Any, Sequence

from . import docstrings, policy, skills
from .logs import get_logger, get_tool_logger
from .registry import PackRecord, blocked_tools, get_pack, get_registry, pack_records, record_pack

PACK_PREFIX = "houdini_mcp_"
ALWAYS_LOADED = ("houdini_mcp_base",)
PRELOAD_ENV = policy.PRELOAD_ENV
DISABLE_ENV = policy.DISABLE_PACKAGES_ENV
MAX_ENV = "HOUDINI_MCP_MAX_PACKAGES"
DEFAULT_MAX = 3

MODULES_ATTR = "TOOL_MODULES"

CORE_KEY = "core"
"""Key of the core's own skills (skill://core/...). Packs use their short key."""

_skill_problems: set[str] = set()
"""Skill problems already logged. The skills are read on every listing, so each problem is reported once."""


def short_key(package: str) -> str:
    return package[len(PACK_PREFIX):] if package.startswith(PACK_PREFIX) else package


def max_packages() -> int:
    raw = os.environ.get(MAX_ENV, "").strip()
    try:
        value = int(raw) if raw else DEFAULT_MAX
    except ValueError:
        value = DEFAULT_MAX
    return max(value, 0)


def served_skills() -> list[skills.Skill]:
    """Skills of the core and of every registered pack, loaded or not. Packs that are denied are left out.

    Read from disk on every call (see skillserver.py). A skill that cannot be served is logged and skipped.
    """
    sources = [(CORE_KEY, Path(__file__).parent / skills.SKILLS_DIR)]
    sources += [(r.key, Path(r.skills_dir)) for r in pack_records() if r.skills_dir and not r.disabled]
    found: list[skills.Skill] = []
    for key, root in sources:
        good, problems = skills.read_skills(key, root)
        found += good
        for problem in problems:
            if problem not in _skill_problems:
                _skill_problems.add(problem)
                get_logger("skills").warning("Skill is not served: %s", problem)
    return found


def skill_uris() -> dict[str, list[str]]:
    """Pack key -> URIs of its skills. Shown with the pack so the model finds the skill when it picks the pack."""
    uris: dict[str, list[str]] = {}
    for skill in served_skills():
        uris.setdefault(skill.key, []).append(skill.uri)
    return uris


def loaded_optional() -> list[PackRecord]:
    """Loaded packs that count toward the limit (not always-loaded)."""
    return [r for r in pack_records() if r.loaded and not r.always]


def register_pack(
    package: str, modules: Sequence[str] | None = None, *, load: bool | None = None
) -> list[str]:
    """Register a pack as an entry, and load it if it is an always-loaded pack. Returns the loaded tool names.

    No exception is propagated outside whatever fails. One tool pack must not block
    Houdini startup or keep other packs from registering.

    Args:
        package: The pack's Python package name.
        modules: Module names to load. If omitted, the pack's TOOL_MODULES is read.
        load: If None, follow the policy - always-loaded packs and packs that were already loaded before a hot reload are
            loaded immediately, and packs matching HOUDINI_MCP_PRELOAD are only marked and loaded later by apply_preload.
            If True, load immediately regardless of the limit (for tests and hot reload). If False, leave only the entry.
            In every case, packs denied by HOUDINI_MCP_DISABLE_PACKAGES are not loaded.
    """
    log = get_tool_logger(package)
    previous = get_pack(package)
    record = PackRecord(package, key=short_key(package), always=package in ALWAYS_LOADED)
    record_pack(record)

    reason = policy.package_block_reason(package, record.key)
    if reason and record.always:
        log.warning("An always-loaded pack cannot be denied, ignoring: %s (%s)", package, reason)
    elif reason:
        record.disabled = reason

    targets = _resolve_modules(package, modules, log, record)
    if targets is None:
        return []
    record.targets = targets
    record.modules = [target.rsplit(".", 1)[-1] for target in targets]
    record.tools = _static_index(targets)

    if record.disabled:
        log.info("Pack is denied, leaving only its entry: %s (%s)", package, record.disabled)
        return []
    if load is None:
        # Even if re-registered by a hot reload, a pack that was loaded stays loaded.
        load = record.always or bool(previous and previous.loaded)
        if not load:
            record.preload = policy.preload_pattern(package, record.key) or ""
    if not load:
        log.info("Entry registered (tools are loaded at load_package): %s, %d tools", package, len(record.tools))
        return []
    return _import_and_register(record, log)


def apply_preload() -> list[str]:
    """Load packs matching HOUDINI_MCP_PRELOAD in name order within the limit. Returns the loaded pack keys.

    Called once after all packs are registered (uiready). Packs that could not be loaded because of the limit are logged.
    """
    log = get_logger("pack")
    waiting = [r for r in pack_records() if r.preload and not r.loaded and not r.disabled]
    loaded: list[str] = []
    for index, record in enumerate(waiting):
        if len(loaded_optional()) >= max_packages():
            left = ", ".join(r.key for r in waiting[index:])
            log.warning("%s limit (%d) reached, packs not preloaded: %s", MAX_ENV, max_packages(), left)
            break
        _import_and_register(record, get_tool_logger(record.pack))
        loaded.append(record.key)
    if loaded:
        log.info("Preloaded packs (name order): %s", ", ".join(loaded))
    return loaded


def warn_unmatched() -> list[str]:
    """Warn about patterns that match no pack or tool. Pattern typos are easily buried silently.

    Called after all packs are registered. Returns the warning sentences left (for tests).
    """
    log = get_logger("pack")
    warnings: list[str] = []
    pack_names = [name for r in pack_records() for name in (r.pack, r.key)]
    for env in (PRELOAD_ENV, DISABLE_ENV):
        for pattern in policy.unmatched(policy.patterns(env), pack_names):
            warnings.append(f"{env}: no pack matches pattern {pattern!r}.")
    tool_names = set(get_registry().names()) | set(blocked_tools())
    for record in pack_records():
        tool_names.update(entry["name"] for entry in record.tools)
    for pattern in policy.unmatched(policy.patterns(policy.DISABLE_TOOLS_ENV), tool_names):
        warnings.append(f"{policy.DISABLE_TOOLS_ENV}: no tool matches pattern {pattern!r}.")
    core = [spec.name for spec in get_registry().all() if spec.package == policy.CORE_PACKAGE]
    for pattern in policy.patterns(policy.DISABLE_TOOLS_ENV):
        hit = [name for name in core if policy.first_match([pattern], name)]
        if hit:
            warnings.append(
                f"{policy.DISABLE_TOOLS_ENV}: core tools cannot be blocked, ignoring: "
                f"{', '.join(hit)} (pattern {pattern!r})"
            )
    for message in warnings:
        log.warning("%s", message)
    return warnings


def _import_and_register(record: PackRecord, log: Any) -> list[str]:
    registry = get_registry()
    with registry.batch():
        if record.imported and record.cached:
            # Unload and load again. The modules are already imported, so restore the specs set aside.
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
                    log.exception("Could not read the module: %s", target)
                    record.failed.append(
                        {"module": target.rsplit(".", 1)[-1], "error": f"{type(exc).__name__}: {exc}"}
                    )
            record.imported = True
    record.loaded = True
    names = [spec.name for spec in registry.all() if spec.package == record.pack]
    if not record.tools and names:
        # A pack that does not declare TOOL_MODULES knows its tool list only after the import.
        record.tools = [{"name": spec.name, "summary": spec.summary} for spec in registry.all()
                        if spec.package == record.pack]
    if names:
        log.info("Loaded %d tools: %s", len(names), ", ".join(names))
    elif not record.failed:
        log.warning("No tools were loaded. Check that the @tool decorator is applied.")
    return names


def load(name: str) -> dict[str, Any]:
    """Load a pack. If it is already loaded, leave it. ValueError if it exceeds the limit."""
    record = _require(name)
    log = get_tool_logger(record.pack)
    if record.disabled:
        raise ValueError(
            f"Package {record.key!r} is disabled in this session ({record.disabled}) and cannot be "
            f"loaded. Do the task with the loaded packages, or tell the user it needs {record.key!r}."
        )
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
    """Unload a pack. Removes its tools from the registry and keeps them so it can be loaded again."""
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
    get_tool_logger(record.pack).info("Unloaded %d tools", len(specs))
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
    uris = skill_uris().get(record.key)
    if uris:
        result["skills"] = uris
    if record.failed:
        result["failed"] = [dict(item) for item in record.failed]
    disabled = sorted(n for n, info in blocked_tools().items() if info["package"] == record.pack)
    if disabled:
        result["disabled_tools"] = disabled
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
    """Decide the module paths to load. Imports only the pack's __init__. None if the pack cannot be read."""
    try:
        pkg = importlib.import_module(package)
    except Exception as exc:
        log.exception("Could not read the pack: %s", package)
        record.failed.append({"module": "__init__", "error": f"{type(exc).__name__}: {exc}"})
        return None
    record.doc = docstrings.summary(pkg.__doc__ or "")
    if pkg.__file__:
        record.skills_dir = str(Path(pkg.__file__).parent / skills.SKILLS_DIR)

    if modules is not None:
        return [f"{package}.{name}" for name in modules]

    declared = getattr(pkg, MODULES_ATTR, None)
    if not declared:
        # A pack that does not declare modules is treated as having had its __init__.py pull in everything.
        return []
    return [f"{package}.{name}" for name in declared]


def _static_index(targets: Sequence[str]) -> list[dict[str, Any]]:
    """Read module sources without importing and collect the @tool functions' names, docstring summaries and side-effect marks.

    undoable (the @undoable decorator) and writes/code (@tool(writes=True) / @tool(code=True)) are read so that the policy
    (read-only, code execution off) applies even before loading and get_entries can show an accurate list.
    """
    tools: list[dict[str, Any]] = []
    for target in targets:
        try:
            spec = importlib.util.find_spec(target)
        except Exception:  # noqa: BLE001 - registration still works even if the list cannot be built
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
                tools.append({
                    "name": name,
                    "summary": docstrings.summary(ast.get_docstring(node) or ""),
                    "undoable": _has_decorator(node, "undoable"),
                    "writes": _tool_flag(node, "writes"),
                    "code": _tool_flag(node, "code"),
                })
    return tools


def _decorator_label(dec: ast.expr) -> str | None:
    target = dec.func if isinstance(dec, ast.Call) else dec
    return target.id if isinstance(target, ast.Name) else getattr(target, "attr", None)


def _has_decorator(node: ast.FunctionDef | ast.AsyncFunctionDef, label: str) -> bool:
    return any(_decorator_label(dec) == label for dec in node.decorator_list)


def _tool_flag(node: ast.FunctionDef | ast.AsyncFunctionDef, flag: str) -> bool:
    """Whether it is @tool(<flag>=True) (writes, code)."""
    for dec in node.decorator_list:
        if isinstance(dec, ast.Call) and _decorator_label(dec) == "tool":
            for kw in dec.keywords:
                if kw.arg == flag and isinstance(kw.value, ast.Constant):
                    return bool(kw.value.value)
    return False


def _tool_name(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str | None:
    """The name to register if the function is decorated with @tool() / @tool(name="x")."""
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
