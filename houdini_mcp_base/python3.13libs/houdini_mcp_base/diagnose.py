"""Find out what went wrong: node errors, cook state, unused nodes.

When a node was created and wired but produces no result, the only option so far was to guess by looking at
the viewport. Errors are attached to the nodes, so they can simply be read.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import time
from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import MAX_TEXT, messages, require, walk
from .context import collect_referenced

MAX_NODES = 500

_messages = messages
"""analyze and explain use this under its former name."""


@tool()
def node_errors(path: str) -> dict[str, Any]:
    """Read one node's errors and warnings without cooking it - the lightest check.

    A node that has not been cooked may show no messages (cook_count is 0); then use
    cook_node to cook it. For cook time and time dependence use cook_node(cook=False)
    (it returns the messages too). To find error nodes across the scene use find_error_nodes.

    Args:
        path: Node path.
    """
    node = require(path)
    result: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
    }
    count = getattr(node, "cookCount", None)
    if count is not None:
        try:
            result["cook_count"] = count()
            result["cooked"] = count() > 0
        except hou.OperationFailed:
            pass
    result.update(messages(node))
    if "errors" not in result and "warnings" not in result:
        result["clean"] = True
        if result.get("cooked") is False:
            result["note"] = "The node has never cooked, so messages may be missing. Cook it with cook_node."
    return result


@tool()
def find_error_nodes(root: str = "/", depth: int = 4) -> dict[str, Any]:
    """Find nodes with errors or warnings under a root. Call it first when the scene is wrong and you do not know where.

    The default scope is the whole scene (/obj, /out, /stage, /mat ...). Narrow root if it is slow.

    Args:
        root: Path to start scanning from. E.g. "/", "/obj/castle", "/stage"
        depth: How many levels of sub-networks to descend into.
    """
    scope = require(root)
    found = []
    scanned = 0
    for node, _level in walk(scope, depth, MAX_NODES):
        scanned += 1
        found_messages = messages(node)
        if found_messages:
            found.append({
                "path": node.path(),
                "type": node.type().name(),
                "comment": node.comment(),
                **found_messages,
            })
    return {
        "root": scope.path(),
        "scanned": scanned,
        "problem_count": len(found),
        "nodes": found,
        "truncated": scanned >= MAX_NODES,
    }


def _cook_state(node: hou.Node) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, attr in (
        ("cook_count", "cookCount"),
        # The elapsed time is lastCookTime() (milliseconds). cookTime does not exist in this HOM (measured).
        ("last_cook_ms", "lastCookTime"),
        ("needs_cook", "needsToCook"),
        ("time_dependent", "isTimeDependent"),
        ("bypassed", "isBypassed"),
        ("hard_locked", "isHardLocked"),
    ):
        method = getattr(node, attr, None)
        if method is None:
            continue
        try:
            out[key] = method()
        except hou.OperationFailed:
            pass
    return out


@tool()
def cook_node(path: str, force: bool = False, cook: bool = True) -> dict[str, Any]:
    """Cook a node to check that it actually computes. With cook=False it only reads the cook state.

    If you only need error/warning messages, node_errors is lighter (it does not cook).

    Errors often show up only after cooking. A heavy node can take a long time. The result
    also includes cook count, last cook time and time dependence.

    Args:
        path: Node path.
        force: Re-cook even if the node is already cooked.
        cook: If False, do not cook; just read the current state (cook count, time taken, errors).
    """
    node = require(path)
    result: dict[str, Any] = {"path": node.path(), "type": node.type().name(), "comment": node.comment()}
    if cook:
        started = time.time()
        try:
            node.cook(force=force)
        except hou.OperationFailed as exc:
            result["cook_failed"] = str(exc).splitlines()[0][:MAX_TEXT]
        result["seconds"] = round(time.time() - started, 3)
    result.update(_cook_state(node))
    result.update(messages(node))

    getter = getattr(node, "geometry", None)
    if getter is not None and cook:
        try:
            geo = getter()
        except hou.OperationFailed:
            geo = None
        if geo is not None:
            result["points"] = geo.pointCount()
            result["prims"] = geo.primCount()
    return result


def _has_flags(node: hou.Node) -> bool:
    return any(getattr(node, attr, None) is not None for attr in ("isDisplayFlagSet", "isRenderFlagSet"))


def _flagged(node: hou.Node) -> bool:
    for attr in ("isDisplayFlagSet", "isRenderFlagSet"):
        method = getattr(node, attr, None)
        if method is None:
            continue
        try:
            if method():
                return True
        except hou.OperationFailed:
            pass
    return False


@tool()
@undoable("Delete unused nodes")
def delete_unused(parent: str, keep: list[str] | None = None, dry_run: bool = True) -> dict[str, Any]:
    """Find nodes that do not contribute to the result and, with dry_run=False, delete them. By default it only lists them.

    Use it to clean up leftovers of trial and error. It keeps:

    - nodes with the display or render flag, and their input ancestors
    - nodes referenced from anywhere in the scene, and their ancestors: targets of Object Merge
      (objpath), ch() expressions and node-path parameters. Looking at input wires alone would delete these.
      If the scene is so large that this check hits its limit, the result carries scan_truncated
      and dry_run=False is refused.
    - names passed in keep

    Networks without flags (matnet/VOP, ROPs in /out, most LOP/DOP) are refused: there is no
    way to tell what the "result" is, so everything would be deleted.

    Args:
        parent: Network path to clean up. E.g. /obj/castle
        keep: Node names to always keep.
        dry_run: True (default) only returns the list to delete. Review it, then call again with False.
    """
    network = require(parent)
    children = list(network.children())
    if children and not any(_has_flags(child) for child in children):
        raise ValueError(
            f"Nodes in {network.path()} ({network.childTypeCategory().name()} network) have no "
            f"display/render flags, so the result cannot be determined. Such networks are not "
            f"cleaned up automatically - inspect them with network_overview and node_references, "
            f"then delete nodes one by one with delete_node."
        )
    protected: set[str] = set(keep or [])
    unknown_keep = [name for name in protected if network.node(name) is None]

    anchors = [child for child in children if _flagged(child)]
    if not anchors:
        raise ValueError(
            f"{network.path()} has no node with the display/render flag set. The result cannot be "
            f"determined, so nothing is deleted. Set the result node first with set_flags."
        )

    # References to this network's nodes from the whole scene (objpath, ch(), node path parameters).
    referenced, scan_truncated = collect_referenced(network)
    if scan_truncated and not dry_run:
        raise ValueError(
            "The scene is large and the reverse-reference scan stopped at its limit. References to "
            "this network's nodes could not all be checked, so nothing is deleted. List with "
            "dry_run=True, check with node_references(direction='used_by'), then delete one by one "
            "with delete_node, or add the nodes to keep."
        )
    seeds = anchors + [child for child in children if child.path() in referenced or child.name() in protected]

    alive: set[str] = set()
    for seed in seeds:
        alive.add(seed.name())
        try:
            for ancestor in seed.inputAncestors():
                if ancestor.parent() == network:
                    alive.add(ancestor.name())
        except hou.OperationFailed:
            pass

    doomed = [child for child in children if child.name() not in alive]
    result: dict[str, Any] = {
        "parent": network.path(),
        "dry_run": dry_run,
        "kept": sorted(alive),
        "kept_by_reference": sorted(
            c.name() for c in children if c.path() in referenced and c not in anchors
        ),
        "removed" if not dry_run else "would_remove": [
            {"name": c.name(), "type": c.type().name(), "comment": c.comment()} for c in doomed
        ],
        "count": len(doomed),
    }
    if unknown_keep:
        result["unknown_keep"] = unknown_keep
    if scan_truncated:
        result["scan_truncated"] = True
        result["warning"] = (
            "The scene is large and the reverse-reference scan did not finish. Some listed nodes "
            "may be referenced from elsewhere. dry_run=False will be refused."
        )
    if dry_run:
        result["note"] = "Nothing was deleted. If the list is right, call again with dry_run=False. Undo can also revert it."
        return result
    for child in doomed:
        child.destroy()
    return result
