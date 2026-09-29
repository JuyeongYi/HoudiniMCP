"""Check a stage before rendering (validate_render).

렌더는 비싸다. 한 프레임에 몇 분이 걸리는데, 카메라가 안 걸렸거나 라이트가
없어서 새까만 그림이 나오면 그 시간을 통째로 버린다. 걸기 전에 안다.

`start_render` 는 기본적으로 이 점검을 먼저 돌리고, errors 가 있으면 렌더를
시작하지 않는다.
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
    """LOP 이면 그대로, ROP 이면 그 ROP 이 렌더하는 LOP 을 찾아 준다.

    사용자는 보통 렌더 버튼이 달린 ROP 을 손에 들고 있다. 거기서 LOP 을
    직접 찾아 오라고 하면 왕복이 는다.
    """
    node = require_node(path)
    if isinstance(node, hou.LopNode):
        return node

    # usdrender_rop / karma LOP ROP 은 loppath 로 대상을 가리킨다.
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

    # /out 의 karma ROP 처럼 LOP 을 직접 가리키지 않으면 표시 노드를 쓴다.
    stage_net = hou.node("/stage")
    if stage_net is not None:
        display = stage_net.displayNode()
        if isinstance(display, hou.LopNode):
            return display

    raise ValueError(
        f"Could not find a LOP to render from {path} "
        f"(type={node.type().name()}). Pass a LOP path under /stage directly."
    )
