"""Retarget animation from one skeleton to another and measure the result.

Assembly uses the standard SideFX chain as is (confirmed by measurement, Houdini 22.0.368):

    rigmatchpose (0 target, 1 source)      matches the two rest poses. Two outputs
      -> mappoints (0 target, 1 source)    attaches a `mapping` dictionary to the target points
      -> fullbodyik (0 target, 1 source)   solves the mapped joints to follow the source
      -> null                              result skeleton

mappoints' multiparms count from 0 (`from0`/`to0`). `from` is the target and `to` is
the source. **`reftype` must be attribvalue(1) with the value `@name=<joint>`** for
names to map - giving only the name silently maps nothing. The resulting
`mapping` has the shape `{'reference': 'name', 'value': '<source joint>'}`.

Validation (`retarget_report`) does not compare positions directly, because the two
rigs differ in proportions and in joint axes. Instead it measures whether the **world
rotation change** from the reference frame is the same, whether the root translation
normalized by height is the same, and whether the feet slide while planted.
"""

from __future__ import annotations

import re
from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool, undoable

from . import _output
from ._common import (
    NAME_ATTRIB,
    TRANSFORM_ATTRIB,
    Skeleton,
    build,
    clip_info,
    geometry_of,
    node_brief,
    orthonormal,
    point_floats,
    read_skeleton,
    require_comment,
    require_sop,
    rotation_angles,
    same_parent_hint,
)

MAPPING_ATTRIB = "mapping"
"""Dictionary attribute that mappoints attaches to the target points."""

MAX_FRAMES = 120
"""Upper limit on frames evaluated by retarget_report. Above it, frames are thinned out evenly."""

MAX_NAMES = 20

FOOT_PATTERN = re.compile(r"foot|ankle|toe|ball", re.IGNORECASE)


# --------------------------------------------------------------------------
# Mapping
# --------------------------------------------------------------------------


def _plain(name: str) -> str:
    """Canonical form for name comparison. Strips the namespace (mixamorig:) and symbols and lowercases."""
    return re.sub(r"[^a-z0-9]", "", name.rsplit(":", 1)[-1].lower())


def _check_names(names: Sequence[str], wanted: Sequence[str], side: str) -> None:
    known = set(names)
    missing = [n for n in wanted if n not in known]
    if missing:
        sample = ", ".join(list(names)[:15])
        raise ValueError(
            f"mapping {side} joints {', '.join(missing[:10])} are not in the {side} skeleton. "
            f"Some existing names: {sample}. Check with list_joints."
        )


def _mapping_attrib(geo: hou.Geometry, names: list[str]) -> dict[str, str]:
    """Read target->source names from the mapping dictionary that mappoints attached."""
    if geo.findPointAttrib(MAPPING_ATTRIB) is None:
        return {}
    out: dict[str, str] = {}
    for point in geo.points():
        value = point.attribValue(MAPPING_ATTRIB)
        if isinstance(value, dict) and value.get("reference") == NAME_ATTRIB and value.get("value"):
            out[names[point.number()]] = str(value["value"])
    return out


def resolve_mapping(
    target: Skeleton,
    source: Skeleton,
    mapping: dict[str, str] | None,
    target_geo: hou.Geometry | None = None,
) -> tuple[list[tuple[int, int]], str]:
    """Pairs of target joint index and source joint index. The second value is where it came from.

    Order: explicit mapping -> the target's mapping attribute -> same name -> normalized name.
    """
    if mapping:
        _check_names(target.names, list(mapping), "target")
        _check_names(source.names, list(mapping.values()), "source")
        pairs = {t: s for t, s in mapping.items()}
        how = "explicit"
    else:
        pairs = _mapping_attrib(target_geo, target.names) if target_geo is not None else {}
        how = "mapping_attrib"
        if not pairs:
            source_names = set(source.names)
            pairs = {n: n for n in target.names if n in source_names}
            how = "same_name"
            plain = {_plain(n): n for n in source.names}
            for name in target.names:
                if name not in pairs and _plain(name) in plain:
                    pairs[name] = plain[_plain(name)]
                    how = "same_name+normalized"
    target_index = {n: i for i, n in enumerate(target.names)}
    source_index = {n: i for i, n in enumerate(source.names)}
    resolved = [
        (target_index[t], source_index[s])
        for t, s in pairs.items()
        if t in target_index and s in source_index
    ]
    return resolved, how


def _no_mapping_error(target: Skeleton, source: Skeleton) -> ValueError:
    return ValueError(
        f"No joint names match between target and source. Pass mapping as "
        f"{{target: source}}, e.g. {{\"{target.names[0] if target.count else 'hips'}\": "
        f"\"{source.names[0] if source.count else 'Hips'}\"}}. "
        f"Some target names: {', '.join(target.names[:12])}. Some source names: "
        f"{', '.join(source.names[:12])}."
    )


# --------------------------------------------------------------------------
# Assembly
# --------------------------------------------------------------------------


@tool()
@undoable("Build retarget chain")
def retarget_skeleton(
    source: str,
    target: str,
    comment: str,
    mapping: dict[str, str] | None = None,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Build a KineFX retarget chain that moves a source skeleton's animation onto a target skeleton.

    Wires rigmatchpose -> mappoints -> fullbodyik -> null next to the target. The joint
    mapping is written by name into mappoints' multiparm so a person can read and edit
    it in the scene. Measure the result with retarget_report.

    Args:
        source: SOP path of the animated source skeleton, e.g. a mocap FBX's animated_pose.
        target: SOP path of the target skeleton in rest (bind) pose, e.g. capture_pose.
        comment: What this retarget is, in English. E.g. "Retarget mocap kicks onto hero".
        mapping: {target joint: source joint}. If omitted, pairs by identical name, then by
            name ignoring namespace/case/symbols. Required when the naming schemes differ.
        name: Node name prefix. Default "retarget"; name it by role.
        display: True moves the display/render flags to the result node. Default
            False leaves the currently displayed node alone.

    Returns:
        Result node info, chain paths, mapping_source, mapped joints and unmapped names
        on each side, node_errors, and a `next` call to retarget_report.
    """
    require_comment(comment)
    source_node = require_sop(source)
    target_node = require_sop(target)
    same_parent_hint(target_node, source_node)
    target_skeleton = read_skeleton(geometry_of(target_node), target)
    source_skeleton = read_skeleton(geometry_of(source_node), source)

    pairs, how = resolve_mapping(target_skeleton, source_skeleton, mapping)
    if not pairs:
        raise _no_mapping_error(target_skeleton, source_skeleton)

    base = name or "retarget"
    text = comment.strip()
    match = build(
        target_node, "kinefx::rigmatchpose", f"{text} (match rest poses)",
        name=f"{base}_match", extra_inputs=(source_node,), display=False,
    )
    mapper = build(
        match, "kinefx::mappoints", f"{text} (joint mapping)",
        name=f"{base}_map", extra_inputs=((match, 1),), display=False,
    )
    mapper.parm("reftype").set(1)  # attribvalue: read from/to as names
    mapper.parm("mappings").set(len(pairs))
    for slot, (t, s) in enumerate(pairs):
        mapper.parm(f"from{slot}").set(f"@name={target_skeleton.names[t]}")
        mapper.parm(f"to{slot}").set(f"@name={source_skeleton.names[s]}")
    solver = build(
        mapper, "kinefx::fullbodyik", f"{text} (solve)",
        name=f"{base}_solve", extra_inputs=((mapper, 1),), display=False,
    )
    output = build(solver, "null", f"{text} (retargeted skeleton)", name=f"{base}_out", display=display)

    result_geo = geometry_of(output)
    mapped_target = {t for t, _ in pairs}
    mapped_source = {s for _, s in pairs}
    return {
        **node_brief(output),
        "chain": [match.path(), mapper.path(), solver.path(), output.path()],
        "mapping_source": how,
        "mapped_joints": len(pairs),
        "mapping": {
            target_skeleton.names[t]: source_skeleton.names[s] for t, s in pairs[:MAX_NAMES]
        },
        "unmapped_target": [
            n for i, n in enumerate(target_skeleton.names) if i not in mapped_target
        ][:MAX_NAMES],
        "unmapped_source": [
            n for i, n in enumerate(source_skeleton.names) if i not in mapped_source
        ][:MAX_NAMES],
        "output_joints": result_geo.pointCount(),
        "node_errors": {
            node.name(): list(node.errors()) for node in (match, mapper, solver) if node.errors()
        },
        "next": f"retarget_report(source={source_node.path()!r}, target={output.path()!r})",
    }


# --------------------------------------------------------------------------
# Validation
# --------------------------------------------------------------------------


def _frames(source: hou.SopNode, frame_range: Sequence[float] | None) -> numpy.ndarray:
    parsed = _output.parse_range(frame_range)
    if parsed is None:
        clip = clip_info(geometry_of(source))
        if clip and clip.get("animated"):
            parsed = (clip["frame_range"][0], clip["frame_range"][1], 1.0)
        else:
            start, end = hou.playbar.frameRange()
            parsed = (float(start), float(end), 1.0)
    start, end, step = parsed
    frames = numpy.arange(start, end + step * 0.5, step)
    if frames.size > MAX_FRAMES:
        frames = frames[numpy.linspace(0, frames.size - 1, MAX_FRAMES).round().astype(int)]
    return frames


def _sample(node: hou.SopNode, frames: numpy.ndarray, count: int) -> tuple[numpy.ndarray, numpy.ndarray | None]:
    """Read position and (scale-stripped) rotation per frame. Fails if the joint count changes."""
    positions, rotations = [], []
    for frame in frames:
        geo = node.geometryAtFrame(float(frame))
        if geo is None or geo.pointCount() != count:
            raise ValueError(
                f"Joint count of {node.path()} changes at frame {frame:g}. Pass a skeleton "
                f"with constant topology."
            )
        positions.append(point_floats(geo, "P", 3))
        if geo.findPointAttrib(TRANSFORM_ATTRIB) is not None:
            rotations.append(orthonormal(point_floats(geo, TRANSFORM_ATTRIB, 9).reshape(-1, 3, 3)))
    pos = numpy.stack(positions).astype(numpy.float64)
    rot = numpy.stack(rotations) if len(rotations) == len(frames) else None
    return pos, rot


def _height(pos: numpy.ndarray) -> float:
    extent = float(pos[:, 1].max() - pos[:, 1].min())
    return extent if extent > 1e-9 else 1.0


def _slide(pos: numpy.ndarray, tolerance: float) -> dict[str, Any]:
    """Horizontal travel while grounded. pos is (frames, 3)."""
    heights = pos[:, 1]
    contact = heights <= heights.min() + tolerance
    both = contact[1:] & contact[:-1]
    steps = numpy.linalg.norm(numpy.diff(pos[:, [0, 2]], axis=0), axis=1)
    slid = steps[both]
    return {
        "contact_frames": int(contact.sum()),
        "slide": float(slid.sum()),
        "max_slide_step": float(slid.max()) if slid.size else 0.0,
    }


@tool()
def retarget_report(
    source: str,
    target: str,
    mapping: dict[str, str] | None = None,
    frame_range: Sequence[float] | None = None,
    feet: Sequence[str] | None = None,
    contact_tolerance: float = 0.02,
) -> dict[str, Any]:
    """Measure per frame whether a retargeted result follows the source motion: rotation error, root travel, foot sliding.

    The two rigs differ in proportions and joint axes, so comparing positions is
    meaningless. Instead, per paired joint it reports how far the world-rotation change
    since the first frame differs from the source (degrees), how far the height-normalized
    root travel diverges, and how much feet slide while in ground contact (with the
    source's slide scaled by height ratio for comparison).

    Args:
        source: SOP path of the source animated skeleton.
        target: SOP path of the retargeted skeleton, e.g. retarget_skeleton's <name>_out.
        mapping: {target joint: source joint}. If omitted, uses the target's mapping
            attribute (set by mappoints), then identical names.
        frame_range: [start, end] or [start, end, step]. Defaults to the source clipinfo
            range, else the playback range. At most 120 frames are sampled evenly.
        feet: Target joint names to measure sliding on. Default: joints whose names
            contain foot/ankle/toe/ball (up to 4).
        contact_tolerance: Ground-contact height as a fraction of target height
            (0.02 = 2%).

    Returns:
        Frames evaluated, mapping info, height ratio, rotation_error_degrees, root drift
        and per-foot slide (with excess_slide versus the scaled source).
    """
    source_node = require_sop(source)
    target_node = require_sop(target)
    frames = _frames(source_node, frame_range)
    first = float(frames[0])

    target_geo = target_node.geometryAtFrame(first)
    target_skeleton = read_skeleton(target_geo, target)
    source_skeleton = read_skeleton(source_node.geometryAtFrame(first), source)
    pairs, how = resolve_mapping(target_skeleton, source_skeleton, mapping, target_geo)
    if not pairs:
        raise _no_mapping_error(target_skeleton, source_skeleton)
    ti = numpy.array([t for t, _ in pairs])
    si = numpy.array([s for _, s in pairs])

    t_pos, t_rot = _sample(target_node, frames, target_skeleton.count)
    s_pos, s_rot = _sample(source_node, frames, source_skeleton.count)
    t_height, s_height = _height(t_pos[0]), _height(s_pos[0])
    scale = t_height / s_height

    report: dict[str, Any] = {
        "source": source_node.path(),
        "target": target_node.path(),
        "target_comment": target_node.comment(),
        "frames": {"first": first, "last": float(frames[-1]), "evaluated": int(frames.size)},
        "mapping_source": how,
        "mapped_joints": len(pairs),
        "unmapped_target": [
            n for i, n in enumerate(target_skeleton.names) if i not in set(ti.tolist())
        ][:MAX_NAMES],
        "height": {"target": t_height, "source": s_height, "ratio": scale},
    }

    if t_rot is not None and s_rot is not None:
        # Row-vector convention: R_f = R_ref @ D  ->  D = R_ref^T @ R_f (world-axis rotation change)
        t_delta = numpy.transpose(t_rot[0][ti], (0, 2, 1))[None] @ t_rot[:, ti]
        s_delta = numpy.transpose(s_rot[0][si], (0, 2, 1))[None] @ s_rot[:, si]
        frames_n, pairs_n = t_delta.shape[:2]
        error = rotation_angles(
            t_delta.reshape(-1, 3, 3), s_delta.reshape(-1, 3, 3)
        ).reshape(frames_n, pairs_n)
        per_joint = error.max(axis=0)
        worst = numpy.argsort(-per_joint)[:10]
        report["rotation_error_degrees"] = {
            "mean": float(error.mean()),
            "max": float(error.max()),
            "worst_frame": float(frames[int(error.max(axis=1).argmax())]),
            "worst_joints": [
                {
                    "target": target_skeleton.names[int(ti[i])],
                    "source": source_skeleton.names[int(si[i])],
                    "max": float(per_joint[i]),
                    "mean": float(error[:, i].mean()),
                }
                for i in worst
            ],
        }
    else:
        report["rotation_error_degrees"] = None
        report["note"] = "One side has no transform attribute, so rotation error could not be measured."

    depths = target_skeleton.depths()
    root = int(numpy.argmin(numpy.where(depths[ti] < 0, 1 << 20, depths[ti])))
    t_root = t_pos[:, ti[root]] - t_pos[0, ti[root]]
    s_root = (s_pos[:, si[root]] - s_pos[0, si[root]]) * scale
    drift = numpy.linalg.norm(t_root - s_root, axis=1) / t_height
    report["root"] = {
        "target": target_skeleton.names[int(ti[root])],
        "source": source_skeleton.names[int(si[root])],
        "target_travel": float(numpy.linalg.norm(t_root[-1])),
        "source_travel_scaled": float(numpy.linalg.norm(s_root[-1])),
        "drift_max_fraction_of_height": float(drift.max()),
        "drift_mean_fraction_of_height": float(drift.mean()),
    }

    report["feet"] = _feet_report(
        target_skeleton, source_skeleton, pairs, feet, t_pos, s_pos,
        contact_tolerance * t_height, contact_tolerance * s_height, scale,
    )
    return report


def _feet_report(
    target: Skeleton,
    source: Skeleton,
    pairs: list[tuple[int, int]],
    feet: Sequence[str] | None,
    t_pos: numpy.ndarray,
    s_pos: numpy.ndarray,
    t_tol: float,
    s_tol: float,
    scale: float,
) -> list[dict[str, Any]]:
    if feet:
        _check_names(target.names, list(feet), "target")
        chosen = [target.names.index(f) for f in feet]
    else:
        chosen = [i for i, n in enumerate(target.names) if FOOT_PATTERN.search(n)][:4]
    to_source = dict(pairs)
    out = []
    for index in chosen:
        entry: dict[str, Any] = {"joint": target.names[index], **_slide(t_pos[:, index], t_tol)}
        partner = to_source.get(index)
        if partner is not None:
            src = _slide(s_pos[:, partner], s_tol)
            entry["source_joint"] = source.names[partner]
            entry["source_slide_scaled"] = src["slide"] * scale
            entry["excess_slide"] = entry["slide"] - src["slide"] * scale
        out.append(entry)
    return out
