"""Check a stage before rendering (validate_render).

Rendering is expensive. A frame takes minutes, and if the camera is not set or there are no lights
and a pitch-black picture comes out, all that time is thrown away. Know before launching.

`start_render` runs this check first by default, and if there are errors it does not
start the render.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from ._common import lop_stage, require_node
from ._usdrender import render_checks


@tool()
def validate_render(path: str, settings_prim: str | None = None) -> dict[str, Any]:
    """Scan the stage and check it is ready to render.

    Checks: a RenderSettings prim exists; the camera is set and really is a
    camera; the resolution is sane; there are lights; there is geometry to
    render; materials are assigned; the output path is writable; RenderProduct
    and RenderVar (AOV) prims exist.

    If `errors` is not empty, rendering is pointless. `warnings` mean an image
    will come out but may not be what you intended (no lights, no materials).

    Args:
        path: LOP node path, or a usdrender_rop / karma ROP path. For a ROP,
            the LOP it points to is followed.
        settings_prim: RenderSettings prim to check. Defaults to the stage default.
    """
    node = _resolve_lop(path)
    stage = lop_stage(node)
    result = render_checks(stage, settings_prim)
    result["node"] = node.path()
    result["comment"] = node.comment()
    return result


def _resolve_lop(path: str) -> hou.LopNode:
    """If it is a LOP, as is; if it is a ROP, find the LOP that ROP renders.

    The user usually holds the ROP that has the render button. If we ask them to find the LOP
    themselves from there, the round trips increase.
    """
    node = require_node(path)
    if isinstance(node, hou.LopNode):
        return node

    # usdrender_rop / karma LOP ROP point at the target through loppath.
    for parm_name in ("loppath", "lopoutput"):
        parm = node.parm(parm_name)
        if parm is None:
            continue
        target = parm.evalAsString().strip()
        if not target:
            continue
        candidate = hou.node(target)
        if isinstance(candidate, hou.LopNode):
            return candidate

    # If it does not point at a LOP directly, like the karma ROP in /out, use the display node.
    stage_net = hou.node("/stage")
    if stage_net is not None:
        display = stage_net.displayNode()
        if isinstance(display, hou.LopNode):
            return display

    raise ValueError(
        f"Could not find a LOP to render from {path} "
        f"(type={node.type().name()}). Pass a LOP path under /stage directly."
    )
