"""Move data between CHOPs and parameters: bake to keyframes, export flag, import from parameters.

There are three paths, and all three are needed.

1. **Bake to keyframes** (`export_to_keyframes`) - read the track samples and set them as
   keys on a parameter. It is a disconnected copy from the CHOP, so the animation remains
   even if the CHOP is deleted.
2. **Export flag** (`set_chop_export`) - the CHOP keeps driving the parameter. It is a live
   connection, so editing the CHOP is reflected immediately.
3. **Pull parameters** (`import_from_parms`) - bring an already animated parameter into a
   CHOP channel. From there, apply filters and analyze.

Writing the channel name by hand into `name<i>` makes all values come out as 0 (measured).
`hou.Parm.appendClip` is the correct path, and SideFX's own choptoolutils also uses it.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool, undoable

from . import _common as c

VERIFY_SAMPLES = 16
"""At how many points the CHOP value and the parameter value are compared after baking."""


def channel_parm_path(node: hou.ChopNode, name: str) -> str:
    """Resolve a CHOP channel name to a parameter path. Accepts the same forms as the export rule.

    The measured rule is that `/obj/box/tx`, `box:tx` and `box/tx` all work and `tx` does not.
    A relative name is resolved relative to the **parent of the CHOP network** -
    `box:tx` in /obj/shake_net/lag1 is /obj/box/tx.
    """
    reference = name.replace(":", "/")
    if reference.startswith("/"):
        return reference
    base = node.parent().parent()
    root = "" if base is None or base.path() == "/" else base.path()
    return f"{root}/{reference}"


@tool()
@undoable("Bake CHOP to keyframes")
def export_to_keyframes(
    path: str,
    targets: dict[str, str] | None = None,
    channels: Sequence[str] | None = None,
    interpolation: str = "linear",
    output_index: int = 0,
) -> dict[str, Any]:
    """Bake CHOP channels into parameter keyframes and verify the values match.

    Unlike the export flag, the result is a copy detached from the CHOP: the
    animation survives deleting the CHOP network and can be edited by hand.

    If a channel name already points at a parameter (`/obj/box/tx`, `box:tx`)
    targets can be omitted; otherwise map channel name -> parameter path.

    Check `verified` in the result. If `max_error` is not near 0 the
    interpolation did not follow the source: switch to linear or raise the
    sample rate.

    Args:
        path: CHOP path.
        targets: Channel name -> parameter path, e.g. {"shake": "/obj/cam/tx"}.
        channels: Channels to bake. Defaults to all (or the keys of targets).
        interpolation: constant, linear, cubic, bezier or ease. Default linear.
        output_index: Output number for CHOPs with several outputs.
    """
    if interpolation not in c.INTERPOLATIONS:
        raise ValueError(
            f"interpolation must be one of {', '.join(c.INTERPOLATIONS)}: "
            f"{interpolation!r}"
        )

    node = c.require_chop(path)
    wanted = list(targets) if (targets and channels is None) else channels
    tracks = c.pick_tracks(node, wanted, output_index)
    start, step = c.frame_axis(node, tracks[0].numSamples())

    baked = []
    for track in tracks:
        reference = (targets or {}).get(track.name()) or channel_parm_path(
            node, track.name()
        )
        parm = c.resolve_parm(reference)
        values = c.track_values(track)
        if values.size == 0:
            raise ValueError(
                f"Channel {track.name()!r} has no samples. "
                f"Check with list_channels that the CHOP actually produces values."
            )

        keys = []
        for index in range(values.size):
            key = hou.Keyframe()
            key.setFrame(c.frame_of(index, start, step))
            key.setValue(float(values[index]))
            key.setExpression(f"{interpolation}()", hou.exprLanguage.Hscript)
            keys.append(key)

        try:
            parm.deleteAllKeyframes()
            # setKeyframes sets everything in a single update. The HOM docs state it is faster than
            # calling setKeyframe per sample.
            parm.setKeyframes(keys)
        except hou.PermissionError as exc:
            raise ValueError(
                f"Cannot set keys on {parm.path()}: {exc} "
                f"Unlock the parameter (lock_parm) or the HDA first."
            ) from exc

        # Check at a few points that the baked values match the original. Re-evaluating all samples
        # is itself a Python loop, so verification would cost more than the bake.
        probe = numpy.linspace(0, values.size - 1, min(VERIFY_SAMPLES, values.size))
        probe = probe.round().astype(numpy.int64)
        errors = [
            abs(parm.evalAtFrame(c.frame_of(index, start, step)) - float(values[index]))
            for index in probe
        ]
        baked.append(
            {
                "channel": track.name(),
                "parm": parm.path(),
                "keyframes": len(parm.keyframes()),
                "frame_range": [
                    c.frame_of(0, start, step),
                    c.frame_of(values.size - 1, start, step),
                ],
                "verified": {
                    "probes": len(errors),
                    "max_error": round(max(errors), 9),
                    "matches": max(errors) < 1e-6,
                },
            }
        )

    mismatched = [entry["channel"] for entry in baked if not entry["verified"]["matches"]]
    return {
        "path": node.path(),
        "interpolation": interpolation,
        "count": len(baked),
        "baked": baked,
        "all_match": not mismatched,
        "mismatched_channels": mismatched,
        "hint": (
            "Baked values differ from the source. Set interpolation to linear "
            "or raise the sample rate with a resample filter."
            if mismatched
            else None
        ),
    }


@tool()
@undoable("Import parameters into CHOP")
def import_from_parms(
    parent: str,
    parms: Sequence[str],
    comment: str,
    name: str | None = None,
) -> dict[str, Any]:
    """Import animated parameters into a Channel CHOP.

    Keyed parameters must be brought into a CHOP before they can be filtered or
    analyzed. Uses `hou.Parm.appendClip`; filling channel names on a Channel
    CHOP by hand yields all-zero values.

    Afterwards analyze with channel_stats or smooth with apply_chop_filter.

    Args:
        parent: CHOP network path, as returned by create_node(node_type="chopnet").
        parms: Parameter paths to import, e.g. ["/obj/cam/tx", "/obj/cam/ty"].
        comment: What is being imported. Write it in English.
        name: Node name. Houdini picks one if omitted.
    """
    if not parms:
        raise ValueError(
            "parms is empty. Pass the parameter paths to import. "
            "list_animated_parms shows which parameters are animated."
        )

    net = c.require_chop_parent(parent)
    resolved = [c.resolve_parm(ref) for ref in parms]
    node = c.build(net, "channel", comment, name)

    # A Channel CHOP has one default channel as soon as it is created. appendClip appends after
    # it, so clear it beforehand.
    node.parm("numchannels").set(0)
    for parm in resolved:
        try:
            parm.appendClip(node, False, False)
        except hou.Error as exc:
            raise ValueError(
                f"Could not import {parm.path()} into a CHOP: {exc} "
                f"String and menu parameters cannot become channels."
            ) from exc

    report = c.node_report(node)
    report["imported"] = [parm.path() for parm in resolved]
    report["static_channels"] = [
        channel["name"]
        for channel in report["channels"]
        if channel.get("std") == 0.0
    ]
    if report["static_channels"]:
        report["hint"] = (
            "Some channels do not change. Those parameters have no animation; "
            "check with list_animated_parms."
        )
    return report


@tool()
@undoable("Set CHOP export")
def set_chop_export(path: str, enable: bool = True) -> dict[str, Any]:
    """Turn a CHOP's export flag on or off; it drives parameters live.

    Unlike baking to keys (export_to_keyframes), editing the CHOP updates the
    parameter immediately. Deleting the CHOP network removes the animation too.

    Everything depends on the channel name pointing at a parameter. Measured rules:

        tx                  does not work - the node is unknown
        camera:tx           works
        camera/tx           works
        /obj/camera/tx      works

    After enabling, `targets` shows whether values were actually applied. A
    channel with `resolved: false` has a name that does not point at a parameter.

    Args:
        path: CHOP path.
        enable: True turns the flag on, False turns it off.
    """
    node = c.require_chop(path)
    tracks = c.cooked_tracks(node)
    node.setExportFlag(bool(enable))

    targets = []
    unresolved = []
    for track in tracks:
        reference = channel_parm_path(node, track.name())
        parm = hou.parm(reference)
        if parm is None:
            unresolved.append(track.name())
            targets.append({"channel": track.name(), "resolved": False})
            continue
        targets.append(
            {
                "channel": track.name(),
                "resolved": True,
                "parm": parm.path(),
                "value": parm.eval(),
            }
        )

    return {
        "path": node.path(),
        "comment": node.comment(),
        "export": node.isExportFlagSet(),
        "count": len(targets),
        "targets": targets,
        "unresolved_channels": unresolved,
        "hint": (
            "Some channel names do not point at a parameter. Rename them with a "
            "rename CHOP to the form /obj/node/parm."
            if unresolved and enable
            else None
        ),
    }
