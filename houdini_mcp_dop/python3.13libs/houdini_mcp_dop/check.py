"""Find what is missing in the simulation setup before running it.

A sim takes minutes to hours to run once. Finding out 20 minutes later that a source
is not attached or a collider is missing is what this pack tries to prevent.

What is looked at here is **only what can be known without cooking**: network connections, the paths
parameters point to, the frame range, node errors. Whether it really blows up is tried by `test_simulation`
at low resolution. Using the two in this order is the flow this pack recommends.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from ._common import (
    chain_nodes,
    is_solver,
    require_dopnet,
    solver_nodes,
    solver_of,
)
from ._recipes import (
    PAIR_CHECKED,
    SOURCE_KINDS,
    SOURCE_NODES,
    base_name,
    compatible_solvers,
    input_by_label,
    recipes,
)

# Parameter names that point to the source geometry. They differ per object type.
_SOURCE_PARMS = (
    "soppath", "geopath", "source_path", "objpath", "displaysoppath", "constraintsoppath",
    "constraintpath",
)
# Things to warn about if empty. Optional ones like objpath are excluded.
_REQUIRED_SOURCE_PARMS = ("soppath", "geopath", "displaysoppath")

# Solvers that are not odd to run without a collider. No warning is given.
# Gas families (smoke, pyro, fluid containers) have the container itself as the boundary, so
# they are fine without a floor. Rigid, cloth and sand keep falling if there is nothing to hit, so a warning is given.
_NO_COLLIDER_NEEDED = (
    "staticsolver",
    "popsolver",
    "ripplesolver",
    "filamentsolver",
    "smokesolver",
    "pyrosolver",
    "smokesolver_sparse",
    "pyrosolver_sparse",
    "fluidsolver",
)


def _issue(level: str, message: str, fix: str, where: str | None = None) -> dict[str, Any]:
    entry = {"level": level, "message": message, "fix": fix}
    if where:
        entry["node"] = where
    return entry


def _check_chain(net: hou.Node, chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """Whether it is connected through to the output. A node that is not connected does not take part in the sim."""
    issues: list[dict[str, Any]] = []
    if net.displayNode() is None:
        issues.append(
            _issue(
                "error",
                "There is no output node. Without the end of the sim chain, nothing solves.",
                f"Create one with create_node('{net.path()}', 'output', ...) and set its display flag.",
            )
        )
        return issues

    in_chain = {node.path() for node in chain}
    orphans = [
        node
        for node in net.children()
        if isinstance(node, hou.DopNode) and node.path() not in in_chain
    ]
    for node in orphans:
        issues.append(
            _issue(
                "warning",
                f"{node.name()} ({node.type().name()}) is not connected to the output, so "
                "it does not take part in the sim.",
                "Wire it into the chain with connect_nodes, or delete_node it if unneeded.",
                node.path(),
            )
        )
    return issues


def _check_solvers(net: hou.Node, chain: list[hou.DopNode]) -> tuple[list[dict[str, Any]], list[hou.DopNode]]:
    solvers = solver_nodes(net)
    issues: list[dict[str, Any]] = []
    if not solvers:
        issues.append(
            _issue(
                "error",
                "The chain has no solver. Objects alone do nothing.",
                f"Add an object together with its solver via add_dop_object('{net.path()}', "
                "'rbdobject', '<comment>', source_object=...).",
            )
        )
    for solver in solvers:
        if solver.isBypassed():
            issues.append(
                _issue(
                    "error",
                    f"{solver.name()} is bypassed, so it solves nothing.",
                    "Turn bypass off with set_flags.",
                    solver.path(),
                )
            )
        if not [n for n in solver.inputs() if n is not None]:
            issues.append(
                _issue(
                    "error",
                    f"{solver.name()} has no objects connected.",
                    "Add objects with add_dop_object or wire them in with connect_nodes.",
                    solver.path(),
                )
            )
    return issues, solvers


def _check_sources(chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """Whether the source path parameter points at a real node and that node is not empty."""
    issues: list[dict[str, Any]] = []
    for node in chain:
        for parm_name in _SOURCE_PARMS:
            parm = node.parm(parm_name)
            if parm is None:
                continue
            value = parm.evalAsString().strip()
            if not value:
                if parm_name in _REQUIRED_SOURCE_PARMS and not _fed_by_source(node):
                    issues.append(
                        _issue(
                            "warning",
                            f"{parm_name} on {node.name()} is empty. "
                            "This object starts with no geometry.",
                            "Set the source SOP path with set_parms.",
                            node.path(),
                        )
                    )
                continue
            target = hou.node(value)
            if target is None:
                issues.append(
                    _issue(
                        "error",
                        f"{parm_name} on {node.name()} points to a nonexistent node: {value}",
                        "Set the correct path with set_parms; find_nodes can locate it.",
                        node.path(),
                    )
                )
                continue
            issues.extend(_check_source_geometry(node, parm_name, target))
    return issues


def _check_source_geometry(node: hou.DopNode, parm_name: str, target: hou.Node) -> list[dict[str, Any]]:
    """Cook the source SOP and check that geometry really comes out."""
    if not isinstance(target, hou.SopNode):
        return []
    try:
        target.cook()
    except hou.Error as exc:
        return [
            _issue(
                "error",
                f"The source {target.path()} of {node.name()} fails to cook: {exc}",
                "Fix the source SOP's errors first (see node_errors).",
                node.path(),
            )
        ]
    geo = target.geometry()
    if geo is None or (geo.pointCount() == 0 and geo.primCount() == 0):
        return [
            _issue(
                "error",
                f"The source {target.path()} of {node.name()} is empty "
                "(0 points, 0 prims). There is nothing to feed the sim.",
                "Check with geometry_stats that the source SOP actually outputs geometry.",
                node.path(),
            )
        ]
    return []


def _check_colliders(net: hou.Node, solvers: list[hou.DopNode], chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """Whether a collider looks needed but is missing. Rigid bodies falling with no floor are common."""
    needs = [
        solver
        for solver in solvers
        if solver.type().name().split("::", 1)[0] not in _NO_COLLIDER_NEEDED
    ]
    if not needs:
        return []
    has_collider = any(
        node.type().name() in ("staticobject", "terrainobject") for node in chain
    )
    if has_collider:
        return []
    return [
        _issue(
            "warning",
            "There is no collider (staticobject). "
            f"{', '.join(s.name() for s in needs)} has nothing to hit and keeps falling.",
            f"Add a ground with add_dop_object('{net.path()}', 'staticobject', '<comment>', "
            "source_object='<ground /obj geo>').",
        )
    ]


def _fed_by_source(object_node: hou.Node) -> bool:
    """Whether a source node (Volume/POP/Vellum Source) is attached to the object's solver."""
    kind = SOURCE_KINDS.get(object_node.type().name())
    if kind is None:
        return False
    solver, _ = solver_of(object_node)
    if solver is None:
        return False
    node_type, needle = SOURCE_NODES[kind]
    index = input_by_label(solver, needle)
    if index is None or index >= len(solver.inputs()) or solver.inputs()[index] is None:
        return False
    stack = [solver.inputs()[index]]
    seen: set[str] = set()
    while stack:
        node = stack.pop()
        if node.path() in seen:
            continue
        seen.add(node.path())
        if base_name(node.type().name()) == base_name(node_type):
            return True
        stack.extend(n for n in node.inputs() if n is not None)
    return False


def _object_nodes(chain: list[hou.DopNode]) -> list[hou.DopNode]:
    return [node for node in chain if "object" in node.type().name() and not is_solver(node)]


def _check_pairs(chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """Pairing of object and solver. Smoke needs a pyro/smoke solver, FLIP a FLIP solver ..."""
    issues: list[dict[str, Any]] = []
    for node in _object_nodes(chain):
        object_type = node.type().name()
        if object_type not in PAIR_CHECKED:
            continue
        solver, _ = solver_of(node)
        allowed = sorted(compatible_solvers(object_type))
        if solver is None:
            issues.append(
                _issue(
                    "error",
                    f"{node.name()} ({object_type}) is not connected to any solver.",
                    f"Wire it into the first input of {' or '.join(allowed)}; add_dop_object does this automatically.",
                    node.path(),
                )
            )
            continue
        if base_name(solver.type().name()) not in allowed:
            issues.append(
                _issue(
                    "error",
                    f"{node.name()} ({object_type}) is wired to {solver.name()} ({solver.type().name()}). "
                    f"This object only solves with {', '.join(allowed)}.",
                    "Switch to the matching solver; dop_recipes shows the pairing.",
                    node.path(),
                )
            )
    return issues


def _check_sim_sources(chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """Whether objects that need a source to produce anything (smoke, POP) have a source attached."""
    issues: list[dict[str, Any]] = []
    for node in _object_nodes(chain):
        object_type = node.type().name()
        kind = SOURCE_KINDS.get(object_type)
        if kind not in ("volume", "pop") or _fed_by_source(node):
            continue
        popobject_initial = object_type == "popobject" and node.parm("initial_geo") is not None             and node.parm("initial_geo").evalAsString().strip()
        if popobject_initial:
            continue
        issues.append(
            _issue(
                "warning",
                f"The solver of {node.name()} ({object_type}) has no source. "
                + ("The container solves empty." if kind == "volume" else "No particles will be born."),
                f"Wire a {SOURCE_NODES[kind][0]} in with "
                f"add_sim_source(dopnet, '<source SOP>', '{node.name()}', ...).",
                node.path(),
            )
        )
    return issues


def _readback_nodes(net: hou.Node) -> list[hou.SopNode]:
    """DOP Import family SOPs that read this dopnet."""
    found = []
    for type_name in ("dopimport", "dopimport::2.0", "dopimportfield", "dopimportfield::2.0", "dopio"):
        node_type = hou.nodeType(hou.sopNodeTypeCategory(), type_name)
        for sop in node_type.instances() if node_type else ():
            doppath = sop.parm("doppath")
            target = hou.node(doppath.evalAsString()) if doppath is not None else None
            if target is not None and target.path() == net.path():
                found.append(sop)
    return found


def _check_readback(net: hou.Node, chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """Whether the readback node suits the object kind. Reading a container with fetch gives an empty result."""
    table = recipes()
    containers = {
        node.path(): node for node in _object_nodes(chain)
        if table.get(node.type().name(), {}).get("readback") == "fields"
    }
    if not containers:
        return []
    issues: list[dict[str, Any]] = []
    for sop in _readback_nodes(net):
        if base_name(sop.type().name()) != "dopimport":
            continue
        parm = sop.parm("objpattern")
        raw = parm.unexpandedString() if parm is not None else ""
        pattern = parm.evalAsString() if parm is not None else ""
        for path, node in containers.items():
            if path in raw or node.name() in pattern:
                issues.append(
                    _issue(
                        "warning",
                        f"{sop.path()} reads {node.name()} ({node.type().name()}) with DOP Import(fetch). "
                        "A container has no geometry, so the result is empty.",
                        "Read the fields with DOP Import Fields (dopimportfield, defobj=object name). "
                        "add_dop_object creates this for containers.",
                        sop.path(),
                    )
                )
    return issues


def _check_timing(net: hou.Node, solvers: list[hou.DopNode]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    start = int(net.evalParm("startframe"))
    playbar = [int(v) for v in hou.playbar.frameRange()]
    if start < playbar[0]:
        issues.append(
            _issue(
                "warning",
                f"The sim start frame ({start}) is before the playbar start ({playbar[0]}). "
                "Scrubbing the playbar cannot show the first frame.",
                f"Align it with set_parms('{net.path()}', {{'startframe': {playbar[0]}}}) or "
                "set_frame_range.",
            )
        )
    substeps = int(net.evalParm("substep"))
    if substeps <= 1 and any(
        "rigidbody" in s.type().name() or "bullet" in s.type().name() for s in solvers
    ):
        issues.append(
            _issue(
                "info",
                "Substeps is 1. Fast-moving rigid bodies can pass through thin colliders.",
                f"If you see tunneling, raise it with set_parms('{net.path()}', {{'substep': 2}}).",
            )
        )
    return issues


def _check_node_messages(chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for node in chain:
        for text in node.errors():
            issues.append(
                _issue("error", f"{node.name()}: {text}", "Fix the node error, then run again.", node.path())
            )
        for text in node.warnings():
            issues.append(
                _issue("warning", f"{node.name()}: {text}", "Review the warning.", node.path())
            )
    return issues


@tool()
def validate_simulation(dopnet: str) -> dict[str, Any]:
    """Check the simulation setup before running; reports what is missing and how to fix it.

    Checks only what can be known without cooking.

    - Is there an output node; are there nodes not connected to the chain
    - Is there a solver; is it bypassed; does it have objects wired in
    - Do source-path parameters point to real nodes; are those nodes non-empty
    - Do object and solver pair correctly (smoke<->pyro/smoke, FLIP<->FLIP, Vellum<->Vellum, POP<->POP)
    - Do the solvers of smoke/POP objects have sources wired in
    - Do readback nodes suit the object kind (containers must not be read with DOP Import fetch)
    - Is a collider missing where one seems needed
    - Does the start frame match the playbar; are substeps sufficient
    - Do chain nodes carry errors or warnings

    Whether the sim actually blows up cannot be known here. After this passes, run a few
    low-resolution frames with `test_simulation`.

    Args:
        dopnet: DOP network path.
    """
    net = require_dopnet(dopnet)
    chain = chain_nodes(net)

    issues: list[dict[str, Any]] = []
    issues.extend(_check_chain(net, chain))
    solver_issues, solvers = _check_solvers(net, chain)
    issues.extend(solver_issues)
    issues.extend(_check_sources(chain))
    issues.extend(_check_pairs(chain))
    issues.extend(_check_sim_sources(chain))
    issues.extend(_check_readback(net, chain))
    issues.extend(_check_colliders(net, solvers, chain))
    issues.extend(_check_timing(net, solvers))
    issues.extend(_check_node_messages(chain))

    errors = [i for i in issues if i["level"] == "error"]
    warnings = [i for i in issues if i["level"] == "warning"]
    notes = [i for i in issues if i["level"] == "info"]

    objects_in_chain = [
        {"path": node.path(), "type": node.type().name(), "comment": node.comment()}
        for node in _object_nodes(chain)
    ]

    next_steps: list[str] = []
    if errors:
        next_steps.append("Fix the errors first. Running now would produce nothing.")
    elif warnings:
        next_steps.append("Review the warnings, then do a trial run with test_simulation.")
    else:
        next_steps.append(
            f"Nothing is missing from the setup. Do a low-resolution trial run with "
            f"test_simulation('{net.path()}', 1, 10)."
        )

    return {
        "dopnet": net.path(),
        "ok": not errors,
        "counts": {"errors": len(errors), "warnings": len(warnings), "info": len(notes)},
        "errors": errors,
        "warnings": warnings,
        "info": notes,
        "solvers": [{"path": s.path(), "type": s.type().name()} for s in solvers],
        "objects": objects_in_chain,
        "chain_length": len(chain),
        "next_steps": next_steps,
    }
