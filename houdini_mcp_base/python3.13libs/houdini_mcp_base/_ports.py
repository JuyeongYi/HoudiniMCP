"""Node input/output ports: reads name, label, data type and connections in one shape and resolves names to indexes. Not a tool module.

Shared by node_info / node_type_info / network_graph / connect_nodes / disconnect_input.
Ports do not depend on the network type. Data types exist only on VOP and COP (Copernicus) nodes
(`inputDataTypes` exists only on hou.VopNode and hou.CopNode - not on SOP/LOP/CHOP).

Measured (Houdini 22.0.368)
- The names on `hou.NodeConnection` are confusing. `inputNode()` is the side emitting the value,
  `inputName()` is the name of **that side's output** ("out", "output1"), and `outputName()` is the name of
  **this node's input** ("base_color", "input2").
- For a connection attached to a subnet's indirect input, `inputNode()` is None and `inputName()`
  raises hou.ObjectWasDeleted.
- `isInputCompatible(idx, other, other_idx, allow_conversions)` is Houdini's own compatibility
  check. With allow_conversions=True, combinations Houdini converts automatically (float -> color,
  mtlxadd whose signature changes along, etc.) are also True. With False, even if connected a "Input data type does
  not match" cook error occurs (surface output of mtlxstandard_surface -> float input,
  id(ID) of worleynoise -> source(Mono) of blur).
- The COP `input`/`output` proxies and the VOP `subnetconnector`/`subinput` have empty type lists.
  If the type is unknown, no check is made (so a valid connection is not wrongly caught by string comparison).
- `rop_image` is in the Cop category but is a hou.RopNode, so it has no data type.
"""

from __future__ import annotations

from typing import Any

import hou

MAX_PORTS = 64
"""Upper limit on ports read at once. MaterialX shaders have more than 40 inputs."""


def port_list(node: hou.Node, method: str) -> list[Any]:
    """Safely call port list methods (inputNames, outputDataTypes ...). [] if absent."""
    getter = getattr(node, method, None)
    if getter is None:
        return []
    try:
        return list(getter())
    except hou.Error:
        return []


def is_typed(node: hou.Node) -> bool:
    """Whether the node has data types on its ports (VOP, Copernicus COP)."""
    return hasattr(node, "inputDataTypes")


def _source_output_name(connection: hou.NodeConnection) -> str | None:
    try:
        return connection.inputName()
    except hou.Error:
        return None


def ports(node: hou.Node, connections: bool = True) -> dict[str, Any]:
    """Input and output port lists. Each port has index, name, label and (if typed) data_type.

    With connections, each input gets connected_from (node path) and from_output (that side's output name).
    """
    typed = is_typed(node)
    in_names = port_list(node, "inputNames")
    in_labels = port_list(node, "inputLabels")
    in_types = port_list(node, "inputDataTypes") if typed else []
    out_names = port_list(node, "outputNames")
    out_labels = port_list(node, "outputLabels")
    out_types = port_list(node, "outputDataTypes") if typed else []

    wired: dict[int, dict[str, Any]] = {}
    if connections:
        for connection in node.inputConnections():
            source = connection.inputNode()
            wired[connection.inputIndex()] = {
                "connected_from": source.path() if source is not None else "(subnet input)",
                "from_output": _source_output_name(connection) if source is not None else None,
                "from_output_index": connection.outputIndex(),
            }
    # For nodes with variable inputs like merge, inputNames grows only as far as the connected count.
    count = max([len(in_names)] + [index + 1 for index in wired])

    inputs = []
    for index in range(min(count, MAX_PORTS)):
        entry: dict[str, Any] = {
            "index": index,
            "name": in_names[index] if index < len(in_names) else f"input{index + 1}",
            "label": in_labels[index] if index < len(in_labels) else "",
        }
        if typed:
            entry["data_type"] = in_types[index] if index < len(in_types) else None
        if index in wired:
            entry.update(wired[index])
        inputs.append(entry)

    outputs = []
    for index, name in enumerate(out_names[:MAX_PORTS]):
        entry = {
            "index": index,
            "name": name,
            "label": out_labels[index] if index < len(out_labels) else "",
        }
        if typed:
            entry["data_type"] = out_types[index] if index < len(out_types) else None
        outputs.append(entry)

    result: dict[str, Any] = {"typed": typed, "inputs": inputs, "outputs": outputs}
    if count > MAX_PORTS or len(out_names) > MAX_PORTS:
        result["truncated"] = f"More than {MAX_PORTS} ports; only the first {MAX_PORTS} are listed."
    if not typed and node.type().category().name() == "Cop":
        result["note"] = (
            f"{node.type().name()} is in the Cop category but is a {type(node).__name__}, not an image COP "
            f"(e.g. a ROP placed in a copnet). It has no typed image ports, so no data_type. "
            f"To bake COP results to files use export_cop_layers (cop package)."
        )
    return result


def resolve_input(node: hou.Node, port: int | str) -> int:
    """Input index or name (or label) to index. If absent, says what exists."""
    if isinstance(port, int):
        if port < 0:
            raise ValueError(f"Input index must be 0 or greater: {port}")
        return port
    if isinstance(port, str) and port.strip().lstrip("-").isdigit():
        return resolve_input(node, int(port))
    names = port_list(node, "inputNames")
    if port in names:
        return names.index(port)
    labels = port_list(node, "inputLabels")
    lowered = port.lower()
    for index, label in enumerate(labels[: max(len(names), 1)]):
        if label.lower() == lowered:
            return index
    close = [n for n in names if lowered in n.lower()][:8]
    hint = f" Similar: {', '.join(close)}." if close else ""
    raise ValueError(
        f"{node.path()} has no input named {port!r}.{hint} "
        f"Available inputs: {', '.join(names[:MAX_PORTS]) or '(none)'}. "
        f"Check names and types with `ports` in node_info(path={node.path()!r})."
    )


def resolve_output(node: hou.Node, port: int | str) -> int:
    """Output index or name (or label) to index."""
    if isinstance(port, int):
        if port < 0:
            raise ValueError(f"Output index must be 0 or greater: {port}")
        return port
    if isinstance(port, str) and port.strip().lstrip("-").isdigit():
        return resolve_output(node, int(port))
    names = port_list(node, "outputNames")
    if port in names:
        return names.index(port)
    labels = port_list(node, "outputLabels")
    lowered = port.lower()
    for index, label in enumerate(labels[: len(names)]):
        if label.lower() == lowered:
            return index
    raise ValueError(
        f"{node.path()} has no output named {port!r}. "
        f"Available outputs: {', '.join(names) or '(none)'}. MaterialX nodes usually use 'out'."
    )


def port_name(names: list[str], index: int) -> str | None:
    return names[index] if 0 <= index < len(names) else None


def type_check(
    target: hou.Node, input_index: int, source: hou.Node, output_index: int
) -> dict[str, Any] | None:
    """Data type check for a VOP/COP connection. None if the node has no types.

    {"from_type", "to_type", "compatible", "converted"}. If compatible is False, the combination gives
    a cook error even when connected. converted is a combination where Houdini converts or switches signature itself.
    """
    if not (is_typed(target) and is_typed(source)) or not hasattr(target, "isInputCompatible"):
        return None
    to_types = port_list(target, "inputDataTypes")
    from_types = port_list(source, "outputDataTypes")
    to_type = to_types[input_index] if input_index < len(to_types) else None
    from_type = from_types[output_index] if output_index < len(from_types) else None
    if not to_type or not from_type:
        # Proxies with empty types (COP input/output, VOP subnetconnector) are not checked.
        return None
    try:
        exact = bool(target.isInputCompatible(input_index, source, output_index))
        loose = exact or bool(
            target.isInputCompatible(input_index, source, output_index, allow_conversions=True)
        )
    except (hou.Error, TypeError):
        return None
    return {"from_type": from_type, "to_type": to_type, "compatible": loose, "converted": loose and not exact}


def mismatch_message(target: hou.Node, to_input: str, source: hou.Node, from_output: str, check: dict[str, Any]) -> str:
    """What to do next when the types do not match and no connection was made."""
    if target.type().category().name() == "Cop":
        fix = (
            "Pick a source output of a matching type with output_index (see `ports` in node_info), "
            "or insert a conversion COP between them (e.g. idtomono, monotorgb, mono, channelsplit)."
        )
    else:
        fix = (
            "Pick an output of a matching type, or insert a conversion node between them "
            "(mtlxconvert, mtlxseparate3c, mtlxcombine3, etc.)."
        )
    return (
        f"Output {from_output!r} ({check['from_type']}) of {source.path()} cannot connect to input "
        f"{to_input!r} ({check['to_type']}) of {target.path()} - Houdini cannot convert this combination, "
        f"so it would cook with an error. Not connected. {fix}"
    )
