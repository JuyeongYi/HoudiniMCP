"""Tools that create geometry from scratch.

입력이 없는 생성 노드라 `_common.build` 를 쓰지 않고 직접 만든다. 만든 뒤
쿡해서 결과 통계를 돌려주는 것은 같다 — 원뿔이 뒤집혔는지, 점이 몇 개 나왔는지
모델이 다시 묻지 않아도 되어야 한다.

노드 이름은 역할이 드러나게 짓는다. box1, geo2 같은 기본 이름을 쓰지 않는다.
"""

from __future__ import annotations

from typing import Any, Literal, Sequence

import hou

from houdini_mcp import tool, undoable

from ._common import (
    geometry_of,
    report,
    require_comment,
    require_sop,
    rollback_on_error,
    same_network,
    set_comment,
    set_menu,
    set_parms,
    snapshot,
    vec3,
)

# 셰이프 이름 -> (노드 타입, 크기 파라미터 이름들, 분할 파라미터 이름들)
# 크기 파라미터가 노드마다 다르다. box 는 sizex/sizey/sizez, sphere 는
# radx/rady/radz, tube 는 rad1/rad2/height 다. 하나로 묶어 두면 모델이
# 노드마다 다른 이름을 외우지 않아도 된다.
_SHAPES: dict[str, dict[str, Any]] = {
    "box": {"type": "box", "size": ("sizex", "sizey", "sizez"), "divs": ("divsx", "divsy", "divsz")},
    "sphere": {"type": "sphere", "size": ("radx", "rady", "radz"), "divs": ("rows", "cols")},
    "tube": {"type": "tube", "size": ("rad1", "rad2", "height"), "divs": ("rows", "cols")},
    "grid": {"type": "grid", "size": ("sizex", "sizey"), "divs": ("rows", "cols")},
    "torus": {"type": "torus", "size": ("radx", "rady"), "divs": ("rows", "cols")},
    "circle": {"type": "circle", "size": ("radx", "rady"), "divs": ("divs",)},
    "platonic": {"type": "platonic", "size": ("radius",), "divs": ()},
}

# platonic 의 type 메뉴는 숫자 토큰('0'..'6')이라 이름으로 못 건다. 이름을 받아
# 토큰으로 바꿔 준다.
_PLATONIC = {
    "tetrahedron": "0",
    "cube": "1",
    "octahedron": "2",
    "icosahedron": "3",
    "dodecahedron": "4",
    "soccerball": "5",
    "teapot": "6",
}

_CURVE_TYPES = {"poly": None, "nurbs": "nurbCurve", "bezier": "bezCurve"}


def _require_network(parent: str) -> hou.Node:
    node = hou.node(parent)
    if node is None:
        raise ValueError(
            f"No such network: {parent}. "
            f"Pass the parent that will hold the SOP, e.g. /obj/castle"
        )
    if node.childTypeCategory() != hou.sopNodeTypeCategory():
        raise ValueError(
            f"Cannot create SOPs inside {parent} "
            f"(child category: {node.childTypeCategory().name()}). "
            f"Pass the path of a Geometry object (a geo node under /obj)."
        )
    return node


def _finish(node: hou.SopNode, comment: str, display: bool = False) -> dict[str, Any]:
    """만든 생성 노드를 마무리하고 결과 통계를 붙인다. display=True 면 표시 플래그를 옮긴다."""
    set_comment(node, comment)
    try:
        node.moveToGoodPosition()
    except hou.Error:
        pass
    if display:
        node.setDisplayFlag(True)
        node.setRenderFlag(True)

    geo = geometry_of(node)
    return {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "result": snapshot(geo),
        "warnings": list(node.warnings()),
    }


@tool()
@undoable("Create primitive")
@rollback_on_error("parent")
def create_primitive(
    parent: str,
    shape: Literal["box", "sphere", "tube", "grid", "torus", "circle", "platonic"],
    comment: str,
    name: str | None = None,
    size: Sequence[float] | None = None,
    center: Sequence[float] | None = None,
    rotate: Sequence[float] | None = None,
    divisions: Sequence[int] | None = None,
    prim_type: Literal[
        "poly", "polysoup", "polymesh", "mesh", "nurbs", "bezier", "prim", "points"
    ] = "poly",
    platonic_solid: Literal[
        "tetrahedron", "cube", "octahedron", "icosahedron", "dodecahedron",
        "soccerball", "teapot",
    ] = "cube",
    display: bool = False,
) -> dict[str, Any]:
    """Create a primitive-shape SOP, cook it and return result statistics.

    Size parameter names differ per node type (box sizex, sphere radx, tube
    rad1/rad2/height); here a single `size` is mapped onto the right ones.

    Nodes that default to Primitive type (sphere, tube, circle) are set to
    prim_type="poly", since a Primitive sphere is a single point and is barely
    usable downstream.

    Name nodes for their role (wall_body, tower_shaft), never box1 or geo2.

    Args:
        parent: Network that will hold the SOP, e.g. /obj/castle
        shape: box / sphere / tube / grid / torus / circle / platonic
        comment: Required. What this node is for; saved in the scene, so write it
            in English. E.g. "Wall body, 20 x 4 x 1.2"
        name: Node name that shows its role, e.g. wall_body, tower_shaft
        size: Shape-specific size values. box=(x,y,z), sphere=(rx,ry,rz),
            tube=(rad_bottom, rad_top, height), grid=(x,y), torus=(major,minor),
            circle=(rx,ry), platonic=(radius,). Omit for the node default.
        center: Center position (x,y,z). Omit for the origin.
        rotate: Rotation (rx,ry,rz) in degrees. Omit for none.
        divisions: Division counts. box=(x,y,z), others=(rows,cols), circle=(divs,).
        prim_type: poly / polysoup / polymesh / mesh / nurbs / bezier / prim /
            points. If the shape does not support the value, the error lists the
            valid ones.
        platonic_solid: Only for shape="platonic": tetrahedron / cube /
            octahedron / icosahedron / dodecahedron / soccerball / teapot.
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    require_comment(comment)
    if shape not in _SHAPES:
        raise ValueError(
            f"Unknown shape {shape!r}. Valid values: {', '.join(_SHAPES)}"
        )
    spec = _SHAPES[shape]
    # 노드를 만들기 전에 인자를 검사한다. 만든 뒤에 틀리면 반쯤 된 노드가 남는다.
    if shape == "platonic" and platonic_solid not in _PLATONIC:
        raise ValueError(
            f"Unknown platonic_solid {platonic_solid!r}. "
            f"Valid values: {', '.join(_PLATONIC)}"
        )
    if size is not None and len(size) != len(spec["size"]):
        raise ValueError(
            f"size for {shape} needs {len(spec['size'])} values "
            f"({', '.join(spec['size'])}); got {list(size)}"
        )
    if divisions is not None:
        if not spec["divs"]:
            raise ValueError(f"{shape} does not accept divisions.")
        if len(divisions) != len(spec["divs"]):
            raise ValueError(
                f"divisions for {shape} needs {len(spec['divs'])} values "
                f"({', '.join(spec['divs'])}); got {list(divisions)}"
            )

    network = _require_network(parent)
    node = network.createNode(spec["type"], node_name=name)

    if shape == "platonic":
        node.parm("type").set(_PLATONIC[platonic_solid])
    elif node.parm("type") is not None:
        set_menu(node, "type", prim_type)

    if size is not None:
        set_parms(node, dict(zip(spec["size"], (float(v) for v in size))))
    if divisions is not None:
        set_parms(node, dict(zip(spec["divs"], (int(v) for v in divisions))))

    if center is not None:
        tx, ty, tz = vec3(center, (0.0, 0.0, 0.0))
        # platonic 은 t 성분 이름이 t1/t2/t3 다.
        keys = ("t1", "t2", "t3") if shape == "platonic" else ("tx", "ty", "tz")
        set_parms(node, dict(zip(keys, (tx, ty, tz))))
    if rotate is not None:
        rx, ry, rz = vec3(rotate, (0.0, 0.0, 0.0))
        set_parms(node, {"rx": rx, "ry": ry, "rz": rz})

    return _finish(node, comment, display=display)


@tool()
@undoable("Create curve")
@rollback_on_error("parent")
def create_curve(
    parent: str,
    points: Sequence[Sequence[float]],
    comment: str,
    name: str | None = None,
    closed: bool = False,
    curve_type: Literal["poly", "nurbs", "bezier"] = "poly",
    display: bool = False,
) -> dict[str, Any]:
    """Create a curve from a list of points.

    The Houdini 22 Curve SOP stores coordinates as drawn viewer geometry, not as
    parameters, so it cannot be filled by script. Instead this places the points
    with an Add SOP and joins them into one polygon; the coordinates stay as
    parameters a person can edit later.

    NURBS/Bezier curves are made by adding a Convert SOP after the Add SOP.

    Args:
        parent: Network that will hold the SOP, e.g. /obj/castle
        points: List of point coordinates, e.g. [[0,0,0], [1,2,0], [3,0,0]]
        comment: Required. What this curve is, in English.
        name: Node name that shows its role, e.g. tower_profile, path_spine
        closed: Whether to join the last point back to the first.
        curve_type: poly / nurbs / bezier.
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    require_comment(comment)
    if curve_type not in _CURVE_TYPES:
        raise ValueError(
            f"Unknown curve_type {curve_type!r}. "
            f"Valid values: {', '.join(_CURVE_TYPES)}"
        )
    if len(points) < 2:
        raise ValueError(f"At least 2 points are required; got {len(points)}")
    for index, point in enumerate(points):
        if len(point) != 3:
            raise ValueError(
                f"Point {index} has {len(point)} values. Pass 3 values (x, y, z)."
            )

    network = _require_network(parent)
    node = network.createNode("add", node_name=name)
    node.parm("points").set(len(points))
    for index, point in enumerate(points):
        node.parmTuple(f"pt{index}").set(tuple(float(v) for v in point))
    node.parm("prims").set(1)
    node.parm("prim0").set(f"0-{len(points) - 1}")
    node.parm("closed0").set(int(bool(closed)))

    to_type = _CURVE_TYPES[curve_type]
    if to_type is None:
        return _finish(node, comment, display=display)

    # Add SOP 은 폴리곤만 만든다. NURBS/Bezier 는 Convert 를 붙인다.
    node.setName(f"{node.name()}_points", unique_name=True)
    set_comment(node, f"{comment} (control points)")
    convert = network.createNode("convert", node_name=name)
    convert.setFirstInput(node)
    convert.parm("totype").set(to_type)
    return _finish(convert, comment, display=display)


@tool()
@undoable("Copy to points")
@rollback_on_error("source")
def copy_to_points(
    source: str,
    target: str,
    comment: str,
    name: str | None = None,
    target_group: str = "",
    pack: bool = False,
    pivot: Literal["origin", "centroid"] = "centroid",
    use_target_orientation: bool = True,
    display: bool = False,
) -> dict[str, Any]:
    """Copy the source geometry onto each point of the target.

    Returns the source and target point counts (`inputs`) so the size of the result
    is explained: copying a box onto 100k points gives 600k prims, so check the
    numbers.

    Args:
        source: SOP path of the geometry to copy.
        target: SOP path whose points are the copy locations.
        comment: Required. What is copied and why, in English.
        name: Node name that shows its role, e.g. copy_merlons
        target_group: Group/pattern to use only some target points, e.g. "@type==1"
        pack: If True, pack the copies; saves a lot of memory for large counts.
        pivot: origin / centroid. Which part of the source is placed on each point.
        use_target_orientation: Whether to rotate by the target points' N/up/orient
            attributes. Create orient with create_attribute(attrib_type="vector4").
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    source_node, source_geo = _geometry_pair(source, "source")
    target_node, target_geo = _geometry_pair(target, "target")
    if not same_network(source_node, target_node):
        raise ValueError(
            f"source and target are in different networks: "
            f"{source_node.parent().path()} vs {target_node.parent().path()}. "
            f"Pass two SOPs in the same network."
        )

    # before/delta 는 소스 기준이다. 타깃 점 수는 inputs 에 따로 담는다 —
    # 결과 크기가 왜 그만큼인지(소스 x 타깃 점 수) 바로 읽히게 하려는 것이다.
    before = snapshot(source_geo)
    inputs = {
        "source": {
            "path": source_node.path(),
            "points": source_geo.pointCount(),
            "prims": source_geo.primCount(),
        },
        "target": {
            "path": target_node.path(),
            "points": target_geo.pointCount(),
        },
    }

    require_comment(comment)
    node = source_node.parent().createNode("copytopoints::2.0", node_name=name)
    node.setFirstInput(source_node)
    node.setInput(1, target_node)
    set_comment(node, comment)
    node.parm("targetgroup").set(target_group)
    node.parm("pack").set(int(bool(pack)))
    node.parm("useimplicitn").set(int(bool(use_target_orientation)))
    set_menu(node, "pivot", pivot)
    try:
        node.moveToGoodPosition()
    except hou.Error:
        pass
    if display:
        node.setDisplayFlag(True)
        node.setRenderFlag(True)
    return report(node, before, extra={"inputs": inputs})


@tool()
@undoable("Merge SOPs")
@rollback_on_error("inputs")
def merge_sops(
    inputs: list[str],
    comment: str,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Merge several SOPs into one (Merge SOP), reporting per-input counts and attributes that differ between inputs.

    Merge fills an attribute that exists on only some inputs with defaults (0, empty
    string) for the others. Houdini only signals this as an "attribute mismatch"
    warning, so `attribute_mismatch` here names which inputs lack which attributes.
    A typical case: Cd on one input only leaves the rest black.

    All inputs must be in the same network. Order is the input index. To add inputs
    later, wire them into this node's next input index with connect_nodes.

    Args:
        inputs: SOP paths to merge; they become inputs 0, 1, 2 ... in order. At
            least one. E.g. ["/obj/house/walls", "/obj/house/roof"]
        comment: Required. What is merged and why, in English. E.g. "Final assembly
            of the house"
        name: Node name that shows its role, e.g. merge_house
        display: If True, move the display/render flags to this merge. Default False
            leaves the currently displayed node alone. Pass True for the final
            assembly node.
    """
    if not inputs:
        raise ValueError("inputs is empty. Pass at least one SOP path to merge.")
    nodes: list[hou.SopNode] = []
    geos: list[Any] = []
    for index, path in enumerate(inputs):
        node, geo = _geometry_pair(path, f"inputs[{index}]")
        nodes.append(node)
        geos.append(geo)
    network = nodes[0].parent()
    strays = [n.path() for n in nodes if n.parent() != network]
    if strays:
        raise ValueError(
            f"inputs are not all in one network. Outside {network.path()}: "
            f"{', '.join(strays)}. Only SOPs in the same geo can be merged; bring geometry "
            f"from another object in first with an Object Merge SOP "
            f"(create_node node_type='object_merge')."
        )

    require_comment(comment)
    node = network.createNode("merge", node_name=name)
    for index, source in enumerate(nodes):
        node.setInput(index, source)
    set_comment(node, comment)
    try:
        node.moveToGoodPosition()
    except hou.Error:
        pass
    if display:
        node.setDisplayFlag(True)
        node.setRenderFlag(True)

    before = {
        key: sum(snapshot(geo)[key] for geo in geos) for key in ("points", "prims", "vertices")
    }
    listed = [
        {"path": n.path(), "comment": n.comment(), "points": g.pointCount(), "prims": g.primCount()}
        for n, g in zip(nodes, geos)
    ]
    return report(
        node,
        before,
        extra={"inputs": listed, "attribute_mismatch": _attribute_mismatch(nodes, geos)},
    )


def _attribute_mismatch(nodes: list[hou.SopNode], geos: list[Any]) -> list[dict[str, Any]]:
    """입력 일부에만 있는 어트리뷰트. Merge 가 나머지 입력 쪽을 기본값으로 채우는 것들이다."""
    if len(geos) < 2:
        return []
    classes = {
        "point": lambda g: g.pointAttribs(),
        "prim": lambda g: g.primAttribs(),
        "vertex": lambda g: g.vertexAttribs(),
        "detail": lambda g: g.globalAttribs(),
    }
    found: list[dict[str, Any]] = []
    for klass, attribs_of in classes.items():
        present = [{a.name() for a in attribs_of(geo)} for geo in geos]
        for attr in sorted(set().union(*present)):
            missing = [nodes[i].path() for i, names in enumerate(present) if attr not in names]
            if missing:
                found.append({"class": klass, "name": attr, "missing_in": missing})
    return found


def _geometry_pair(path: str, label: str) -> tuple[hou.SopNode, Any]:
    try:
        node = require_sop(path)
    except ValueError as exc:
        raise ValueError(f"{label}: {exc}") from exc
    return node, geometry_of(node)
