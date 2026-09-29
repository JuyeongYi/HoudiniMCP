"""Tools that edit polygons: bevel, extrude, bridge, revolve, boolean.

전부 같은 모양이다. 입력 지오메트리를 찍고(before), 노드를 만들어 잇고, 쿡해서
결과를 찍어(after) 둘을 비교해 돌려준다. 모델이 "먹었는지"를 다시 묻지 않아도
되게 하려는 것이다.

22.0 에서 실제로 만들어지는 노드 타입은 이름과 다르다. bevel 은 없고
polybevel::3.0 이, boolean 은 boolean::2.0 이, lathe 는 revolve::2.0 이 뜬다.
파라미터 이름도 버전에 묶여 있으므로 여기서 한 번 고정해 둔다.

build+report 외에 아는 것이 없던 얇은 래퍼(mirror, skin)는 지웠다. base 의
create_node(report=True) 가 같은 전후 리포트를 준다.
"""

from __future__ import annotations

from typing import Any, Literal, Sequence

import hou

from houdini_mcp import tool, undoable

from ._common import (
    build,
    geometry_at,
    geometry_of,
    report,
    require_sop,
    rollback_on_error,
    same_network,
    set_group_type,
    set_menu,
    snapshot,
    vec3,
)
from ._mesh import open_edge_count

_EDGE_GROUP_HINT = (
    "Edge groups are written as point-number pairs: 'p0-1 p1-2', or '*' for all. "
    "A prim number range ('0-11') is not an edge group. "
    "Check existing edge groups with list_groups, or create one first with create_group."
)


@tool()
@undoable("Bevel")
@rollback_on_error("path")
def bevel(
    path: str,
    comment: str,
    offset: float = 0.05,
    group: str = "*",
    group_type: Literal["edge", "point", "prim", "guess"] = "edge",
    divisions: int = 1,
    shape: Literal["round", "chamfer", "crease", "solid", "none"] = "round",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Bevel edges or points (PolyBevel); returns before/after point and prim counts.

    With group_type="edge", `group` is an edge pattern; a prim number range makes
    the cook fail. All edges is "*".

    Args:
        path: Input SOP path.
        comment: Required. What is beveled and why, in English.
            E.g. "Soften wall top edges, 0.05"
        offset: Bevel width. Too large relative to the geometry flips polygons.
        group: Target pattern. Edges: "*" or "p0-1 p1-2"; points/prims: number range.
        group_type: edge / point / prim / guess.
        divisions: Fillet divisions. 1 is angular like a chamfer; higher is rounder.
        shape: round / chamfer / crease / solid / none.
        name: Node name that shows its role, e.g. bevel_wall_top
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    source, geo = geometry_at(path)
    before = snapshot(geo)

    node = build(source, "polybevel", comment, name, display=display)
    set_group_type(node, "grouptype", group_type)
    set_menu(node, "filletshape", shape)
    node.parm("group").set(group)
    node.parm("offset").set(float(offset))
    node.parm("divisions").set(int(divisions))

    try:
        return report(node, before)
    except ValueError as exc:
        if group_type in ("edge", "edges") and "group" in str(exc):
            raise ValueError(f"{exc} {_EDGE_GROUP_HINT}") from exc
        raise


@tool()
@undoable("Extrude faces")
@rollback_on_error("path")
def extrude_faces(
    path: str,
    comment: str,
    distance: float = 0.1,
    inset: float = 0.0,
    group: str = "",
    divisions: int = 1,
    split_type: Literal["elements", "components"] = "elements",
    output_front: bool = True,
    output_side: bool = True,
    output_back: bool = False,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Extrude faces (PolyExtrude). For an inset only, pass distance=0 and inset>0.

    There is no separate inset node in 22.0; the inset parameter of PolyExtrude
    does that job.

    Args:
        path: Input SOP path.
        comment: Required. What is extruded and why, in English.
            E.g. "Extrude merlon tops 0.4 up"
        distance: Extrusion distance. Negative digs inward.
        inset: Amount the extruded face shrinks inward. Positive narrows it.
        group: Target prim pattern. Empty means all.
        divisions: Side divisions.
        split_type: elements (face by face) / components (connected pieces together).
        output_front: Keep the extruded front faces.
        output_side: Create the side faces.
        output_back: Keep the back faces at the original position. Turn on when
            hollowing out.
        name: Node name that shows its role, e.g. extrude_merlon_tops
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    source, geo = geometry_at(path)
    before = snapshot(geo)

    node = build(source, "polyextrude", comment, name, display=display)
    set_menu(node, "splittype", split_type)
    node.parm("group").set(group)
    node.parm("dist").set(float(distance))
    node.parm("inset").set(float(inset))
    node.parm("divs").set(int(divisions))
    node.parm("outputfront").set(int(bool(output_front)))
    node.parm("outputside").set(int(bool(output_side)))
    node.parm("outputback").set(int(bool(output_back)))
    return report(node, before)


@tool()
@undoable("Bridge edges")
@rollback_on_error("path")
def bridge_edges(
    path: str,
    comment: str,
    source_group: str,
    destination_group: str,
    divisions: int = 1,
    keep_input: bool = True,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Create faces between two edge loops (PolyBridge).

    Args:
        path: Input SOP path. Both loops must be in this geometry.
        comment: Required. What is bridged, in English.
        source_group: Edge/prim group name or pattern of the start loop.
        destination_group: Edge/prim group name or pattern of the end loop.
        divisions: Divisions across the bridge.
        keep_input: Keep the original geometry as well.
        name: Node name that shows its role, e.g. bridge_tower_to_wall
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    source, geo = geometry_at(path)
    before = snapshot(geo)

    node = build(source, "polybridge", comment, name, display=display)
    node.parm("srcgroup").set(source_group)
    node.parm("dstgroup").set(destination_group)
    node.parm("srcdivs").set(int(divisions))
    node.parm("dstdivs").set(int(divisions))
    node.parm("keepinputgeo").set(int(bool(keep_input)))

    try:
        return report(node, before)
    except ValueError as exc:
        raise ValueError(f"{exc} {_EDGE_GROUP_HINT}") from exc


@tool()
@undoable("Revolve profile")
@rollback_on_error("path")
def revolve_profile(
    path: str,
    comment: str,
    axis: Sequence[float] | None = None,
    origin: Sequence[float] | None = None,
    divisions: int = 16,
    begin_angle: float = 0.0,
    end_angle: float = 360.0,
    cap: bool = False,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Revolve a profile curve around an axis to make a surface of revolution (lathe).

    There is no lathe node in 22.0; the Revolve SOP does that job.

    Args:
        path: SOP path that outputs the profile curve.
        comment: Required. What is made, in English.
            E.g. "Revolve tower profile into cone roof"
        axis: Axis direction (x,y,z). Default (0,1,0), the Y axis.
        origin: Point the axis passes through (x,y,z). Default the origin.
        divisions: Divisions around the circumference. Higher is smoother.
        begin_angle: Start angle in degrees, for partial revolves.
        end_angle: End angle in degrees. 360 is a full turn.
        cap: Whether to close the ends of a partial revolve.
        name: Node name that shows its role, e.g. revolve_tower_roof
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    source, geo = geometry_at(path)
    before = snapshot(geo)
    if geo.pointCount() < 2:
        raise ValueError(
            f"{path} has only {geo.pointCount()} point(s), so there is no profile to "
            f"revolve. Create a profile curve first with create_curve."
        )

    ax, ay, az = vec3(axis, (0.0, 1.0, 0.0))
    ox, oy, oz = vec3(origin, (0.0, 0.0, 0.0))
    full = abs(end_angle - begin_angle) >= 360.0

    node = build(
        source,
        "revolve",
        comment,
        name,
        parms={
            "dirx": ax,
            "diry": ay,
            "dirz": az,
            "originx": ox,
            "originy": oy,
            "originz": oz,
            "divs": int(divisions),
            "beginangle": float(begin_angle),
            "endangle": float(end_angle),
            "cap": int(bool(cap)),
        },
            display=display,
        )
    set_menu(node, "type", "closed" if full else "openarc")
    return report(node, before)


@tool()
@undoable("Boolean")
@rollback_on_error("path_a")
def boolean_op(
    path_a: str,
    path_b: str,
    comment: str,
    operation: Literal["union", "intersect", "subtract", "shatter", "seam"] = "union",
    subtract_order: Literal["aminusb", "bminusa", "both"] = "aminusb",
    a_is_solid: bool = True,
    b_is_solid: bool = True,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Boolean operation on two meshes (Boolean SOP).

    Before cooking, checks whether both inputs are closed meshes. A solid operation
    on an open mesh silently gives wrong results, so the open edge counts are put
    in the report (`inputs`, `notes`). After filling holes, confirm open_edges is 0
    with mesh_report and call again.

    Args:
        path_a: SOP path of input A.
        path_b: SOP path of input B.
        comment: Required. What is cut and why, in English.
            E.g. "Cut window openings out of wall body"
        operation: union / intersect / subtract / shatter / seam.
        subtract_order: For operation="subtract": aminusb / bminusa / both.
        a_is_solid: Treat A as a filled solid. False treats it as a surface.
        b_is_solid: Treat B as a filled solid.
        name: Node name that shows its role, e.g. cut_windows
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    node_a, geo_a = _side(path_a, "path_a")
    node_b, geo_b = _side(path_b, "path_b")
    if not same_network(node_a, node_b):
        raise ValueError(
            f"path_a and path_b are in different networks: "
            f"{node_a.parent().path()} vs {node_b.parent().path()}. "
            f"Pass two SOPs in the same network."
        )

    open_a, open_b = open_edge_count(geo_a), open_edge_count(geo_b)
    # before/delta 는 A 기준이다. B 쪽 숫자는 inputs 에 따로 담는다.
    before = snapshot(geo_a)
    inputs = {
        "a": dict(snapshot(geo_a), path=node_a.path(), open_edges=open_a),
        "b": dict(snapshot(geo_b), path=node_b.path(), open_edges=open_b),
    }

    node = build(node_a, "boolean", comment, name, extra_inputs=(node_b,), display=display)
    set_menu(node, "booleanop", operation)
    if operation == "subtract":
        set_menu(node, "subtractchoices", subtract_order)
    set_menu(node, "asurface", "solid" if a_is_solid else "surface")
    set_menu(node, "bsurface", "solid" if b_is_solid else "surface")

    result = report(node, before, extra={"inputs": inputs})
    notes = []
    if a_is_solid and open_a:
        notes.append(
            f"A ({node_a.path()}) has {open_a} open edge(s), so it is not a closed solid. "
            f"Use a_is_solid=False for a surface operation, or fill the holes first "
            f"(polyfill via create_node). Then check with mesh_report({node_a.path()}) "
            f"that open_edges is 0."
        )
    if b_is_solid and open_b:
        notes.append(
            f"B ({node_b.path()}) has {open_b} open edge(s), so it is not a closed solid. "
            f"Use b_is_solid=False for a surface operation, or fill the holes first "
            f"(polyfill via create_node). Then check with mesh_report({node_b.path()}) "
            f"that open_edges is 0."
        )
    if notes:
        result["notes"] = notes
    return result


def _side(path: str, label: str) -> tuple[hou.SopNode, hou.Geometry]:
    try:
        node = require_sop(path)
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc
    return node, geometry_of(node)
