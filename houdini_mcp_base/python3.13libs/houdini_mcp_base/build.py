"""Build several nodes, their parameters and their wiring in one atomic call.

create_node creates one node. When joining three or more nodes the number of calls grows with the node count,
and if one fails midway a half-built network is left behind. Here everything is built in one call, and if
any part fails everything that was made is deleted.

Order: create all nodes (so later nodes can be referenced earlier) -> comments and parameters
-> connections -> display flags -> layout. dry_run does the same work to the end and then deletes it. That is
the surest way to have the real Houdini validate type names, parameter names, menu values and even port types.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import require, require_comment
from ._common import set_comment as _set_comment
from ._nodeops import connect_one, move_display, node_report, type_failure
from .parmset import apply_parms

MAX_NODES = 64
"""Upper limit on nodes created in one call. If exceeded, split into several calls."""

_KEYS = {"type", "name", "comment", "parms", "inputs", "display"}


def _check_specs(parent: hou.Node, nodes: list[dict[str, Any]]) -> None:
    """What can be caught before touching Houdini: missing keys, duplicate names."""
    if not nodes:
        raise ValueError(
            'nodes is empty. E.g. [{"type": "box", "name": "wall_body", "comment": "Wall body"}]'
        )
    if len(nodes) > MAX_NODES:
        raise ValueError(f"{len(nodes)} nodes given. Max is {MAX_NODES} per call; split the network.")
    seen: set[str] = set()
    for index, spec in enumerate(nodes):
        where = f"nodes[{index}]"
        if not isinstance(spec, dict):
            raise ValueError(f"{where} must be an object with type, name and comment.")
        unknown = sorted(set(spec) - _KEYS)
        if unknown:
            raise ValueError(
                f"{where} has unknown key(s): {', '.join(unknown)}. Allowed: {', '.join(sorted(_KEYS))}."
            )
        for key in ("type", "name"):
            if not isinstance(spec.get(key), str) or not spec[key].strip():
                raise ValueError(
                    f"{where} needs {key!r}. Every node needs a type and a role-revealing name "
                    f"(wall_body, not box1)."
                )
        try:
            require_comment(spec.get("comment"), f"{where} ({spec['name']})")
        except ValueError as exc:
            raise ValueError(str(exc)) from None
        name = spec["name"]
        if name in seen:
            raise ValueError(f"{where}: name {name!r} is used twice in this call. Names must be unique.")
        if parent.node(name) is not None:
            raise ValueError(
                f"{where}: {parent.path()}/{name} already exists. Pick another name, or wire to the "
                f"existing node by listing its name in another node's inputs instead of creating it."
            )
        seen.add(name)


def _resolve_source(parent: hou.Node, created: dict[str, hou.Node], ref: Any, where: str) -> tuple[hou.Node, int | str]:
    """Input reference -> (node, output port). Looked up by this call's names, sibling names, then absolute paths."""
    output: int | str = 0
    if isinstance(ref, dict):
        unknown = sorted(set(ref) - {"node", "output"})
        if unknown or "node" not in ref:
            raise ValueError(f'{where}: an input object looks like {{"node": "name", "output": 1}}.')
        output = ref.get("output", 0)
        ref = ref["node"]
    if not isinstance(ref, str) or not ref:
        raise ValueError(f"{where}: an input is a node name, a node path, or null to leave the slot empty.")
    node = created.get(ref) or parent.node(ref) or hou.node(ref)
    if node is None:
        raise ValueError(
            f"{where}: input {ref!r} is neither a node of this call ({', '.join(created)}), "
            f"a node in {parent.path()}, nor a node path."
        )
    return node, output


def _wire(target: hou.Node, port: int | str, source: hou.Node, output: int | str, where: str) -> dict[str, Any]:
    """Connect with the same rules as connect_nodes - named ports, VOP/COP type checks."""
    try:
        made = connect_one(source, target, port, output)
    except ValueError as exc:
        raise ValueError(f"{where}: {exc}") from exc
    link: dict[str, Any] = {"input": made["input_index"], "source": source.path()}
    if made["output_index"]:
        link["output"] = made["output_index"]
    return link


def _wire_all(parent: hou.Node, created: dict[str, hou.Node], spec: dict[str, Any], where: str) -> list[dict[str, Any]]:
    inputs = spec.get("inputs")
    if not inputs:
        return []
    if isinstance(inputs, dict):
        pairs = list(inputs.items())
    elif isinstance(inputs, list):
        pairs = list(enumerate(inputs))
    else:
        raise ValueError(
            f'{where}: inputs is a list in input order (["a", null, "b"]) or an object keyed by '
            f'input name ({{"base_color": "albedo"}}).'
        )
    target = created[spec["name"]]
    links = []
    for port, ref in pairs:
        if ref is None or ref == "":
            continue
        source, output = _resolve_source(parent, created, ref, where)
        links.append(_wire(target, port, source, output, where))
    return links


@tool()
@undoable("Create network")
def create_network(
    parent: str,
    nodes: list[dict[str, Any]],
    dry_run: bool = False,
    layout: bool = True,
    report: bool = False,
    box: str | None = None,
) -> dict[str, Any]:
    """Create several nodes with their parameters and wiring in one atomic call.

    Use it instead of repeated create_node calls when building three or more connected
    nodes. **All or nothing**: if any type, parameter or connection is wrong, every node of
    this call is removed and the error names the node that failed, so a corrected retry
    starts clean. For a single node use create_node.

    Each entry of `nodes`:

    - `type` (required): node type name. Look it up with list_node_types / node_type_info.
    - `name` (required): role-revealing English name, unique in the parent (wall_body,
      not box1).
    - `comment` (required): why the node exists, in English.
    - `parms`: same values as set_parms (vectors as lists, menus by token/label/index).
    - `inputs`: what feeds this node. A list in input order (`["wall_body", null, "pts"]`)
      or an object keyed by input name (`{"base_color": "albedo_tex"}`). Each source is
      the `name` of another node of this call (order does not matter), a node already in
      the parent, or a full path. For a non-default output use
      `{"node": "solver", "output": 1}` (index or output name).
    - `display`: true to move the display/render flag here (at most one node).

    Nothing is displayed unless a node asks for it. Typed VOP/COP ports are checked the
    same way as connect_nodes. Wrangle code (`snippet`) is refused here: add wrangles with
    create_wrangle (vex package), which compile-checks the code and checks the type info
    of new position/direction attributes, then wire them.

    Args:
        parent: Parent network path, e.g. /obj/castle.
        nodes: Node entries as described above. Max 64.
        dry_run: Build, validate, then remove everything. Returns what would be created,
            or the same error a real call would raise. The scene is left unchanged.
        layout: Arrange the new nodes after wiring.
        report: Cook the end nodes of this call (those nothing else in the call reads) and
            return their point/prim counts and errors.
        box: Title of a network box drawn around the created nodes, so a person reading the
            graph sees the group's purpose, e.g. "Wall body with crenellations". English.
    """
    parent_node = require(parent)
    _check_specs(parent_node, nodes)
    showing = [spec["name"] for spec in nodes if spec.get("display")]
    if len(showing) > 1:
        raise ValueError(f"display is set on {len(showing)} nodes ({', '.join(showing)}). Only one can be displayed.")

    created: dict[str, hou.Node] = {}
    results: list[dict[str, Any]] = []
    warnings: list[str] = []
    network_box: Any = None
    try:
        for spec in nodes:
            try:
                node = parent_node.createNode(spec["type"], node_name=spec["name"])
            except hou.OperationFailed as exc:
                raise type_failure(parent_node, spec["type"], exc) from exc
            created[spec["name"]] = node
        for index, spec in enumerate(nodes):
            where = f"nodes[{index}] ({spec['name']})"
            node = created[spec["name"]]
            _set_comment(node, spec["comment"].strip())
            entry: dict[str, Any] = {"path": node.path(), "type": node.type().name(), "comment": node.comment()}
            if spec.get("parms"):
                try:
                    applied = apply_parms(node, spec["parms"])
                except ValueError as exc:
                    raise ValueError(f"{where}: {exc}") from exc
                entry["parms"] = applied["applied"]
                warnings.extend(f"{spec['name']}: {w}" for w in applied["warnings"])
            results.append(entry)
        for index, spec in enumerate(nodes):
            links = _wire_all(parent_node, created, spec, f"nodes[{index}] ({spec['name']})")
            if links:
                results[index]["inputs"] = links
        for index, spec in enumerate(nodes):
            if spec.get("display"):
                results[index]["flags"] = move_display(created[spec["name"]])
        if layout:
            parent_node.layoutChildren(items=tuple(created.values()))
        if box:
            network_box = _wrap_in_box(parent_node, created, box)
        reports = _end_reports(created) if report else None
    except Exception as exc:
        if network_box is not None:
            network_box.destroy()
        for node in created.values():
            try:
                node.destroy()
            except hou.ObjectWasDeleted:
                pass
        raise ValueError(
            f"{exc} - nothing was created (all {len(nodes)} node(s) of this call were removed). "
            f"Fix the entry and call again."
        ) from exc

    result: dict[str, Any] = {"parent": parent_node.path(), "nodes": results}
    if network_box is not None:
        result["box"] = {"name": network_box.name(), "title": network_box.comment()}
    if warnings:
        result["warnings"] = warnings
    if reports is not None:
        result["report"] = reports
    if dry_run:
        if network_box is not None:
            network_box.destroy()
        for node in created.values():
            node.destroy()
        result["dry_run"] = True
        result["note"] = "Validated only; the nodes were removed. Call again with dry_run=False to create them."
    return result


def _wrap_in_box(parent: hou.Node, created: dict[str, hou.Node], title: str) -> Any:
    """Group the created nodes into a titled network box. The title shows as the box comment."""
    title = title.strip()
    if not title:
        raise ValueError('box is empty. Give a title in English, e.g. "Wall body with crenellations".')
    network_box = parent.createNetworkBox()
    network_box.setComment(title)
    for node in created.values():
        network_box.addItem(node)
    network_box.fitAroundContents()
    return network_box


def _end_reports(created: dict[str, hou.Node]) -> list[dict[str, Any]]:
    """Cook and summarize nodes nobody in this call reads (end nodes)."""
    made = set(created.values())
    ends = [node for node in created.values() if not any(out in made for out in node.outputs())]
    return [{"path": node.path(), **node_report(node)} for node in ends]
