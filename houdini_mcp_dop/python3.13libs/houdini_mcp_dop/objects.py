"""Inspect inside the simulation: objects, relationships, solver setup.

A `hou.DopObject` is not a node but **the state of a cooked sim**. So it cannot be seen with
base's `list_children`, which reads the network. Every tool here reads the result after the sim
is cooked - if it has not been cooked yet, 0 objects is normal, and they appear
once `step_simulation` advances one frame.

The existing implementations' `get_dop_object` / `list_dop_objects` return only names and paths.
Here we also give world position, element count, memory, relationships and the fields it has.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from ._common import (
    chain_nodes,
    input_summary,
    require_dopnet,
    require_sim_object,
    solver_nodes,
)
from ._state import (
    field_names,
    is_field,
    memory_of,
    object_summary,
    record_dict,
)


def _empty_hint(dopnet: hou.Node) -> str:
    return (
        f"The sim in {dopnet.path()} has no objects. "
        f"If it has not cooked yet, advance one frame with step_simulation; "
        f"if no objects were added, add them with add_dop_object."
    )


@tool()
def list_dop_objects(dopnet: str, pattern: str = "*") -> dict[str, Any]:
    """List the objects in the cooked simulation with their state.

    Per object: world position, point/prim counts, memory, what affects it, and which
    fields it has. Geometry coordinates are in object space, so world position comes
    from the object transform, not the raw points.

    Args:
        dopnet: DOP network path, e.g. /obj/castle_collapse_sim
        pattern: Object-name pattern, e.g. "tower_*". Default: all.
    """
    net = require_dopnet(dopnet)
    sim = net.simulation()
    objects = sim.findAllObjects(pattern) if pattern != "*" else sim.objects()

    summaries = [object_summary(obj) for obj in objects]
    result: dict[str, Any] = {
        "dopnet": net.path(),
        "frame": hou.frame(),
        "sim_time": round(float(sim.time()), 6),
        "count": len(summaries),
        "total_memory_bytes": int(sim.memoryUsage()),
        "objects": summaries,
    }
    if not summaries:
        result["hint"] = _empty_hint(net)
    return result


def _bucket(key: str, data: hou.DopData) -> str:
    """Kinds of subdata. A pyro object has nearly 30 subdata, so it is only readable when split."""
    if is_field(data):
        return "temp_fields" if key.startswith("__tempfield") else "fields"
    if "Container" in data.dataType() or "Solver" in data.dataType():
        return "containers"
    return "other"


@tool()
def dop_object_info(dopnet: str, name: str, group_subdata: bool = False) -> dict[str, Any]:
    """Deep view of one simulation object: records, subdata, and the creating node with its comment.

    Returns `records` (Basic / Options / relationships) and `subData` (Position, Forces,
    fields ...). Subdata carries name, type and memory only; read field values with
    `field_stats`.

    With `group_subdata=True`, subdata is split into fields / temp fields / containers and
    solvers / other, with counts and memory per kind. Use it to tell which entries are
    fields and which are solver settings.

    Args:
        dopnet: DOP network path.
        name: Object name as shown by list_dop_objects.
        group_subdata: Split subdata into buckets by kind. Default: a flat list.
    """
    net = require_dopnet(dopnet)
    obj = require_sim_object(net, name)

    records: dict[str, Any] = {}
    for record_type in obj.recordTypes():
        rows = obj.records(record_type)
        records[record_type] = [record_dict(row) for row in rows]

    sub_data = []
    for key, data in sorted(obj.subData().items()):
        entry = {"name": key, "data_type": data.dataType(), "memory_bytes": memory_of(data)}
        if group_subdata:
            entry["kind"] = _bucket(key, data)
        sub_data.append(entry)

    creator_path = str(record_dict(obj.record("Basic")).get("creator", ""))
    creator_node = hou.node(creator_path.rsplit("/", 1)[0]) if creator_path else None

    result: dict[str, Any] = {
        "dopnet": net.path(),
        "frame": hou.frame(),
        **object_summary(obj),
        "records": records,
        "fields": field_names(obj),
        "creator_node": creator_node.path() if creator_node is not None else creator_path,
        "creator_comment": creator_node.comment() if creator_node is not None else "",
        "next_steps": [
            f"Read field values with field_stats('{net.path()}', '{name}', '<field>')",
            f"List fields and resolutions with list_dop_fields('{net.path()}', '{name}')",
        ],
    }
    if group_subdata:
        buckets: dict[str, list[dict[str, Any]]] = {
            "fields": [], "temp_fields": [], "containers": [], "other": []
        }
        for entry in sub_data:
            buckets[entry.pop("kind")].append(entry)
        result["sub_data"] = buckets
        result["sub_data_counts"] = {key: len(value) for key, value in buckets.items()}
        result["sub_data_memory_bytes"] = {
            key: sum(e["memory_bytes"] for e in value) for key, value in buckets.items()
        }
    else:
        result["sub_data"] = sub_data
    return result


@tool()
def dop_relationships(dopnet: str) -> dict[str, Any]:
    """Simulation relationships: what affects what, and which constraints exist.

    Includes solver-made relationships (multi-solver links, initial overlap checks) and
    user-made ones (pin, glue, attach). When rigid bodies pass through each other, check
    here that the affector relationships are actually present.

    Args:
        dopnet: DOP network path.
    """
    net = require_dopnet(dopnet)
    sim = net.simulation()

    relationships = []
    for rel in sim.relationships():
        options = record_dict(rel.options())
        relationships.append(
            {
                "name": rel.name(),
                "data_type": rel.dataType(),
                "options": options,
                "memory_bytes": memory_of(rel),
            }
        )

    affectors = {}
    for obj in sim.objects():
        options = record_dict(obj.options())
        affectors[obj.name()] = {
            "affectors": str(options.get("affectors", "")).split(),
            "groups": str(options.get("groups", "")).split(),
        }

    result: dict[str, Any] = {
        "dopnet": net.path(),
        "frame": hou.frame(),
        "count": len(relationships),
        "relationships": relationships,
        "object_affectors": affectors,
    }
    if not relationships and not affectors:
        result["hint"] = _empty_hint(net)
    return result


@tool()
def simulation_info(dopnet: str) -> dict[str, Any]:
    """Whole simulation setup: solvers, timestep, substeps, cache settings, and current state.

    See the current configuration in one call before running. Solvers are listed in merge
    order (static -> rigid -> cloth -> particles -> fluid); a wrong order breaks
    interaction.

    Each solver comes with its input labels and connections, so you can see which input
    takes the sources (Sourcing) and POP forces (Particle Forces etc.).
    `unconnected_nodes` are nodes inside the dopnet that do not reach the output and so
    do not take part in the sim.

    Args:
        dopnet: DOP network path.
    """
    net = require_dopnet(dopnet)
    sim = net.simulation()

    solvers = [
        {
            "path": node.path(),
            "type": node.type().name(),
            "comment": node.comment(),
            "bypassed": node.isBypassed(),
            "inputs": input_summary(node),
        }
        for node in solver_nodes(net)
    ]

    timestep = float(net.evalParm("timestep"))
    substeps = int(net.evalParm("substep"))
    fps = hou.fps()

    in_chain = {n.path() for n in chain_nodes(net)}
    unconnected = [
        {"path": node.path(), "type": node.type().name(), "comment": node.comment()}
        for node in net.children()
        if isinstance(node, hou.DopNode) and node.path() not in in_chain
    ]

    return {
        "dopnet": net.path(),
        "comment": net.comment(),
        "frame": hou.frame(),
        "sim_time": round(float(sim.time()), 6),
        "sim_timestep": round(float(sim.timestep()), 8),
        "object_count": len(sim.objects()),
        "memory_bytes": int(sim.memoryUsage()),
        "timing": {
            "start_frame": int(net.evalParm("startframe")),
            "timestep": timestep,
            "substeps": substeps,
            "effective_step": round(timestep / max(substeps, 1), 8),
            "time_scale": float(net.evalParm("timescale")),
            "fps": fps,
            "playbar_range": [int(v) for v in hou.playbar.frameRange()],
        },
        "cache": {
            "enabled": bool(net.evalParm("cacheenabled")),
            "max_size_mb": int(net.evalParm("cachemaxsize")),
            "to_disk": bool(net.evalParm("cachetodisk")),
            "cache_substeps": bool(net.evalParm("cachesubsteps")),
            "compressed": bool(net.evalParm("compresssims")),
        },
        "solvers": solvers,
        "output_node": net.displayNode().path() if net.displayNode() else None,
        "unconnected_nodes": unconnected,
        "next_steps": [
            f"Find what is missing with validate_simulation('{net.path()}')",
            "If objects tunnel through each other, raise substeps (set_parms on the dopnet's substep)",
        ],
    }
