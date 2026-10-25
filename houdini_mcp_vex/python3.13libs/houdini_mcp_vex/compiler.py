"""vcc — the VEX compiler Houdini ships as an executable.

Existing MCP implementations validate VEX by creating a wrangle node and cooking it. That
pollutes the scene, a cook is far more expensive than a compile, and errors get lumped
together per node. Houdini keeps the compiler as-is at `$HFS/bin/vcc`, so we can just call it.

Measured in Houdini 22.0.368:

    vcc -c <context> -o <out> <src.vfl>     compile. Diagnostics come out on stderr.
    vcc -X                                  list of contexts
    vcc --list-context-json=<context>       global variables + function signatures (JSON)
    vcc -I <dir>                            add an include search path
    vcc -u <file>                           print a dialog script

The format of one diagnostic line is as follows. The column may also come as a range.

    vex:3:2: Error 1088: Syntax error, unexpected identifier, expecting ';'.
    vex:1:5-9: Warning 2005: Implicit cast from float to int.

The leading `vex` is not a file name but the `#line` label we plant in the source. Thanks to
this the temp file path does not leak, and line numbers come out relative to the code the
user gave, as is.

One compile takes about 0.4 s (measured). Far cheaper than a cook.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

TIMEOUT = 60
"""Time allowed for one vcc run (seconds)."""

USER_LABEL = "vex"
"""The #line label planted in the user code section. Appears as-is in the file slot of diagnostics."""

BINDING_LABEL = "vex_bindings"
"""Label of the wrapper section we generate. Diagnostics from here are not the user code's fault."""

SCOPE_CODE = "code"
SCOPE_BINDINGS = "bindings"
SCOPE_COMPILER = "compiler"

_DIAGNOSTIC = re.compile(
    r"^(?P<file>.+?):(?P<line>\d+):(?P<column>\d+)(?:-(?P<end_column>\d+))?:\s+"
    r"(?P<severity>Error|Warning|Info)\s+(?P<code>\d+):\s+(?P<message>.*)$"
)
"""One diagnostic line. Even if a Windows path (C:\\...) comes in the file slot, it backtracks non-greedily."""

_vcc_path: Path | None = None
_contexts: tuple[str, ...] | None = None
_context_json: dict[str, dict[str, Any]] = {}


# ---- locating vcc -----------------------------------------------------


def vcc_path() -> Path:
    """Path to the vcc executable. Looks in `$HFS/bin` first, then PATH."""
    global _vcc_path
    if _vcc_path is not None:
        return _vcc_path

    # _common imports hou. The diagnostic parser must be readable without hou,
    # so it is only called here.
    from . import _common

    found = _common.hfs_bin("vcc")
    if found is None:
        on_path = shutil.which("vcc")
        found = Path(on_path) if on_path else None
    if found is None:
        raise RuntimeError(
            f"VEX compiler (vcc) not found in $HFS/bin or on PATH "
            f"({_common.expand('$HFS') or '$HFS not set'}). Check that the Houdini installation is intact."
        )
    _vcc_path = found
    return _vcc_path


def _include_dir(raw: str) -> str:
    """Directory to pass to `-I`. Expands variables like `$HIP` and reports first if it is missing."""
    from . import _common

    return str(_common.require_dir(raw))


def _spawn_options() -> dict[str, Any]:
    """Options for spawning the child process."""
    if sys.platform == "win32":
        # Keep a console window from flashing every time vcc is called on Windows.
        return {"creationflags": subprocess.CREATE_NO_WINDOW}
    return {}


def run_vcc(args: list[str], *, timeout: int = TIMEOUT) -> subprocess.CompletedProcess:
    """Call vcc and return the result as is."""
    command = [str(vcc_path()), *args]
    try:
        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            **_spawn_options(),
        )
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError(
            f"vcc did not finish within {timeout}s. Check whether the code is very large "
            f"or the includes are circular."
        ) from exc


# ---- diagnostic parsing -----------------------------------------------


def parse_diagnostics(text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Extract diagnostics from vcc output. (diagnostics, remaining lines in a different format)."""
    diagnostics: list[dict[str, Any]] = []
    notes: list[str] = []
    for line in text.splitlines():
        line = line.rstrip()
        if not line:
            continue
        match = _DIAGNOSTIC.match(line)
        if match is None:
            notes.append(line)
            continue
        origin = match.group("file")
        if origin == USER_LABEL:
            scope = SCOPE_CODE
        elif origin == BINDING_LABEL:
            scope = SCOPE_BINDINGS
        else:
            scope = SCOPE_COMPILER
        end_column = match.group("end_column")
        diagnostics.append(
            {
                "severity": match.group("severity").lower(),
                "code": int(match.group("code")),
                "line": int(match.group("line")),
                "column": int(match.group("column")),
                "end_column": int(end_column) if end_column else None,
                "message": match.group("message"),
                "scope": scope,
            }
        )
    return diagnostics, notes


def attach_source(diagnostics: list[dict[str, Any]], code: str) -> None:
    """Attach the source text of the line to diagnostics raised in the user code.

    If only the line number is given, the model has to count through the code again. With
    the source text alongside it can fix the problem right away.
    """
    lines = code.splitlines()
    for diagnostic in diagnostics:
        if diagnostic.get("scope") != SCOPE_CODE:
            continue
        index = diagnostic["line"] - 1
        if 0 <= index < len(lines):
            diagnostic["source"] = lines[index]


# ---- compiling --------------------------------------------------------


def compile_source(
    source: str,
    *,
    context: str = "cvex",
    include_dirs: list[str] | None = None,
) -> dict[str, Any]:
    """Compile one chunk of VEX source. Creates no nodes.

    The output .vex is written to a temp directory and discarded immediately. We only want the diagnostics.

    Args:
        source: Source to pass to vcc as is, including the `#line` labels.
        context: vcc context name (`sop`, `cvex`, `surface` ...).
        include_dirs: Additional include search paths.
    """
    with tempfile.TemporaryDirectory(prefix="houdini_mcp_vex_") as workdir:
        work = Path(workdir)
        source_file = work / "check.vfl"
        source_file.write_text(source, encoding="utf-8")

        args = ["-c", context, "-o", str(work / "check.vex")]
        for directory in include_dirs or ():
            args += ["-I", _include_dir(directory)]
        args.append(str(source_file))
        proc = run_vcc(args)

    diagnostics, notes = parse_diagnostics(proc.stderr)
    extra, extra_notes = parse_diagnostics(proc.stdout)
    diagnostics.extend(extra)
    notes.extend(extra_notes)

    errors = [d for d in diagnostics if d["severity"] == "error"]
    return {
        "ok": not errors and proc.returncode == 0,
        "returncode": proc.returncode,
        "diagnostics": diagnostics,
        "notes": notes,
    }


# ---- context info -----------------------------------------------------


def contexts() -> tuple[str, ...]:
    """Context names vcc knows. Asked only once per process lifetime."""
    global _contexts
    if _contexts is None:
        proc = run_vcc(["-X"])
        names = [line.strip() for line in proc.stdout.splitlines() if line.strip()]
        _contexts = tuple(names)
    return _contexts


def context_info(context: str) -> dict[str, Any]:
    """Global variables and function signatures of a context. 700KB per context, so cached."""
    cached = _context_json.get(context)
    if cached is not None:
        return cached

    known = contexts()
    if context not in known:
        raise ValueError(
            f"No such VEX context: {context!r}. "
            f"Available: {', '.join(known)}"
        )

    proc = run_vcc([f"--list-context-json={context}"])
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise RuntimeError(
            f"vcc did not return JSON for context {context!r}. "
            f"Check whether a Houdini version change altered the output format. ({exc})"
        ) from exc
    _context_json[context] = data
    return data
