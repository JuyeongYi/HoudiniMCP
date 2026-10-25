"""Escape hatch for what no tool covers: run Python inside Houdini. A last resort.

Tools make common tasks safe but cover only part of what Houdini can do.
If work gets stuck where they do not reach, the task itself stops, so an escape hatch is provided. Four of the
five existing implementations surveyed have the same tool.

**This is a dangerous tool.** Arbitrary code runs as is in the user's scene. Observe
the following.

  - If a dedicated tool exists, use it. This is the last resort.
  - Record what and why in comment. It is logged together with the code.
  - It is bundled into an Undo group so it can be reverted.
  - Do not produce disk output such as caches, renders and exports here. Make them with ROP tools
    (run_rop, write_cache, the export tools of each pack) - a ROP stays in the scene so a person can
    rerun it, whereas writing directly from Python leaves no trace.

HScript-only features (opparm, chwrite, etc.) are also called here with `hou.hscript("...")`. The separate
run_hscript tool had neither a comment nor Undo, so it was merged into this tool.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import contextlib
import io
import json
import traceback
from typing import Any

import hou

from houdini_mcp import tool, undoable
from houdini_mcp.logs import get_logger

_log = get_logger("execute")

MAX_OUTPUT = 8000


@tool(code=True)
@undoable("Run Python")
def run_python(code: str, comment: str) -> dict[str, Any]:
    """Run Python inside Houdini. Use only when no dedicated tool can do the job.

    `hou` is already imported. Put the value you want back in the `result` variable; print
    output is returned too. Call HScript with `hou.hscript("opparm ...")`.

    **Do not use it for caches, renders or exports** - use run_rop / write_cache / the
    export tools of each package. Do not use it to look up parameter names, menus or node
    types either - list_parms(search=), parm_info, node_type_info and
    list_node_types(query=) do that.

        code:    "geo = hou.node('/obj/castle')\\n"
                 "result = [n.name() for n in geo.children()]"
        comment: "Why: quickly list node names"

    Arbitrary code runs in the user's scene, so write scene-changing code carefully. It is
    wrapped in one Undo group, but irreversible actions (writing files, etc.) are not undone.

    Args:
        code: Python code to run.
        comment: What and why, in English. Logged together with the code. Required.
    """
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Say what this code is for."
        )
    if not code or not code.strip():
        raise ValueError("code is empty.")

    _log.info("run_python: %s", comment.strip())
    _log.debug("code:%s%s", "\n", code)

    namespace: dict[str, Any] = {"hou": hou, "__name__": "__mcp_exec__"}
    stdout = io.StringIO()

    try:
        with contextlib.redirect_stdout(stdout):
            exec(compile(code, "<mcp>", "exec"), namespace)  # noqa: S102 - intentional escape hatch
    except Exception as exc:
        _log.exception("run_python failed: %s", comment.strip())
        detail = traceback.format_exc().splitlines()
        # Show only the last frame of the user's code. The internal stack is noise.
        raise ValueError(
            f"{type(exc).__name__}: {exc}\n" + "\n".join(detail[-4:])
        ) from exc

    printed = stdout.getvalue()
    result: dict[str, Any] = {"comment": comment.strip()}
    if printed:
        result["stdout"] = printed[:MAX_OUTPUT]
        result["stdout_truncated"] = len(printed) > MAX_OUTPUT
    if "result" in namespace:
        value = namespace["result"]
        try:
            # Values that cannot go out as JSON (hou.Node, Vector ...) are converted to repr beforehand.
            json.dumps(value)
            result["result"] = value
        except (TypeError, ValueError):
            result["result"] = repr(value)[:MAX_OUTPUT]
            result["result_note"] = "Value is not JSON-serializable, so it was converted with repr."
    elif not printed:
        result["note"] = "Neither a result variable nor print output, so there is nothing to return."
    return result
