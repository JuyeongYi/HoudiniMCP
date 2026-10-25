"""Create, modify and wire nodes in any network type (OBJ/SOP/DOP/COP/LOP...).

Works the same way in OBJ / SOP / DOP / COP / LOP. Tools that make sense only in a particular
context go in that context's dedicated pack (houdini_mcp_sop etc.).

These tools change the scene. Each is wrapped in `@undoable` so one tool call is one Undo.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import _ports
from ._common import require, require_comment
from ._common import set_comment as _set_comment
from ._nodeops import connect_inputs, connect_one, current_input, move_display, node_report, type_failure
from .parmset import ParmValue, apply_many, apply_parms

MAX_BATCH = 64
"""Upper limit on node count of set_parms(batch=) and connection count of connect_nodes(connections=)."""


@tool()
@undoable("Create node")
def create_node(
    parent: str,
    node_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, ParmValue] | None = None,
    inputs: list[str | None] | None = None,
    report: bool = False,
    display: bool = False,
) -> dict[str, Any]:
    """Create a node in a network, optionally setting parameters, wiring inputs and reporting the result in one call.

    comment is required: whoever opens the scene later (human or model) must be able to see
    why the node exists. It is also shown in the network view.

    Give name a role-revealing name; defaults like box1, geo2 make the graph unreadable.
    Good: wall_body, merlon_points, copy_merlons. Node names and comments are stored in the
    scene file and shown in the Houdini UI, so write them in English.

    **Atomic.** If parms or inputs fail, the new node is deleted and the call fails, so a
    corrected retry does not leave duplicates like name_bricks1.

    To place a SOP in one call: wire with `inputs`, move the display flag with
    `display=True`, get the cook result with `report=True` (replaces create -> connect ->
    set_flags -> explain). If you do not know the type name, use
    `list_node_types(query=...)`; for parameter names use `node_type_info` first.
    For three or more connected nodes use `create_network`: one call, all or nothing.
    Wrangle code is not set here: create wrangles with create_wrangle (vex package), which
    compile-checks the code and checks the type info of new position/direction attributes.

    Works in any network type. A CHOP network is created with `node_type="chopnet"`
    (sample rate and frame range: scene_info); a CHOP inside it with `report=True` returns a
    cooked channel summary. Wiring typed VOP/COP ports by name is done by `connect_nodes`.

    Args:
        parent: Parent network path, e.g. /obj, /obj/geo1.
        node_type: Node type name, e.g. geo, box, merge, copytopoints.
        comment: Why this node exists. Required. Stored in the scene and read by other
            tools, so write English. E.g. "Wall body, 20 x 4 x 1.2".
        name: Node name, English, revealing its role. If omitted Houdini picks one.
        parms: Parameters to set immediately. Vectors may be given as a whole list; menus
            accept token, label or index. E.g. {"size": [2, 1, 2], "ty": 1.5, "type": "poly"}.
        inputs: Node paths to wire into the inputs, in input order; null to leave a slot
            empty. E.g. ["/obj/geo1/wall_body", null, "/obj/geo1/points"].
        report: If True, cook and return point/prim counts before (input) and after
            (result), bounding box and errors. For a CHOP node returns a channel summary
            instead (name, sample count, first/last, min/max, std).
        display: If True, move the display and render flags to this node (nodes that have
            them, e.g. SOPs).
    """
    comment = require_comment(comment)
    parent_node = require(parent)
    try:
        node = parent_node.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise type_failure(parent_node, node_type, exc) from exc

    try:
        _set_comment(node, comment)
        applied = apply_parms(node, parms) if parms else {"applied": [], "warnings": []}
        connected = connect_inputs(node, inputs or [])
        # This fails here for a node with no display flag (Driver ROP, VOP). Keep it inside
        # the undo scope so no node is left behind.
        flags = move_display(node) if display else None
    except Exception as exc:
        created = node.path()
        node.destroy()
        raise ValueError(f"{exc} - node not created ({created} was deleted). Fix the problem and call again.") from exc

    result: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
    }
    if applied["applied"]:
        result["parms"] = applied["applied"]
    if applied["warnings"]:
        result["warnings"] = applied["warnings"]
    if connected:
        result["inputs"] = connected
    if flags is not None:
        result["flags"] = flags
    if report:
        result["report"] = node_report(node)
    return result


@tool()
@undoable("Set comment")
def set_comment(path: str, comment: str) -> dict[str, str]:
    """Change a node's comment. Update it whenever the node's role changes.

    Args:
        path: Node path.
        comment: New comment. Stored in the scene, so write English.
    """
    comment = require_comment(comment)
    node = require(path)
    _set_comment(node, comment)
    return {"path": node.path(), "comment": node.comment()}


@tool()
@undoable("Delete node")
def delete_node(path: str) -> dict[str, str]:
    """Delete a node.

    Args:
        path: Path of the node to delete.
    """
    node = require(path)
    deleted = node.path()
    node.destroy()
    return {"deleted": deleted}


@tool()
@undoable("Rename node")
def rename_node(path: str, name: str) -> dict[str, str]:
    """Rename a node. Pick a name that shows its role; defaults like box1, geo2 make the graph unreadable.

    Args:
        path: Node path.
        name: New name, English, revealing its role.
    """
    node = require(path)
    node.setName(name, unique_name=True)
    return {"path": node.path(), "name": node.name()}


@tool()
@undoable("Set parameters")
def set_parms(
    path: str | None = None,
    parms: dict[str, ParmValue] | None = None,
    run_callbacks: bool = False,
    batch: dict[str, dict[str, ParmValue]] | None = None,
) -> dict[str, Any]:
    """Set node parameters and return the values actually applied. One node, or many in one call.

    Everything is validated first, then applied, so one wrong name never leaves a
    half-applied result. With `batch`, every value on every node is validated before
    anything is set, and the whole call is one undo step - use it instead of several
    set_parms calls when you change parameters on more than one node.

    - Vectors: pass a whole list (`{"t": [0, 1, 0]}`) or component names (`tx`).
    - Menus accept token (`"poly"`), label (`"Polygon"`) or 0-based index; a wrong value
      lists the valid ones.
    - USD attribute names (`inputs:intensity`) are accepted as-is.
    - Buttons: `press_button`; ramps: `set_ramp`. Set a multiparm's count with an integer
      on its count parameter (e.g. `remap`).
    - A parameter with an expression or keyframes may ignore the value; reported in warnings.

    Args:
        path: Node path. Use together with parms, or leave both out and pass batch.
        parms: Name/value pairs. E.g. {"sizex": 2.0, "t": [0, 1.5, 0], "type": "poly", "group": "0-3"}.
        run_callbacks: Also run each parameter's callback script, as editing it in the UI
            does. Setting a value by script does not trigger callbacks, so turn this on for
            HDAs whose parameters rebuild something in a callback (a menu that fills other
            parameters, a preset selector). Callbacks that ran are listed in `callbacks`.
        batch: Several nodes at once, node path -> name/value pairs. E.g.
            {"/obj/geo1/wall": {"sizex": 4}, "/obj/geo1/lift": {"ty": 1.5}}. Max 64 nodes.
    """
    if batch is not None:
        if path is not None or parms is not None:
            raise ValueError("Pass either path + parms (one node) or batch (several nodes), not both.")
        if not batch:
            raise ValueError('batch is empty. Example: {"/obj/geo1/wall": {"sizex": 4}}')
        if len(batch) > MAX_BATCH:
            raise ValueError(f"{len(batch)} nodes in batch. Max is {MAX_BATCH}; split the call.")
        return {"nodes": apply_many(batch, run_callbacks=run_callbacks)}
    if path is None:
        raise ValueError('Give path and parms, e.g. set_parms(path="/obj/geo1/box1", parms={"sizex": 2}), or batch.')
    node = require(path)
    if not parms:
        raise ValueError("parms is empty. Example: {\"sizex\": 2.0}")
    result = apply_parms(node, parms, run_callbacks=run_callbacks)
    out: dict[str, Any] = {"path": node.path(), "applied": result["applied"]}
    if run_callbacks:
        out["callbacks"] = result["callbacks"]
    if result["warnings"]:
        out["warnings"] = result["warnings"]
    return out


Port = int | str
"""Port number (from 0) or name. The name is the name (or label) in the ports of node_info."""


@tool()
@undoable("Connect nodes")
def connect_nodes(
    source: str | None = None,
    target: str | None = None,
    input_index: Port = 0,
    output_index: Port = 0,
    connections: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Connect source's output to target's input - one wire, or many in one call. Ports by index or **name**.

    Works in any network type. For nodes with many typed ports (shader VOPs, Copernicus
    COP) connect by name (`base_color`, `specular_roughness`, `source`). Such connections
    are type-checked with Houdini's own compatibility test (`isInputCompatible`) first.

    - Combinations Houdini cannot convert (surface output -> float input, COP ID -> Mono)
      are **refused, not connected**, and the error says what to insert.
    - Combinations Houdini converts or re-signatures automatically (float -> color, mtlxadd,
      etc.) are connected and flagged with `type_check.converted=True`.

    For a new node, `create_node(inputs=[...])` wires while creating and needs fewer calls.
    Port names, types and current connections: `ports` in `node_info`; before creating the
    node, `ports` in `node_type_info`.

    Several wires: pass `connections` instead of source/target. They are made in order as
    one undo step; if any fails, the inputs already changed by this call are put back and
    the error names the failing entry.

    Args:
        source: Path of the node providing the output. Leave out when passing connections.
        target: Path of the node receiving the input.
        input_index: Input of target: 0-based index or input name (labels accepted).
            E.g. 1, "base_color", "input2".
        output_index: Output of source: index or name. MaterialX nodes usually use "out".
        connections: Several wires, each {"source", "target", "input_index", "output_index"}
            (the two indices default to 0). E.g. [{"source": "/obj/geo1/a", "target":
            "/obj/geo1/merge1", "input_index": 0}, {"source": "/obj/geo1/b", "target":
            "/obj/geo1/merge1", "input_index": 1}]. Max 64.
    """
    if connections is not None:
        if source is not None or target is not None:
            raise ValueError("Pass either source + target (one wire) or connections (several), not both.")
        return _connect_many(connections)
    if source is None or target is None:
        raise ValueError(
            'Give source and target, e.g. connect_nodes(source="/obj/geo1/a", target="/obj/geo1/b"), '
            "or a connections list."
        )
    return connect_one(require(source), require(target), input_index, output_index)


_CONNECTION_KEYS = {"source", "target", "input_index", "output_index"}


def _connect_many(connections: list[dict[str, Any]]) -> dict[str, Any]:
    """Several connections. If one fails, restore every input this call changed to the original."""
    if not connections:
        raise ValueError('connections is empty. E.g. [{"source": "/obj/geo1/a", "target": "/obj/geo1/b"}]')
    if len(connections) > MAX_BATCH:
        raise ValueError(f"{len(connections)} connections given. Max is {MAX_BATCH}; split the call.")
    resolved = []
    for index, entry in enumerate(connections):
        where = f"connections[{index}]"
        if not isinstance(entry, dict) or "source" not in entry or "target" not in entry:
            raise ValueError(f'{where} needs "source" and "target" (and optionally "input_index", "output_index").')
        unknown = sorted(set(entry) - _CONNECTION_KEYS)
        if unknown:
            raise ValueError(f"{where} has unknown key(s): {', '.join(unknown)}. Allowed: {', '.join(sorted(_CONNECTION_KEYS))}.")
        resolved.append((where, require(entry["source"]), require(entry["target"]),
                         entry.get("input_index", 0), entry.get("output_index", 0)))

    previous: list[tuple[hou.Node, int, hou.Node | None, int]] = []
    results = []
    try:
        for where, source_node, target_node, input_index, output_index in resolved:
            try:
                to_index = _ports.resolve_input(target_node, input_index)
                if not any(p[0] == target_node and p[1] == to_index for p in previous):
                    previous.append((target_node, to_index, *current_input(target_node, to_index)))
                results.append(connect_one(source_node, target_node, input_index, output_index))
            except (ValueError, hou.Error) as exc:
                raise ValueError(f"{where}: {str(exc).strip() or type(exc).__name__}") from exc
    except Exception as exc:
        for target_node, to_index, old_source, old_output in reversed(previous):
            try:
                target_node.setInput(to_index, old_source, old_output)
            except hou.Error:
                pass
        raise ValueError(f"{exc} - no connection of this call was kept; the inputs were restored.") from exc
    return {"connections": results}


@tool()
@undoable("Disconnect input")
def disconnect_input(path: str, input_index: Port = 0) -> dict[str, Any]:
    """Disconnect one input of a node, by index or name.

    On nodes whose inputs have same-named parameters (shader VOPs), the parameter value
    takes effect once disconnected; it is returned as `value_now_in_effect`.

    Caution: on variable-input nodes such as merge, disconnecting one input **shifts the
    later inputs down**. When disconnecting several, go from the **highest index first**,
    then verify with node_info.

    Args:
        path: Node path.
        input_index: Input to disconnect: 0-based index or input name. E.g. 1, "base_color".
    """
    node = require(path)
    index = _ports.resolve_input(node, input_index)
    name = _ports.port_name(_ports.port_list(node, "inputNames"), index)
    removed = None
    for connection in node.inputConnections():
        if connection.inputIndex() == index:
            source = connection.inputNode()
            removed = source.path() if source is not None else "(subnet input)"
            break
    node.setInput(index, None)
    result: dict[str, Any] = {
        "path": node.path(),
        "input_index": index,
        "input_name": name,
        "disconnected_from": removed,
    }
    if name and _ports.is_typed(node):
        parm_tuple = node.parmTuple(name)
        if parm_tuple is not None:
            values = list(parm_tuple.eval())
            result["value_now_in_effect"] = values[0] if len(values) == 1 else values
    return result


@tool()
@undoable("Set flags")
def set_flags(
    path: str,
    display: bool | None = None,
    render: bool | None = None,
    bypass: bool | None = None,
    template: bool | None = None,
) -> dict[str, bool]:
    """Set node flags. Only the ones passed change.

    Which flags exist depends on the node context. Passing a flag the node lacks reports
    which one and changes nothing. For locking the cook result use `set_node_lock`.

    Args:
        path: Node path.
        display: Viewport display flag.
        render: Render flag.
        bypass: Bypass flag.
        template: Template (grey reference display) flag.
    """
    node = require(path)
    wanted = {"display": display, "render": render, "bypass": bypass, "template": template}
    setters = {
        "display": "setDisplayFlag",
        "render": "setRenderFlag",
        "bypass": "bypass",
        "template": "setTemplateFlag",
    }
    missing = [
        key for key, value in wanted.items()
        if value is not None and getattr(node, setters[key], None) is None
    ]
    if missing:
        raise ValueError(
            f"{path} ({node.type().category().name()}) has no {', '.join(missing)} flag. "
            f"Check the available flags with `flags` in node_info."
        )
    changed: dict[str, bool] = {}
    for key, value in wanted.items():
        if value is None:
            continue
        getattr(node, setters[key])(value)
        changed[key] = value
    if not changed:
        raise ValueError("Pass at least one of display, render, bypass, template.")
    return changed


@tool()
@undoable("Set node lock")
def set_node_lock(
    path: str, hard: bool | None = None, soft: bool | None = None
) -> dict[str, Any]:
    """Freeze a node's cook result (hard/soft lock). Parameter locking is lock_parm; HDA locking is set_hda_editable (hda package).

    **Hard lock** stores the current cook result inside the node. Changing inputs no longer
    changes the result, and the geometry is saved in the scene file (larger file). Use it to
    freeze an expensive result or keep a result without its inputs.

    **Soft lock** stores nothing and only stops recooking. The scene file stays small, but
    reopening the scene loses the result.

    Neither is a parameter lock (`lock_parm`): that prevents values from changing, these
    prevent the result from being recomputed. Locking HDA contents (match definition /
    make editable) is `set_hda_editable` in the hda package.

    Args:
        path: Node path. Locks are usually supported on SOPs.
        hard: Set or clear the hard lock.
        soft: Set or clear the soft lock.
    """
    if hard is None and soft is None:
        raise ValueError("Pass at least one of hard or soft.")
    node = require(path)

    changed: dict[str, bool] = {}
    for key, value, setter in (("hard", hard, "setHardLocked"), ("soft", soft, "setSoftLocked")):
        if value is None:
            continue
        method = getattr(node, setter, None)
        if method is None:
            raise ValueError(
                f"{path} does not support a {key} lock. "
                f"(It is a {node.type().category().name()} node; locks are usually "
                f"available on SOPs.)"
            )
        try:
            method(value)
        except hou.OperationFailed as exc:
            raise ValueError(
                f"Could not set the {key} lock on {path} ({exc}). Check that the node "
                f"can cook with cook_node first."
            ) from exc
        changed[key] = value

    state: dict[str, Any] = {"path": node.path(), "comment": node.comment(), "changed": changed}
    for key, getter in (("hard_locked", "isHardLocked"), ("soft_locked", "isSoftLocked")):
        method = getattr(node, getter, None)
        if method is not None:
            state[key] = bool(method())
    return state


@tool()
@undoable("Layout children")
def layout_children(path: str) -> dict[str, Any]:
    """Auto-arrange the nodes in a network. Nodes created by tools overlap, so call this once after building.

    Network boxes are fitted around their contents again afterwards (a box grows when its
    nodes move apart but never shrinks by itself).

    Args:
        path: Network path.
    """
    node = require(path)
    node.layoutChildren()
    refit = 0
    for box in node.networkBoxes():
        if box.items():
            box.fitAroundContents()
            refit += 1
    result: dict[str, Any] = {"path": node.path(), "child_count": len(node.children())}
    if refit:
        result["network_boxes_refit"] = refit
    return result


@tool()
@undoable("Copy node")
def copy_node(path: str, parent: str | None = None, name: str | None = None) -> dict[str, Any]:
    """Duplicate a node, including its parameters and internal network.

    Args:
        path: Path of the node to copy.
        parent: Network to paste into. Default: the original's parent.
        name: New name, English, revealing its role. If omitted Houdini picks one.
    """
    source = require(path)
    target = require(parent) if parent else source.parent()
    if target is None:
        raise ValueError(f"Could not find the parent of {path}. Pass parent.")

    copies = target.copyItems([source])
    if not copies:
        raise ValueError(f"Could not copy {path}.")
    copy = copies[0]
    if name:
        copy.setName(name, unique_name=True)
    return {"source": source.path(), "path": copy.path(), "name": copy.name(), "comment": copy.comment()}


@tool()
@undoable("Reorder inputs")
def reorder_inputs(path: str, order: list[int]) -> dict[str, Any]:
    """Reorder a node's inputs. Use it on nodes where input order affects the result, such as merge.

    order lists the current input indices in the new order; e.g. [1, 0, 2] swaps the first
    two inputs.

    Args:
        path: Node path.
        order: New order: current input indices in the desired sequence.
    """
    node = require(path)
    current = list(node.inputs())
    if sorted(order) != list(range(len(current))):
        raise ValueError(
            f"order must use each of 0..{len(current) - 1} exactly once. Got: {order}"
        )

    rearranged = [current[i] for i in order]
    # Disconnect everything and plug back in the new order. For a node with variable inputs like merge,
    # cutting in the middle pulls the later ones forward, so rewire wholesale rather than replacing part.
    for index in range(len(current)):
        node.setInput(index, None)
    for index, source in enumerate(rearranged):
        if source is not None:
            node.setInput(index, source)
    return {
        "path": node.path(),
        "inputs": [n.path() if n else None for n in node.inputs()],
    }


def _brief(node: hou.Node) -> dict[str, Any]:
    return {"path": node.path(), "type": node.type().name(), "comment": node.comment()}


@tool()
def get_selection() -> dict[str, Any]:
    """Nodes the user currently has selected in the network view.

    Use it to resolve requests with an implied target such as "fix this".
    """
    selected = hou.selectedNodes()
    return {"count": len(selected), "nodes": [_brief(n) for n in selected]}


@tool()
@undoable("Set selection")
def set_selection(
    paths: list[str] | None = None,
    pattern: str | None = None,
    root: str = "/obj",
    node_type: str | None = None,
    clear_existing: bool = True,
) -> dict[str, Any]:
    """Change the network-view selection, by path list or by pattern/type.

    Use it to point the user at the nodes you worked on. Pass `paths` or `pattern` (both
    are merged). To preview what would be picked, call `find_nodes` first - this tool
    changes the selection immediately. `paths=[]` with clear_existing=True clears the
    selection.

    `selected` in the result is a list of node summary dicts (path/type/comment), not path
    strings.

    Args:
        paths: Node paths to select. An empty list selects nothing new (clears the selection).
        pattern: Node name pattern. `*` matches one level, `**` recurses. E.g. "*wall*", "**/*merlon*".
        root: Network path where the pattern search starts.
        node_type: Further filter the pattern matches by type; version suffixes are ignored.
            E.g. box, copytopoints.
        clear_existing: Clear the existing selection before selecting.
    """
    if paths is None and not pattern:
        raise ValueError(
            "Pass paths or pattern. E.g. set_selection(paths=['/obj/geo1/box1']) "
            "or set_selection(pattern='*wall*', root='/obj/geo1'). "
            "To clear the selection use set_selection(paths=[])."
        )
    nodes = [require(path) for path in (paths or [])]
    if pattern:
        matched = list(require(root).glob(pattern))
        if node_type:
            # A type with a version suffix (box::2.0) is treated as the same.
            matched = [n for n in matched if n.type().name().split("::", 1)[0] == node_type]
        seen = {n.path() for n in nodes}
        nodes += [n for n in matched if n.path() not in seen]

    if clear_existing:
        hou.clearAllSelected()
    for node in nodes:
        node.setSelected(True)
    result: dict[str, Any] = {"count": len(nodes), "selected": [_brief(n) for n in nodes]}
    if pattern:
        result.update({"pattern": pattern, "root": root, "node_type": node_type})
    return result
