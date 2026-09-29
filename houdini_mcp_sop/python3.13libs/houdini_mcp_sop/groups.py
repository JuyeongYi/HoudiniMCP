"""그룹을 만드는 툴.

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
    """그룹을 만들고 **실제로 몇 개가 걸렸는지** 돌려준다(GroupCreate SOP).

    세 가지 방식을 조합할 수 있다.

    - pattern: 번호 범위나 표현식. 예: "0-5", "@Cd.r>0.5"
    - bounding_box: 박스 안에 든 것만. (cx,cy,cz,sx,sy,sz) 6개.
    - normal_direction: 이 방향을 normal_angle 안쪽으로 향하는 면만.
      위를 보는 면을 고를 때 (0,1,0) 에 각도 45 같은 식으로 쓴다.

    Args:
        path: 입력 SOP 경로.
        comment: 이 그룹이 무엇을 위한 것인지. 필수. 영어로.
            예: "Top faces of wall, for merlon placement"
        group_name: 만들 그룹 이름. 역할이 드러나게, 영어로. 예: wall_top_faces
        group_type: point / prim / edge / vertex.
        pattern: 번호 범위나 표현식. 비우고 bounding_box 나 normal_direction 만
            쓸 수도 있다. 에지는 "p0-1 p1-2" 처럼 점 쌍으로(mesh_report 의
            samples 를 그대로 넣을 수 있다).
        bounding_box: (중심x, 중심y, 중심z, 크기x, 크기y, 크기z) 6개.
        normal_direction: 기준 방향 (x,y,z).
        normal_angle: normal_direction 에서 몇 도까지 받아줄지.
        keep_by_normals: normal_direction 을 쓸지. normal_direction 을 주면
            자동으로 켜진다.
        name: 노드 이름. 역할이 드러나게. 예: group_wall_top
        display: True 면 표시·렌더 플래그를 새 노드로 옮긴다. 기본 False - 지금 보이는
            노드를 바꾸지 않는다(합치는 노드의 플래그가 새 노드로 넘어가지 않게).
    """
    if group_type not in _GROUP_LISTS:
        raise ValueError(
            f"group_type {group_type!r} 는 모릅니다. "
            f"쓸 수 있는 값: {', '.join(_GROUP_LISTS)}"
        )
    if not group_name or not group_name.strip():
        raise ValueError("group_name 이 비어 있습니다. 역할이 드러나는 이름을 주세요.")
    if bounding_box is not None and len(bounding_box) != 6:
        raise ValueError(
            f"bounding_box 는 값 6개(중심 x,y,z + 크기 x,y,z)가 필요합니다. "
            f"받은 것: {list(bounding_box)}"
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
            f"그룹 {group_name!r} 에 아무것도 걸리지 않았습니다. pattern/bounding_box/"
            f"normal_direction 을 넓혀 보세요. list_attributes 로 표현식에 쓴 "
            f"어트리뷰트가 실제로 있는지도 확인하세요."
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
