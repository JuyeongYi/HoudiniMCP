"""Groom-chain 3-stream (Guides / Skin / Skin VDB) wiring validation.

Houdini groom nodes (Guide Groom, Guide Process, Hair Clump, Guide Mask, Hair Gen ...)
carry the same streams on input and output. There is one rule:

    **Pass the three streams down the chain as they are. Never re-feed from upstream.**

Output 0/1/2 of the preceding node must connect to input 0/1/2 of the next node. If the skin
or VDB is pulled each time from the original (Object Merge etc.) or from a groom node further
up, the changes an intermediate node planted in the skin/VDB vanish downstream. Ordinary
nodes (wrangle, null ...) in between are fine - follow input 0 of that node upward.

Streams are recognized by **input/output labels** (measured in Houdini 22). Since labels are
looked at rather than input numbers, nodes with a different order such as Hair Gen
(0=Rest Skin, 1=Guides) are checked with the same rule.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from ._common import node_entry

# Label (lowercase) -> stream. Confirmed in Houdini 22's guideinit/guidegroom/guideprocess/hairclump/
# guidemask/guidepartition/guideadvect/reguide/hairgen/guidedeform/haircardgen.
_STREAMS = {
    "guides": "curves",
    "hair curves": "curves",
    "curves to be deformed": "curves",
    "deformed curves": "curves",
    "skin": "skin",
    "rest skin": "skin",
    "rest skin or points": "skin",
    "source skin": "skin",
    "skin vdb": "skin_vdb",
    "deformed skin": "animated_skin",
    "animated skin": "animated_skin",
    "animated skin or points": "animated_skin",
}

MAX_HOPS = 256
"""Upper limit on the number of ordinary nodes passed when tracing a stream upward (prevents cycles)."""


def _stream(label: str) -> str | None:
    return _STREAMS.get(label.strip().lower())


def _input_streams(node: hou.Node) -> dict[int, str]:
    """Input number -> stream. Dropped if the label is not a stream."""
    labels = node.inputLabels()
    return {i: s for i, label in enumerate(labels) if (s := _stream(label))}


def _output_streams(node: hou.Node) -> dict[int, str]:
    """Output number -> stream."""
    try:
        labels = node.outputLabels()
    except hou.Error:
        return {}
    return {i: s for i, label in enumerate(labels) if (s := _stream(label))}


def _is_source(node: hou.Node) -> bool:
    """Is it a groom node that emits a curve stream (can another node take the stream from it)."""
    return "curves" in _output_streams(node).values()


def _is_consumer(node: hou.Node) -> bool:
    """Is it a groom node that takes a curve input together with other stream inputs."""
    streams = list(_input_streams(node).values())
    return "curves" in streams and len(streams) >= 2


def _incoming(node: hou.Node, index: int) -> tuple[hou.Node | None, int, str | None] | None:
    """(upstream node, upstream output number, subnet input marker) plugged into input index."""
    for conn in node.inputConnections():
        if conn.inputIndex() != index:
            continue
        item = conn.inputItem()
        if isinstance(item, hou.SubnetIndirectInput):
            return None, 0, f"subnet input {item.number()}"
        return conn.inputNode(), conn.outputIndex(), None
    return None


def _trace(node: hou.Node, index: int) -> dict[str, Any]:
    """Trace the stream of input index upward to find its origin.

    Stops when it meets a groom node. Ordinary nodes continue upward along input 0.
    """
    via: list[str] = []
    hop = _incoming(node, index)
    if hop is None:
        return {"connected": False}
    for _ in range(MAX_HOPS):
        upstream, out_index, indirect = hop
        if upstream is None:
            return {"connected": True, "source": None, "origin": indirect, "via": via}
        if _is_source(upstream):
            return {
                "connected": True,
                "source": upstream,
                "output_index": out_index,
                "stream": _output_streams(upstream).get(out_index),
                "via": via,
            }
        via.append(upstream.path())
        hop = _incoming(upstream, 0)
        if hop is None:
            return {"connected": True, "source": None, "origin": upstream.path(), "via": via}
    return {"connected": True, "source": None, "origin": "cycle or too deep", "via": via}


def _fix(upstream: hou.Node, out_index: int, node: hou.Node, in_index: int) -> str:
    return (
        f"connect_nodes(source='{upstream.path()}', target='{node.path()}', "
        f"output_index={out_index}, input_index={in_index})"
    )


def _check(node: hou.Node) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """Check the input streams of one groom node."""
    inputs = _input_streams(node)
    labels = node.inputLabels()
    primary = next(i for i, s in inputs.items() if s == "curves")
    head = _trace(node, primary)
    upstream = head.get("source")
    violations: list[dict[str, Any]] = []

    def violation(kind: str, severity: str, index: int, message: str, fix: str | None) -> str:
        violations.append({
            "node": node.path(),
            "input": index,
            "input_label": labels[index],
            "kind": kind,
            "severity": severity,
            "message": message,
            "fix": fix,
        })
        return kind

    entry = node_entry(node)
    streams: list[dict[str, Any]] = []

    if upstream is not None and head.get("stream") != "curves":
        # The curve input came from the Skin/VDB output of an upstream groom node.
        status = violation(
            "crossed_output", "error", primary,
            f"The curve input ({labels[primary]}) of {node.path()} is wired to output "
            f"{head['output_index']} ({head.get('stream')}) of {upstream.path()}.",
            _fix(upstream, 0, node, primary),
        )
        upstream = None
    else:
        status = "ok" if upstream is not None else "head"
    streams.append(_stream_entry(primary, labels[primary], "curves", head, status))
    entry["role"] = "chain" if upstream is not None else "head"
    entry["upstream"] = upstream.path() if upstream is not None else None

    # hou.Node is a different Python object every time even for the same node, so compare by path.
    ancestors = {n.path() for n in upstream.inputAncestors()} if upstream is not None else set()
    carried = _output_streams(upstream) if upstream is not None else {}
    for index, stream in inputs.items():
        if index == primary:
            continue
        found = _trace(node, index)
        if upstream is None:
            status = "head"
        else:
            expected = next((o for o, s in carried.items() if s == stream), None)
            source = found.get("source")
            same = source is not None and source.path() == upstream.path()
            if expected is None:
                # Upstream does not emit this stream - outside the rule wherever it is taken from.
                status = "external" if found["connected"] else "unconnected"
            elif not found["connected"]:
                status = violation(
                    "missing", "warning", index,
                    f"{upstream.path()} emits {stream} on output {expected} but input "
                    f"{index} ({labels[index]}) of {node.path()} is empty.",
                    _fix(upstream, expected, node, index),
                )
            elif same and found["output_index"] == expected:
                status = "ok"
            elif same:
                status = violation(
                    "crossed_output", "error", index,
                    f"Input {index} ({labels[index]}) of {node.path()} is wired to output "
                    f"{found['output_index']} of {upstream.path()}; it must be output {expected}.",
                    _fix(upstream, expected, node, index),
                )
            elif source is not None and source.path() in ancestors:
                status = violation(
                    "refed_from_upstream", "error", index,
                    f"{labels[index]} of {node.path()} skips the preceding groom node "
                    f"{upstream.path()} and comes from {source.path()} further up, so changes "
                    f"intermediate nodes made to {stream} are lost.",
                    _fix(upstream, expected, node, index),
                )
            elif source is not None:
                status = violation(
                    "foreign_chain", "warning", index,
                    f"{labels[index]} of {node.path()} comes from {source.path()} in a "
                    f"different chain than the curves. Unless intended, take it from {upstream.path()}.",
                    _fix(upstream, expected, node, index),
                )
            else:
                status = violation(
                    "refed_from_source", "error", index,
                    f"{labels[index]} of {node.path()} is re-fed from the original "
                    f"{found.get('origin')} instead of the groom chain. Take output "
                    f"{expected} of {upstream.path()} instead.",
                    _fix(upstream, expected, node, index),
                )
        streams.append(_stream_entry(index, labels[index], stream, found, status))

    entry["streams"] = streams
    return entry, violations


def _stream_entry(
    index: int, label: str, stream: str, found: dict[str, Any], status: str
) -> dict[str, Any]:
    source = found.get("source")
    return {
        "input": index,
        "label": label,
        "stream": stream,
        "connected": found["connected"],
        "source": source.path() if source is not None else found.get("origin"),
        "output_index": found.get("output_index"),
        "via": found.get("via", []),
        "status": status,
    }


def _collect(node: hou.Node) -> tuple[str, list[hou.Node]]:
    """Collect the groom nodes to check: for a node, that node and its upstream; for a network, all children."""
    if isinstance(node, hou.SopNode) and (_is_consumer(node) or not node.children()):
        candidates = [node, *node.inputAncestors()]
        mode = "upstream"
    else:
        candidates = list(node.children())
        mode = "network"
    grooms = [n for n in candidates if isinstance(n, hou.SopNode) and _is_consumer(n)]
    # Upstream first - nodes with fewer ancestors come first.
    grooms.sort(key=lambda n: len(n.inputAncestors()))
    return mode, grooms


@tool()
def groom_chain_info(path: str) -> dict[str, Any]:
    """Validate the Guides/Skin/Skin VDB 3-stream wiring of a groom chain and report violations.

    Rule: pass outputs 0/1/2 of the previous groom node straight to inputs 0/1/2 of the
    next one. Re-feeding skin/VDB from the original or from a groom node further up
    discards changes made by intermediate nodes. Plain nodes in between are followed up
    through input 0 (other inputs of Switch/Merge are not inspected). Each violation
    carries a `connect_nodes` call in `fix` that repairs it.

    Args:
        path: A groom node path (that node and its whole upstream chain are checked) or
            the path of a network containing groom nodes (e.g. /obj/groom; all groom
            nodes inside are checked).
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No node at {path}. Check the groom network with list_children first."
        )
    mode, grooms = _collect(node)
    entries: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []
    for groom in grooms:
        entry, found = _check(groom)
        entries.append(entry)
        violations.extend(found)

    result: dict[str, Any] = {
        "path": path,
        "mode": mode,
        "groom_nodes": entries,
        "violations": violations,
        "errors": sum(1 for v in violations if v["severity"] == "error"),
        "warnings": sum(1 for v in violations if v["severity"] == "warning"),
        "ok": not violations,
    }
    if not grooms:
        result["hint"] = (
            "No groom node (a node taking Guides and Skin inputs together) found. "
            "Pass a groom node path or the network containing it (/obj/<groom>)."
        )
    elif violations:
        result["hint"] = "Apply the fix call of each violation so the streams come from the directly preceding groom node."
    return result
