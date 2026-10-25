"""Create, analyze, fix and apply skin weights (boneCapture).

On a 100k-point character, `boneCapture` holds more than 400k values. A Python
point loop would be unusable. Every tool here runs on arrays that
`_common.read_capture` read with numpy in one go (README principle 3).

The same goes for what is returned. The raw weights are not sent as is but reduced to
sums, distributions and per-joint summaries. To look at a particular point, narrow
down with find_unweighted_points or joint_influence.

Fixing weights (`fix_weights`) uses a chain of standard Houdini nodes (confirmed by measurement):

    captureattribunpack   boneCapture -> boneCapture_index / boneCapture_data arrays
    block_begin/end       smoothing iterations (itermethod=count, method=feedback)
      attribwrangle       average of neighboring point weights - VEX. No Python point loop
    captureattribpack     arrays -> boneCapture
    capturecorrect        drop small weights - limit influence count - normalize the sum to 1
"""

from __future__ import annotations

from typing import Any, Literal

import numpy

from houdini_mcp import tool, undoable

from ._common import (
    Capture,
    bbox_dict,
    build,
    capture_at,
    effective_weights,
    geometry_at,
    geometry_of,
    node_brief,
    point_floats,
    read_capture,
    read_skeleton,
    require_comment,
    require_sop,
    WEIGHT_TOLERANCE,
    same_parent_hint,
    weight_summary,
)

CAPTURE_METHODS = {
    "proximity": "kinefx::jointcaptureproximity",
    "biharmonic": "kinefx::jointcapturebiharmonic",
}
"""Available capture methods. proximity is distance-based and fast; biharmonic
solves through the mesh interior, so it is smooth but slow."""

MAX_LISTED = 100
"""Upper limit on points/joints returned at once."""


@tool()
@undoable("Capture skin")
def capture_skin(
    mesh: str,
    skeleton: str,
    comment: str,
    name: str | None = None,
    method: Literal["proximity", "biharmonic"] = "proximity",
    max_influences: int = 4,
    dropoff: float | None = None,
    normalize: bool = True,
    display: bool = False,
) -> dict[str, Any]:
    """Bind a mesh to a skeleton and return statistics on the result.

    Does not just create the node: it immediately reports whether weights sum to 1
    and whether any points are unbound, so a bad capture is caught here rather than
    at deformation time.

    Args:
        mesh: SOP path of the mesh to skin.
        skeleton: SOP path of the skeleton; must be in the bind pose.
        comment: What is being captured, in English. E.g. "Capture body mesh to spine joints".
        name: Node name. Houdini picks one if omitted.
        method: "proximity" (distance based, fast) or "biharmonic" (solves inside the
            mesh; smoother but slow).
        max_influences: Max joints bound per point.
        dropoff: Distance falloff. Node default if omitted.
        normalize: Normalize weights to sum to 1.
        display: True moves the display/render flags to the result node. Default
            False leaves the currently displayed node alone.

    Returns:
        Node info plus weight summary (sums, influence histogram) and unused_joints.
        Follow up with fix_weights if it shows problems.
    """
    require_comment(comment)
    if method not in CAPTURE_METHODS:
        raise ValueError(
            f"method must be one of {', '.join(CAPTURE_METHODS)}: {method!r}"
        )
    if max_influences < 1:
        raise ValueError(
            f"max_influences must be at least 1: {max_influences}. "
            f"Every point must bind to at least one joint."
        )

    mesh_node, mesh_geo = geometry_at(mesh)
    skeleton_node = require_sop(skeleton)
    skeleton_data = read_skeleton(geometry_of(skeleton_node), skeleton)
    same_parent_hint(mesh_node, skeleton_node)

    node = build(
        mesh_node,
        CAPTURE_METHODS[method],
        comment,
        name=name,
        parms={
            "maxinfluences": int(max_influences),
            "normweights": bool(normalize),
            "dropoff": dropoff,
        },
        extra_inputs=(skeleton_node,),
        display=display,
    )

    geo = geometry_of(node)
    capture = _read_or_explain(geo, node.path(), method)
    return {
        **node_brief(node),
        "mesh": mesh_node.path(),
        "skeleton": skeleton_node.path(),
        "method": method,
        "mesh_points": int(mesh_geo.pointCount()),
        "skeleton_joints": skeleton_data.count,
        "captured_joints": len(capture.joints),
        "max_influences": capture.max_influences,
        "weights": weight_summary(capture),
        "unused_joints": _unused_joints(capture),
    }


def _read_or_explain(geo: Any, path: str, method: str) -> Capture:
    """Read the capture result. If it did not come out, point out why."""
    try:
        return read_capture(geo, path)
    except ValueError as exc:
        raise ValueError(
            f"{path} produced no capture weights ({method}). Check that the skeleton "
            f"lies inside the mesh and both inputs share a coordinate space. ({exc})"
        ) from exc


@tool()
def weight_stats(path: str, top: int = 12) -> dict[str, Any]:
    """Report skin weight distribution: weight sums, influences per point, per-joint load.

    Counts everything in bulk (no per-point loop), so it stays fast on 100k points.

    Args:
        path: SOP node path carrying boneCapture.
        top: Max highest-influence joints shown. Max 100.
    """
    node, geo, capture = capture_at(path)
    top = max(1, min(int(top), MAX_LISTED))
    weights = effective_weights(capture)
    per_joint = _per_joint(capture, weights)

    order = numpy.argsort(-per_joint["total"])[:top]
    return {
        "path": node.path(),
        "comment": node.comment(),
        "points": capture.point_count,
        "joints": len(capture.joints),
        "max_influences": capture.max_influences,
        "weights": weight_summary(capture),
        "bbox": bbox_dict(geo.boundingBox()),
        "top_joints": [
            {
                "name": capture.joints[i],
                "points": int(per_joint["points"][i]),
                "total_weight": float(per_joint["total"][i]),
                "max_weight": float(per_joint["max"][i]),
            }
            for i in order
        ],
        "unused_joints": _unused_joints(capture),
    }


def _per_joint(capture: Capture, weights: numpy.ndarray) -> dict[str, numpy.ndarray]:
    """Per-joint sum, point count and max weight. Counted in one go with bincount."""
    count = max(len(capture.joints), 1)
    flat_index = capture.indices.reshape(-1)
    flat_weight = weights.reshape(-1)
    valid = (flat_index >= 0) & (flat_index < count) & (flat_weight > 0)

    index = flat_index[valid]
    value = flat_weight[valid]
    total = numpy.bincount(index, weights=value, minlength=count)
    points = numpy.bincount(index, minlength=count)
    largest = numpy.zeros(count)
    if index.size:
        numpy.maximum.at(largest, index, value)
    return {"total": total, "points": points, "max": largest}


def _unused_joints(capture: Capture) -> list[str]:
    """Joints that are in the capture table but pull no point."""
    weights = effective_weights(capture)
    per_joint = _per_joint(capture, weights)
    return [
        capture.joints[i]
        for i in numpy.flatnonzero(per_joint["points"] == 0)[:MAX_LISTED]
    ]


@tool()
def find_unweighted_points(path: str, limit: int = 20) -> dict[str, Any]:
    """Find points bound to no joint (they stay in place when deformed).

    Returns both points whose weight sum is 0 and points whose sum is off 1, each with
    a bounding box showing where they cluster. Fix them with fix_weights.

    Args:
        path: SOP node path carrying boneCapture.
        limit: Max points listed per group. Max 100.
    """
    node, geo, capture = capture_at(path)
    limit = max(1, min(int(limit), MAX_LISTED))

    weights = effective_weights(capture)
    totals = weights.sum(axis=1)
    positions = point_floats(geo, "P", 3)

    zero = numpy.flatnonzero(totals <= 0)
    off = numpy.flatnonzero(
        (numpy.abs(totals - 1.0) > WEIGHT_TOLERANCE) & (totals > 0)
    )

    def describe(indices: numpy.ndarray) -> list[dict[str, Any]]:
        return [
            {
                "point": int(i),
                "position": [round(float(v), 6) for v in positions[i]],
                "weight_sum": float(totals[i]),
            }
            for i in indices[:limit]
        ]

    return {
        "path": node.path(),
        "comment": node.comment(),
        "points": capture.point_count,
        "unweighted": {
            "count": int(zero.size),
            "points": describe(zero),
            "bbox": _subset_bbox(positions, zero),
        },
        "sum_off_one": {
            "count": int(off.size),
            "points": describe(off),
            "bbox": _subset_bbox(positions, off),
        },
    }


def _subset_bbox(positions: numpy.ndarray, indices: numpy.ndarray) -> dict[str, Any]:
    """Where the problem points cluster. Far more useful than sending every position."""
    if not indices.size:
        return {}
    subset = positions[indices]
    low, high = subset.min(axis=0), subset.max(axis=0)
    return {
        "min": [float(v) for v in low],
        "max": [float(v) for v in high],
        "center": [float(v) for v in (low + high) / 2.0],
    }


@tool()
def joint_influence(path: str, joint: str, limit: int = 20) -> dict[str, Any]:
    """Show which points one joint drives and how strongly.

    Use when rotating a joint moves the wrong region. Returns the weight distribution
    and the influence bounding box.

    Args:
        path: SOP node path carrying boneCapture.
        joint: Joint name; see top_joints from weight_stats.
        limit: Max highest-weight points shown. Max 100.
    """
    node, geo, capture = capture_at(path)
    limit = max(1, min(int(limit), MAX_LISTED))

    if joint not in capture.joints:
        close = [n for n in capture.joints if joint.lower() in n.lower()][:8]
        hint = ", ".join(close) if close else ", ".join(capture.joints[:10])
        raise ValueError(
            f"Joint {joint!r} is not in the capture. Similar names: {hint}. "
            f"See the captured joints with weight_stats."
        )

    index = capture.joints.index(joint)
    weights = effective_weights(capture)
    mask = capture.indices == index
    per_point = numpy.where(mask, weights, 0.0).sum(axis=1)
    touched = numpy.flatnonzero(per_point > 0)
    positions = point_floats(geo, "P", 3)

    order = touched[numpy.argsort(-per_point[touched])][:limit]
    values = per_point[touched]
    return {
        "path": node.path(),
        "comment": node.comment(),
        "joint": joint,
        "index": index,
        "points": int(touched.size),
        "fraction_of_mesh": (
            round(float(touched.size) / capture.point_count, 6)
            if capture.point_count
            else 0.0
        ),
        "weight": {
            "min": float(values.min()) if values.size else 0.0,
            "max": float(values.max()) if values.size else 0.0,
            "mean": float(values.mean()) if values.size else 0.0,
            "total": float(values.sum()),
            "fully_owned": int((per_point >= 1.0 - WEIGHT_TOLERANCE).sum()),
        },
        "influence_bbox": _subset_bbox(positions, touched),
        "strongest_points": [
            {
                "point": int(i),
                "weight": float(per_point[i]),
                "position": [round(float(v), 6) for v in positions[i]],
            }
            for i in order
        ],
    }


@tool()
@undoable("Deform skin")
def deform_skin(
    rest: str,
    capture_pose: str,
    animated_pose: str,
    comment: str,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Deform skin to a pose and measure whether it actually moved.

    Returns measurements, not a bare ok: how many points moved and by how much, and
    the bounding box before/after. Bad weights show up here as no movement or wild jumps.

    Args:
        rest: SOP path of the captured mesh (carrying boneCapture).
        capture_pose: SOP path of the bind-pose skeleton.
        animated_pose: SOP path of the target-pose skeleton.
        comment: What is deformed, in English. E.g. "Deform body to bent elbow pose".
        name: Node name. Houdini picks one if omitted.
        display: True moves the display/render flags to the result node. Default
            False leaves the currently displayed node alone.
    """
    require_comment(comment)
    rest_node, rest_geo, capture = capture_at(rest)
    bind_node = require_sop(capture_pose)
    anim_node = require_sop(animated_pose)
    same_parent_hint(rest_node, bind_node)

    before = point_floats(rest_geo, "P", 3)
    node = build(
        rest_node,
        "kinefx::jointdeform",
        comment,
        name=name,
        extra_inputs=(bind_node, anim_node),
        display=display,
    )

    geo = geometry_of(node)
    after = point_floats(geo, "P", 3)
    if after.shape != before.shape:
        return {
            **node_brief(node),
            "warning": (
                f"Point count changed from {before.shape[0]} to {after.shape[0]}, "
                f"so movement cannot be measured."
            ),
            "bbox": bbox_dict(geo.boundingBox()),
        }

    moved = numpy.linalg.norm(after - before, axis=1)
    return {
        **node_brief(node),
        "rest": rest_node.path(),
        "capture_pose": bind_node.path(),
        "animated_pose": anim_node.path(),
        "points": int(moved.size),
        "moved_points": int((moved > 1e-5).sum()),
        "movement": {
            "min": float(moved.min()),
            "max": float(moved.max()),
            "mean": float(moved.mean()),
        },
        "joints": len(capture.joints),
        "bbox_before": bbox_dict(rest_geo.boundingBox()),
        "bbox_after": bbox_dict(geo.boundingBox()),
    }


# --------------------------------------------------------------------------
# Fixing weights
# --------------------------------------------------------------------------

_SMOOTH_VEX = """\
// VEX generated by houdini_mcp_rig.fix_weights. Each pass blends with the neighboring point weights.
// boneCapture_index / boneCapture_data are the arrays unpacked by captureattribunpack.
float strength = {strength};
int nb[] = neighbours(0, @ptnum);
int ids[];
float acc[];
int own_ids[] = i[]@boneCapture_index;
float own_w[] = f[]@boneCapture_data;
float keep = len(nb) ? 1.0 - strength : 1.0;
for (int k = 0; k < len(own_ids); k++) {{
    if (own_ids[k] < 0) continue;
    append(ids, own_ids[k]);
    append(acc, own_w[k] * keep);
}}
float share = len(nb) ? strength / len(nb) : 0.0;
foreach (int n; nb) {{
    int ni[] = point(0, "boneCapture_index", n);
    float nw[] = point(0, "boneCapture_data", n);
    for (int k = 0; k < len(ni); k++) {{
        if (ni[k] < 0) continue;
        int at = find(ids, ni[k]);
        if (at < 0) {{ append(ids, ni[k]); append(acc, nw[k] * share); }}
        else acc[at] += nw[k] * share;
    }}
}}
i[]@boneCapture_index = ids;
f[]@boneCapture_data = acc;
"""

MAX_SMOOTH_ITERATIONS = 50


@tool()
@undoable("Fix skin weights")
def fix_weights(
    path: str,
    comment: str,
    normalize: bool = True,
    prune_below: float | None = None,
    max_influences: int | None = None,
    smooth_iterations: int = 0,
    smooth_strength: float = 0.5,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Fix skin weights: smooth, prune small weights, cap influences, normalize; returns before/after summaries.

    Repairs the current weights without recapturing. Smoothing runs a VEX
    neighbour-blend in a loop block; the rest uses Houdini's capturecorrect. Order:
    smooth -> prune -> limit influences -> normalize. The nodes stay in the scene so a
    person can tweak and recook.

    Pairing with validate_rig findings:
        weight_sum_not_one   normalize=True
        negative_weights     prune_below=0 (zeroes negatives)
        excess_influences    max_influences=4
        unweighted_points    smooth_iterations=2-5 (neighbour weights spread) + normalize;
                             if the gap is large, call capture_skin again

    Args:
        path: SOP path of the skin carrying boneCapture.
        comment: What is fixed, in English. E.g. "Clean up weights to 4 influences for game".
        normalize: Normalize each point's weights to sum to 1.
        prune_below: Zero weights smaller than this; 0 drops only negatives. E.g. 0.01.
        max_influences: Max joints kept per point, largest weights first.
        smooth_iterations: Neighbour-average passes; 0 disables smoothing. Max 50.
        smooth_strength: Fraction blended toward neighbours per pass, in (0, 1]. Default 0.5.
        name: Node name prefix. Default "fix_weights"; name it by role.
        display: True moves the display/render flags to the result node. Default
            False leaves the currently displayed node alone.

    Returns:
        Node info plus the node chain built, before/after weight summaries and
        unused_joints_after.
    """
    require_comment(comment)
    node, _, before = capture_at(path)
    if prune_below is not None and not 0.0 <= prune_below < 1.0:
        raise ValueError(f"prune_below must be in [0, 1): {prune_below}")
    if max_influences is not None and max_influences < 1:
        raise ValueError(f"max_influences must be at least 1: {max_influences}")
    if not 0 <= smooth_iterations <= MAX_SMOOTH_ITERATIONS:
        raise ValueError(
            f"smooth_iterations must be 0-{MAX_SMOOTH_ITERATIONS}: {smooth_iterations}"
        )
    if not 0.0 < smooth_strength <= 1.0:
        raise ValueError(f"smooth_strength must be greater than 0 and at most 1: {smooth_strength}")
    if not (normalize or prune_below is not None or max_influences or smooth_iterations):
        raise ValueError(
            "Nothing to fix. Pass at least one of normalize, prune_below, "
            "max_influences, smooth_iterations."
        )

    base = name or "fix_weights"
    text = comment.strip()
    current = node
    if smooth_iterations:
        current = _smoothing_chain(current, base, text, smooth_iterations, smooth_strength)

    correct = build(
        current,
        "capturecorrect",
        text,
        name=base,
        parms={
            # Options for object-bone capture. Turned off for KineFX capture.
            "updateregions": False,
            "delstaleregions": False,
            "clampnegative": prune_below is not None,
            "negativethreshold": prune_below if prune_below is not None else 0.0,
            "limitregions": max_influences is not None,
            "maxregions": int(max_influences) if max_influences else None,
            "renormalize": bool(normalize),
        },
        display=display,
    )
    after = read_capture(geometry_of(correct), correct.path())
    chain = _chain_between(node, correct)
    return {
        **node_brief(correct),
        "source": node.path(),
        "chain": chain,
        "before": weight_summary(before),
        "after": weight_summary(after),
        "captured_joints": len(after.joints),
        "unused_joints_after": _unused_joints(after),
    }


def _smoothing_chain(
    source: Any, base: str, text: str, iterations: int, strength: float
) -> Any:
    """Chain unpack -> block_begin -> attribwrangle -> block_end -> pack."""
    unpack = build(
        source, "captureattribunpack", f"{text} (unpack weights)",
        name=f"{base}_unpack", display=False,
    )
    begin = build(
        unpack, "block_begin", f"{text} (smoothing loop)",
        name=f"{base}_smooth_begin", display=False,
    )
    wrangle = build(
        begin, "attribwrangle", f"{text} (blend weights with neighbours)",
        name=f"{base}_smooth", display=False,
        parms={"snippet": _SMOOTH_VEX.format(strength=float(strength))},
    )
    end = build(
        wrangle, "block_end", f"{text} (smoothing loop, {iterations} iterations)",
        name=f"{base}_smooth_end", display=False,
    )
    # The two block ends must point at each other to form a loop. itermethod=count(2), method=feedback(0).
    begin.parm("blockpath").set(f"../{end.name()}")
    end.parm("blockpath").set(f"../{begin.name()}")
    end.parm("templatepath").set(f"../{begin.name()}")
    end.parm("itermethod").set(2)
    end.parm("method").set(0)
    end.parm("iterations").set(int(iterations))
    return build(
        end, "captureattribpack", f"{text} (pack weights)",
        name=f"{base}_pack", display=False,
    )


def _chain_between(start: Any, end: Any) -> list[str]:
    """Paths traced back from end along the first input to start (start excluded)."""
    out: list[str] = []
    current = end
    while current is not None and current.path() != start.path():
        out.append(current.path())
        inputs = current.inputs()
        current = inputs[0] if inputs else None
    return list(reversed(out))
