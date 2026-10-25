"""Validate a Copernicus network: cook errors, type mismatches and unconnected inputs.

    validate_cop_network  Sweep an already built copnet and collect errors, warnings, unconnected inputs and type mismatches

Background (audit COP-1, 2026-09-28): COP connectors differ in type as Mono/RGB/RGBA/UV/ID
and so on, so this pack used to have a dedicated tool (`cop_node_ports`) that looked at port
names and data types before building. In audit D3 (2026-09-29, one concept per tool), base
`node_type_info` was fixed to extend the path that reads ports by placing a temporary node to
all contexts including COP and to also output `ports` (name, data type), so it was removed
here - use `node_type_info(category="Cop", type_name=...)`. For types that are not
`hou.CopNode`, such as `rop_image` (a ROP placed inside a copnet), there is no image port data
type, so `ports` may be empty or missing - see the guidance of `validate_cop_network`.

`hou.CopNode.isInputCompatible(idx, other_node, other_idx)` gives Houdini's own compatibility
verdict (Mono -> RGB expansion etc.) as it is. This is why type names are not compared
directly as strings - doing so wrongly flags even normal connections as mismatches (measured, houdini 22.0.368).

Modules are not imported here. register_pack reads TOOL_MODULES and loads them one by one
in isolation, so even if one module is broken the remaining tools are still registered.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

_UNTYPED_PROXIES = ("input", "output")
"""Node types for which isInputCompatible gives False even for the same type (see validate_cop_network)."""


def _require_cop_network(path: str) -> hou.Node:
    net = hou.node(path)
    if net is None:
        raise ValueError(f"No such node: {path}")
    try:
        child_category = net.childTypeCategory()
    except AttributeError:
        child_category = None
    if child_category is None or child_category.name() != "Cop":
        raise ValueError(
            f"{path} is not a COP network ({net.type().name()}). Pass a copnet path, "
            f"e.g. /img/tex: the network that contains the nodes, not a single node."
        )
    return net


@tool()
def validate_cop_network(path: str, cook: bool = True) -> dict[str, Any]:
    """Scan a copnet and report wiring mistakes. COP nodes nested in subnets/blocks are checked recursively.

    Checks:
    - Cook errors and warnings of every node (`cook=True` cooks first for fresh state).
    - Connections with mismatched data types, using Houdini's own
      `isInputCompatible`. Automatic conversions such as Mono -> RGB pass; only
      real mismatches such as Geometry -> Mono are flagged.
    - Unconnected inputs, reported as information only (some inputs such as
      `mask` or `size_ref` are often left empty).
    - `rop_image` ROPs inside a copnet are not image COPs: only errors, warnings
      and empty inputs are checked. `output`/`input` nodes also skip only the type
      check (Houdini's answer is wrong for them). `node_type_info(category="Cop",
      type_name="rop_image")` likewise has no image data types in `ports`; to write
      files use `export_cop_layers`.
    - `nodes` lists the node paths that were actually inspected.

    Args:
        path: copnet path, e.g. "/img/tex".
        cook: If True, cook the children first to get current errors. If False,
            only the last cooked (cached) state is read: faster but may be stale.
    """
    net = _require_cop_network(path)
    # Look not only at direct children but also at COP nodes inside nested networks the user
    # actually made, such as subnet/block (audit finding: silently skipping them makes ok=True give false safety).
    # recurse_in_locked_nodes=False matters - atomic COP nodes such as worleynoise also
    # internally have opencl/input/output subnetworks (locked,
    # isEditable()==False), but that is an implementation detail, not nodes the user connected.
    # Measured (Houdini 22.0.368): with recurse_in_locked_nodes=True, a single worleynoise
    # swells into 3 nodes and node_count goes wrong.
    # Nodes whose type name is "input"/"output" (the subnet interface proxies "inputs"/"outputs",
    # and Cop/output and Cop/input that the user places) skip **only the type comparison**.
    # Measured (Houdini 22.0.368): these nodes hold connections even though inputNames() is empty,
    # and isInputCompatible returns False even for the same type (RGBA -> RGBA, RGB -> Output) -
    # comparing gives a false type_mismatch. Errors and warnings are still collected
    # (dropping the node entirely would make the cook error of the top-level Output node vanish - audit finding).
    nodes = [
        child for child in net.allSubChildren(recurse_in_locked_nodes=False)
        if child.type().category().name() == "Cop"
    ]
    if not nodes:
        raise ValueError(f"{path} contains no COP nodes.")

    issues: list[dict[str, Any]] = []
    disconnected: list[dict[str, Any]] = []

    for node in nodes:
        # A Cop-category `rop_image` is a hou.RopNode - it has no inputDataTypes()/
        # isInputCompatible (measured AttributeError). It does not cook (= render risk) or compare
        # types, and only looks at errors, warnings and empty inputs.
        is_cop = isinstance(node, hou.CopNode)
        if cook and is_cop:
            try:
                node.cook()
            except hou.OperationFailed:
                pass
        for message in node.errors():
            issues.append({"node": node.path(), "kind": "error", "detail": message})
        for message in node.warnings():
            issues.append({"node": node.path(), "kind": "warning", "detail": message})

        check_types = is_cop and node.type().name() not in _UNTYPED_PROXIES
        input_names = list(node.inputNames())
        input_types = list(node.inputDataTypes()) if is_cop else []
        connected: set[int] = set()
        for conn in node.inputConnections():
            idx = conn.inputIndex()
            connected.add(idx)
            if not check_types:
                continue
            source = conn.inputNode()
            out_idx = conn.outputIndex()
            if not isinstance(source, hou.CopNode) or node.isInputCompatible(idx, source, out_idx):
                continue
            source_types = list(source.outputDataTypes())
            source_type = source_types[out_idx] if out_idx < len(source_types) else "?"
            dest_type = input_types[idx] if idx < len(input_types) else "?"
            dest_name = input_names[idx] if idx < len(input_names) else str(idx)
            issues.append({
                "node": node.path(),
                "kind": "type_mismatch",
                "input_index": idx,
                "input_name": dest_name,
                "input_type": dest_type,
                "source": source.path(),
                "source_output": out_idx,
                "source_type": source_type,
                "detail": (
                    f"{node.path()} input {idx} ({dest_name}, {dest_type}) is wired to "
                    f"{source.path()}:{out_idx} ({source_type}) but the types do not match. "
                    f"Check both nodes' connector types with node_type_info(category=\"Cop\", type_name=...) "
                    f"and reconnect compatible ones."
                ),
            })
        for idx, name in enumerate(input_names):
            if idx in connected:
                continue
            disconnected.append({
                "node": node.path(),
                "input_index": idx,
                "input_name": name,
                "data_type": input_types[idx] if idx < len(input_types) else "?",
            })

    return {
        "network": net.path(),
        "cooked": cook,
        "node_count": len(nodes),
        "nodes": [node.path() for node in nodes],
        "ok": not issues,
        "issues": issues,
        "disconnected_inputs": disconnected,
    }
