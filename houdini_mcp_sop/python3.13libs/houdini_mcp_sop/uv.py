"""Tools that check UV quality.

UV 는 노드를 놓았다고 된 것이 아니다 - 0~1 밖으로 새거나, 아일랜드가 겹치거나,
늘어나 있으면 텍스처가 어긋난다. 그걸 보려면 UV 를 읽어 봐야 한다.

UV 를 만드는 얇은 래퍼(uv_project, auto_uv)는 지웠다. uvproject / uvflatten +
uvlayout / uvunwrap 노드를 base 의 create_node + set_parms 로 만들고 여기 uv_report 로
검사한다. 검사는 numpy 벌크 경로와 SOP verb(connectivity 의 UV 연결)로 한다.
아일랜드 겹침은 아직 재지 않는다 - 점유율과 0~1 이탈만 본다.
"""

from __future__ import annotations

from typing import Any

import hou
import numpy

from houdini_mcp import tool

from ._common import attrib_array, find_attrib, geometry_at

OCCUPANCY_GRID = 64
"""UV 공간을 나눠 볼 격자 해상도. 정점이 닿은 칸을 센다."""

OCCUPANCY_MIN_SAMPLES = OCCUPANCY_GRID * OCCUPANCY_GRID // 4
"""점유율을 믿을 수 있는 최소 UV 정점 수.

점유율은 정점이 닿은 칸만 세므로 성긴 메시에서는 실제 면적보다 훨씬 작게 나온다.
상자 하나(정점 24개)의 점유율이 0.3% 로 나오는 식이다. 표본이 이보다 적으면
reliable=false 로 표시하고 그 값으로 경고하지 않는다."""

def _uv_array(geo: hou.Geometry, uv_attrib: str) -> tuple[numpy.ndarray, str]:
    """UV 를 vertex 에서 먼저 찾고 없으면 point 에서 찾는다.

    UV 는 보통 vertex 어트리뷰트다(솔기에서 한 점이 여러 UV 를 갖기 때문).
    하지만 point 에 있는 경우도 흔해서 양쪽을 본다.
    """
    for owner in ("vertex", "point"):
        try:
            find_attrib(geo, owner, uv_attrib)
        except ValueError:
            continue
        return attrib_array(geo, owner, uv_attrib), owner
    raise ValueError(
        f"Attribute {uv_attrib!r} exists on neither vertices nor points. Create UVs first: "
        f"add a uvproject, uvflatten + uvlayout, or uvunwrap node with create_node, "
        f"then call uv_report on it."
    )


def _island_count(geo: hou.Geometry, uv_attrib: str) -> int | None:
    """UV 아일랜드 수. connectivity verb 를 UV 연결 기준으로 돌려 class 최댓값을 센다.

    씬에 노드를 만들지 않는다. 폴리곤이 없거나 verb 가 실패하면 None.
    """
    if geo.primCount() == 0:
        return None
    verb = hou.sopNodeTypeCategory().nodeVerb("connectivity")
    # connecttype: 0 point, 1 prim. byuv 는 prim 연결을 UV 이음매로 끊는다.
    verb.setParms(
        {"connecttype": 1, "byuv": 1, "uvattrib": uv_attrib, "attribname": "__uv_island"}
    )
    out = hou.Geometry()
    try:
        verb.execute(out, [geo])
    except hou.Error:
        return None
    if out.findPrimAttrib("__uv_island") is None:
        return None
    islands = numpy.frombuffer(
        out.primIntAttribValuesAsString("__uv_island"), dtype=numpy.int32
    )
    return int(islands.max()) + 1 if islands.size else 0


def _uv_metrics(geo: hou.Geometry, uv_attrib: str) -> dict[str, Any]:
    """UV 품질 지표. 전부 numpy 벌크 연산이라 점 루프가 없다."""
    array, owner = _uv_array(geo, uv_attrib)
    uv = array[:, :2].astype(numpy.float64, copy=False)
    if uv.size == 0:
        return {"attribute": uv_attrib, "owner": owner, "count": 0}

    umin, vmin = uv.min(axis=0)
    umax, vmax = uv.max(axis=0)
    outside = numpy.count_nonzero(
        (uv[:, 0] < 0.0) | (uv[:, 0] > 1.0) | (uv[:, 1] < 0.0) | (uv[:, 1] > 1.0)
    )

    # UV 공간을 얼마나 쓰고 있는지 격자 점유로 어림한다. 면적을 정확히 재려면
    # 프림별 UV 폴리곤 면적을 구해야 하는데 그건 파이썬 프림 루프를 부른다.
    # 여기서는 정점 위치만 보고 하한을 낸다 — 그래서 성긴 메시에서는 실제보다
    # 작게 나오고, OCCUPANCY_MIN_SAMPLES 미만이면 reliable=false 로 표시한다.
    inside = uv[(uv[:, 0] >= 0.0) & (uv[:, 0] <= 1.0) & (uv[:, 1] >= 0.0) & (uv[:, 1] <= 1.0)]
    if inside.size:
        cells = numpy.clip((inside * OCCUPANCY_GRID).astype(numpy.int32), 0, OCCUPANCY_GRID - 1)
        occupied = numpy.unique(cells[:, 0] * OCCUPANCY_GRID + cells[:, 1]).size
    else:
        occupied = 0

    return {
        "attribute": uv_attrib,
        "owner": owner,
        "count": int(uv.shape[0]),
        "islands": _island_count(geo, uv_attrib),
        "bbox": {"min": [float(umin), float(vmin)], "max": [float(umax), float(vmax)]},
        "outside_unit_square": {
            "count": int(outside),
            "fraction": float(outside) / float(uv.shape[0]),
        },
        "occupancy": {
            "grid": OCCUPANCY_GRID,
            "cells_used": int(occupied),
            "fraction": float(occupied) / float(OCCUPANCY_GRID * OCCUPANCY_GRID),
            "reliable": bool(uv.shape[0] >= OCCUPANCY_MIN_SAMPLES),
        },
    }


def _uv_notes(metrics: dict[str, Any]) -> list[str]:
    notes: list[str] = []
    outside = metrics.get("outside_unit_square", {})
    if outside.get("count"):
        notes.append(
            f"{outside['fraction']:.1%} of the UVs lie outside 0-1. Unless tiling is "
            f"intended, redo the layout: add a uvlayout node after it with create_node."
        )
    occupancy = metrics.get("occupancy", {})
    if occupancy.get("reliable") and occupancy.get("fraction", 0.0) < 0.05:
        notes.append(
            f"The UVs use only {occupancy['fraction']:.1%} of the 0-1 space, wasting "
            f"texture resolution. Lay them out with a uvlayout node (create_node), or raise "
            f"the scale parameter of the existing uvlayout with set_parms."
        )
    return notes


@tool()
def uv_report(path: str, uv_attrib: str = "uv") -> dict[str, Any]:
    """Check that UVs are laid out properly.

    Returns the UV bounding box, the fraction outside 0-1, the occupancy grid usage
    and the UV island count. Island overlap is not measured; if overlap is
    suspected, re-lay out with a uvlayout node (create_node; UVLayout places islands
    without overlap). "A uvproject was added" does not mean "the UVs are usable":
    run this after making UVs with uvproject / uvflatten + uvlayout / uvunwrap.

    Occupancy counts only grid cells touched by UV vertices, so it is a lower bound
    of the real area. With few samples occupancy.reliable is false; do not judge by
    that value then.

    Args:
        path: SOP node path.
        uv_attrib: UV attribute name. Default uv. Looked up on vertices first, then points.
    """
    _, geo = geometry_at(path)
    metrics = _uv_metrics(geo, uv_attrib)
    result: dict[str, Any] = {"path": path, **metrics}
    notes = _uv_notes(metrics)
    if notes:
        result["notes"] = notes
    return result
