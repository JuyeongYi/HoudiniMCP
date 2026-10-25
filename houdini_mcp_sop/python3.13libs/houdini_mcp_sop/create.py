"""Tools that combine SOPs: copy geometry onto points, merge inputs.

Both are nodes with two or more inputs, so they do not use `_common.build` (which wires one input); they are
created and wired directly. They are the same in that they cook after creation and return before/after statistics - the model
should not have to ask again why the result has that size (source x target point count, per-input counts).

The thin wrappers that create primitives/curves (create_primitive, create_curve) were removed. base's
create_node + set_parms does the same job.

Name nodes so that their role shows. Do not use default names such as box1 or geo2.
"""

from __future__ import annotations

from typing import Any, Literal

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
    snapshot,
)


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
            attributes. Create orient with create_attributes([{"name": "orient",
            "class": "point", "type": "vector4", "typeinfo": "quaternion"}]).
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

    # before/delta are relative to the source. The target point count goes separately into inputs -
    # so that it is immediately readable why the result has that size (source x target point count).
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
    """Attributes present on only some inputs. These are the ones Merge fills with defaults on the other inputs."""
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
