"""Read node dependencies: what a node uses and what uses it, including indirect references.

Direct connections (wires) alone do not reveal all the dependencies in a Houdini scene. Measured, it looks like this.

| Reference style | inputConnections | inputAncestors(ref=True) | This module |
|---|---|---|---|
| Direct connection | caught | caught | caught |
| Object Merge (`objpath1`) | not caught | **not caught** | caught |
| Parameter expression `ch("...")` | not caught | **not caught** | caught |

So both paths are traversed directly.

  - Node reference parameters: parameters with `stringType() == NodeReference` are
    resolved with `evalAsNodes()`. Object Merge, spare input, Fetch and so on are caught here.
  - Parameter expressions: extract path-like things from the expression string and resolve them to nodes/parameters.

There is no API for the reverse direction (who references me) (`dependents`, `references`,
`parmsReferencingThis` all absent). The only way is to scan the scene, so a scope is taken.

The graph of the whole network (including indirect references) is produced by `network_graph(include_references=True)`
in the info module, using this module's `_references`.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import re
from typing import Any, Iterator, Literal

import hou

from houdini_mcp import tool

from ._common import require as _require_node
from ._common import walk as _common_walk

MAX_NODES = 400
"""Upper limit on nodes scanned at once. Dumping a large scene wholesale would be unreadable."""

MAX_SCAN = 3000
"""Upper limit when scanning the scene for reverse references. Larger because it is not output as a list."""

_PATH_IN_EXPRESSION = re.compile(r"""["']([^"']*/[^"']*)["']""")
"""Quoted span that looks like a path inside an expression string."""


_require = _require_node


def _is_node_reference(parm: hou.Parm) -> bool:
    """Whether it is a string parameter holding a node path."""
    template = parm.parmTemplate()
    string_type = getattr(template, "stringType", None)
    if string_type is None:
        return False
    try:
        return string_type() == hou.stringParmType.NodeReference
    except hou.OperationFailed:
        return False


def _resolve(owner: hou.Node, candidate: str) -> str | None:
    """Resolve a path string to a node path. For a parameter path, return that node.

    A relative path inside an expression (`ch("../ctrl/scale")`, the default of link_parms)
    is relative to the node holding the expression. hou.parm/hou.node are relative to
    hou.pwd() and so miss relative paths; resolve with owner.parm/owner.node. Both also accept absolute paths.
    """
    try:
        parm = owner.parm(candidate)
    except hou.OperationFailed:
        parm = None
    if parm is not None:
        return parm.node().path()
    # Either a node path, or a 'node/parm' pointing at a parameter that does not exist now. The latter is
    # a broken channel reference, but the node is still what the expression depends on, so it must not be dropped.
    for path in (candidate, candidate.rsplit("/", 1)[0]):
        if not path:
            continue
        try:
            node = owner.node(path)
        except hou.OperationFailed:
            node = None
        if node is not None:
            return node.path()
    return None


def _references(node: hou.Node) -> Iterator[dict[str, Any]]:
    """Report what this node references, by kind."""
    for connection in node.inputConnections():
        source = connection.inputNode()
        if source is None:
            # A connection to a subnet's indirect input (the parent's input port). It is not a node.
            continue
        yield {
            "kind": "input",
            "target": source.path(),
            "input_index": connection.inputIndex(),
            "output_index": connection.outputIndex(),
        }

    for parm in node.parms():
        if _is_node_reference(parm):
            raw = parm.evalAsString()
            if not raw:
                continue
            try:
                targets = parm.evalAsNodes()
            except hou.OperationFailed:
                targets = []
            if targets:
                for target in targets:
                    yield {
                        "kind": "parm",
                        "parm": parm.name(),
                        "target": target.path(),
                        "raw": raw,
                    }
            else:
                # Also report cases where the target does not exist. It is a broken reference.
                yield {"kind": "parm", "parm": parm.name(), "target": None, "raw": raw}

        try:
            expression = parm.expression()
        except hou.OperationFailed:
            continue
        seen: set[str] = set()
        for candidate in _PATH_IN_EXPRESSION.findall(expression):
            resolved = _resolve(node, candidate)
            if resolved is None or resolved in seen:
                continue
            seen.add(resolved)
            yield {
                "kind": "expression",
                "parm": parm.name(),
                "target": resolved,
                "expression": expression,
            }


def _walk(root: hou.Node, depth: int, limit: int = MAX_NODES) -> Iterator[tuple[hou.Node, int]]:
    """Scan nodes under root with a depth limit."""
    yield from _common_walk(root, depth, limit)


REFERENCE_SCAN_LIMIT = 10000
"""Upper limit on nodes collect_referenced scans. Larger than MAX_SCAN because the result is not output as a list."""


def collect_referenced(network: hou.Node) -> tuple[set[str], bool]:
    """Paths of the direct children of network that are pointed at somewhere in the scene by
    something other than an input connection (node path parameter, expression), and whether the
    scan hit the limit and could not cover the whole scene.
    delete_unused uses it to protect referenced nodes.

    There is no reverse API, so the scene is scanned (up to REFERENCE_SCAN_LIMIT). It does not
    descend into the inside of a locked HDA - values pointing outside live in the HDA node's own
    (promoted) parameters, and scanning the inside would burn the limit on every HDA like File Cache.
    """
    prefix = network.path().rstrip("/") + "/"
    hits: set[str] = set()
    queue: list[tuple[hou.Node, int]] = [(child, 1) for child in hou.node("/").children()]
    scanned = 0
    while queue:
        if scanned >= REFERENCE_SCAN_LIMIT:
            return hits, True
        node, level = queue.pop(0)
        scanned += 1
        for ref in _references(node):
            if ref["kind"] == "input":
                continue
            target = ref.get("target")
            if not target or not target.startswith(prefix):
                continue
            child = target[len(prefix):].split("/", 1)[0]
            hits.add(prefix + child)
        if level >= 12 or node.isLockedHDA() or node.isInsideLockedHDA():
            continue
        queue.extend((child, level + 1) for child in node.children())
    return hits, False


Direction = Literal["uses", "used_by", "both"]


@tool()
def node_references(
    path: str, direction: Direction = "uses", root: str = "/", depth: int = 6
) -> dict[str, Any]:
    """Show a node's dependencies: what it uses (uses) and what uses it (used_by).

    Covers direct wires plus node-reference parameters (e.g. Object Merge) and parameter
    expressions. Use it to trace why a node gives its result and what breaks if it is deleted.

    Houdini has no reverse-reference API, so used_by scans everything under root. A wide
    scope is slow; narrow root if needed.

    Args:
        path: Node path.
        direction: uses (what this node references) / used_by (what references this node) / both.
        root: Scope to scan when looking for used_by. Default: the whole scene.
        depth: How many levels to descend when looking for used_by.
    """
    node = _require(path)
    result: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "direction": direction,
    }
    if direction in ("uses", "both"):
        refs = list(_references(node))
        result["references"] = refs
        result["counts"] = {
            kind: sum(1 for r in refs if r["kind"] == kind)
            for kind in ("input", "parm", "expression")
        }
    if direction in ("used_by", "both"):
        target_path = node.path()
        scope = _require(root)
        found: list[dict[str, Any]] = []
        scanned = 0
        for other, _level in _walk(scope, depth, MAX_SCAN):
            scanned += 1
            if other.path() == target_path:
                continue
            for ref in _references(other):
                if ref.get("target") == target_path:
                    found.append({"path": other.path(), "comment": other.comment(), **ref})
        result["referenced_by"] = found
        result["referenced_by_count"] = len(found)
        result["scanned"] = scanned
        if scanned >= MAX_SCAN:
            result["truncated"] = f"Only the first {MAX_SCAN} nodes were scanned. Narrow root and call again."
    return result
