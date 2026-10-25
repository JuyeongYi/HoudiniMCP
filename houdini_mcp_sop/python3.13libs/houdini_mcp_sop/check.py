"""Tools that inspect existing SOPs: mesh validity, before/after cook comparison.

The manipulation tools of this pack compare before/after only for nodes they created. Nodes made by base's
create_node or by a person have no such report. The tools here recook **any
SOP** and produce a report of the same shape. Both are read-only - they create no
nodes in the scene.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from ._common import OWNERS, prim_type_counts, require_sop, snapshot
from ._mesh import mesh_metrics, mesh_notes

DEFAULT_TOLERANCE = 1e-4
"""Distance for judging overlapping points / degeneracy. A gap invisible at game asset scale (meters)."""


def _output_geometry(node: hou.SopNode, output: int) -> hou.Geometry:
    """Cook and fetch the geometry of the given output. Failures are reported with the next action."""
    outputs = max(1, node.type().maxNumOutputs())
    if not 0 <= output < outputs:
        raise ValueError(
            f"{node.path()} has {outputs} output(s) (0 to {outputs - 1}). "
            f"Pass an output within that range."
        )
    try:
        node.cook(force=True)
    except hou.Error as exc:
        detail = " ".join(node.errors()) or str(exc)
        raise ValueError(
            f"{node.path()} failed to cook: {detail} Check the errors and inputs with "
            f"sop_report, fix the parameters, then call again."
        ) from exc
    geo = node.geometry(output) if output else node.geometry()
    if geo is None:
        raise ValueError(
            f"Could not read geometry from output {output} of {node.path()}. "
            f"Check that its inputs are connected."
        )
    return geo


@tool()
def mesh_report(
    path: str, tolerance: float = DEFAULT_TOLERANCE, output: int = 0
) -> dict[str, Any]:
    """Check mesh integrity: open edges, non-manifold edges, flipped faces, degenerate prims, coincident points.

    Read-only: creates no nodes; runs SOP verbs on a copy of the geometry. Use it
    before a boolean to confirm a solid is closed, after filling holes to confirm
    they are filled, and before export to confirm the mesh is clean.

    Edge checks look at closed polygons only; curves, volumes and packed prims are
    counted in skipped_prims. Problem edges are sampled in `samples` as "p3-7",
    usable directly as an edge group pattern (e.g. the group parameter of a
    groupcreate or polybevel node made with create_node).
    `notes` says what to do about each problem found.

    Args:
        path: SOP node path to check.
        tolerance: Points closer than this count as coincident; faces with area
            <= tolerance^2 count as degenerate. Must be > 0.
        output: Which output of a multi-output SOP to inspect. Usually 0.
    """
    if tolerance <= 0.0:
        raise ValueError(f"tolerance must be greater than 0: {tolerance}")
    node = require_sop(path)
    geo = _output_geometry(node, output)
    metrics = mesh_metrics(geo, tolerance)
    result: dict[str, Any] = {
        "path": node.path(),
        "comment": node.comment(),
        "output": output,
        "prim_types": prim_type_counts(geo),
        **metrics,
    }
    notes = mesh_notes(metrics)
    result["clean"] = not notes
    if notes:
        result["notes"] = notes
    return result


@tool()
def sop_report(
    path: str, compare_to: str | None = None, output: int = 0
) -> dict[str, Any]:
    """Re-cook an existing SOP and compare it before/after against its input.

    Produces, for any SOP, the same before/after report this pack's editing tools
    return. Use it to verify nodes made with create_node, nodes made by a person,
    or a node after changing its parameters. Reports point/prim/vertex count
    changes, bounding box, added/removed attributes and groups, and cook errors and
    warnings. If the cook fails, errors are returned in the result instead of raising.

    `before` is the compare_to node if given, otherwise the first input. For a
    generator with no input, `before` is null.

    Args:
        path: SOP node path to inspect.
        compare_to: SOP path to compare against. Defaults to the first input of path.
        output: Which output of a multi-output SOP to inspect. Usually 0.
    """
    node = require_sop(path)
    reference = _reference(node, compare_to)

    result: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "output": output,
        "display": bool(node.isDisplayFlagSet()),
        "compare_to": reference.path() if reference is not None else None,
    }

    try:
        geo = _output_geometry(node, output)
    except ValueError as exc:
        result.update(
            {
                "cook_ok": False,
                "errors": list(node.errors()) or [str(exc)],
                "warnings": list(node.warnings()),
                "notes": [
                    "The cook failed. Read errors, fix parameters with set_parms or check "
                    "the input connections, then call sop_report again. Do not create "
                    "a new node."
                ],
            }
        )
        return result

    after = snapshot(geo)
    after_layout = _layout(geo)
    result.update({"cook_ok": True, "after": after, "warnings": list(node.warnings())})

    if reference is not None:
        ref_geo = reference.geometry()
        try:
            reference.cook()
            ref_geo = reference.geometry()
        except hou.Error:
            pass
        if ref_geo is not None:
            before = snapshot(ref_geo)
            result["before"] = before
            result["delta"] = {
                key: after[key] - before[key] for key in ("points", "prims", "vertices")
            }
            result["changes"] = _layout_changes(_layout(ref_geo), after_layout)
    else:
        result["before"] = None
        result["attributes"] = {k: v for k, v in after_layout.items() if k != "groups"}
        result["groups"] = after_layout["groups"]

    notes: list[str] = []
    if not node.isDisplayFlagSet():
        display = node.parent().displayNode() if hasattr(node.parent(), "displayNode") else None
        notes.append(
            f"{node.name()} does not have the display flag"
            f"{f' (currently on {display.name()})' if display is not None else ''}. "
            f"To see it in the viewport, move the display flag with set_flags."
        )
    if after["points"] == 0:
        notes.append("The result has no points. Check the group pattern or the inputs.")
    if notes:
        result["notes"] = notes
    return result


def _reference(node: hou.SopNode, compare_to: str | None) -> hou.SopNode | None:
    if compare_to:
        try:
            return require_sop(compare_to)
        except ValueError as exc:
            raise ValueError(f"compare_to: {exc}") from exc
    inputs = [n for n in node.inputs() if n is not None]
    return inputs[0] if inputs else None


def _layout(geo: hou.Geometry) -> dict[str, Any]:
    """Attribute names and group names per owner. Used for before/after comparison."""
    getters = {
        "point": geo.pointAttribs,
        "prim": geo.primAttribs,
        "vertex": geo.vertexAttribs,
        "detail": geo.globalAttribs,
    }
    layout: dict[str, Any] = {owner: sorted(a.name() for a in getters[owner]()) for owner in OWNERS}
    layout["groups"] = {
        "point": sorted(g.name() for g in geo.pointGroups()),
        "prim": sorted(g.name() for g in geo.primGroups()),
        "edge": sorted(g.name() for g in geo.edgeGroups()),
        "vertex": sorted(g.name() for g in geo.vertexGroups()),
    }
    return layout


def _layout_changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """Pick out only the added/removed attributes and groups. Empty dict if nothing changed."""
    changes: dict[str, Any] = {}
    for owner in OWNERS:
        added = sorted(set(after[owner]) - set(before[owner]))
        removed = sorted(set(before[owner]) - set(after[owner]))
        if added or removed:
            changes.setdefault("attributes", {})[owner] = {"added": added, "removed": removed}
    for kind in ("point", "prim", "edge", "vertex"):
        added = sorted(set(after["groups"][kind]) - set(before["groups"][kind]))
        removed = sorted(set(before["groups"][kind]) - set(after["groups"][kind]))
        if added or removed:
            changes.setdefault("groups", {})[kind] = {"added": added, "removed": removed}
    return changes

