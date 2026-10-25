"""Node manipulation helpers shared by the edit tools of base (no tools).

edit.py (create_node etc.) and build.py (create_network) create, connect and report nodes with the same rules.
They are gathered here because if tool modules import each other, one breaking keeps the other from registering.
"""

from __future__ import annotations

from typing import Any

import hou

from . import _ports
from ._common import geo_summary, messages, require, suggest


def type_failure(parent: hou.Node, node_type: str, exc: Exception) -> ValueError:
    """When a type could not be created, suggest similar types and the next call."""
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


def first_geometry(node: hou.Node) -> dict[str, Any] | None:
    getter = getattr(node, "geometry", None)
    if getter is None:
        return None
    try:
        geo = getter()
    except hou.OperationFailed as exc:
        return {"unavailable": str(exc).splitlines()[0][:300]}
    return geo_summary(geo) if geo is not None else None


MAX_REPORT_CHANNELS = 32
"""Upper limit on channels in a CHOP report. See the rest with list_channels in houdini_mcp_chop."""


def chop_report(node: hou.Node) -> dict[str, Any]:
    """Cook a CHOP and produce a channel summary (name, sample count, first/last, min/max, standard deviation).

    A CHOP has no geometry, so the point-count comparison would be empty. This gives one line per channel in the
    same shape as list_channels of houdini_mcp_chop (pack independence - the code was copied).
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


def node_report(node: hou.Node) -> dict[str, Any]:
    """Summary comparing the inputs (before) and the result (after) after cooking, with errors.
    For a CHOP, a channel summary."""
    if isinstance(node, hou.ChopNode):
        return chop_report(node)
    inputs = [n for n in node.inputs() if n is not None]
    before = first_geometry(inputs[0]) if inputs else None
    cook_failed = None
    try:
        node.cook(force=True)
    except hou.OperationFailed as exc:
        cook_failed = str(exc).splitlines()[0][:400]
    after = first_geometry(node)
    report: dict[str, Any] = {"before": before, "after": after}
    if before and after and "points" in before and "points" in after:
        report["delta"] = {k: after[k] - before[k] for k in ("points", "prims", "vertices")}
    if cook_failed:
        report["cook_failed"] = cook_failed
    report.update(messages(node))
    return report


def connect_inputs(node: hou.Node, inputs: list[str | None]) -> list[str | None]:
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


def move_display(node: hou.Node) -> dict[str, bool]:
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


def connect_one(
    source_node: hou.Node, target_node: hou.Node, input_index: int | str, output_index: int | str
) -> dict[str, Any]:
    """Connect the output of source to the input of target and return the result.
    Raises ValueError if it cannot connect.

    The port is a number or a name. For typed ports such as VOP/COP, Houdini's compatibility check
    (isInputCompatible) is run first, and for combinations that cannot be converted it does not
    connect and says what to insert.
    """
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
    except hou.Error as exc:  # OperationFailed, InvalidInput (index out of range), etc.
        raise ValueError(
            f"Could not connect {source_node.path()} to input {input_index!r} of {target_node.path()} "
            f"({str(exc).strip() or type(exc).__name__}). Check input names and count with `ports` "
            f"in node_info."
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
        # For nodes whose signature changes along (mtlxadd), the type after connecting is the actual type.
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


def current_input(node: hou.Node, index: int) -> tuple[hou.Node | None, int]:
    """What (and which output) is currently attached to one input. For restoring."""
    for connection in node.inputConnections():
        if connection.inputIndex() == index:
            return connection.inputNode(), connection.outputIndex()
    return None, 0

