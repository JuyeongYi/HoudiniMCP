"""Build the simulation network: dopnet, objects, forces, and the recipe table lookup.

A macro like the existing implementations' `setup_pyro_sim()` makes ten nodes and returns
a single path. Without knowing what was made and why, the model cannot fix it. Here, for
every node made, we return its role and the parameters set, and give what to do next
as `next_steps`.

Assembly is done directly, without calling the shelf macros of `doptoolutils` (they
require a shelf context and fail from MCP - measured). The per-object-type solver / source / readback
method follows the table in `_recipes`, and that table can be previewed with `dop_recipes`.

Source connection (Volume Source / POP Source / Vellum Source) is done by `sources.add_sim_source`.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import (
    chain_nodes,
    create_in,
    described,
    find_solver,
    input_summary,
    require_comment,
    require_dop_node,
    require_dopnet,
    require_sop,
    require_source_object,
    set_comment,
    set_parms,
    set_parms_or_discard,
    solver_merge,
    solver_nodes,
    wire_into_input,
)
from ._recipes import FORCE_INPUTS, base_name, dop_type_exists, input_by_label, recipes

# Name of the null SOP used as the sim input. If the sim points at this null instead of
# the original SOP directly, it follows even if a modifier SOP is inserted in between later.
TO_DOPS = "TO_DOPS"


def _to_dops_null(source: hou.ObjNode) -> tuple[hou.SopNode, bool]:
    """Put a null for the sim input after the original object's display SOP. Reuse it if it exists."""
    existing = source.node(TO_DOPS)
    if existing is not None:
        return existing, False

    display = source.displayNode()
    null = source.createNode("null", TO_DOPS)
    null.setFirstInput(display)
    set_comment(null, "Geometry handed to the DOP network")
    # The display flag stays on the original node. The null is just a connection point at the end of the
    # original chain, so there is no reason to change what the user was looking at.
    try:
        null.moveToGoodPosition()
    except hou.Error:
        pass
    return null, True


def _object_name(dop_object: hou.DopNode) -> str:
    """Name of the sim object the DOP object node makes. The parameter name differs per type."""
    for parm_name in ("object_name", "objname"):
        parm = dop_object.parm(parm_name)
        if parm is not None:
            return parm.evalAsString()
    return dop_object.name()


def _readback_parent(source: hou.ObjNode | None, dop_object: hou.DopNode) -> tuple[hou.ObjNode, bool]:
    """Object to put the readback SOP in. If there is no original, create a geo next to the dopnet."""
    if source is not None:
        return source, False
    parent = dop_object.dopNetNode().parent()
    name = f"{dop_object.name()}_result"
    existing = parent.node(name)
    if existing is not None:
        return existing, False
    geo = create_in(parent, "geo", name, f"Reads {dop_object.name()} back from the simulation")
    return geo, True


def _finish_sop(node: hou.SopNode, display: bool) -> None:
    """Place it and, if display, move the display flag.

    When putting the readback inside the original object, do not move it - leave the node the
    user was looking at. For a newly created readback-only object, that node is the only one, so display it.
    """
    if display:
        node.setDisplayFlag(True)
        node.setRenderFlag(True)
    try:
        node.moveToGoodPosition()
    except hou.Error:
        pass


def _dop_import(parent: hou.ObjNode, dop_object: hou.DopNode, display: bool) -> hou.SopNode:
    """DOP Import SOP that reads back objects with geometry (rigid, cloth, FLIP particles, POP).

    Only objects made by this DOP node are fetched, via the `dopobjscreatedby` expression.
    Hardcoding the object name breaks on nodes that make several, like rbdpackedobject.
    """
    node = parent.createNode("dopimport", f"{dop_object.name()}_import")
    node.parm("doppath").set(dop_object.dopNetNode().path())
    node.parm("importstyle").set("fetch")
    node.parm("pointvels").set("instant")
    node.parm("addtoexistingvel").set(False)
    node.parm("adddopobjectpath").set(True)
    node.parm("objpattern").set(f'`dopobjscreatedby("{dop_object.path()}")`')
    set_comment(node, f"Read {dop_object.name()} back from the simulation")
    _finish_sop(node, display)
    return node


def _dop_import_fields(parent: hou.ObjNode, dop_object: hou.DopNode, display: bool) -> hou.SopNode:
    """DOP Import Fields SOP that reads back containers with only fields (smoke, pyro).

    A container's geometry() is None, so fetch gives an empty result (measured).
    DOP Import Fields fetches the default list (density, vel, temperature, heat, fuel ...)
    by object name (defobj).
    """
    node = parent.createNode("dopimportfield", f"{dop_object.name()}_fields")
    node.parm("doppath").set(dop_object.dopNetNode().path())
    node.parm("defobj").set(_object_name(dop_object))
    set_comment(node, f"Read {dop_object.name()} fields back from the simulation")
    _finish_sop(node, display)
    return node


def _wire_into_solver(
    dopnet: hou.Node, dop_object: hou.DopNode, solver: hou.DopNode, merge_objects: bool
) -> tuple[hou.DopNode | None, bool]:
    """Connect the object to the solver. If the solver merges several objects, go through a merge."""
    if not merge_objects:
        solver.setFirstInput(dop_object)
        return None, False

    upstream = solver.inputs()
    merge = upstream[0] if upstream and upstream[0] is not None else None
    if merge is None or merge.type().name() != "merge":
        merge = create_in(dopnet, "merge", f"{solver.name()}_objects", f"Objects fed into {solver.name()}")
        if upstream and upstream[0] is not None:
            merge.setNextInput(upstream[0])
        solver.setFirstInput(merge)
        merge.setNextInput(dop_object)
        return merge, True

    merge.setNextInput(dop_object)
    return merge, False


@tool()
@undoable("Create DOP network")
def create_dopnet(
    parent: str,
    name: str,
    comment: str,
    gravity: float = -9.81,
    start_frame: int | None = None,
    substeps: int | None = None,
    cache_size_mb: int | None = None,
) -> dict[str, Any]:
    """Create an empty DOP network wired as solver_merge -> gravity -> output (display).

    Same structure as the shelf's "Create New Simulation", but every created node is
    returned with its role. Solvers are hung on solver_merge by `add_dop_object`; see
    `dop_recipes` for which object type pairs with which solver.

    Args:
        parent: Network that will hold the dopnet, normally /obj.
        name: dopnet name that says what is simulated, e.g. castle_collapse_sim.
        comment: Required. What this simulation is for, in English (stored in the scene).
        gravity: Gravity acceleration, Y component. 0 skips the gravity node.
        start_frame: Simulation start frame. Omit for the dopnet default (1).
        substeps: Substeps per frame. Omit for 1; raise it if objects tunnel through each other.
        cache_size_mb: Simulation memory cache limit in MB. Omit for the default (5000).
    """
    require_comment(comment)
    container = hou.node(parent)
    if container is None:
        raise ValueError(f"No such network: {parent}. A DOP network is normally created under /obj.")
    if container.childTypeCategory() != hou.objNodeTypeCategory():
        raise ValueError(
            f"Cannot create a dopnet inside {parent} "
            f"(child category: {container.childTypeCategory().name()}). Pass /obj."
        )

    dopnet = container.createNode("dopnet", node_name=name)
    set_comment(dopnet, comment)
    # The sim container itself has nothing to draw in the viewport. Look at the result with the readback SOP.
    dopnet.setDisplayFlag(False)
    applied = set_parms(
        dopnet, {"startframe": start_frame, "substep": substeps, "cachemaxsize": cache_size_mb}
    )
    created: list[dict[str, Any]] = [described(dopnet, "Simulation container", applied or None)]

    output = dopnet.displayNode() or dopnet.createNode("output", "sim_output")
    set_comment(output, "End of the simulation chain")
    merge = create_in(dopnet, "merge", "solver_merge", "Merges every solver")
    merge.parm("affectortype").set("mutual")
    created.append(described(merge, "Solver merge — every solver hangs off this", {"affectortype": "mutual"}))

    tail: hou.DopNode = merge
    if gravity:
        force = create_in(dopnet, "gravity", "gravity_force", f"Gravity {gravity} on Y")
        force.parmTuple("force").set((0.0, gravity, 0.0))
        # uniquedataname must be turned off so gravity is not attached separately per object.
        force.parm("uniquedataname").set(0)
        force.setNextInput(merge)
        tail = force
        created.append(described(force, "Global gravity", {"force": [0.0, gravity, 0.0]}))

    output.setInput(0, tail)
    created.append(described(output, "Simulation output (display node)"))
    dopnet.layoutChildren()

    return {
        "path": dopnet.path(),
        "created": created,
        "chain": [node.path() for node in chain_nodes(dopnet)],
        "next_steps": [
            "Check object types and their solver/source/readback with dop_recipes()",
            f"Add what to simulate with add_dop_object('{dopnet.path()}', '<object_type>', "
            f"'<comment>', source_object=...). Colliders use object_type='staticobject'",
            f"Check for gaps with validate_simulation('{dopnet.path()}'), then run a few "
            f"frames with test_simulation",
        ],
    }


@tool()
def dop_recipes(object_type: str | None = None) -> dict[str, Any]:
    """Recipe table per DOP object type: solver pairing, source parms, source node, readback method.

    `add_dop_object` and `add_sim_source` follow this table exactly, so read it before
    building. `exists` says whether the type is actually present in this Houdini install
    (the doptoolutils table lists names that are not).

    Columns:
    - solver / alt_solvers: the solver it attaches to, and acceptable alternatives.
    - source_parms: object parms that take the source SOP path. Empty means the source
      goes in through `add_sim_source` instead (smoke, POP).
    - sim_source: source node that add_sim_source creates, and the solver input label.
    - readback: fetch (DOP Import), fields (DOP Import Fields), none (not read back).
    - force_input: solver input label that takes POP/gas forces. None means forces go
      on the output chain.

    Args:
        object_type: Show one type only, e.g. smokeobject, flipobject, vellumobject.
            Omit for all.
    """
    table = recipes()
    if object_type is not None:
        row = table.get(object_type)
        if row is None:
            raise ValueError(
                f"{object_type!r} is not in the recipe table. Known types: {', '.join(sorted(table))}. "
                f"Types outside the table can still be added with add_dop_object(solver_type=...)."
            )
        table = {object_type: row}
    rows = []
    for name, row in sorted(table.items()):
        rows.append(
            {
                "object_type": name,
                "exists": dop_type_exists(name),
                "solver_exists": dop_type_exists(row["solver"]),
                **row,
            }
        )
    return {
        "count": len(rows),
        "recipes": rows,
        "notes": [
            "Pyro: smokeobject_sparse (auto-resize) or smokeobject + pyrosolver. "
            "Wire a Volume Source into the Sourcing input with add_sim_source",
            "FLIP: flipobject (soppath = flipsource SOP output) + flipsolver::2.0. "
            "To keep emitting, source surface with op min through add_sim_source",
            "Vellum: vellumobject has no soppath - geometry goes in displaysoppath, "
            "constraints in constraintsoppath (constraints_sop of add_dop_object)",
            "POP: popobject + popsolver::2.0; particles come from the POP Source made by add_sim_source",
        ],
    }


@tool()
@undoable("Add DOP object")
def add_dop_object(
    dopnet: str,
    object_type: str,
    comment: str,
    source_object: str | None = None,
    name: str | None = None,
    solver_type: str | None = None,
    parms: dict[str, Any] | None = None,
    constraints_sop: str | None = None,
    create_import: bool = True,
) -> dict[str, Any]:
    """Add an object to the simulation, wire its solver and readback, and describe everything created.

    Behaviour per type follows the `dop_recipes` table.

    1. Types with source parms (rigid, collider, cloth, FLIP, Vellum ...) get a `TO_DOPS`
       null placed inside the source object, and its path is set (soppath; Vellum uses
       displaysoppath).
    2. The paired solver is found or created and wired; solvers that merge objects go
       through a merge node.
    3. The solver is plugged into the dopnet's solver_merge.
    4. A readback SOP is created: DOP Import (fetch) for objects with geometry, DOP Import
       Fields for smoke/pyro containers. None for colliders.

    Smoke containers and POP objects take their source through `add_sim_source`, not the
    object, so source_object is optional for them; if given, the readback SOP goes there.

    Args:
        dopnet: DOP network path, e.g. /obj/castle_collapse_sim.
        object_type: DOP object type, one of the object_type values in dop_recipes:
            rbdobject (rigid body), staticobject (collider), rbdpackedobject (packed
            pieces), smokeobject_sparse (pyro), flipobject (FLIP), vellumobject (Vellum),
            popobject (particles), etc.
        comment: Required. The role of this object in the sim, in English,
            e.g. "Tower blocks, active rigid bodies".
        source_object: geo node under /obj to feed in, e.g. /obj/falling_box. Required for
            types with source parms. For FLIP, a geo displaying the flipsource SOP; for
            Vellum, a geo displaying the geometry output of Vellum Constraints.
        name: DOP node name that shows its role, e.g. tower_blocks_rbd.
        solver_type: Only to override the table's solver, e.g. bulletrbdsolver, smokesolver::2.0.
        parms: Parameters to set on the DOP object node, e.g. {"divsize": 0.05}. Vectors as lists.
        constraints_sop: vellumobject only. Path of the constraints output SOP of Vellum
            Constraints (set on constraintsoppath), e.g. /obj/flag/OUT_constraints.
        create_import: Whether to create the node that reads results back into SOPs.
            Automatically off for colliders.
    """
    require_comment(comment)
    net = require_dopnet(dopnet)

    table = recipes()
    recipe = table.get(object_type)
    if recipe is None and solver_type is None:
        raise ValueError(
            f"Unknown solver pairing for {object_type!r}. Pass solver_type too, "
            f"or use a known type: {', '.join(sorted(table))}. See dop_recipes() for the table."
        )
    if not dop_type_exists(object_type):
        hint = " FLIP is flipobject." if object_type == "flipfluidobject" else ""
        raise ValueError(
            f"{object_type!r} is not a DOP type in this Houdini install.{hint} "
            f"Use a type with exists=True in dop_recipes()."
        )
    chosen_solver = solver_type or recipe["solver"]
    merge_objects = True if recipe is None else recipe["merge_objects"]
    role = "DOP object" if recipe is None else recipe["role"]
    source_parms = ["soppath"] if recipe is None else recipe["source_parms"]
    readback = "fetch" if recipe is None else recipe["readback"]
    if constraints_sop is not None and object_type != "vellumobject":
        raise ValueError("constraints_sop applies to vellumobject only. Omit it for other types.")

    source = require_source_object(source_object) if source_object else None
    created: list[dict[str, Any]] = []
    dop_object = create_in(net, object_type, name, comment)
    is_passive = object_type in ("staticobject", "terrainobject")

    wanted: dict[str, Any] = {"active": 0 if is_passive else None}
    live_source_parms = [p for p in source_parms if dop_object.parm(p) is not None]
    null, made_null = None, False
    if live_source_parms:
        if source is None:
            dop_object.destroy()
            raise ValueError(
                f"{object_type} takes its source geometry through {', '.join(live_source_parms)}. "
                f"Pass a geo path under /obj as source_object."
            )
        null, made_null = _to_dops_null(source)
        if made_null:
            created.append(described(null, "Geometry handed to the simulation"))
        for parm_name in live_source_parms:
            wanted[parm_name] = null.path()
        wanted["usetransform"] = 1
        wanted["objpath"] = source.path()
    if constraints_sop is not None:
        wanted["constraintsoppath"] = require_sop(constraints_sop, "constraints_sop").path()

    # The parameters that exist differ per object type. Those that do not exist are silently skipped.
    applied = set_parms(
        dop_object,
        {k: v for k, v in wanted.items() if v is not None and dop_object.parm(k) is not None},
    )
    if parms:
        applied.update(set_parms_or_discard(dop_object, parms, null if made_null else None))
    created.append(described(dop_object, role, applied))

    solver = find_solver(net, chosen_solver)
    reused_solver = solver is not None
    if solver is None:
        solver = create_in(
            net, chosen_solver, f"{base_name(chosen_solver)}_solver", f"Solver for {object_type} objects"
        )
        created.append(described(solver, f"Solver driving {object_type}"))

    merge, made_merge = _wire_into_solver(net, dop_object, solver, merge_objects)
    if made_merge and merge is not None:
        created.append(described(merge, f"Collects objects for {solver.name()}"))

    top = solver_merge(net)
    if top is None:
        raise ValueError(
            f"{net.path()} has no merge node to collect solvers. If it was not made by "
            f"create_dopnet, create a merge, wire it to the output, and call again."
        )
    if solver.path() not in [n.path() for n in top.inputs() if n is not None]:
        top.setNextInput(solver)

    import_node = None
    if create_import and readback != "none":
        parent, made_parent = _readback_parent(source, dop_object)
        if made_parent:
            created.append(described(parent, "Holds the simulation read-back"))
        if readback == "fields":
            import_node = _dop_import_fields(parent, dop_object, display=made_parent)
            created.append(described(import_node, "Simulation fields read back into SOPs"))
        else:
            import_node = _dop_import(parent, dop_object, display=made_parent)
            created.append(described(import_node, "Simulation result read back into SOPs"))

    net.layoutChildren()

    next_steps = []
    if recipe and recipe["sim_source"]:
        next_steps.append(
            f"Wire a {recipe['sim_source']['node_type']} into the "
            f"'{recipe['sim_source']['solver_input']}' input of {solver.name()} with "
            f"add_sim_source('{net.path()}', '<source SOP>', '{dop_object.name()}', ...)"
        )
    if object_type == "vellumobject" and constraints_sop is None:
        next_steps.append(
            "constraints_sop was not given. Unless the second output (constraints) of Vellum "
            "Constraints is nulled out and set on constraintsoppath, the cloth falls apart with no constraints"
        )
    if live_source_parms == [] and source_parms and "soppath" in source_parms:
        next_steps.append(
            f"{object_type} has no soppath. Find the source-taking parameter with list_parms and set it yourself"
        )
    if is_passive:
        next_steps.append("Passive objects have nothing to read back, so no readback node was created")
    next_steps += [
        f"Check for missing connections and solver pairing with validate_simulation('{net.path()}')",
        f"Do a low-resolution trial run with test_simulation('{net.path()}', 1, 10)",
    ]
    if import_node is not None:
        next_steps.append(f"Inspect the result with geometry_stats on {import_node.path()}")

    return {
        "dopnet": net.path(),
        "object": dop_object.path(),
        "sim_object_name": _object_name(dop_object),
        "solver": solver.path(),
        "solver_reused": reused_solver,
        "readback": readback if create_import else "none",
        "created": created,
        "chain": [node.path() for node in chain_nodes(net)],
        "next_steps": next_steps,
    }


def _pick_force_solver(net: hou.Node, target_solver: str | None, force_type: str) -> hou.DopNode:
    """The solver that takes POP/gas forces. If not given, the one solver with a force input."""
    if target_solver:
        return require_dop_node(target_solver)
    candidates = [s for s in solver_nodes(net) if base_name(s.type().name()) in FORCE_INPUTS]
    if len(candidates) == 1:
        return candidates[0]
    listed = ", ".join(s.path() for s in candidates) or "(none)"
    raise ValueError(
        f"{force_type} is a force wired into a solver input. Choose the solver with target_solver. "
        f"Solvers with force inputs: {listed}. If there is no solver, create one first with add_dop_object."
    )


@tool()
@undoable("Add DOP force")
def add_dop_force(
    dopnet: str,
    force_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, Any] | None = None,
    affect_objects: str | None = None,
    target_solver: str | None = None,
) -> dict[str, Any]:
    """Insert a force node in the right place and report what changed.

    The force type decides where it goes.

    - DOP forces (gravity, windforce, drag, fan, uniformforce ...) go on the output
      chain after the solvers and attach as data to every object, like the gravity made
      by create_dopnet.
    - POP forces (popforce, popwind, popdrag ...) and gas microsolvers (gas*) plug into a
      solver input: popsolver takes them chained after the sources, vellumsolver on
      Particle Forces, flipsolver on Particle Velocity, pyrosolver on Velocity Update
      (Forces for sparse). With several solvers, pick one with target_solver.

    Args:
        dopnet: DOP network path.
        force_type: Force node type. DOP forces: gravity, windforce, drag, fan, pointforce,
            vortexforce, magnetforce, uniformforce. POP forces: popforce, popwind, popdrag,
            popattract. Gas: gasturbulence etc. Find types with list_node_types('Dop', 'pop*').
        comment: Required. What this force does, in English, e.g. "Side wind pushing the smoke east".
        name: Node name, e.g. side_wind.
        parms: Force node parameters. Vectors as a list or by component name, e.g.
            {"wind": [3, 0, 0]} (popwind), {"forcex": 5.0}. A wrong name returns close
            names and components.
        affect_objects: Object-name pattern the output-chain force affects. Omit for all,
            e.g. "tower_*".
        target_solver: Path of the solver a POP/gas force plugs into. Only for solver-input forces.
    """
    require_comment(comment)
    net = require_dopnet(dopnet)
    solver_input = force_type.startswith(("pop", "gas")) or target_solver is not None

    if solver_input:
        solver = _pick_force_solver(net, target_solver, force_type)
        needle = FORCE_INPUTS.get(base_name(solver.type().name()))
        index = input_by_label(solver, needle) if needle else None
        if index is None:
            labels = ", ".join(f"{i}:{label}" for i, label in enumerate(solver.inputLabels()))
            raise ValueError(
                f"No known input on {solver.path()} ({solver.type().name()}) for {force_type}. "
                f"Input labels: {labels}. POP forces go on popsolver/vellumsolver/flipsolver; "
                f"DOP forces go on the output chain without target_solver."
            )
        force = create_in(net, force_type, name, comment)
        applied = set_parms_or_discard(force, parms) if parms else {}
        wiring = wire_into_input(net, solver, index, force, f"{solver.name()}_forces")
        net.layoutChildren()
        return {
            "dopnet": net.path(),
            "created": [described(force, f"{force_type} on {solver.name()} input {index}", applied)],
            "wired": wiring,
            "solver_inputs": input_summary(solver),
            "chain": [node.path() for node in chain_nodes(net)],
            "next_steps": [
                f"Find the strength parameters with list_parms('{force.path()}')",
                f"Confirm the force has an effect with test_simulation('{net.path()}', 1, 10)",
            ],
        }

    output = net.displayNode()
    if output is None:
        raise ValueError(
            f"{net.path()} has no output node. Create the end of the sim chain (a node with the display flag) first."
        )
    upstream = output.inputs()
    tail = upstream[0] if upstream and upstream[0] is not None else None
    if tail is None:
        raise ValueError(
            f"{output.path()} has no input connected. Wire a solver first with add_dop_object, then add the force."
        )

    force = create_in(net, force_type, name, comment)
    applied = set_parms_or_discard(force, parms) if parms else {}
    if affect_objects is not None and force.parm("group") is not None:
        force.parm("group").set(affect_objects)
        applied["group"] = affect_objects
    if force.parm("uniquedataname") is not None:
        # Attach only one force data of the same name per object.
        force.parm("uniquedataname").set(0)

    force.setNextInput(tail)
    output.setInput(0, force)
    net.layoutChildren()

    return {
        "dopnet": net.path(),
        "created": [described(force, f"{force_type} applied to the whole simulation", applied)],
        "inserted_between": [tail.path(), output.path()],
        "chain": [node.path() for node in chain_nodes(net)],
        "next_steps": [
            f"Find the strength parameters with list_parms('{force.path()}')",
            f"Confirm the force has an effect with test_simulation('{net.path()}', 1, 10)",
        ],
    }
