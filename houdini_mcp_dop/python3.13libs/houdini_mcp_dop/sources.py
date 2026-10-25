"""Wire SOP-made sources into a simulation object at DOP level (Volume / POP / Vellum Source).

For Pyro, FLIP, particles and Vellum, creating the container alone makes nothing happen.
The source must be attached to the solver's **sourcing input**. A single tool in this module does only that -
not a black-box macro, it returns "made one source node and where it was attached".

| Target object | Source node | Solver input (found by label) |
|---|---|---|
| smokeobject(_sparse) | Volume Source (`volumesource`) | Sourcing |
| flipobject | Volume Source (same rows as Source FLIP) | Sourcing |
| popobject | POP Source(`popsource::2.0`) | Sources |
| vellumobject | Vellum Source(`vellumsource`) | Post-Solve |

Measured (Houdini 22.0.368):

- The field rows of a Volume Source are a multiparm: `numvolumes`, and per row `rank#` (scalar/
  vector), `volume#` (SOP volume name), `vfield#` (DOP field), `voperator#` (copy/add/sub/
  mul/div/max/min/average/guide/blend/none), and the masks `sopmask#`/`sopsdf#`.
  The Source Smoke preset of the initialize menu (`initialize`) sets density/temperature/v->vel all
  to add, and Source FLIP sets surface to min. Here we fill the rows directly instead of using a preset,
  and return exactly what was set.
- pyrosource (Volume Scatter) -> volumerasterizeattributes outputs density/temperature (float
  VDB) and v (vector VDB). Giving this as soppath makes pyrosolver::2.0's density
  rise every frame. The flipsource SOP outputs one surface VDB and a point velocity v.
- POP Source and Vellum Source are nodes with **no inputs**, so they are combined with the existing input by a merge.
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import (
    create_in,
    described,
    input_summary,
    require_comment,
    require_dopnet,
    require_object_node,
    require_sop,
    set_parms_or_discard,
    solver_of,
    wire_into_input,
)
from ._recipes import (
    DEFAULT_OPS,
    FLIP_FIELD_DEFAULTS,
    SOURCE_KINDS,
    SOURCE_NODES,
    VECTOR_FIELDS,
    VOLUME_FIELD_DEFAULTS,
    input_by_label,
)

VolumeOp = Literal["copy", "add", "sub", "mul", "div", "max", "min", "average", "guide", "blend", "none"]


def _sop_volumes(sop: hou.SopNode) -> dict[str, str]:
    """Volume name a SOP outputs -> scalar/vector. Volumes without a name are dropped."""
    geo = sop.geometry()
    if geo is None:
        return {}
    has_name = geo.findPrimAttrib("name") is not None
    found: dict[str, str] = {}
    for prim in geo.prims():
        if not isinstance(prim, (hou.Volume, hou.VDB)):
            continue
        name = prim.attribValue("name") if has_name else ""
        if not name:
            continue
        rank = "scalar"
        if isinstance(prim, hou.VDB) and prim.dataType() == hou.vdbData.Vector3:
            rank = "vector"
        # A vector split into Houdini volumes (v.x v.y v.z) is treated as one vector.
        stem, _, comp = name.rpartition(".")
        if comp in ("x", "y", "z") and stem:
            found[stem] = "vector"
            continue
        found[name] = rank
    return found


def _volume_rows(
    sop: hou.SopNode,
    kind: str,
    fields_map: dict[str, str] | None,
    op: str | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Rows to fill into the Volume Source, and the SOP volumes that were not mapped."""
    volumes = _sop_volumes(sop)
    defaults = FLIP_FIELD_DEFAULTS if kind == "flip" else VOLUME_FIELD_DEFAULTS
    if fields_map is None:
        mapping = {name: defaults[name] for name in volumes if name in defaults}
    else:
        mapping = dict(fields_map)
    missing = [name for name in mapping if name not in volumes]
    if missing or not mapping:
        present = ", ".join(f"{n}({r})" for n, r in volumes.items()) or "(no volumes)"
        raise ValueError(
            f"{sop.path()} has no usable source volumes"
            f"{' - missing names: ' + ', '.join(missing) if missing else ''}. Volumes present: {present}. "
            f"For pyro, build density/temperature/v volumes with pyrosource -> volumerasterizeattributes; "
            f"for FLIP, build a surface volume with flipsource, then pass that SOP. "
            f"If names differ, pass fields_map as {{'SOP volume': 'DOP field'}}."
        )
    rows = []
    for volume, field in mapping.items():
        rank = "vector" if volumes[volume] == "vector" or field in VECTOR_FIELDS else "scalar"
        row_op = op or DEFAULT_OPS[kind].get(field, "add")
        row: dict[str, Any] = {"volume": volume, "field": field, "rank": rank, "op": row_op}
        if kind == "flip" and field == "vel" and "surface" in volumes:
            # FLIP velocity is set only inside the source SDF (same mask as the Source Ocean Layer preset).
            row["sopmask"] = "surface"
        rows.append(row)
    unmapped = [name for name in volumes if name not in mapping]
    return rows, unmapped


def _fill_volume_source(node: hou.DopNode, sop: hou.SopNode, rows: list[dict[str, Any]]) -> None:
    node.parm("input").set("sop")
    node.parm("soppath").set(sop.path())
    node.parm("numvolumes").set(len(rows))
    for index, row in enumerate(rows, start=1):
        node.parm(f"rank{index}").set(row["rank"])
        node.parm(f"volume{index}").set(row["volume"])
        node.parm(f"vfield{index}").set(row["field"])
        node.parm(f"voperator{index}").set(row["op"])
        if row.get("sopmask"):
            node.parm(f"sopmask{index}").set(row["sopmask"])
            node.parm(f"sopsdf{index}").set(1)


@tool()
@undoable("Add simulation source")
def add_sim_source(
    dopnet: str,
    source_sop: str,
    target_object: str,
    comment: str,
    fields_map: dict[str, str] | None = None,
    op: VolumeOp | None = None,
    name: str | None = None,
    constraints_sop: str | None = None,
    parms: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Wire a SOP source into a DOP object's solver sourcing input; returns the created node and its field rows.

    The target object's type decides the source node (sim_source column of `dop_recipes`).

    - smokeobject(_sparse): Volume Source. SOP volumes map to pyro fields (density,
      temperature, flame, fuel, v->vel ...) combined with op (default add).
    - flipobject: Volume Source. surface -> surface with min (default); v -> vel
      copied only inside the surface.
    - popobject: POP Source (soppath). Set emission via parms (emittype, constantrate).
    - vellumobject: Vellum Source (soppath, constraintpath). For continuous sourcing;
      for a one-time initial feed, use source_object/constraints_sop of add_dop_object.

    The solver input is found by label. If it already has a connection, the new node is
    chained or merged so nothing is lost.

    Args:
        dopnet: DOP network path.
        source_sop: Source SOP path. Pyro: volumerasterizeattributes output; FLIP:
            flipsource output; POP: the surface/points to emit from; Vellum: the geometry
            output of Vellum Constraints. e.g. /obj/emitter/OUT_source.
        target_object: Name or path of the DOP object node receiving the source, e.g. smoke_container.
        comment: Required. What this source is, in English, e.g. "Burning sphere feeding the pyro".
        fields_map: Volume sources only. {SOP volume name: DOP field name}. Omit to use the
            known names present in the SOP (density, temperature, flame, fuel, burn, heat, v, surface).
        op: Volume sources only. Operation applied to every row. Omit for add (pyro) or min (FLIP surface).
        name: Source node name, e.g. sphere_fuel_source.
        constraints_sop: vellumobject only. Path of the constraints output SOP of Vellum Constraints.
        parms: Extra parameters for the source node, e.g. {"emittype": "surface", "constantrate": 5000}.
    """
    require_comment(comment)
    net = require_dopnet(dopnet)
    target = require_object_node(net, target_object)
    object_type = target.type().name()
    kind = SOURCE_KINDS.get(object_type)
    if kind is None:
        supported = ", ".join(f"{t}({k})" for t, k in SOURCE_KINDS.items())
        raise ValueError(
            f"add_sim_source does not attach sources to {target.path()} ({object_type}). "
            f"Supported targets: {supported}. Rigid bodies and colliders take their geometry via source_object of add_dop_object."
        )
    if kind not in ("volume", "flip") and (fields_map or op):
        raise ValueError(f"fields_map/op apply to volume sources (smoke, FLIP) only. Omit them for {object_type}.")
    if constraints_sop and kind != "vellum":
        raise ValueError("constraints_sop applies to vellumobject targets only.")

    solver, _ = solver_of(target)
    if solver is None:
        raise ValueError(
            f"{target.path()} is not connected to any solver. Check that it was added with add_dop_object, "
            f"and inspect the chain with validate_simulation."
        )
    node_type, needle = SOURCE_NODES[kind]
    index = input_by_label(solver, needle)
    if index is None:
        labels = ", ".join(f"{i}:{label}" for i, label in enumerate(solver.inputLabels()))
        raise ValueError(
            f"No '{needle}' input found on {solver.path()} ({solver.type().name()}). "
            f"Input labels: {labels}. Check the solver pairing with validate_simulation."
        )

    sop = require_sop(source_sop, "source_sop")
    rows: list[dict[str, Any]] = []
    unmapped: list[str] = []
    if kind in ("volume", "flip"):
        rows, unmapped = _volume_rows(sop, kind, fields_map, op)

    node = create_in(net, node_type, name, comment)
    applied: dict[str, Any] = {"soppath": sop.path()}
    if kind in ("volume", "flip"):
        _fill_volume_source(node, sop, rows)
    else:
        node.parm("soppath").set(sop.path())
    if kind == "vellum" and constraints_sop:
        constraint_node = require_sop(constraints_sop, "constraints_sop")
        node.parm("constraintpath").set(constraint_node.path())
        applied["constraintpath"] = constraint_node.path()
    if parms:
        applied.update(set_parms_or_discard(node, parms))

    wiring = wire_into_input(net, solver, index, node, f"{solver.name()}_sources")
    net.layoutChildren()

    result: dict[str, Any] = {
        "dopnet": net.path(),
        "target": target.path(),
        "kind": kind,
        "created": [described(node, f"{kind} source for {target.name()}", applied)],
        "wired": wiring,
        "solver_inputs": input_summary(solver),
        "next_steps": [
            f"Check the source takes effect with test_simulation('{net.path()}', 1, 10) - "
            + ("field max in summary.field_trend should rise" if kind == "volume"
               else "point count in summary.element_trend should grow"),
        ],
    }
    if rows:
        result["fields"] = rows
    if unmapped:
        result["unmapped_volumes"] = unmapped
        result["next_steps"].append(
            f"SOP volumes {', '.join(unmapped)} were not mapped. Call again with fields_map if you need them"
        )
    if "created" in result and wiring.get("merge"):
        result["created"].append({"path": wiring["merge"], "type": "merge", "role": "Merges solver inputs"})
    return result
