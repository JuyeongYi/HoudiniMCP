"""Create, modify and wire nodes in any network type (OBJ/SOP/DOP/COP/LOP...).

OBJ / SOP / DOP / COP / LOP 어디서나 같은 방식으로 동작한다. 특정 컨텍스트에만
의미가 있는 툴은 그 컨텍스트 전용 팩(houdini_mcp_sop 등)에 둔다.

씬을 바꾸는 툴이다. 툴 호출 하나가 Undo 하나가 되도록 `@undoable` 로 감싼다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import _ports
from ._common import geo_summary, messages, require, require_comment, suggest
from ._common import set_comment as _set_comment
from .parmset import ParmValue, apply_parms


def _type_failure(parent: hou.Node, node_type: str, exc: Exception) -> ValueError:
    """타입을 못 만들었을 때 비슷한 타입과 다음 호출을 알려 준다."""
    category = parent.childTypeCategory()
    if category is None:
        return ValueError(f"{parent.path()} is not a network that can contain nodes. ({exc})")
    types = category.nodeTypes()
    base_names = {name.split("::")[-2] if "::" in name else name for name in types}
    by_label = {t.description().lower(): name for name, t in types.items() if not t.hidden()}
    close = suggest(node_type, list(types) + sorted(base_names))
    close += [by_label[label] for label in suggest(node_type.lower(), by_label)]
    close = list(dict.fromkeys(close))[:5]
    listed = f" Similar types: {', '.join(close)}." if close else ""
    return ValueError(
        f"Could not create a {node_type!r} node in {parent.path()} ({category.name()} network)."
        f"{listed} To search by purpose call "
        f"list_node_types(category={category.name()!r}, query='<keyword for what you want>'). "
        f"({str(exc).strip()})"
    )


def _first_geometry(node: hou.Node) -> dict[str, Any] | None:
    getter = getattr(node, "geometry", None)
    if getter is None:
        return None
    try:
        geo = getter()
    except hou.OperationFailed as exc:
        return {"unavailable": str(exc).splitlines()[0][:300]}
    return geo_summary(geo) if geo is not None else None


MAX_REPORT_CHANNELS = 32
"""CHOP 리포트에 실을 채널 수 상한. 나머지는 houdini_mcp_chop 의 list_channels 로 본다."""


def _chop_report(node: hou.Node) -> dict[str, Any]:
    """CHOP 을 쿡해서 채널 요약(이름·샘플 수·처음/끝·최소/최대·표준편차)을 낸다.

    CHOP 에는 지오메트리가 없어 점 수 비교가 비어 버린다. houdini_mcp_chop 의
    list_channels 와 같은 모양으로 채널 한 줄씩을 준다(팩 독립 - 코드를 복사했다).
    """
    import numpy

    report: dict[str, Any] = {}
    try:
        tracks = tuple(node.tracks())
    except hou.Error as exc:
        report["cook_failed"] = " ".join(node.errors()) or str(exc).splitlines()[0][:300]
        report.update(messages(node))
        return report
    count = tracks[0].numSamples() if tracks else 0
    start = float(node.samplesToFrame(0))
    step = float(node.samplesToFrame(1)) - start if count > 1 else 1.0
    channels = []
    for track in tracks[:MAX_REPORT_CHANNELS]:
        values = numpy.asarray(track.allSamples(), dtype=numpy.float64)
        brief: dict[str, Any] = {"name": track.name(), "samples": int(values.size)}
        if values.size:
            finite = values[numpy.isfinite(values)]
            brief.update({
                "first": float(values[0]),
                "last": float(values[-1]),
                "min": float(finite.min()) if finite.size else None,
                "max": float(finite.max()) if finite.size else None,
                "std": float(finite.std()) if finite.size else None,
            })
            if finite.size != values.size:
                brief["non_finite"] = int(values.size - finite.size)
        channels.append(brief)
    report.update({
        "sample_rate": float(node.sampleRate()),
        "samples": int(count),
        "frame_range": [start, round(start + max(count - 1, 0) * step, 6)],
        "channel_count": len(tracks),
        "channels": channels,
    })
    if len(tracks) > MAX_REPORT_CHANNELS:
        report["channels_truncated"] = (
            f"Showing {MAX_REPORT_CHANNELS} of {len(tracks)} channels. "
            f"Use list_channels (chop package) for all of them."
        )
    report.update(messages(node))
    return report


def _report(node: hou.Node) -> dict[str, Any]:
    """쿡한 뒤 입력(전)과 결과(후)를 비교한 요약. 에러도 함께. CHOP 이면 채널 요약."""
    if isinstance(node, hou.ChopNode):
        return _chop_report(node)
    inputs = [n for n in node.inputs() if n is not None]
    before = _first_geometry(inputs[0]) if inputs else None
    cook_failed = None
    try:
        node.cook(force=True)
    except hou.OperationFailed as exc:
        cook_failed = str(exc).splitlines()[0][:400]
    after = _first_geometry(node)
    report: dict[str, Any] = {"before": before, "after": after}
    if before and after and "points" in before and "points" in after:
        report["delta"] = {k: after[k] - before[k] for k in ("points", "prims", "vertices")}
    if cook_failed:
        report["cook_failed"] = cook_failed
    report.update(messages(node))
    return report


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
        raise _type_failure(parent_node, node_type, exc) from exc

    try:
        _set_comment(node, comment)
        applied = apply_parms(node, parms) if parms else {"applied": [], "warnings": []}
        connected = _connect_inputs(node, inputs or [])
        # 표시 플래그가 없는 노드(Driver ROP, VOP)면 여기서 실패한다. 노드를 남기지
        # 않도록 되돌림 구간 안에 둔다.
        flags = _move_display(node) if display else None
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
        result["report"] = _report(node)
    return result


def _connect_inputs(node: hou.Node, inputs: list[str | None]) -> list[str | None]:
    connected: list[str | None] = []
    for index, source in enumerate(inputs):
        if source is None or source == "":
            connected.append(None)
            continue
        source_node = require(source)
        try:
            node.setInput(index, source_node)
        except hou.OperationFailed as exc:
            raise ValueError(
                f"Could not connect {source} to input {index} of {node.path()} ({exc}). "
                f"Check the input count and labels with node_type_info."
            ) from exc
        connected.append(source_node.path())
    return connected


def _move_display(node: hou.Node) -> dict[str, bool]:
    changed: dict[str, bool] = {}
    for key, setter in (("display", "setDisplayFlag"), ("render", "setRenderFlag")):
        method = getattr(node, setter, None)
        if method is None:
            continue
        method(True)
        changed[key] = True
    if not changed:
        raise ValueError(
            f"{node.path()} ({node.type().category().name()}) has no display flag. "
            f"Call again with display=False."
        )
    return changed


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
def set_parms(path: str, parms: dict[str, ParmValue], run_callbacks: bool = False) -> dict[str, Any]:
    """Set node parameters and return the values actually applied.

    Everything is validated first, then applied, so one wrong name never leaves a
    half-applied result.

    - Vectors: pass a whole list (`{"t": [0, 1, 0]}`) or component names (`tx`).
    - Menus accept token (`"poly"`), label (`"Polygon"`) or 0-based index; a wrong value
      lists the valid ones.
    - USD attribute names (`inputs:intensity`) are accepted as-is.
    - Buttons: `press_button`; ramps: `set_ramp`. Set a multiparm's count with an integer
      on its count parameter (e.g. `remap`).
    - A parameter with an expression or keyframes may ignore the value; reported in warnings.

    Args:
        path: Node path.
        parms: Name/value pairs. E.g. {"sizex": 2.0, "t": [0, 1.5, 0], "type": "poly", "group": "0-3"}.
        run_callbacks: Also run each parameter's callback script, as editing it in the UI
            does. Setting a value by script does not trigger callbacks, so turn this on for
            HDAs whose parameters rebuild something in a callback (a menu that fills other
            parameters, a preset selector). Callbacks that ran are listed in `callbacks`.
    """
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
"""포트 번호(0부터) 또는 이름. 이름은 node_info 의 ports 에 있는 name(또는 label)."""


@tool()
@undoable("Connect nodes")
def connect_nodes(
    source: str, target: str, input_index: Port = 0, output_index: Port = 0
) -> dict[str, Any]:
    """Connect source's output to target's input. Ports are given by index or **name**.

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

    Args:
        source: Path of the node providing the output.
        target: Path of the node receiving the input.
        input_index: Input of target: 0-based index or input name (labels accepted).
            E.g. 1, "base_color", "input2".
        output_index: Output of source: index or name. MaterialX nodes usually use "out".
    """
    source_node = require(source)
    target_node = require(target)
    to_index = _ports.resolve_input(target_node, input_index)
    from_index = _ports.resolve_output(source_node, output_index)
    to_name = _ports.port_name(_ports.port_list(target_node, "inputNames"), to_index)
    from_name = _ports.port_name(_ports.port_list(source_node, "outputNames"), from_index)

    check = _ports.type_check(target_node, to_index, source_node, from_index)
    if check is not None and not check["compatible"]:
        raise ValueError(_ports.mismatch_message(
            target_node, to_name or str(to_index), source_node, from_name or str(from_index), check
        ))
    try:
        target_node.setInput(to_index, source_node, from_index)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not connect {source} to input {input_index!r} of {target} ({exc}). "
            f"Check input names and count with `ports` in node_info."
        ) from exc
    result: dict[str, Any] = {
        "source": source_node.path(),
        "target": target_node.path(),
        "input_index": to_index,
        "input_name": to_name,
        "output_index": from_index,
        "output_name": from_name,
    }
    if check is not None:
        # 시그니처가 따라 바뀌는 노드(mtlxadd)는 이은 뒤의 타입이 실제 타입이다.
        after = _ports.port_list(target_node, "inputDataTypes")
        if to_index < len(after):
            check["to_type"] = after[to_index]
        result["type_check"] = check
        if check["converted"]:
            result["note"] = (
                f"Types differ ({check['from_type']} -> {check['to_type']}). Houdini converts it or "
                f"changes the node signature to accept it. If unintended, insert a conversion node between them."
            )
    errors = [e.strip()[:400] for e in target_node.errors() if e.strip()][:5]
    if errors:
        result["errors"] = errors
    return result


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

    Args:
        path: Network path.
    """
    node = require(path)
    node.layoutChildren()
    return {"path": node.path(), "child_count": len(node.children())}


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
    # 전부 끊고 새 순서로 다시 꽂는다. merge 처럼 입력이 가변인 노드는 중간을
    # 끊으면 뒤가 당겨지므로, 부분 교체가 아니라 통째로 다시 배선해야 한다.
    for index in range(len(current)):
        node.setInput(index, None)
    for index, source in enumerate(rearranged):
        if source is not None:
            node.setInput(index, source)
    return {
        "path": node.path(),
        "inputs": [n.path() if n else None for n in node.inputs()],
    }


def _node_shapes() -> list[str] | None:
    """네트워크 에디터가 아는 노드 모양 이름. UI 가 없으면 None."""
    if not hou.isUIAvailable():
        return None
    for tab in hou.ui.paneTabs():
        if tab.type() == hou.paneTabType.NetworkEditor:
            try:
                return list(tab.nodeShapes())
            except hou.Error:
                return None
    return None


@tool()
@undoable("Set node appearance")
def set_node_appearance(
    path: str,
    color: list[float] | None = None,
    position: list[float] | None = None,
    shape: str | None = None,
) -> dict[str, Any]:
    """Set a node's color, position and shape in the network view.

    Use it to make the graph readable for people; it does not affect the resulting
    geometry. A wrong shape name is refused with the list of shapes the network editor
    knows (GUI session).

    Args:
        path: Node path.
        color: Three RGB values in 0-1. E.g. [0.9, 0.3, 0.3].
        position: Two network-view coordinates. E.g. [3.0, -2.0].
        shape: Node shape name. E.g. circle, oval, rect, bulge, cloud.
    """
    node = require(path)
    changed: dict[str, Any] = {}

    if color is not None:
        if len(color) != 3 or not all(0.0 <= c <= 1.0 for c in color):
            raise ValueError(f"color must be three RGB values between 0 and 1: {color}")
        node.setColor(hou.Color(tuple(color)))
        changed["color"] = list(color)

    if position is not None:
        if len(position) != 2:
            raise ValueError(f"position must be two values: {position}")
        node.setPosition(hou.Vector2(tuple(position)))
        changed["position"] = list(position)

    if shape is not None:
        known = _node_shapes()
        if known is not None and shape not in known:
            raise ValueError(f"No such node shape: {shape!r}. Available: {', '.join(known)}")
        try:
            node.setUserData("nodeshape", shape)
        except hou.OperationFailed as exc:
            raise ValueError(f"Could not change the shape: {shape} ({exc})") from exc
        changed["shape"] = shape
        if known is None:
            changed["shape_note"] = "No UI available, so the shape name was not validated."

    if not changed:
        raise ValueError("Pass at least one of color, position, shape.")
    return {"path": node.path(), **changed}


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
            # 버전 접미사(box::2.0)가 붙은 타입도 같은 것으로 본다.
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
