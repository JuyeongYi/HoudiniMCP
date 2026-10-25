"""Shared helper 1 for the whole pack - node resolution and assembly, reading the dopnet structure.

`_state.py` reads the state of a cooked sim, `_recipes.py` holds the per-object-type recipe tables,
and `_paths.py` / `_rop.py` hold paths and ROPs. The criterion for splitting this file was
**whether it touches the scene**.

1. **Node resolution and assembly** - takes a dopnet path and validates it, creates nodes and wires
   them up, and attaches comments. For a wrong parameter name, it reports close names and vector components.
2. **Reading the dopnet structure** - which nodes are really connected through to the output, and which
   solver an object is attached to. A node inside the dopnet but outside the chain does not take part in the sim.

Measured (Houdini 22.0.368): the setup macros of `doptoolutils` (`genericConvertToDopObject`)
require a shelf-tool context (`hou.shelves.runningTool()`, `hou.ui`), so the rbd and flip
families fail from MCP. So we do the assembly ourselves and only read data from doptoolutils.
"""

from __future__ import annotations

import difflib
from typing import Any

import hou

from houdini_mcp import codeguard

from ._recipes import base_name, solver_rank

# --------------------------------------------------------------------------
# Node resolution
# --------------------------------------------------------------------------


def require_dopnet(path: str) -> hou.Node:
    """Get a DOP network (dopnet). If it is not one, say what to pass instead."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check /obj with list_children, or create it first with create_dopnet."
        )
    if node.childTypeCategory() != hou.dopNodeTypeCategory():
        hint = ""
        if "solver" in node.type().name():
            hint = (
                " SOP-level solvers (Pyro/Vellum/FLIP/RBD Bullet Solver SOP) are not "
                "supported here. Build a DOP network with create_dopnet instead."
            )
        raise ValueError(
            f"{path} is not a DOP network "
            f"(child category: {node.childTypeCategory().name()}). "
            f"Pass a dopnet path under /obj, e.g. /obj/rbd_sim.{hint}"
        )
    return node


def require_dop_node(path: str) -> hou.DopNode:
    """Get one DOP node inside a dopnet."""
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}. Check the dopnet contents with list_children.")
    if not isinstance(node, hou.DopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a DOP node. "
            f"Pass a node path inside a dopnet."
        )
    return node


def require_object_node(dopnet: hou.Node, target: str) -> hou.DopNode:
    """Get a DOP object node inside a dopnet by path or name."""
    node = hou.node(target) if target.startswith("/") else dopnet.node(target)
    if node is None or not isinstance(node, hou.DopNode) or "object" not in node.type().name():
        objects = [
            f"{child.name()}({child.type().name()})"
            for child in dopnet.children()
            if isinstance(child, hou.DopNode) and "object" in child.type().name()
        ]
        raise ValueError(
            f"{target!r} is not a DOP object node in {dopnet.path()}. "
            f"Object nodes present: {', '.join(objects) or '(none - add one first with add_dop_object)'}."
        )
    return node


def require_source_object(path: str) -> hou.ObjNode:
    """Get the source geometry object (a geo under /obj) to put into the sim."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such object: {path}. "
            f"The source geometry must be a geo node under /obj, e.g. /obj/falling_box"
        )
    if node.childTypeCategory() != hou.sopNodeTypeCategory():
        raise ValueError(
            f"{path} contains no SOPs (child category: {node.childTypeCategory().name()}). "
            f"Pass the path of a Geometry object (a geo node under /obj)."
        )
    if node.displayNode() is None:
        raise ValueError(
            f"{path} has no display SOP, so there is no geometry to feed the sim. "
            f"Build geometry inside it, set the display flag, then call again."
        )
    return node


def require_sop(path: str, what: str) -> hou.SopNode:
    """One SOP node. Also checks that it cooks to geometry."""
    node = hou.node(path)
    if node is None or not isinstance(node, hou.SopNode):
        kind = "no such node" if node is None else f"{node.type().category().name()} node"
        raise ValueError(
            f"{what} must be a SOP node path: {path} ({kind}). "
            f"e.g. /obj/emitter/OUT_source. Use find_nodes to locate one."
        )
    try:
        node.cook(force=False)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"{path} fails to cook: {exc}. Fix the SOP errors first (see node_errors)."
        ) from exc
    return node


def require_sim_object(dopnet: hou.Node, name: str) -> hou.DopObject:
    """Find a simulation object by name. If missing, list the names that exist."""
    sim = dopnet.simulation()
    found = sim.findObject(name)
    if found is None:
        existing = [obj.name() for obj in sim.objects()]
        raise ValueError(
            f"The sim in {dopnet.path()} has no object {name!r}. "
            f"Existing: {', '.join(existing) or '(none - not cooked yet, or no objects)'}. "
            f"If it has not cooked, advance one frame with step_simulation."
        )
    return found


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Say in English what this node is for, "
            "specifically, e.g. 'Falling box rigid body, 2kg'."
        )


def set_comment(node: hou.Node, comment: str) -> None:
    """Attach a comment and show it in the network view."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def _parm_suggestions(node: hou.Node, name: str) -> str:
    """Guidance for a wrong parameter name. Gives close names and vector components together."""
    tuples = {pt.name(): pt for pt in node.parmTuples()}
    names = sorted(set(tuples) | {p.name() for p in node.parms()})
    close = difflib.get_close_matches(name, names, n=6, cutoff=0.5)
    parts = []
    if close:
        described = []
        for candidate in close:
            tuple_parm = tuples.get(candidate)
            if tuple_parm is not None and len(tuple_parm) > 1:
                components = ", ".join(p.name() for p in tuple_parm)
                described.append(f"{candidate}(vector - pass a list or set components {components})")
            else:
                described.append(candidate)
        parts.append(f"Close names: {', '.join(described)}.")
    parts.append("See list_parms for the full list.")
    return " ".join(parts)


def set_parms(node: hou.Node, parms: dict[str, Any]) -> dict[str, Any]:
    """Skip entries whose value is None. Vectors are set via parmTuple. Returns what was actually set.

    A token given to a menu parameter is set as a token; for an integer menu that rejects tokens,
    it is set again by index (File DOP's mode behaves this way - measured).
    """
    applied: dict[str, Any] = {}
    for name, value in parms.items():
        if value is None:
            continue
        parm = node.parm(name)
        if parm is not None:
            codeguard.check_parm_value(parm, value)
            if isinstance(value, str) and parm.parmTemplate().type() == hou.parmTemplateType.Menu:
                set_menu(node, name, value)
            else:
                parm.set(value)
            applied[name] = value
            continue
        tuple_parm = node.parmTuple(name)
        if tuple_parm is None:
            raise ValueError(
                f"{node.type().name()} has no parameter {name!r}. "
                f"{_parm_suggestions(node, name)}"
            )
        if not isinstance(value, (list, tuple)):
            components = ", ".join(p.name() for p in tuple_parm)
            raise ValueError(
                f"{name!r} is a vector with {len(tuple_parm)} components. "
                f"Pass a list, or set the components by name: {components}"
            )
        for component, item in zip(tuple_parm, value):
            codeguard.check_parm_value(component, item)
        tuple_parm.set(tuple(value))
        applied[name] = list(value)
    return applied


def set_parms_or_discard(node: hou.Node, parms: dict[str, Any], *also: hou.Node | None) -> dict[str, Any]:
    """Set parms on the node just created. On failure, delete that node (and also) and re-raise.

    `@undoable` does not roll back on an exception, so one wrongly named parameter would leave
    a half-built node behind, and retrying piles up duplicates like side_wind1 (measured in the GUI).
    """
    try:
        return set_parms(node, parms)
    except Exception:
        for leftover in (node, *also):
            if leftover is not None:
                leftover.destroy()
        raise


def set_menu(node: hou.Node, parm_name: str, token: str) -> None:
    """Set a menu parameter by token. An integer menu that cannot take tokens is set again by index."""
    parm = node.parm(parm_name)
    if parm is None:
        raise ValueError(
            f"{node.type().name()} has no parameter {parm_name!r}. "
            f"{_parm_suggestions(node, parm_name)}"
        )
    items = parm.parmTemplate().menuItems()
    usable = [item for item in items if item != "_separator_"]
    if token not in usable:
        raise ValueError(
            f"{token!r} is not valid for {parm_name}. Valid values: {', '.join(usable)}"
        )
    try:
        parm.set(token)
    except TypeError:
        parm.set(items.index(token))


def create_in(parent: hou.Node, node_type: str, name: str | None, comment: str) -> hou.Node:
    """Create a node in the network and attach a comment."""
    try:
        node = parent.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} node in {parent.path()}. "
            f"Check with list_node_types that the type exists and that the name is not already taken. ({exc})"
        ) from exc
    set_comment(node, comment)
    return node


def described(node: hou.Node, role: str, parms: dict[str, Any] | None = None) -> dict[str, Any]:
    """Describe one created node. A device that keeps setup tools from being black boxes."""
    entry: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "role": role,
        "comment": node.comment(),
    }
    if parms:
        entry["key_parms"] = parms
    return entry


def wire_into_input(
    net: hou.Node, target: hou.Node, index: int, node: hou.Node, merge_name: str
) -> dict[str, Any]:
    """Plug node into input number index of target. If something is already there, wire so it is not lost.

    - If empty, plug in directly.
    - If there is a merge, add to it.
    - If node takes inputs, chain the existing one into node's first input.
    - For a node with no inputs (POP Source, Vellum Source), create a new merge.
    """
    upstream = target.inputs()[index] if index < len(target.inputs()) else None
    label = target.inputLabels()[index] if index < len(target.inputLabels()) else str(index)
    result: dict[str, Any] = {"into": target.path(), "input": index, "label": label}
    if upstream is None:
        target.setInput(index, node)
        result["how"] = "direct"
    elif upstream.type().name() == "merge":
        upstream.setNextInput(node)
        result["how"] = f"added to {upstream.path()}"
    elif node.type().maxNumInputs() > 0:
        node.setInput(0, upstream)
        target.setInput(index, node)
        result["how"] = f"chained after {upstream.path()}"
    else:
        merge = create_in(net, "merge", merge_name, f"Collects inputs for {target.name()} {label}")
        merge.setNextInput(upstream)
        merge.setNextInput(node)
        target.setInput(index, merge)
        result["how"] = f"merged with {upstream.path()} in {merge.path()}"
        result["merge"] = merge.path()
    return result


# --------------------------------------------------------------------------
# Reading the dopnet structure
# --------------------------------------------------------------------------


def output_node(dopnet: hou.Node) -> hou.DopNode | None:
    """The dopnet's display node. The end of the sim chain."""
    return dopnet.displayNode()


def chain_nodes(dopnet: hou.Node) -> list[hou.DopNode]:
    """Every node that actually flows into the display node.

    A node inside the dopnet that is not connected to the output does not take part in the sim.
    """
    out = output_node(dopnet)
    if out is None:
        return []
    seen: dict[str, hou.DopNode] = {out.path(): out}
    stack = [out]
    while stack:
        node = stack.pop()
        for upstream in node.inputs():
            if upstream is None or upstream.path() in seen:
                continue
            seen[upstream.path()] = upstream
            stack.append(upstream)
    return list(seen.values())


def is_solver(node: hou.Node) -> bool:
    return "solver" in base_name(node.type().name())


def solver_nodes(dopnet: hou.Node) -> list[hou.DopNode]:
    """Solver nodes connected to the chain. Returned sorted in merge order."""
    solvers = [node for node in chain_nodes(dopnet) if is_solver(node)]
    return sorted(solvers, key=lambda n: solver_rank(n.type().name()))


def find_solver(dopnet: hou.Node, solver_type: str) -> hou.DopNode | None:
    """Find a solver of the same type in the chain. Ignores the version suffix (::2.0)."""
    base = base_name(solver_type)
    for node in chain_nodes(dopnet):
        if base_name(node.type().name()) == base:
            return node
    return None


def solver_of(object_node: hou.Node) -> tuple[hou.DopNode | None, int | None]:
    """The first solver an object node flows into and its input number. Follows through merges."""
    frontier = [object_node]
    seen = {object_node.path()}
    while frontier:
        node = frontier.pop(0)
        for downstream in node.outputs():
            if downstream.path() in seen:
                continue
            seen.add(downstream.path())
            if is_solver(downstream):
                for index, upstream in enumerate(downstream.inputs()):
                    if upstream is not None and upstream.path() == node.path():
                        return downstream, index
                return downstream, None
            frontier.append(downstream)
    return None, None


def solver_merge(dopnet: hou.Node) -> hou.DopNode | None:
    """The top-level merge node that collects the solvers. The one create_dopnet made."""
    for node in chain_nodes(dopnet):
        if node.type().name() == "merge" and node.name().endswith("solver_merge"):
            return node
    # The name may have changed. Use the merge closest to the output.
    for node in chain_nodes(dopnet):
        if node.type().name() == "merge":
            return node
    return None


def input_summary(node: hou.Node) -> list[dict[str, Any]]:
    """Input labels and connections. Here the model sees where a solver's source and force inputs are."""
    inputs = node.inputs()
    return [
        {"index": i, "label": label, "path": inputs[i].path() if i < len(inputs) and inputs[i] else None}
        for i, label in enumerate(node.inputLabels())
    ]
