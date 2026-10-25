"""Validate VEX without creating nodes (compile with vcc, optionally cross-check attributes).

The tools in this module **do not change the scene by a single character.** All they do is write a file in a
temp directory, call `vcc`, and delete it. This is where it parts from the existing approach of creating a
wrangle and cooking it to validate.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, Literal

import hou

from houdini_mcp import tool

from . import compiler, snippet

MODE_SNIPPET = "snippet"
MODE_SOURCE = "source"

DEFAULT_CONTEXT = "cvex"
"""wrangle snippets all run as CVEX. Only change this when looking at shader source."""

ElementClass = Literal["point", "prim", "vertex", "detail"]
ELEMENT_CLASSES: tuple[ElementClass, ...] = ("point", "prim", "vertex", "detail")

VexType = Literal[
    "float", "int", "vector", "vector2", "vector4",
    "matrix2", "matrix3", "matrix", "string", "dict",
]

RUN_OVER_ALIASES = {"primitive": "prim", "points": "point", "prims": "prim"}
"""Names that different callers spell differently. Accepted only when cross-checking."""

MAX_SOURCE = 400
"""Maximum length of the one source line attached to a diagnostic."""

_OPINPUT = re.compile(r"^opinput(\d+)_(.+)$")
"""Attribute bindings of additional inputs. `@opinput1_P` is the P of the second input (index 1)."""


def _require(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


# ---- geometry attributes --------------------------------------------


def vex_type(attrib: hou.Attrib) -> str:
    """hou.Attrib as a VEX type name. Tells vector/matrix apart by size."""
    data = attrib.dataType()
    if data == hou.attribData.String:
        base = "string"
    elif data == hou.attribData.Dict:
        base = "dict"
    elif data == hou.attribData.Int:
        base = "int"
    else:
        base = {
            1: "float",
            2: "vector2",
            3: "vector",
            4: "vector4",
            9: "matrix3",
            16: "matrix",
        }.get(attrib.size(), "float")
    return f"{base}[]" if attrib.isArrayType() else base


def geometry_attribs(node: hou.Node) -> dict[str, dict[str, str]]:
    """Attributes the node outputs, per class. An empty dict if it is not a SOP."""
    getter = getattr(node, "geometry", None)
    if getter is None:
        return {}
    try:
        geo = getter()
    except hou.OperationFailed:
        return {}
    if geo is None:
        return {}

    sources = (
        ("point", geo.pointAttribs),
        ("prim", geo.primAttribs),
        ("vertex", geo.vertexAttribs),
        ("detail", geo.globalAttribs),
    )
    out: dict[str, dict[str, str]] = {}
    for name, source in sources:
        try:
            out[name] = {a.name(): vex_type(a) for a in source()}
        except hou.OperationFailed:
            out[name] = {}
    return out


def _check_one(
    name: str,
    binding: snippet.Binding,
    attribs: dict[str, dict[str, str]],
    order: list[str],
    *,
    extra: dict[str, Any] | None = None,
) -> tuple[str, dict[str, Any]]:
    """Cross-check one name against the attributes per class. ("missing"|"mismatch"|"matched", entry)."""
    where = next((c for c in order if name in attribs.get(c, {})), None)
    if where is None:
        entry = {
            "name": name,
            "type": binding.vex_type,
            "lines": binding.lines,
            "creates": binding.write,
        }
        if extra:
            entry.update(extra)
        return ("missing" if binding.read else "skip"), entry

    found = attribs[where][name]
    entry = {
        "name": name,
        "found_in": where,
        "geometry_type": found,
        "snippet_type": binding.vex_type,
        "lines": binding.lines,
    }
    if extra:
        entry.update(extra)
    return ("mismatch" if found != binding.vex_type else "matched"), entry


def cross_check(
    bindings: list[snippet.Binding],
    attribs: dict[str, dict[str, str]],
    *,
    run_over: str = "point",
    input_attribs: dict[int, dict[str, dict[str, str]]] | None = None,
) -> dict[str, Any]:
    """Cross-check that the attributes the snippet reads actually exist on the input.

    If a name that is only read exists nowhere, the value comes in as 0 - it is not an error, so
    the compiler says nothing. This is the most common reason a wrangle is silently wrong.

    Args:
        bindings: Bindings extracted by translate.
        attribs: The geometry_attribs result of the first input.
        run_over: The element class the wrangle runs over. Looked up here first, then falls back to other classes.
        input_attribs: Attributes of the 2nd and later inputs. Given by input index, like
            `{1: geometry_attribs(input1), ...}`. Used to cross-check bindings such as
            `@opinput1_P` against that input. If not given (the default), opinput bindings are
            not cross-checked and are skipped - same as the old behaviour.
    """
    if not attribs:
        return {"checked": False}

    order = [run_over] + [c for c in ELEMENT_CLASSES if c != run_over]
    missing: list[dict[str, Any]] = []
    mismatched: list[dict[str, Any]] = []
    matched: list[dict[str, Any]] = []
    unchecked_opinputs: list[str] = []

    for binding in bindings:
        name = binding.name
        if name in snippet.WRANGLE_GLOBALS or name.startswith(snippet.GROUP_PREFIX):
            continue

        opinput = _OPINPUT.match(name)
        if opinput is not None:
            index = int(opinput.group(1))
            attr_name = opinput.group(2)
            source = (input_attribs or {}).get(index)
            if source is None:
                unchecked_opinputs.append(name)
                continue
            kind, entry = _check_one(
                attr_name, binding, source, order, extra={"binding": name, "input": index}
            )
            if kind == "missing":
                missing.append(entry)
            elif kind == "mismatch":
                mismatched.append(entry)
            elif kind == "matched":
                matched.append(entry)
            continue

        kind, entry = _check_one(name, binding, attribs, order)
        if kind == "missing":
            missing.append(entry)
        elif kind == "mismatch":
            mismatched.append(entry)
        elif kind == "matched":
            matched.append(entry)

    result: dict[str, Any] = {
        "checked": True,
        "run_over": run_over,
        "matched": matched,
        "missing": missing,
        "type_mismatch": mismatched,
    }
    if unchecked_opinputs:
        result["unchecked_opinputs"] = unchecked_opinputs
    return result


# ---- validation -------------------------------------------------------


def check(
    code: str,
    *,
    mode: Literal["snippet", "source"] = MODE_SNIPPET,
    context: str = DEFAULT_CONTEXT,
    attrib_types: Mapping[str, str] | None = None,
    include_dirs: list[str] | None = None,
) -> dict[str, Any]:
    """Try compiling the code. Not a tool but a shared entry point other modules also use."""
    if mode not in (MODE_SNIPPET, MODE_SOURCE):
        raise ValueError(
            f"mode must be {MODE_SNIPPET!r} or {MODE_SOURCE!r}: {mode!r}. "
            f"Use {MODE_SNIPPET!r} for code that goes into a wrangle, "
            f"{MODE_SOURCE!r} for a full VEX file with its own context function."
        )
    known = compiler.contexts()
    if context not in known:
        raise ValueError(
            f"No such VEX context: {context!r}. "
            f"Available: {', '.join(known)}"
        )

    bindings: list[snippet.Binding] = []
    conflicts: list[dict[str, Any]] = []
    if mode == MODE_SNIPPET:
        source, bindings, conflicts = snippet.wrap(_as_houdini_sees(code), attrib_types=attrib_types)
    else:
        source = snippet.anchor(code, compiler.USER_LABEL) + "\n"

    outcome = compiler.compile_source(
        source, context=context, include_dirs=include_dirs
    )
    diagnostics = outcome["diagnostics"]
    compiler.attach_source(diagnostics, code)
    for diagnostic in diagnostics:
        text = diagnostic.get("source")
        if text is not None and len(text) > MAX_SOURCE:
            diagnostic["source"] = text[:MAX_SOURCE] + " …"

    errors = [d for d in diagnostics if d["severity"] == "error"]
    warnings = [d for d in diagnostics if d["severity"] == "warning"]
    infos = [d for d in diagnostics if d["severity"] == "info"]

    assumed = [
        binding.name
        for binding in bindings
        if not binding.explicit
        and binding.name not in snippet.IMPLICIT_TYPES
        and not binding.name.startswith(snippet.GROUP_PREFIX)
        and not (attrib_types and binding.name in attrib_types)
    ]

    result: dict[str, Any] = {
        "ok": not errors,
        "mode": mode,
        "context": context,
        "line_count": len(code.splitlines()),
        "errors": errors,
        "warnings": warnings,
        "bindings": [binding.to_dict() for binding in bindings],
        "channels": snippet.channels(code),
    }
    if infos:
        result["infos"] = infos
    if conflicts:
        result["type_conflicts"] = conflicts
    if assumed:
        # Without a prefix it is treated as float. Houdini does the same, but if it was not the type the model
        # intended, it must be possible to correct it right here.
        result["assumed_float"] = assumed
    if outcome["notes"]:
        result["compiler_notes"] = outcome["notes"][:10]
    hints = _hints(errors)
    if hints:
        result["hints"] = hints
    result["summary"] = _summary(result)
    return result


_HOUDINI_VAR = re.compile(r"(?<!\\)\$(?:\{[A-Za-z_][A-Za-z0-9_]*\}|[A-Za-z_][A-Za-z0-9_]*)")
"""Houdini variable tokens in the snippet (`$PI`, `${HIP}`). A `\\$` escaped with a backslash is excluded."""


def _as_houdini_sees(code: str) -> str:
    """A wrangle snippet goes through Houdini string expansion (`$VAR`, backticks, `\\\\`) before VEX compilation (measured).

    The pre-compile must compile the same thing - if the original were fed to vcc as is, the real wrangle would
    reject a received `$PI` as "Unknown token '$'" (2026-10-06 test session report H4).

    Only `$VAR` tokens are expanded, one at a time. If the whole code went into expandString, HScript expressions
    inside backticks would actually run - `system()` reaches shell commands (measured). This check also runs in
    validate_vex, which creates no nodes, and validate_vex is visible even in read-only sessions, so it must not
    become an execution channel. So the backtick and backslash layers are not imitated (rare in VEX code).
    Line numbers stay the same.
    """
    if "$" not in code:
        return code

    def one(match: re.Match[str]) -> str:
        token = match.group(0)
        try:
            return hou.text.expandString(token)
        except hou.Error:
            return token

    return _HOUDINI_VAR.sub(one, code)


_HINTS: tuple[tuple[re.Pattern[str], str], ...] = (
    (
        re.compile(r"Ambiguous call to function (\w+)\(\)"),
        "{0}() cannot pick an overload. Functions that differ only by return type - point(), "
        "prim(), vertex(), detail(), rand(), noise(), ident(), array() - must go into a typed "
        'variable first (vector p = point(0, "P", pt);) or be cast (float(rand(s)), vector(...)) '
        "before they are passed on.",
    ),
    (
        re.compile(r"Call to undefined function '(smoothstep)'"),
        "VEX has no {0}(); use smooth(min, max, value).",
    ),
    (
        re.compile(r"Call to undefined function '(\w+)'"),
        "No VEX function named {0}(). Find the right name with vex_function_info(query=...).",
    ),
    (
        re.compile(r"Unknown token '\$'"),
        "Use M_PI for pi in VEX, and @Frame / @Time for the frame and time.",
    ),
)
"""Compile error text -> how to fix. Extracted from the 6/26 compile rejections in the 2026-10-06 tool log (H9)."""


def _hints(errors: list[dict[str, Any]]) -> list[str]:
    """The first guidance matching each error. The same guidance only once."""
    found: list[str] = []
    for diagnostic in errors:
        message = diagnostic.get("message", "")
        for pattern, template in _HINTS:
            match = pattern.search(message)
            if match:
                hint = template.format(*match.groups())
                if hint not in found:
                    found.append(hint)
                break
    return found


def _summary(result: dict[str, Any]) -> str:
    """So that the model can tell what to do next even if it reads only one line."""
    errors = result["errors"]
    if errors:
        first = errors[0]
        where = (
            f"line {first['line']}, column {first['column']}"
            if first.get("scope") == compiler.SCOPE_CODE
            else "the generated binding section"
        )
        return f"{len(errors)} error(s). First error at {where}: {first['message']}"
    parts = ["Compiled successfully"]
    if result["warnings"]:
        parts.append(f"{len(result['warnings'])} warning(s)")
    if result.get("assumed_float"):
        parts.append(
            f"{len(result['assumed_float'])} attribute(s) without a prefix were assumed "
            f"to be float; add a prefix (v@, i@ ...) if that is wrong"
        )
    return ". ".join(parts)


def format_errors(result: dict[str, Any]) -> str:
    """Errors as one human-readable chunk. Used when rejecting before creating a node."""
    lines = []
    for diagnostic in result["errors"]:
        if diagnostic.get("scope") == compiler.SCOPE_CODE:
            head = f"  line {diagnostic['line']}, column {diagnostic['column']}: "
        else:
            head = "  (generated binding section): "
        lines.append(head + diagnostic["message"])
        if diagnostic.get("source"):
            lines.append(f"      | {diagnostic['source']}")
    for hint in result.get("hints", ()):
        lines.append(f"  Hint: {hint}")
    return "\n".join(lines)


# ---- tools ------------------------------------------------------------


@tool()
def validate_vex(
    code: str,
    mode: Literal["snippet", "source"] = MODE_SNIPPET,
    context: str = DEFAULT_CONTEXT,
    attrib_types: dict[str, VexType] | None = None,
    include_dirs: list[str] | None = None,
    input_path: str | None = None,
    run_over: ElementClass = "point",
) -> dict[str, Any]:
    """Compile-check wrangle code with vcc. Creates no nodes and leaves the scene untouched.

    Calls Houdini's VEX compiler (`$HFS/bin/vcc`) directly, so it works with no
    input geometry and an empty scene. Errors come with line and column numbers
    plus the source text of that line.

    The input is strictly a **VEXpression** (the wrangle snippet parm), where
    bindings like `@P` live. Plain VEX has no `@`, so the tool first translates
    the snippet to plain VEX, then compiles. For plain VEX pass mode="source".

    Run wrangle code through this first. create_wrangle and update_wrangle run
    the same check internally, so if you expect several rounds of edits, refine
    the code here first (cheaper).

    In the result, `bindings` lists the attributes the code touches and whether
    they are read or written; `channels` lists calls like `chf("scale")` that
    need spare parameters.

    With input_path, also checks that the attributes the code reads exist on
    that node (`cross_check`). The most common silent wrangle bug that still
    compiles is reading a missing attribute: VEX reads it as 0 without an
    error. The check uses static analysis only, so it works even when the code
    fails to compile.

    Args:
        code: Code to check: a VEXpression or plain VEX source, per mode.
        mode: "snippet" treats it as a wrangle VEXpression (`@P.y += 1;`).
            "source" treats it as a plain VEX file with its own context function.
        context: VEX context. Wrangle snippets are all "cvex"; change to
            "surface" etc. only for shader source. See list_vex_contexts.
        attrib_types: Explicit types for unprefixed attributes, e.g.
            {"myvec": "vector"}. Otherwise inferred with Houdini's rules;
            unknown names are treated as float.
        include_dirs: Extra directories to search for `#include "..."`.
        input_path: Input node path to check read attributes against, usually
            the wrangle's first input. Cooked if not yet cooked. Omit to get
            only the static analysis (bindings, channels).
        run_over: With input_path: the element class the code runs over:
            "point", "prim", "vertex" or "detail". Searched first, then the
            other classes.
    """
    result = check(
        code,
        mode=mode,
        context=context,
        attrib_types=attrib_types,
        include_dirs=include_dirs,
    )

    if not input_path:
        return result

    element_class: str = RUN_OVER_ALIASES.get(run_over, run_over)
    if element_class not in ELEMENT_CLASSES:
        raise ValueError(
            f"run_over must be one of {', '.join(ELEMENT_CLASSES)}: "
            f"{element_class!r}"
        )

    node = _require(input_path)
    try:
        node.cook()
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not cook {input_path}, so its attributes cannot be read. "
            f"Fix that node's errors first. ({str(exc).splitlines()[0]})"
        ) from exc
    attribs = geometry_attribs(node)
    if not attribs:
        result["input"] = {
            "path": node.path(),
            "comment": node.comment(),
            "note": "Not a geometry-producing node; cross-check skipped.",
        }
        return result

    _body, bindings, _conflicts = snippet.translate(code, attrib_types=attrib_types)
    result["input"] = {
        "path": node.path(),
        "comment": node.comment(),
        "attribs": {k: sorted(v) for k, v in attribs.items()},
    }
    result["cross_check"] = cross_check(bindings, attribs, run_over=element_class)
    return result
