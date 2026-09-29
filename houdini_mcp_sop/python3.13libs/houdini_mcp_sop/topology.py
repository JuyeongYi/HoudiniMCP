"""Tools that change topology: convert, triangulate, remesh, reduce, transform, delete.

polyedit 와 같은 규약이다. 전후 통계를 비교해 돌려준다. 감면처럼 "얼마나
줄었나"가 곧 결과인 작업은 비교가 없으면 툴이 무의미하다.

triangulate / transform_geometry / delete_geometry 는 얇아 보이지만 남겼다.
triangulate 는 usemaxsides 를 켜야 삼각화가 된다는 실측을, 나머지 둘은
그룹 타입 토큰 변환(단수형 -> 노드 토큰)과 벡터 인자 매핑을 갖고 있다.
base create_node(report=True) 로 만들면 그 지식을 모델이 다시 외워야 한다.
"""

from __future__ import annotations

from typing import Any, Literal, Sequence

from houdini_mcp import tool, undoable

from ._common import (
    build,
    geometry_at,
    report,
    rollback_on_error,
    set_group_type,
    set_menu,
    snapshot,
    vec3,
)

ConvertTo = Literal[
    "poly", "polySoup", "mesh", "nurbCurve", "nurbSurf", "bezCurve", "bezSurf",
    "pasteSurf", "circle", "trimBezSurf", "trimNurbSurf", "tribez", "volume", "vdb",
]
"""Convert SOP totype 토큰(22.0 메뉴 그대로)."""

ConvertFrom = Literal[
    "all", "sphere", "tube", "part", "metaball", "poly", "mesh", "bezCurve",
    "bezSurf", "nurbCurve", "nurbSurf", "pasteSurf", "circle", "tristrip",
    "trifan", "tribez", "volume", "polySoup", "vdb",
]
"""Convert SOP fromtype 토큰(22.0 메뉴 그대로)."""

XformGroup = Literal["guess", "point", "prim", "edge", "breakpoint"]

_REDUCE_TARGETS = {
    "poly_percent": "percentage",
    "pt_percent": "percentage",
    "poly_count": "finalcount",
    "pt_count": "finalcount",
}


@tool()
@undoable("Convert geometry")
@rollback_on_error("path")
def convert_geometry(
    path: str,
    comment: str,
    to_type: ConvertTo,
    from_type: ConvertFrom = "all",
    group: str = "",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Convert primitive types (Convert SOP).

    Use it to turn Primitive spheres/tubes into polygons. Returns per-type prim
    counts after conversion, so you can see whether it actually converted.

    Args:
        path: Input SOP path.
        comment: Required. What is converted and why, in English.
        to_type: Target type: poly / polySoup / mesh / nurbCurve / nurbSurf /
            bezCurve / bezSurf / volume / vdb etc. (Convert SOP tokens).
        from_type: Source type to convert. all means everything; sphere / tube are
            Primitive spheres/tubes.
        group: Target prim pattern. Empty means all.
        name: Node name that shows its role, e.g. convert_sphere_to_poly
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    source, geo = geometry_at(path)
    before = snapshot(geo)

    node = build(source, "convert", comment, name, parms={"group": group}, display=display)
    set_menu(node, "fromtype", from_type)
    set_menu(node, "totype", to_type)

    result = report(node, before)
    if result["after"]["prim_types"] == before["prim_types"]:
        result.setdefault("notes", []).append(
            f"Prim types are unchanged: the Convert SOP could not do {from_type} -> "
            f"{to_type}. To turn polygons into a VDB/volume, do not use Convert; "
            f"create a vdbfrompolygons or isooffset node with create_node."
        )
    return result


@tool()
@undoable("Triangulate")
@rollback_on_error("path")
def triangulate(
    path: str,
    comment: str,
    max_sides: int = 3,
    avoid_slivers: bool = True,
    group: str = "",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Split polygons into triangles (or into polygons of at most a given side count) (Divide SOP).

    Args:
        path: Input SOP path.
        comment: Required. What is triangulated and why, in English.
        max_sides: Maximum sides per polygon. 3 means full triangulation.
        avoid_slivers: Avoid thin, elongated triangles.
        group: Target prim pattern. Empty means all.
        name: Node name that shows its role, e.g. triangulate_for_export
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    if max_sides < 3:
        raise ValueError(f"max_sides must be at least 3: {max_sides}")

    source, geo = geometry_at(path)
    before = snapshot(geo)

    node = build(
        source,
        "divide",
        comment,
        name,
        parms={
            "group": group,
            "convex": 1,
            # usemaxsides 를 끄면 Divide 는 "볼록하게"만 하고 사각형을 그대로 둔다.
            # 삼각형까지 쪼개려면 켜야 한다(실측: 끄면 6면체가 6프림 그대로).
            "usemaxsides": 1,
            "numsides": int(max_sides),
            "avoidsmallangles": int(bool(avoid_slivers)),
        },
            display=display,
        )
    return report(node, before)


@tool()
@undoable("Remesh")
@rollback_on_error("path")
def remesh_geometry(
    path: str,
    comment: str,
    target_size: float = 0.1,
    iterations: int = 3,
    smoothing: float = 0.2,
    group: str = "",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Rebuild the mesh with even triangle size (Remesh SOP).

    Also returns the average edge length before/after (`average_edge_length`), so
    the next call can choose target_size on evidence.

    Args:
        path: Input SOP path.
        comment: Required. What is remeshed and why, in English.
        target_size: Target edge length. Smaller is denser and heavier.
        iterations: Iteration count. Higher is more even but slower.
        smoothing: Smoothing amount 0 to 1. High values blur the shape.
        group: Target prim pattern. Empty means all.
        name: Node name that shows its role, e.g. remesh_rock_surface
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    source, geo = geometry_at(path)
    before = snapshot(geo)
    input_edge = float(geo.averageEdgeLength()) if geo.primCount() else 0.0

    node = build(
        source,
        "remesh",
        comment,
        name,
        parms={
            "group": group,
            "targetsize": float(target_size),
            "iterations": int(iterations),
            "smoothing": float(smoothing),
        },
            display=display,
        )
    result = report(node, before)
    result["average_edge_length"] = {
        "before": input_edge,
        "after": float(node.geometry().averageEdgeLength())
        if result["after"]["prims"]
        else 0.0,
        "target": float(target_size),
    }
    return result


@tool()
@undoable("Reduce polygons")
@rollback_on_error("path")
def reduce_polygons(
    path: str,
    comment: str,
    target: float,
    mode: Literal["poly_percent", "pt_percent", "poly_count", "pt_count"] = "poly_percent",
    group: str = "",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Reduce the polygon count (PolyReduce SOP).

    Returns how much it actually reduced versus the request (`reduction`);
    PolyReduce sometimes cannot hit the requested number exactly, so check it.

    Args:
        path: Input SOP path.
        comment: Required. What is reduced and why, in English.
        target: Percent (0 to 100) when mode is a percent mode, a count when it is
            a count mode.
        mode: poly_percent / pt_percent / poly_count / pt_count.
        group: Target prim pattern. Empty means all.
        name: Node name that shows its role, e.g. reduce_rock_lod1
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    if mode not in _REDUCE_TARGETS:
        raise ValueError(
            f"Unknown mode {mode!r}. Valid values: {', '.join(_REDUCE_TARGETS)}"
        )

    source, geo = geometry_at(path)
    before = snapshot(geo)

    node = build(source, "polyreduce::2.0", comment, name, parms={"group": group}, display=display)
    set_menu(node, "target", mode)
    parm_name = _REDUCE_TARGETS[mode]
    node.parm(parm_name).set(float(target) if parm_name == "percentage" else int(target))

    result = report(node, before)
    measured = "prims" if mode.startswith("poly") else "points"
    achieved = result["after"][measured]
    requested = (
        before[measured] * float(target) / 100.0 if "percent" in mode else float(target)
    )
    result["reduction"] = {
        "mode": mode,
        "requested": requested,
        "achieved": achieved,
        "ratio": (achieved / before[measured]) if before[measured] else 0.0,
    }
    return result


@tool()
@undoable("Transform geometry")
@rollback_on_error("path")
def transform_geometry(
    path: str,
    comment: str,
    translate: Sequence[float] | None = None,
    rotate: Sequence[float] | None = None,
    scale: Sequence[float] | None = None,
    pivot: Sequence[float] | None = None,
    group: str = "",
    group_type: XformGroup = "guess",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Move, rotate and scale geometry, or part of it (Transform SOP).

    Unlike an object-level transform, this changes the **point positions
    themselves** inside the SOP (bakes the geometry). Returns the bounding box
    before/after so you can see whether the direction is right. Two easily
    confused neighbours:

    - To move an **OBJ node** (e.g. `/obj/geo1`) itself, leaving points alone and
      changing only the node's transform matrix, use `set_transform`.
    - To move a **prim on a USD stage** (xformOp), use `set_prim_transform` (lop package).

    Args:
        path: Input SOP path.
        comment: Required. What is moved and why, in English.
        translate: Translation (x,y,z).
        rotate: Rotation (rx,ry,rz) in degrees.
        scale: Scale factors (sx,sy,sz).
        pivot: Pivot point for rotation and scale (x,y,z).
        group: Target pattern. Empty means all.
        group_type: guess / point / prim / edge / breakpoint.
        name: Node name that shows its role, e.g. place_tower_northwest
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    source, geo = geometry_at(path)
    before = snapshot(geo)

    tx, ty, tz = vec3(translate, (0.0, 0.0, 0.0))
    rx, ry, rz = vec3(rotate, (0.0, 0.0, 0.0))
    sx, sy, sz = vec3(scale, (1.0, 1.0, 1.0))
    px, py, pz = vec3(pivot, (0.0, 0.0, 0.0))

    node = build(
        source,
        "xform",
        comment,
        name,
        parms={
            "group": group,
            "tx": tx, "ty": ty, "tz": tz,
            "rx": rx, "ry": ry, "rz": rz,
            "sx": sx, "sy": sy, "sz": sz,
            "px": px, "py": py, "pz": pz,
        },
            display=display,
        )
    set_group_type(node, "grouptype", group_type)
    return report(node, before)


@tool()
@undoable("Delete geometry")
@rollback_on_error("path")
def delete_geometry(
    path: str,
    comment: str,
    group: str,
    group_type: XformGroup = "guess",
    keep_selected: bool = False,
    delete_unused_points: bool = True,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Delete what a group or pattern selects (Blast SOP).

    With keep_selected=True the selection is kept instead and the rest is deleted.
    Returns how many remain, so you can see whether the pattern selected what you
    intended.

    Args:
        path: Input SOP path.
        comment: Required. What is deleted and why, in English.
        group: Group name or pattern to delete, e.g. "@name=debris*", "0-5"
        group_type: guess / point / prim / edge / breakpoint.
        keep_selected: If True, keep only the selection and delete the rest.
        delete_unused_points: Also delete points left unused after deleting prims.
        name: Node name that shows its role, e.g. remove_inner_faces
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    source, geo = geometry_at(path)
    before = snapshot(geo)

    node = build(
        source,
        "blast",
        comment,
        name,
        parms={
            "group": group,
            "negate": int(bool(keep_selected)),
            "removegrp": int(bool(delete_unused_points)),
        },
            display=display,
        )
    set_group_type(node, "grouptype", group_type)
    return report(node, before)
