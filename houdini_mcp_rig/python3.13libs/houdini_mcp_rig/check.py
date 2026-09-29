"""Validate that a rig is correct: hierarchy, names, joint orientation, skin weights, bind pose.

조사한 기존 MCP 구현 다섯 중 **리그를 검증하는 것이 하나도 없다.** 전부 만들기만
하고, 맞는지는 사람이 뷰포트에서 보고 판단해야 한다. 리깅에서 가장 값비싼 실수는
"잘못된 채로 다음 단계로 넘어가는 것"이다 — 웨이트 합이 1이 아닌 것은 캐릭터가
애니메이션에서 늘어난 뒤에야 눈에 띈다.

검사는 전부 numpy 벌크 경로로 돈다. 점 10만 개짜리 캐릭터에서 파이썬 루프를
돌면 검증 자체가 못 쓸 물건이 된다 (README 제3원칙).

각 지적에는 **다음에 무엇을 할지**가 붙는다. "웨이트 합이 1이 아니다"로 끝내지
않고 어느 툴로 어떻게 고치는지까지 적는다.
"""

from __future__ import annotations

from typing import Any

import numpy

from houdini_mcp import tool

from ._common import (
    WEIGHT_TOLERANCE,
    Capture,
    Skeleton,
    capture_at,
    effective_weights,
    point_floats,
    skeleton_at,
)

ERROR = "error"
WARNING = "warning"
INFO = "info"

BONE_EPSILON = 1e-6
"""본 길이가 이보다 짧으면 부모와 겹친 것으로 본다."""

SCALE_TOLERANCE = 1e-3
"""회전행렬 축 길이가 1 에서 이만큼 벗어나면 스케일이 섞인 것으로 본다."""

BIND_TOLERANCE = 1e-3
"""바인드 포즈와 현재 포즈가 이만큼 벌어지면 알려 준다."""

MAX_NAMED = 20
"""지적 하나에 이름을 몇 개까지 붙일지. 전부 보내면 컨텍스트만 태운다."""


def _issue(
    check: str, severity: str, message: str, fix: str, **extra: Any
) -> dict[str, Any]:
    return {"check": check, "severity": severity, "message": message, "fix": fix, **extra}


def _names(skeleton: Skeleton, indices: Any) -> list[str]:
    return [skeleton.names[int(i)] for i in list(indices)[:MAX_NAMED]]


# --------------------------------------------------------------------------
# 스켈레톤 검사
# --------------------------------------------------------------------------


def _check_hierarchy(skeleton: Skeleton) -> list[dict[str, Any]]:
    """계층이 끊겼는지, 루트가 여럿인지, 사이클이 있는지."""
    issues: list[dict[str, Any]] = []
    count = skeleton.count

    if count == 0:
        return [
            _issue(
                "no_joints",
                ERROR,
                "There are no joints.",
                "Create joints with create_skeleton, or pass a node that outputs a skeleton.",
            )
        ]

    roots = skeleton.roots()
    if not roots:
        issues.append(
            _issue(
                "no_root",
                ERROR,
                "There is no root joint. Every joint has a parent, so the hierarchy "
                "is closed.",
                "The parent links form a loop. Scan the parents with list_joints and "
                "break the loop.",
            )
        )
    elif len(roots) > 1:
        issues.append(
            _issue(
                "multiple_roots",
                WARNING,
                f"There are {len(roots)} roots. A character normally has one.",
                "Connect stray pieces to the root, or check whether several characters "
                "are mixed. Ignore if intended.",
                joints=_names(skeleton, roots),
                count=len(roots),
            )
        )

    out_of_range = numpy.flatnonzero(
        (skeleton.parents >= count) | ((skeleton.parents < 0) & (skeleton.parents != -1))
    )
    if out_of_range.size:
        issues.append(
            _issue(
                "orphan_joints",
                ERROR,
                f"{out_of_range.size} joints have an out-of-range parent index.",
                "The skeleton geometry is corrupt. Run it through kinefx::rigdoctor "
                "again or rebuild it with create_skeleton.",
                joints=_names(skeleton, out_of_range),
                count=int(out_of_range.size),
            )
        )

    self_parent = numpy.flatnonzero(skeleton.parents == numpy.arange(count))
    if self_parent.size:
        issues.append(
            _issue(
                "self_parented",
                ERROR,
                f"{self_parent.size} joints are their own parent.",
                "Reassign their parents. A self-reference sends pose evaluation into "
                "an infinite loop.",
                joints=_names(skeleton, self_parent),
                count=int(self_parent.size),
            )
        )

    unreachable = numpy.flatnonzero(skeleton.depths() < 0)
    if unreachable.size:
        issues.append(
            _issue(
                "hierarchy_cycle",
                ERROR,
                f"{unreachable.size} joints are unreachable from the root. "
                f"The parent links contain a loop.",
                "Use chain_to_root from joint_info to see where the loop closes, "
                "then break that parent link.",
                joints=_names(skeleton, unreachable),
                count=int(unreachable.size),
            )
        )

    return issues


def _check_names(skeleton: Skeleton) -> list[dict[str, Any]]:
    """이름이 유일한지, 비어 있지 않은지. 캡처와 리타깃이 이름으로 조인트를 찾는다."""
    issues: list[dict[str, Any]] = []

    empty = [i for i, name in enumerate(skeleton.names) if not name.strip()]
    if empty:
        issues.append(
            _issue(
                "empty_joint_names",
                ERROR,
                f"{len(empty)} joints have an empty name.",
                "Capture and retargeting find joints by name; an unnamed joint binds "
                "to nothing. Give them names.",
                indices=[int(i) for i in empty[:MAX_NAMED]],
                count=len(empty),
            )
        )

    seen: dict[str, int] = {}
    duplicated: list[str] = []
    for name in skeleton.names:
        seen[name] = seen.get(name, 0) + 1
    duplicated = [name for name, n in seen.items() if n > 1 and name.strip()]
    if duplicated:
        issues.append(
            _issue(
                "duplicate_joint_names",
                ERROR,
                f"{len(duplicated)} joint names are duplicated.",
                "Every step that finds joints by name (capture, retarget, controls) "
                "will pick the wrong joint. Make the names unique.",
                joints=duplicated[:MAX_NAMED],
                count=len(duplicated),
            )
        )

    generic = [
        name
        for name in skeleton.names
        if name.rstrip("0123456789") in ("joint", "point", "pt", "bone")
    ]
    if generic:
        issues.append(
            _issue(
                "generic_joint_names",
                INFO,
                f"{len(generic)} joints have default names like joint1.",
                "Use role names such as hips, spine, upper_arm_L so whoever opens "
                "this rig later can tell from the name alone.",
                joints=generic[:MAX_NAMED],
                count=len(generic),
            )
        )
    return issues


def _check_transforms(skeleton: Skeleton) -> list[dict[str, Any]]:
    """조인트 방향(transform 어트리뷰트)이 일관된지. 전부 numpy 한 번에."""
    if skeleton.transforms is None:
        return [
            _issue(
                "missing_transform",
                ERROR,
                "The joint orientation attribute transform is missing.",
                "Turn on Initialize Transforms in kinefx::rigdoctor and re-run. "
                "Without transform, posing and capture cannot know joint orientation.",
            )
        ]

    issues: list[dict[str, Any]] = []
    matrices = skeleton.transforms.astype(numpy.float64)
    determinant = numpy.linalg.det(matrices)

    degenerate = numpy.flatnonzero(numpy.abs(determinant) < 1e-9)
    if degenerate.size:
        issues.append(
            _issue(
                "degenerate_transform",
                ERROR,
                f"{degenerate.size} joints have a near-zero determinant. "
                f"Their axes have collapsed and lost orientation.",
                "Reinitialize their transform: turn on Initialize Transforms in "
                "kinefx::rigdoctor and re-run.",
                joints=_names(skeleton, degenerate),
                count=int(degenerate.size),
            )
        )

    mirrored = numpy.flatnonzero(determinant < -1e-9)
    if mirrored.size:
        issues.append(
            _issue(
                "mirrored_transform",
                WARNING,
                f"{mirrored.size} joints have a negative determinant: their axes are flipped.",
                "Common when mirroring a symmetric rig. Reorient with "
                "kinefx::orientjoints, or check with pose_joints whether the mirrored "
                "side rotates the opposite way.",
                joints=_names(skeleton, mirrored),
                count=int(mirrored.size),
            )
        )

    axis = numpy.linalg.norm(matrices, axis=2)
    scaled = numpy.flatnonzero(
        (numpy.abs(axis - 1.0) > SCALE_TOLERANCE).any(axis=1)
    )
    if scaled.size:
        issues.append(
            _issue(
                "scaled_transform",
                WARNING,
                f"{scaled.size} joints have axis lengths other than 1: scale is mixed "
                f"into the rotation.",
                "Skinning inherits the joint scale and stretches the mesh. Check "
                "axis_lengths with joint_info and reset the scale to 1.",
                joints=_names(skeleton, scaled),
                count=int(scaled.size),
            )
        )

    nonuniform = numpy.flatnonzero(
        (axis.max(axis=1) - axis.min(axis=1)) > SCALE_TOLERANCE
    )
    if nonuniform.size:
        issues.append(
            _issue(
                "nonuniform_scale",
                WARNING,
                f"{nonuniform.size} joints have different lengths per axis.",
                "Non-uniform scale creates shear down the child joints. Make the "
                "scale uniform.",
                joints=_names(skeleton, nonuniform),
                count=int(nonuniform.size),
            )
        )
    return issues


def _check_bones(skeleton: Skeleton) -> list[dict[str, Any]]:
    """부모와 겹친 조인트. 길이 0인 본은 방향을 정의하지 못한다."""
    has_parent = skeleton.parents >= 0
    if not has_parent.any():
        return []

    indices = numpy.flatnonzero(has_parent)
    offsets = skeleton.positions[indices] - skeleton.positions[skeleton.parents[indices]]
    lengths = numpy.linalg.norm(offsets, axis=1)

    zero = indices[lengths < BONE_EPSILON]
    if not zero.size:
        return []
    return [
        _issue(
            "zero_length_bone",
            WARNING,
            f"{zero.size} joints sit at their parent's position: zero bone length.",
            "IK and orientation cannot determine a direction. Move the joint away "
            "from its parent (translate in pose_joints), or delete it if unneeded.",
            joints=_names(skeleton, zero),
            count=int(zero.size),
        )
    ]


# --------------------------------------------------------------------------
# 스킨 검사
# --------------------------------------------------------------------------


def _check_weights(capture: Capture, max_influences: int) -> list[dict[str, Any]]:
    """웨이트 합·영향 수·음수 웨이트. 전부 numpy 벌크."""
    issues: list[dict[str, Any]] = []
    if capture.point_count == 0:
        return [
            _issue(
                "empty_skin",
                ERROR,
                "The skin mesh has no points.",
                "Check with geometry_stats whether the mesh input of capture_skin is empty.",
            )
        ]

    weights = effective_weights(capture)
    totals = weights.sum(axis=1)

    unweighted = numpy.flatnonzero(totals <= 0)
    if unweighted.size:
        issues.append(
            _issue(
                "unweighted_points",
                ERROR,
                f"{unweighted.size} points are bound to no joint.",
                "Only those points stay in place when deforming and the mesh tears. "
                "See where they cluster with find_unweighted_points. For a few spots, "
                "spread neighbour weights with fix_weights(smooth_iterations=3, "
                "normalize=true); if the gap is wide, call capture_skin again with a "
                "larger dropoff.",
                count=int(unweighted.size),
                fraction=round(float(unweighted.size) / capture.point_count, 6),
            )
        )

    off = numpy.flatnonzero(
        (numpy.abs(totals - 1.0) > WEIGHT_TOLERANCE) & (totals > 0)
    )
    if off.size:
        issues.append(
            _issue(
                "weight_sum_not_one",
                ERROR,
                f"{off.size} points have a weight sum other than 1 "
                f"(sum range {float(totals.min()):.6f} to {float(totals.max()):.6f}).",
                "Below 1 the deformation is weak; above 1 the mesh inflates. "
                "Normalize to 1 with fix_weights(normalize=true).",
                count=int(off.size),
                min_sum=float(totals.min()),
                max_sum=float(totals.max()),
            )
        )

    negative = numpy.flatnonzero((weights < 0).any(axis=1))
    if negative.size:
        issues.append(
            _issue(
                "negative_weights",
                ERROR,
                f"{negative.size} points have negative weights.",
                "Negative weights pull points the wrong way when deforming. Zero them "
                "with fix_weights(prune_below=0, normalize=true).",
                count=int(negative.size),
                min_weight=float(weights.min()),
            )
        )

    influences = (weights > 0).sum(axis=1)
    excess = numpy.flatnonzero(influences > max_influences)
    if excess.size:
        issues.append(
            _issue(
                "excess_influences",
                WARNING,
                f"{excess.size} points have more than {max_influences} influences "
                f"(max {int(influences.max())}).",
                "Game engines usually accept at most 4 per point. Reduce with "
                f"fix_weights(max_influences={max_influences}, normalize=true).",
                count=int(excess.size),
                max_found=int(influences.max()),
                limit=max_influences,
            )
        )

    bad_index = numpy.flatnonzero(
        ((capture.indices >= len(capture.joints)) & (weights > 0)).any(axis=1)
    )
    if bad_index.size:
        issues.append(
            _issue(
                "invalid_joint_index",
                ERROR,
                f"{bad_index.size} points have weights pointing at a nonexistent joint.",
                "The index-pair table of boneCapture is broken. Recapture with capture_skin.",
                count=int(bad_index.size),
                joint_count=len(capture.joints),
            )
        )
    return issues


def _check_binding(skeleton: Skeleton, capture: Capture) -> list[dict[str, Any]]:
    """캡처된 조인트와 스켈레톤이 서로 맞는지, 바인드 포즈가 현재 포즈와 같은지."""
    issues: list[dict[str, Any]] = []
    skeleton_names = set(skeleton.names)

    unknown = [name for name in capture.joints if name not in skeleton_names]
    if unknown:
        issues.append(
            _issue(
                "unknown_capture_joints",
                ERROR,
                f"The capture references joints missing from the skeleton ({len(unknown)}).",
                "The skin and skeleton come from different rigs. Recapture onto the "
                "current skeleton with capture_skin.",
                joints=unknown[:MAX_NAMED],
                count=len(unknown),
            )
        )

    weights = effective_weights(capture)
    used = set()
    if capture.joints:
        flat_index = capture.indices.reshape(-1)
        flat_weight = weights.reshape(-1)
        valid = (flat_index >= 0) & (flat_index < len(capture.joints)) & (flat_weight > 0)
        used = {capture.joints[int(i)] for i in numpy.unique(flat_index[valid])}

    idle = [name for name in skeleton.names if name not in used and name in set(capture.joints)]
    if idle:
        issues.append(
            _issue(
                "unused_joints",
                WARNING,
                f"{len(idle)} joints are in the capture but drive no point.",
                "Rotating them will not move the mesh. Unless intended, recapture with "
                "a larger dropoff in capture_skin.",
                joints=idle[:MAX_NAMED],
                count=len(idle),
            )
        )

    uncaptured = [name for name in skeleton.names if name not in set(capture.joints)]
    if uncaptured:
        issues.append(
            _issue(
                "uncaptured_joints",
                INFO,
                f"{len(uncaptured)} joints are not in the capture table.",
                "Fine for helper or control joints. If they should drive the skin, "
                "recapture with capture_skin.",
                joints=uncaptured[:MAX_NAMED],
                count=len(uncaptured),
            )
        )

    # 바인드 포즈는 pCaptData 의 역 바인드 행렬에 들어 있다. 뒤집으면 캡처 당시의
    # 조인트 월드 위치가 나온다(실측 확인).
    bind = capture.bind_positions()
    if bind.size:
        index = {name: i for i, name in enumerate(skeleton.names)}
        pairs = [
            (i, index[name]) for i, name in enumerate(capture.joints) if name in index
        ]
        if pairs:
            mine = numpy.array([i for i, _ in pairs])
            theirs = numpy.array([j for _, j in pairs])
            distance = numpy.linalg.norm(bind[mine] - skeleton.positions[theirs], axis=1)
            distance = numpy.nan_to_num(distance, nan=0.0)
            drifted = numpy.flatnonzero(distance > BIND_TOLERANCE)
            if drifted.size:
                order = drifted[numpy.argsort(-distance[drifted])][:MAX_NAMED]
                issues.append(
                    _issue(
                        "bind_pose_drift",
                        WARNING,
                        f"{drifted.size} joints differ between the bind pose and the "
                        f"current skeleton (max {float(distance.max()):.6f}).",
                        "The current skeleton is not the bind pose. Give deform_skin's "
                        "capture_pose the skeleton used at capture time. To rebind at "
                        "the current pose, call capture_skin again.",
                        count=int(drifted.size),
                        max_distance=float(distance.max()),
                        joints=[
                            {
                                "name": capture.joints[int(i)],
                                "distance": float(distance[int(i)]),
                            }
                            for i in order
                        ],
                    )
                )
    return issues


# --------------------------------------------------------------------------
# 툴
# --------------------------------------------------------------------------


@tool()
def validate_rig(
    skeleton: str, skin: str | None = None, max_influences: int = 4
) -> dict[str, Any]:
    """Validate a rig with numeric checks; run it before moving to the next rigging step.

    Skeleton checks:
        broken hierarchy, multiple roots, parent loops
        duplicate or empty names
        flipped joint orientation (transform), mixed-in scale
        zero-length bones (joint on top of its parent)

    With skin also given:
        weight sums off 1, points bound to nothing
        negative weights, points with too many influences
        capture referencing joints missing from the skeleton
        bind pose differing from the current pose

    Every finding carries a `fix` saying what to do next (which tool, with what values).

    Args:
        skeleton: SOP path of the skeleton.
        skin: SOP path of the skin mesh carrying boneCapture. If omitted, only the
            skeleton is checked.
        max_influences: Max influences allowed per point. Game engines usually use 4.

    Returns:
        ok (no errors), skeleton summary, skin summary, checks run, counts per severity
        and issues (check, severity, message, fix, plus joint names/counts).
    """
    skeleton_node, skeleton_geo, skeleton_data = skeleton_at(skeleton)

    issues: list[dict[str, Any]] = []
    issues += _check_hierarchy(skeleton_data)
    issues += _check_names(skeleton_data)
    issues += _check_transforms(skeleton_data)
    issues += _check_bones(skeleton_data)

    checked = ["hierarchy", "names", "transforms", "bones"]
    skin_summary: dict[str, Any] | None = None

    if skin:
        skin_node, skin_geo, capture = capture_at(skin)
        issues += _check_weights(capture, int(max_influences))
        issues += _check_binding(skeleton_data, capture)
        checked += ["weights", "binding"]

        weights = effective_weights(capture)
        totals = weights.sum(axis=1) if capture.point_count else numpy.zeros(0)
        skin_summary = {
            "path": skin_node.path(),
            "comment": skin_node.comment(),
            "points": capture.point_count,
            "captured_joints": len(capture.joints),
            "max_influences_stored": capture.max_influences,
            "weight_sum": {
                "min": float(totals.min()) if totals.size else 0.0,
                "max": float(totals.max()) if totals.size else 0.0,
                "mean": float(totals.mean()) if totals.size else 0.0,
            },
            "bbox_points": int(point_floats(skin_geo, "P", 3).shape[0]),
        }

    severity_rank = {ERROR: 0, WARNING: 1, INFO: 2}
    issues.sort(key=lambda issue: (severity_rank[issue["severity"]], issue["check"]))
    counts = {
        level: sum(1 for i in issues if i["severity"] == level)
        for level in (ERROR, WARNING, INFO)
    }

    return {
        "ok": counts[ERROR] == 0,
        "skeleton": {
            "path": skeleton_node.path(),
            "comment": skeleton_node.comment(),
            "joints": skeleton_data.count,
            "bones": int(skeleton_geo.primCount()),
            "roots": [skeleton_data.names[i] for i in skeleton_data.roots()],
            "hierarchy_source": skeleton_data.parent_source,
            "has_transform": skeleton_data.transforms is not None,
        },
        "skin": skin_summary,
        "checked": checked,
        "counts": counts,
        "issues": issues,
    }
