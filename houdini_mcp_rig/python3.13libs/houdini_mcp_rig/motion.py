"""Bake skeleton animation into a MotionClip and summarize it.

KineFX animation is a SOP skeleton changing over time. The format that carries it
around in one piece is the MotionClip. This pack owns it (because the data is a SOP skeleton).
CHOP channel analysis belongs to `houdini_mcp_chop`.

Measured (Houdini 22.0.368):

- The output of `kinefx::motionclip` is **one packed prim per sample**. It has a prim
  attribute `time` (seconds), and inside is the skeleton at that moment (P, name, transform).
  The detail carries a `clipinfo` dictionary (range in seconds, rate).
- `framerange` carries `$FSTART`/`$FEND` expressions, so setting only a value is ignored.
  Clear the expression and then set it (`_output.set_values`).
- Without a range, it samples the whole playback range (default 1-240).
"""

from __future__ import annotations

from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool, undoable

from . import _output
from ._common import (
    CLIPINFO_ATTRIB,
    NAME_ATTRIB,
    TRANSFORM_ATTRIB,
    build,
    clip_info,
    geometry_at,
    geometry_of,
    node_brief,
    orthonormal,
    point_floats,
    read_skeleton,
    require_comment,
    require_sop,
    rotation_angles,
)

MAX_SAMPLES = 240
"""Upper limit on samples read by motionclip_info. Above it, samples are thinned out evenly."""

MOVE_EPSILON = 1e-4


def _clip_samples(geo: hou.Geometry, path: str) -> tuple[list[hou.Prim], numpy.ndarray]:
    """The MotionClip's packed prims and time array. If it is not a MotionClip, say so and fail."""
    if geo.findPrimAttrib("time") is None or geo.findGlobalAttrib(CLIPINFO_ATTRIB) is None:
        hint = (
            "If this is a skeleton, create a MotionClip first with skeleton_to_motionclip."
            if geo.findPointAttrib(NAME_ATTRIB) is not None
            else "Pass the output of a kinefx::motionclip node."
        )
        raise ValueError(
            f"{path} is not a MotionClip (it lacks the prim attribute time or the detail "
            f"clipinfo). {hint}"
        )
    prims = [p for p in geo.prims() if isinstance(p, hou.PackedPrim)]
    if not prims:
        raise ValueError(f"The MotionClip at {path} has no samples (packed prims).")
    times = numpy.array([float(p.attribValue("time")) for p in prims])
    order = numpy.argsort(times)
    return [prims[i] for i in order], times[order]


def summarize_clip(path: str, limit: int = 10) -> dict[str, Any]:
    """Read a MotionClip and summarize samples, range and per-joint motion."""
    node, geo = geometry_at(path)
    prims, times = _clip_samples(geo, path)
    picks = numpy.unique(numpy.linspace(0, len(prims) - 1, min(len(prims), MAX_SAMPLES)).round().astype(int))

    first = prims[int(picks[0])].getEmbeddedGeometry()
    skeleton = read_skeleton(first, f"{path} (sample 0)")
    has_xform = first.findPointAttrib(TRANSFORM_ATTRIB) is not None

    positions = []
    rotations = []
    for index in picks:
        sample = prims[int(index)].getEmbeddedGeometry()
        if sample.pointCount() != skeleton.count:
            raise ValueError(
                f"Joint count differs between samples of {path} ({skeleton.count} vs "
                f"{sample.pointCount()}). Turn on Use First Frame for Topology on the MotionClip."
            )
        positions.append(point_floats(sample, "P", 3))
        if has_xform:
            rotations.append(point_floats(sample, TRANSFORM_ATTRIB, 9).reshape(-1, 3, 3))
    pos = numpy.stack(positions).astype(numpy.float64)  # (samples, joints, 3)
    moved = numpy.linalg.norm(pos - pos[0], axis=2).max(axis=0)

    turned = numpy.zeros(skeleton.count)
    if rotations:
        base = orthonormal(rotations[0])
        for rot in rotations[1:]:
            turned = numpy.maximum(turned, rotation_angles(orthonormal(rot), base))

    fps = hou.fps()
    roots = skeleton.roots()
    root = roots[0] if roots else 0
    steps = numpy.linalg.norm(numpy.diff(pos[:, root], axis=0), axis=1)
    order = numpy.argsort(-(moved + turned * 1e-3))[: max(1, min(int(limit), 50))]
    static = int(((moved < MOVE_EPSILON) & (turned < 1e-3)).sum())

    return {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "clip": clip_info(geo),
        "samples": len(prims),
        "samples_read": int(len(picks)),
        "time_range": [float(times[0]), float(times[-1])],
        "frame_range": [round(float(times[0]) * fps + 1, 4), round(float(times[-1]) * fps + 1, 4)],
        "sample_step_frames": (
            round(float(numpy.median(numpy.diff(times))) * fps, 4) if len(times) > 1 else 0.0
        ),
        "joints": skeleton.count,
        "roots": [skeleton.names[i] for i in roots][:10],
        "static_joints": static,
        "moving_joints": skeleton.count - static,
        "root_travel": {
            "joint": skeleton.names[root] if skeleton.count else None,
            "path_length": float(steps.sum()),
            "net_offset": [float(v) for v in (pos[-1, root] - pos[0, root])],
        },
        "most_moving": [
            {
                "name": skeleton.names[int(i)],
                "max_offset": float(moved[i]),
                "max_rotation_degrees": float(turned[i]) if rotations else None,
            }
            for i in order
        ],
    }


@tool()
def motionclip_info(path: str, limit: int = 10) -> dict[str, Any]:
    """Summarize a MotionClip: sample count, frame range, root travel, most-moving joints.

    Does not dump samples. Reports how many frames the clip spans, which joints move
    and how much (max offset/rotation from the first sample), and how far the root
    travels. The static joint count shows at a glance whether the animation came in.

    Args:
        path: SOP path that outputs a MotionClip, such as kinefx::motionclip. Passing a
            plain skeleton fails with a hint to use skeleton_to_motionclip first.
        limit: Max most-moving joints shown. Max 50.
    """
    return summarize_clip(path, limit)


@tool()
@undoable("Create MotionClip")
def skeleton_to_motionclip(
    path: str,
    comment: str,
    frame_range: Sequence[float] | None = None,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Bake an animated skeleton into a MotionClip (kinefx::motionclip) and summarize it.

    A MotionClip carries the whole animation as one geometry chunk and feeds KineFX
    motion nodes (blend, sequence, retime).

    Without frame_range, the input's clipinfo range (attached to FBX-imported animation)
    is used. If neither exists it refuses and asks for a range rather than cooking the
    whole playback range.

    Args:
        path: SOP path of the animated skeleton, e.g. import_character's <name>_animated_pose.
        comment: What this clip is, in English. E.g. "Walk cycle clip for retarget".
        frame_range: [start, end] or [start, end, step]. If step is not 1 the sample
            rate is set to scene fps / step.
        name: Node name. Houdini picks one if omitted; name it by role.
        display: True moves the display/render flags to the result node. Default
            False leaves the currently displayed node alone.

    Returns:
        Node info, requested_range and the clip summary as in motionclip_info.
    """
    require_comment(comment)
    source = require_sop(path)
    geo = geometry_of(source)
    read_skeleton(geo, path)

    frames = _output.parse_range(frame_range)
    source_clip = clip_info(geo)
    if frames is None:
        if source_clip and source_clip.get("animated"):
            start, end = source_clip["frame_range"]
            frames = (float(start), float(end), 1.0)
        else:
            raise ValueError(
                f"frame_range is missing and {path} has no clipinfo. Not cooking the whole "
                f"playback range ({hou.playbar.frameRange()[0]:g}-{hou.playbar.frameRange()[1]:g}). "
                f"Pass [start, end]."
            )

    node = build(source, "kinefx::motionclip", comment, name=name, display=display)
    node.parm("useframerange").set(1)
    _output.set_values(node, {"framerange1": frames[0], "framerange2": frames[1]})
    if abs(frames[2] - 1.0) > 1e-9:
        node.parm("usesamplerate").set(1)
        _output.set_values(node, {"samplerate": hou.fps() / frames[2]})

    return {
        **node_brief(node),
        "source": source.path(),
        "requested_range": list(frames),
        **{k: v for k, v in summarize_clip(node.path()).items() if k not in ("path", "type", "comment")},
    }
