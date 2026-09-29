"""Tools that create groups.

그룹은 만들고 나서 **몇 개가 걸렸는지**가 전부다. 0개가 걸린 그룹은 뒤 공정을
조용히 망가뜨린다. 그래서 create_group 은 반드시 멤버 수를 돌려준다.

멤버 목록 조회(`group_members`)는 base 의 geometry 모듈로 옮겼다 — 컨텍스트를
가리지 않는 조회이기 때문이다.
"""

from __future__ import annotations

from typing import Any, Literal, Sequence

import hou

from houdini_mcp import tool, undoable

from ._common import (
    build,
    geometry_at,
    report,
    rollback_on_error,
    set_group_type,
    snapshot,
    vec3,
)

_GROUP_LISTS = {
    "point": "pointGroups",
    "prim": "primGroups",
    "edge": "edgeGroups",
    "vertex": "vertexGroups",
}


@tool()
@undoable("Create group")
@rollback_on_error("path")
def create_group(
    path: str,
    comment: str,
    group_name: str,
    group_type: Literal["point", "prim", "edge", "vertex"] = "point",
    pattern: str = "",
    bounding_box: Sequence[float] | None = None,
    normal_direction: Sequence[float] | None = None,
    normal_angle: float = 180.0,
    keep_by_normals: bool = False,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Create a group and return **how many elements it actually selected** (GroupCreate SOP).

    Three methods can be combined:

    - pattern: number range or expression, e.g. "0-5", "@Cd.r>0.5"
    - bounding_box: only elements inside the box, 6 values (cx,cy,cz,sx,sy,sz).
    - normal_direction: only faces pointing within normal_angle of this direction.
      To pick upward-facing faces use (0,1,0) with angle 45.

    A group that selects nothing silently breaks later steps; `notes` warns if the
    count is 0.

    Args:
        path: Input SOP path.
        comment: Required. What this group is for, in English.
            E.g. "Top faces of wall, for merlon placement"
        group_name: Name of the group to create; show its role, in English,
            e.g. wall_top_faces
        group_type: point / prim / edge / vertex.
        pattern: Number range or expression. May be empty when only bounding_box
            or normal_direction is used. For edges use point pairs like
            "p0-1 p1-2" (the samples from mesh_report can be passed as-is).
        bounding_box: 6 values (center x,y,z then size x,y,z).
        normal_direction: Reference direction (x,y,z).
        normal_angle: Maximum angle in degrees from normal_direction to accept.
        keep_by_normals: Whether to use normal_direction. Turned on automatically
            when normal_direction is given.
        name: Node name that shows its role, e.g. group_wall_top
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    if group_type not in _GROUP_LISTS:
        raise ValueError(
            f"Unknown group_type {group_type!r}. "
            f"Valid values: {', '.join(_GROUP_LISTS)}"
        )
    if not group_name or not group_name.strip():
        raise ValueError("group_name is empty. Give a name that shows the group's role.")
    if bounding_box is not None and len(bounding_box) != 6:
        raise ValueError(
            f"bounding_box needs 6 values (center x,y,z + size x,y,z); "
            f"got {list(bounding_box)}"
        )
    direction = vec3(normal_direction, (0.0, 1.0, 0.0))

    source, geo = geometry_at(path)
    before = snapshot(geo)

    node = build(source, "groupcreate", comment, name, display=display)
    node.parm("groupname").set(group_name)
    set_group_type(node, "grouptype", group_type)
    node.parm("groupbase").set(1 if pattern else 0)
    node.parm("basegroup").set(pattern)

    if bounding_box is not None:
        cx, cy, cz, sx, sy, sz = (float(v) for v in bounding_box)
        node.parm("groupbounding").set(1)
        node.parm("boundtype").set(0)
        node.parmTuple("t").set((cx, cy, cz))
        node.parmTuple("size").set((sx, sy, sz))

    if normal_direction is not None or keep_by_normals:
        node.parm("groupnormal").set(1)
        node.parmTuple("dir").set(direction)
        node.parm("angle").set(float(normal_angle))

    result = report(node, before)
    counts = _group_counts(node.geometry(), group_type)
    result["group"] = {
        "name": group_name,
        "type": group_type,
        "count": counts.get(group_name, 0),
    }
    if not counts.get(group_name, 0):
        result.setdefault("notes", []).append(
            f"Group {group_name!r} selected nothing. Widen pattern/bounding_box/"
            f"normal_direction. Also check with list_attributes that the attributes "
            f"used in the expression really exist."
        )
    return result


def _group_counts(geo: hou.Geometry, group_type: str) -> dict[str, int]:
    """만든 직후 그룹 멤버 수. 개수는 C++ 카운터로 얻는다."""
    counts: dict[str, int] = {}
    for group in getattr(geo, _GROUP_LISTS[group_type])():
        if group_type == "point":
            counts[group.name()] = group.pointCount()
        elif group_type == "prim":
            counts[group.name()] = len(group.prims())
        elif group_type == "edge":
            counts[group.name()] = group.edgeCount()
        else:
            counts[group.name()] = len(group.vertices())
    return counts
