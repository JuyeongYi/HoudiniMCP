"""Diagnose OpenCL SOP kernels: compile errors and binding problems.

The groom pack's design (heavy computation goes to VEX/OpenCL) put this in this pack. Unlike
the VEX compiler (vcc), an OpenCL kernel only compiles when a node is cooked - there is no
separate executable (measured: `$HFS/bin` has no OpenCL-only compiler). So, unlike
validate.py, it cannot be validated outside the scene, and this module diagnoses by cooking a node.

Measured in Houdini 22.0.368:

    kernel void k(int nelem, __global float3* P) { ... }   kernel function
    #bind point P float3                                    @-binding pragma
    #bind point &err float                                  & means write (export)
    #bind detail cluster_start int[] input=1                input= is the input index (default 0)
    #bind point Ps float3 name=P input=1                     name= overrides the actual attribute name
    #bind parm ns int val=32                                 constant parameter

When `usecode` (use the code snippet) and `atbinding` (use @-binding pragmas) are turned on and a
kernel is written, the kernel function name **must be exactly the same as the `kernelname` parameter
value** to compile (measured: if different, `clCreateKernel (-46: CL_INVALID_KERNEL_NAME)`). And the
Bindings multiparm defaults to one empty entry (measured: `bindings=1`, `bindings1_name=""`)
- if you do not clear it (`bindings=0`) when using only @-binding pragmas, the cook is blocked with
`Binding named '' has invalid name.` even if the code is perfectly right. These two pitfalls are the
same as what the groom pack design (groom.md) measured.

If the attribute `#bind` points at is not on the input, reading (`name`) quietly gives 0 (only the
warning `No output attribute/volume/vdb specified.` remains), but writing (`&name`) is blocked by the
cook error `Invalid attribute '<name>'` (measured) - the OpenCL SOP can write a write binding only to an
already existing attribute, and even a negative `input=` does not create a new attribute.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import re
from typing import Any

import hou

from houdini_mcp import tool

from . import _common
from .validate import geometry_attribs

NODE_TYPE = "opencl"

_KERNEL_DIAGNOSTIC = re.compile(
    r"<kernel>:(?P<line>\d+):(?P<column>\d+):\s*(?P<severity>error|warning|note):\s*(?P<message>[^\n]*)"
)
"""OpenCL compiler (clang) diagnostics (measured). The format differs from vcc, so a separate regex is used.

Measured: the lines `node.errors()` gives carry a prefix before `<kernel>:`, as in `OpenCL Exception:
<kernel>:2714:1: error: ...` - anchoring to the line start with `^` does not match. And `line` (2714) is the
line number in the generated program after the OpenCL SOP attaches a lot of header, so it differs from the
line number in the user's kernelcode (measured: a difference of thousands of lines). Instead, on the line
right after the diagnostic clang echoes the problem source line as is - `_parse_kernel_diagnostics` /
`_attach_source` find that text in the original kernelcode and trace back to the real line number."""

_BIND = re.compile(
    r"^\s*#\s*bind\s+(?P<cls>point|prim|primitive|vertex|detail|parm)\s+"
    r"(?P<write>&)?(?P<name>[A-Za-z_]\w*)\s+(?P<type>[A-Za-z_]\w*(?:\[\])?)"
    r"(?P<rest>[^\n]*)$",
    re.M,
)
_BIND_KV = re.compile(r"(?P<key>\w+)\s*=\s*(?P<value>\S+)")

ATTRIB_CLASSES = ("detail", "primitive", "point", "vertex")
"""Order of the bindings#_attribclass menu (measured). validate.ELEMENT_CLASSES uses prim,
but the menu label here is primitive."""

MAX_ENTRIES = 32
"""Upper limit when reading the Bindings multiparm. Stops here if there are abnormally many."""


def _require_opencl(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    if node.type().name() != NODE_TYPE:
        raise ValueError(
            f"{path} is not an OpenCL SOP (type {node.type().name()}). "
            f"diagnose_opencl only accepts opencl nodes."
        )
    return node


def _parse_kernel_diagnostics(text: str) -> list[dict[str, Any]]:
    """Extract `<kernel>:` diagnostics from `node.errors()`/`node.warnings()` text.

    `generated_line` is the line number after the OpenCL SOP attaches the header, so it is
    useless as is - the source text clang echoes on the line right after the diagnostic is
    saved in `_echoed_source` so that `_attach_source` can trace it back in the user's kernelcode.
    """
    lines = text.splitlines()
    diagnostics = []
    for m in _KERNEL_DIAGNOSTIC.finditer(text):
        line_index = text.count("\n", 0, m.start())
        echoed = lines[line_index + 1] if line_index + 1 < len(lines) else ""
        diagnostics.append(
            {
                "severity": m.group("severity"),
                "generated_line": int(m.group("line")),
                "column": int(m.group("column")),
                "message": m.group("message").strip(),
                "_echoed_source": echoed,
            }
        )
    return diagnostics


def _attach_source(diagnostics: list[dict[str, Any]], code: str) -> None:
    """Find `_echoed_source` in the user's kernelcode and attach the real line number.

    `line` is fixed when a line matches uniquely in the code. For a diagnostic whose line appears
    several times so it is unclear which one, if the generated-line offsets (header length) that the
    fixed diagnostics point to converge on one value, that offset is used to trace it back. If that
    fails too, only the echoed text is left as `source` and `line` is left empty (`generated_line`
    always remains).
    """
    lines = code.splitlines()
    # In @-binding mode clang echoes the line after macro replacement (`@P.set(q)` ->
    # `AT_P_set(q)`, measured in the GUI). The user's lines are converted to the same shape to compare.
    expanded = [_expand_at_syntax(line).strip() for line in lines]
    offsets: set[int] = set()
    unresolved: list[dict[str, Any]] = []
    for diagnostic in diagnostics:
        echoed = diagnostic.pop("_echoed_source", "")
        stripped = echoed.strip()
        if not stripped:
            unresolved.append(diagnostic)
            continue
        matches = [
            i for i, line in enumerate(lines)
            if line.strip() == stripped or expanded[i] == stripped
        ]
        if len(matches) == 1:
            diagnostic["line"] = matches[0] + 1
            diagnostic["source"] = lines[matches[0]]
            offsets.add(diagnostic["generated_line"] - diagnostic["line"])
        else:
            diagnostic["source"] = stripped
            unresolved.append(diagnostic)
    # The header is attached wholesale before the user code, so the line offset is constant
    # within one cook. If the fixed diagnostics point to the same offset, apply it to the rest too.
    if len(offsets) == 1:
        offset = offsets.pop()
        for diagnostic in unresolved:
            line = diagnostic["generated_line"] - offset
            if 1 <= line <= len(lines):
                diagnostic["line"] = line
                diagnostic["source"] = lines[line - 1]


_AT_METHOD = re.compile(r"@(\w+)\.(\w+)")
_AT_NAME = re.compile(r"@(\w+)")


def _expand_at_syntax(line: str) -> str:
    """Convert the OpenCL SOP @-binding syntax to the macro names the compiler sees."""
    return _AT_NAME.sub(r"AT_\1", _AT_METHOD.sub(r"AT_\1_\2", line))


def _parse_binds(code: str) -> list[dict[str, Any]]:
    """Read the `#bind` pragmas of the kernel code. Separately from what is actually passed to the
    compiler, summarize what was meant to be bound in a form that is easy for people to read."""
    entries = []
    for m in _BIND.finditer(code):
        rest = dict(_BIND_KV.findall(m.group("rest") or ""))
        entries.append(
            {
                "class": m.group("cls"),
                "name": m.group("name"),
                "type": m.group("type"),
                "write": bool(m.group("write")),
                "input": int(rest["input"]) if "input" in rest else 0,
                "attribute": rest.get("name"),  # name= overrides the actual attribute name
            }
        )
    return entries


def _binding_multiparm(node: hou.Node) -> list[dict[str, Any]]:
    """Read the Bindings multiparm (bindings made in the UI). A separate path from the #bind pragma."""
    count = node.parm("bindings").eval()
    entries: list[dict[str, Any]] = []
    if count <= 0:
        return entries
    class_template = node.parm("bindings1_attribclass").parmTemplate()
    class_labels = class_template.menuItems()
    for i in range(1, min(count, MAX_ENTRIES) + 1):
        name = node.parm(f"bindings{i}_name").eval()
        class_index = node.parm(f"bindings{i}_attribclass").eval()
        entries.append(
            {
                "index": i,
                "name": name,
                "attribclass": class_labels[class_index] if 0 <= class_index < len(class_labels) else class_index,
                "empty_name": not name.strip(),
            }
        )
    return entries


@tool()
def diagnose_opencl(path: str, input_path: str | None = None) -> dict[str, Any]:
    """Cook an OpenCL SOP and report kernel compile errors and binding problems.

    Cooks the node for real (unlike VEX, OpenCL has no standalone compiler, so
    there is no scene-free check). Flags two common blockers first even when the
    code is correct: the default empty entry in the Bindings multiparm
    (`Binding named '' has invalid name.`) and a `kernelname` parm that differs
    from the kernel function name (`CL_INVALID_KERNEL_NAME`).

    Also lists the `#bind` pragmas (@-binding snippet mode). With input_path,
    checks that point/prim/vertex/detail bound attributes exist on that node.

    Args:
        path: OpenCL SOP node path.
        input_path: Input node path to check bound attributes against, usually
            the node feeding the kernel's `input=` index. Omit to list pragmas
            without checking.
    """
    node = _require_opencl(path)

    use_code = bool(node.parm("usecode").eval())
    at_binding = bool(node.parm("atbinding").eval())
    kernel_name = node.parm("kernelname").eval()

    report: dict[str, Any] = {
        "path": node.path(),
        "comment": node.comment(),
        "use_code": use_code,
        "at_binding": at_binding,
        "kernel_name": kernel_name,
    }

    if use_code:
        code = node.parm("kernelcode").eval()
        report["source"] = "kernelcode"
    else:
        raw = node.parm("kernelfile").eval()
        report["source"] = "kernelfile"
        report["kernel_file"] = raw
        if raw:
            resolved = _common.to_path(raw)
            report["kernel_file_exists"] = resolved.is_file()
            code = resolved.read_text(encoding="utf-8", errors="replace") if resolved.is_file() else ""
        else:
            code = ""
            report["kernel_file_exists"] = False

    if not code.strip():
        report["warning"] = (
            "Kernel code is empty. Check kernelcode if usecode is on, "
            "kernelfile if it is off."
        )

    binds = _parse_binds(code) if at_binding else []
    if at_binding:
        report["binds"] = binds
    multiparm = _binding_multiparm(node)
    report["bindings_multiparm"] = multiparm
    empty_bindings = [e for e in multiparm if e["empty_name"]]

    if input_path:
        upstream = hou.node(input_path)
        if upstream is None:
            raise ValueError(f"No such node: {input_path}")
        attribs = geometry_attribs(upstream)
        report["input"] = {"path": upstream.path(), "comment": upstream.comment()}
        if attribs:
            unresolved = []
            for bind in binds:
                if bind["class"] == "parm" or bind["input"] != 0:
                    continue
                # attribs uses the validate.ELEMENT_CLASSES keys ("point"/"prim"/"vertex"/
                # "detail"). The #bind pragma also accepts "primitive"
                # (measured), so it is mapped to "prim" only for lookup - the class label for reporting
                # keeps the name the pragma actually used.
                lookup_cls = "prim" if bind["class"] == "primitive" else bind["class"]
                attrib_name = bind["attribute"] or bind["name"]
                found = attrib_name in attribs.get(lookup_cls, {})
                if not found:
                    unresolved.append(
                        {
                            "bind": bind["name"],
                            "attribute": attrib_name,
                            "class": bind["class"],
                            "write": bind["write"],
                        }
                    )
            if unresolved:
                report["unresolved_binds"] = unresolved

    try:
        node.cook(force=True)
        cook_failed = None
    except hou.OperationFailed as exc:
        cook_failed = str(exc).splitlines()[0]

    errors = [t.strip() for t in node.errors() if t and t.strip()]
    warnings = [t.strip() for t in node.warnings() if t and t.strip()]
    report["errors"] = errors[:5]
    report["warnings"] = warnings[:5]
    if cook_failed:
        report["cook_failed"] = cook_failed

    kernel_diagnostics = _parse_kernel_diagnostics("\n".join(errors + warnings))
    if kernel_diagnostics:
        _attach_source(kernel_diagnostics, code)
        report["kernel_diagnostics"] = kernel_diagnostics

    report["summary"] = _diagnosis(report, empty_bindings, use_code, at_binding, kernel_name, code)
    return report


def _diagnosis(
    report: dict[str, Any],
    empty_bindings: list[dict[str, Any]],
    use_code: bool,
    at_binding: bool,
    kernel_name: str,
    code: str,
) -> str:
    """One line on what to fix first."""
    errors = report.get("errors") or []
    if any("invalid name" in e.lower() for e in errors) and empty_bindings:
        indices = ", ".join(str(e["index"]) for e in empty_bindings)
        return (
            f"Cause: empty entry(ies) in the Bindings multiparm (#{indices}). "
            f"Set the bindings parm to 0 or fill in the entry names."
        )
    if any("invalid_kernel_name" in e.lower().replace(" ", "_") for e in errors) or any(
        "clCreateKernel" in e for e in errors
    ):
        found = f"kernel void {kernel_name}" in code or f"kernel {kernel_name}" in code
        if use_code and at_binding and not found:
            return (
                f"The kernelname parm ({kernel_name!r}) differs from the function name in the kernel code. "
                f"Name the function `kernel void {kernel_name}(...)` or set "
                f"kernelname to the function name in the code."
            )
        return "OpenCL could not find the kernel (CL_INVALID_KERNEL_NAME). Make kernelname match the kernel function name."
    # The "Invalid attribute" error (measured: when bindings=0 and #bind points at an attribute
    # not on the input) is already pinpointed by unresolved_binds (which binding and
    # which attribute), so this explanation is given before the generic error fallback below.
    if report.get("unresolved_binds") and any("invalid attribute" in e.lower() for e in errors):
        names = ", ".join(b["attribute"] for b in report["unresolved_binds"])
        return (
            f"Bound attributes missing from the input: {names}. OpenCL cannot bind "
            f"attributes that do not exist - create them with an upstream wrangle."
        )
    # Several compile errors arrive lumped in one node.errors() item - the count is
    # taken from the parsed diagnostics, and the first error is pinpointed by its kernelcode line number.
    compile_errors = [
        d for d in report.get("kernel_diagnostics") or [] if d["severity"] == "error"
    ]
    if compile_errors:
        first = compile_errors[0]
        where = f"line {first['line']}" if "line" in first else f"generated code line {first['generated_line']}"
        return (
            f"{len(compile_errors)} compile error(s). First: {report.get('source', 'kernelcode')} {where}"
            f" (column {first['column']}): {first['message']}"
        )
    if errors:
        return f"{len(errors)} error(s). First: {errors[0]}"
    if report.get("unresolved_binds"):
        names = ", ".join(b["attribute"] for b in report["unresolved_binds"])
        return (
            f"Bound attributes missing from the input: {names}. OpenCL cannot bind "
            f"attributes that do not exist - create them with an upstream wrangle."
        )
    if report.get("warnings"):
        return f"{len(report['warnings'])} warning(s): {report['warnings'][0]}"
    return "No cook errors."
