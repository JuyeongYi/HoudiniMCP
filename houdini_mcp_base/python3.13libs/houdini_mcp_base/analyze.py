"""Scan a whole network: overview, cook chain, expensive nodes, scene snapshots and diffs.

If `explain_node` looks at one node, this looks at the network. With around
thirty nodes, asking about them one by one does not give the whole picture.

**No guessing.** Which node is expensive is not guessed from names or types;
`lastCookTime()` / `cookCount()` are read. If there is no measured value (a node
not yet cooked), that fact is reported as is.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import time
from typing import Any, Iterator

import hou

from houdini_mcp import tool

from ._common import messages as _messages
from ._common import network_annotations

MAX_NODES = 500
"""Upper limit on nodes scanned at once. Dumping a whole large scene would go unread."""

MAX_LIST = 40
"""Upper limit on items in one list."""

_SNAPSHOTS: dict[str, dict[str, Any]] = {}
"""What `scene_snapshot` leaves behind. Lives only inside the process - not saved in the scene."""


def _require(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


def _walk(root: hou.Node, depth: int) -> Iterator[tuple[hou.Node, int]]:
    """Scan nodes under root breadth-first with a depth limit."""
    stack: list[tuple[hou.Node, int]] = [(child, 1) for child in root.children()]
    seen = 0
    while stack:
        node, level = stack.pop(0)
        yield node, level
        seen += 1
        if seen >= MAX_NODES:
            return
        if level < depth:
            stack.extend((child, level + 1) for child in node.children())


def _flag(node: hou.Node, getter: str) -> bool:
    method = getattr(node, getter, None)
    if method is None:
        return False
    try:
        return bool(method())
    except hou.OperationFailed:
        return False


@tool()
def network_overview(path: str = "/obj", depth: int = 1) -> dict[str, Any]:
    """Get an overview of a network at a glance. Call it when first looking at a scene.

    Returns:

      - node count and type distribution: what the network is made of
      - output chain: nodes actually connected to the result (display/render flag)
      - orphan nodes: not connected anywhere, so they do not contribute to the result
      - problem nodes: those with errors or warnings
      - network boxes and sticky notes: what people wrote about the graph (box titles with
        the nodes they hold, note text with the nearest node) - read them before changing
        that part

    Many orphans mean leftovers from trial and error. Review the list with `delete_unused`
    (dry_run) before removing them. Orphan detection only looks at input wires: nodes
    referenced by Object Merge or expressions can show up as orphans, so confirm with
    node_references(direction='used_by').

    Args:
        path: Network path. E.g. /obj, /obj/castle
        depth: How many levels of sub-networks to descend into.
    """
    root = _require(path)

    types: dict[str, int] = {}
    nodes: list[hou.Node] = []
    problems: list[dict[str, Any]] = []

    annotated = [root]
    for node, level in _walk(root, depth):
        nodes.append(node)
        if level < depth and node.isNetwork():
            annotated.append(node)
        name = node.type().name()
        types[name] = types.get(name, 0) + 1
        messages = _messages(node)
        if messages:
            problems.append(
                {"path": node.path(), "type": name, "comment": node.comment(), **messages}
            )

    # Things leading to the result: flagged nodes and all their ancestors.
    outputs = [n for n in root.children() if _flag(n, "isDisplayFlagSet") or _flag(n, "isRenderFlagSet")]
    chain: set[str] = set()
    for anchor in outputs:
        chain.add(anchor.path())
        try:
            chain.update(a.path() for a in anchor.inputAncestors())
        except hou.OperationFailed:
            pass

    # Orphans: nodes outside the output chain that nobody uses as an input.
    orphans = [
        {"path": n.path(), "type": n.type().name(), "comment": n.comment()}
        for n in root.children()
        if n.path() not in chain and not n.outputs()
    ]

    ordered_types = sorted(types.items(), key=lambda kv: (-kv[1], kv[0]))
    result: dict[str, Any] = {
        "path": root.path(),
        "comment": root.comment(),
        "node_count": len(nodes),
        "type_counts": dict(ordered_types[:MAX_LIST]),
        "distinct_types": len(types),
        "output_nodes": [
            {"path": n.path(), "type": n.type().name(), "comment": n.comment()}
            for n in outputs
        ],
        "output_chain_size": len(chain),
        "orphans": orphans[:MAX_LIST],
        "orphan_count": len(orphans),
        "problem_count": len(problems),
        "problems": problems[:MAX_LIST],
    }
    for network in annotated:
        for key, entries in network_annotations(network).items():
            result.setdefault(key, []).extend(entries)
    for key in ("network_boxes", "sticky_notes"):
        if len(result.get(key, [])) > MAX_LIST:
            result[f"{key}_count"] = len(result[key])
            result[key] = result[key][:MAX_LIST]
    if not outputs and root.children():
        result["note"] = (
            "No node has the display or render flag, so the result cannot be "
            "determined. Set it with set_flags."
        )
    if len(nodes) >= MAX_NODES:
        result["truncated"] = (
            f"Truncated: more than {MAX_NODES} nodes. Reduce depth or pass a "
            f"sub-path and call again."
        )
    return result


@tool()
def cook_chain(path: str) -> dict[str, Any]:
    """Show what cooks, and in what order, to produce this node.

    Use it to trace back where a wrong result starts. The order follows the real
    dependencies: earlier nodes are computed first.

    Only input wires are followed. For indirect references (Object Merge, parameter
    expressions) use `node_references`.

    Args:
        path: Path of the node whose result you care about. E.g. /obj/castle/OUT
    """
    target = _require(path)

    order: list[hou.Node] = []
    seen: set[str] = set()

    def visit(node: hou.Node) -> None:
        # Scan the inputs fully first, then add itself. That makes the order produced the cook order.
        if node.path() in seen or len(order) >= MAX_NODES:
            return
        seen.add(node.path())
        for source in node.inputs():
            if source is not None:
                visit(source)
        order.append(node)

    visit(target)

    steps = []
    for index, node in enumerate(order):
        entry: dict[str, Any] = {
            "step": index,
            "path": node.path(),
            "type": node.type().name(),
            "comment": node.comment(),
        }
        if _flag(node, "isBypassed"):
            entry["bypassed"] = True
        messages = _messages(node)
        if messages:
            entry.update(messages)
        steps.append(entry)

    return {
        "target": target.path(),
        "depth": len(order),
        "chain": steps,
        "truncated": len(order) >= MAX_NODES,
    }


@tool()
def find_expensive_nodes(
    root: str = "/", depth: int = 4, top: int = 15
) -> dict[str, Any]:
    """Find which nodes take the most time, using **measured values**.

    Reads `lastCookTime()` and `cookCount()`; it never guesses from type or name.

    A node that has not cooked yet has time 0: it is **not measured**, not fast.
    `never_cooked` in the result counts them. To measure properly, run `cook_node`
    once and call again.

    Args:
        root: Path to start scanning from. Default: the whole scene (/obj, /out, /stage ...).
        depth: How many levels of sub-networks to descend into.
        top: How many nodes to show, slowest first.
    """
    if top < 1:
        raise ValueError(f"top must be at least 1: {top}")
    scope = _require(root)

    measured: list[dict[str, Any]] = []
    never = 0
    total = 0.0
    scanned = 0

    for node, _level in _walk(scope, depth):
        scanned += 1
        count_fn = getattr(node, "cookCount", None)
        time_fn = getattr(node, "lastCookTime", None)
        if count_fn is None or time_fn is None:
            continue
        try:
            count = count_fn()
            # lastCookTime() returns milliseconds (measured: a node in a chain that cook_node
            # timed at 10.45 s showed up as 9939). Convert to seconds as the name says.
            seconds = time_fn() / 1000.0
        except hou.OperationFailed:
            continue
        if not count:
            never += 1
            continue
        total += seconds
        measured.append(
            {
                "path": node.path(),
                "type": node.type().name(),
                "comment": node.comment(),
                "last_seconds": round(seconds, 4),
                "cook_count": count,
                "time_dependent": _flag(node, "isTimeDependent"),
            }
        )

    measured.sort(key=lambda e: e["last_seconds"], reverse=True)
    result: dict[str, Any] = {
        "root": scope.path(),
        "scanned": scanned,
        "measured": len(measured),
        "never_cooked": never,
        "total_seconds": round(total, 4),
        "slowest": measured[:top],
    }
    if never:
        result["note"] = (
            f"{never} nodes have never cooked, so their time could not be measured. "
            f"Cook them with cook_node and call again to get measured values."
        )
    return result


def _snapshot(root: hou.Node, depth: int) -> dict[str, dict[str, Any]]:
    """Capture the state used for comparison. What you want to know changed decides what is stored."""
    state: dict[str, dict[str, Any]] = {}
    for node, _level in _walk(root, depth):
        state[node.path()] = {
            "type": node.type().name(),
            "comment": node.comment(),
            "inputs": [n.path() if n else None for n in node.inputs()],
            # Only what deviates from the default. Storing everything makes the snapshot huge.
            "parms": {p.name(): p.eval() for p in node.parms() if not p.isAtDefault()},
        }
    return state


@tool()
def scene_snapshot(label: str, root: str = "/obj", depth: int = 3) -> dict[str, Any]:
    """Capture the current state. Later, `diff_scene` shows what changed.

    After many edits you lose track of what you changed. Take a snapshot before editing
    and compare afterwards.

    Snapshots live only in the running process: they are not saved in the scene file and
    disappear when Houdini restarts. Calling again with the same label overwrites it.

    Args:
        label: Name for this snapshot. E.g. "before_bevel"
        root: Scope to capture.
        depth: How many levels of sub-networks to descend into.
    """
    if not label or not label.strip():
        raise ValueError("label is empty. Give a name to refer to the snapshot later.")
    scope = _require(root)
    state = _snapshot(scope, depth)

    _SNAPSHOTS[label.strip()] = {
        "root": scope.path(),
        "depth": depth,
        "taken_at": time.time(),
        "state": state,
    }
    return {
        "label": label.strip(),
        "root": scope.path(),
        "node_count": len(state),
        "stored": sorted(_SNAPSHOTS),
    }


@tool()
def diff_scene(label: str, other: str | None = None) -> dict[str, Any]:
    """Compare a snapshot with the current scene (or another snapshot) to see what changed.

    Reports added and removed nodes, changed connections, and parameters whose values
    differ. Take a `scene_snapshot` before editing.

    Args:
        label: Name of the baseline snapshot.
        other: Snapshot to compare against. Default: compare with the current scene.
    """
    before = _SNAPSHOTS.get(label)
    if before is None:
        stored = ", ".join(sorted(_SNAPSHOTS)) or "none"
        raise ValueError(
            f"No such snapshot: {label!r}. Take one first with scene_snapshot. "
            f"Existing snapshots: {stored}"
        )

    if other is None:
        scope = hou.node(before["root"])
        if scope is None:
            raise ValueError(
                f"The snapshot's root path no longer exists: {before['root']}. "
                f"Nothing to compare."
            )
        after_state = _snapshot(scope, before["depth"])
        after_label = "current"
    else:
        after = _SNAPSHOTS.get(other)
        if after is None:
            raise ValueError(f"No such snapshot: {other!r}")
        after_state = after["state"]
        after_label = other

    before_state = before["state"]
    added = sorted(set(after_state) - set(before_state))
    removed = sorted(set(before_state) - set(after_state))

    changed: list[dict[str, Any]] = []
    for path in sorted(set(before_state) & set(after_state)):
        old, new = before_state[path], after_state[path]
        entry: dict[str, Any] = {}
        if old["inputs"] != new["inputs"]:
            entry["inputs"] = {"was": old["inputs"], "now": new["inputs"]}
        if old["comment"] != new["comment"]:
            entry["comment"] = {"was": old["comment"], "now": new["comment"]}

        parm_diff = {}
        for name in set(old["parms"]) | set(new["parms"]):
            was, now = old["parms"].get(name), new["parms"].get(name)
            if was != now:
                parm_diff[name] = {"was": was, "now": now}
        if parm_diff:
            entry["parms"] = parm_diff
        if entry:
            changed.append({"path": path, **entry})

    return {
        "label": label,
        "compared_to": after_label,
        "root": before["root"],
        "added": [{"path": p, "type": after_state[p]["type"]} for p in added[:MAX_LIST]],
        "added_count": len(added),
        "removed": [{"path": p, "type": before_state[p]["type"]} for p in removed[:MAX_LIST]],
        "removed_count": len(removed),
        "changed": changed[:MAX_LIST],
        "changed_count": len(changed),
        "identical": not (added or removed or changed),
    }
