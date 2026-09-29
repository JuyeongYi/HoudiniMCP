"""Create, read and pose KineFX skeletons.

KineFX 스켈레톤은 특수 자료구조가 아니라 **점과 폴리라인**이다(실측 확인).
조인트 하나가 점 하나고, 이름은 `name` 점 어트리뷰트, 월드 회전은 `transform`
(matrix3), 계층은 폴리라인이 잇는 순서다. 그래서 여기 툴들은 전부 numpy 벌크
경로로 읽는다 — 조인트 200개짜리 캐릭터에서 파이썬 점 루프를 돌 이유가 없다.

포즈는 KineFX 표준 노드 `kinefx::rigpose` 하나로 건다(실측 확인, 22.0.368).

- 멀티파라미터 `transformations` 는 0 부터 센다: `group0`, `t0`, `r0`, `mode0` ...
- 조인트는 이름으로 고른다(`group# = @name=<조인트>`). 위쪽에서 점 순서가 바뀌어도
  같은 조인트를 잡는다.
- `mode` 기본값 pre(Pre-Multiply)는 조인트 **자기 축**으로 돌린다. 자손은 FK 로
  따라온다. `worldspace` 를 켜면 자손이 따라오지 않으므로 쓰지 않는다.
- 월드 축으로 돌리고 싶으면(space="world") 툴을 부를 때의 포즈로 월드 회전을
  로컬 회전으로 바꿔 넣는다: D = W · Rw · Wᵀ (행벡터 규약). 이 값은 노드에 굳으므로
  위쪽 포즈가 바뀌면 다시 불러야 한다. local 은 그런 제약이 없다.
"""

from __future__ import annotations

import json
from typing import Any, Literal, Sequence

import hou
import numpy

from houdini_mcp import tool, undoable

from ._common import (
    NAME_ATTRIB,
    PARENT_ATTRIB,
    TRANSFORM_ATTRIB,
    Skeleton,
    bbox_dict,
    build,
    geometry_of,
    node_brief,
    orthonormal,
    read_skeleton,
    require_comment,
    rotation_angles,
    sample_indices,
    skeleton_at,
)

MAX_JOINTS_LISTED = 400
"""한 번에 돌려줄 조인트 수 상한. 더 보내 봐야 모델 컨텍스트만 태운다."""

# 조인트 점과 폴리라인을 만드는 파이썬 SOP 코드. 이 팩을 import 하지 않는다 —
# 팩이 없는 머신에서 씬을 열어도 노드가 쿡돼야 하기 때문이다.
_BUILD_SKELETON = '''\
# houdini_mcp_rig.create_skeleton 이 생성한 코드.
# JOINTS 를 고치면 스켈레톤이 바뀐다.
import json

import hou

JOINTS = json.loads("""{payload}""")

geo = hou.pwd().geometry()
name_attrib = geo.addAttrib(hou.attribType.Point, "name", "")
points = []
for spec in JOINTS:
    point = geo.createPoint()
    point.setPosition(hou.Vector3(*spec["position"]))
    point.setAttribValue(name_attrib, spec["name"])
    points.append(point)
for index, spec in enumerate(JOINTS):
    parent = spec["parent"]
    if parent is None:
        continue
    line = geo.createPolygon(is_closed=False)
    line.addVertex(points[parent])
    line.addVertex(points[index])
'''

@tool()
@undoable("Create skeleton")
def create_skeleton(
    parent: str, joints: Sequence[dict[str, Any]], comment: str, name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Create a KineFX skeleton from a joint list.

    The Skeleton SOP places joints by clicking in the viewport, which is unusable
    over MCP. This tool builds the same result (points + polylines + name +
    transform) from code, as a readable Python SOP feeding a kinefx::rigdoctor.
    Name joints by role (hips, spine, upper_arm_L), never joint1, joint2.

    Args:
        parent: Parent network to build in, usually a geo node under /obj.
        joints: Joint list. Each item has these keys:
            name     - Joint name (English), must be unique.
            position - World position [x, y, z].
            parent   - Parent joint name. Omit or null for a root.
        comment: What this skeleton is, in English. E.g. "Three joint test skeleton".
        name: Node name. Houdini picks one if omitted.
        display: True moves the display/render flags to the result node. Default
            False leaves the currently displayed node alone.

    Returns:
        The rigdoctor node info plus definition_path (the Python SOP holding the joint
        list), joint count, roots, max depth, bbox.
    """
    require_comment(comment)
    specs = _normalize_joints(joints)

    network = hou.node(parent)
    if network is None:
        raise ValueError(
            f"No such network: {parent}. "
            f"Pass a geo node path under /obj, e.g. /obj/character"
        )
    if network.childTypeCategory() != hou.sopNodeTypeCategory():
        raise ValueError(
            f"Cannot create SOPs inside {parent} "
            f"(it is a {network.childTypeCategory().name()} network). "
            f"Pass a geo node path under /obj."
        )

    source = network.createNode("python", node_name=name or "skeleton_points")
    payload = json.dumps(specs).replace("\\", "\\\\").replace('"', '\\"')
    source.parm("python").set(_BUILD_SKELETON.format(payload=payload))
    source.setComment(f"{comment.strip()} (joint definition)")
    source.setGenericFlag(hou.nodeFlag.DisplayComment, True)

    doctor = build(
        source,
        "kinefx::rigdoctor",
        comment,
        name=f"{name}_doctor" if name else "skeleton",
        parms={"inittransforms": True, "outputparentidx": True},
        display=display,
    )
    try:
        source.moveToGoodPosition()
    except hou.Error:
        pass

    geo = geometry_of(doctor)
    skeleton = read_skeleton(geo, doctor.path())
    return {
        **node_brief(doctor),
        "definition_path": source.path(),
        "joints": skeleton.count,
        "roots": [skeleton.names[i] for i in skeleton.roots()],
        "max_depth": int(skeleton.depths().max()) if skeleton.count else 0,
        "bbox": bbox_dict(geo.boundingBox()),
        "has_transform": skeleton.transforms is not None,
    }


def _normalize_joints(joints: Sequence[dict[str, Any]]) -> list[dict[str, Any]]:
    """조인트 목록을 검사하고 부모를 이름에서 번호로 바꾼다."""
    if not joints:
        raise ValueError(
            "joints is empty. Provide at least a root joint, "
            'e.g. [{"name": "root", "position": [0, 0, 0]}]'
        )

    order: dict[str, int] = {}
    for index, spec in enumerate(joints):
        joint_name = str(spec.get("name", "")).strip()
        if not joint_name:
            raise ValueError(
                f"Joint #{index} has no name. Give it an English role name, "
                f"e.g. hips, spine, upper_arm_L"
            )
        if joint_name in order:
            raise ValueError(
                f"Joint name {joint_name!r} appears twice. Names must be unique so "
                f"capture and retargeting can find the joint."
            )
        order[joint_name] = index

    out: list[dict[str, Any]] = []
    for index, spec in enumerate(joints):
        position = spec.get("position")
        if position is None or len(position) != 3:
            raise ValueError(
                f"position of joint {spec.get('name')!r} must be three values "
                f"[x, y, z]. Got: {position!r}"
            )
        parent_name = spec.get("parent")
        if parent_name in (None, ""):
            parent_index = None
        else:
            if parent_name not in order:
                raise ValueError(
                    f"Parent {parent_name!r} of joint {spec.get('name')!r} is not in "
                    f"the list. Names present: {', '.join(order)}"
                )
            if order[parent_name] == index:
                raise ValueError(
                    f"Joint {spec.get('name')!r} lists itself as its parent."
                )
            parent_index = order[parent_name]
        out.append(
            {
                "name": str(spec["name"]).strip(),
                "position": [float(v) for v in position],
                "parent": parent_index,
            }
        )
    return out


@tool()
def skeleton_info(path: str, attributes: bool = False, limit: int = 12) -> dict[str, Any]:
    """Summarize a whole skeleton: joint count, roots, depth, bone lengths, attributes.

    Gives structure only, not a per-joint listing; use list_joints for that and
    validate_rig to check the rig is correct.

    With attributes=True each point attribute gets its type, size, KineFX role and
    sample values labelled by joint name (attribute_details). What a skeleton carries
    depends on the nodes it passed through (`transform`, `parent_idx`, capture
    attributes), so inspect this before choosing the next step.

    Args:
        path: SOP node path that outputs the skeleton.
        attributes: Also return point attribute roles and sample values.
        limit: With attributes=True, joints sampled per attribute. Max 40.
    """
    node, geo, skeleton = skeleton_at(path)
    depths = skeleton.depths()
    lengths = _bone_lengths(skeleton)

    result: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "joints": skeleton.count,
        "bones": int(geo.primCount()),
        "roots": [skeleton.names[i] for i in skeleton.roots()],
        "leaves": [
            skeleton.names[i]
            for i, kids in enumerate(skeleton.children())
            if not kids
        ][:MAX_JOINTS_LISTED],
        "max_depth": int(depths.max()) if skeleton.count else 0,
        "hierarchy_source": skeleton.parent_source,
        "bone_length": _length_stats(lengths),
        "bbox": bbox_dict(geo.boundingBox()),
        "has_transform": skeleton.transforms is not None,
        "point_attribs": sorted(a.name() for a in geo.pointAttribs()),
        "detail_attribs": sorted(a.name() for a in geo.globalAttribs()),
    }
    if attributes:
        picks = sample_indices(skeleton.count, max(1, min(int(limit), 40)))
        result["sampled"] = [skeleton.names[i] for i in picks]
        result["attribute_details"] = _attribute_details(geo, skeleton, picks)
    return result


KNOWN_ATTRIBS = {
    NAME_ATTRIB: "joint name",
    TRANSFORM_ATTRIB: "world rotation/scale matrix3",
    PARENT_ATTRIB: "parent point number (enabled by kinefx::rigdoctor)",
    "localtransform": "local 4x4 relative to the parent",
    "rest_transform": "rest-pose local transform (used by retargeting and rigpose)",
    "mapping": "retarget mapping (added by kinefx::mappoints)",
    "P": "joint world position",
}
"""KineFX 스켈레톤에서 뜻이 정해진 점 어트리뷰트."""


def _attribute_details(
    geo: hou.Geometry, skeleton: Skeleton, picks: list[int]
) -> list[dict[str, Any]]:
    """점 어트리뷰트마다 타입·역할·조인트 이름을 붙인 값 예시."""
    attribs = []
    for attrib in geo.pointAttribs():
        entry: dict[str, Any] = {
            "name": attrib.name(),
            "type": str(attrib.dataType()).rsplit(".", 1)[-1],
            "size": attrib.size(),
            "qualifier": attrib.qualifier() or None,
            "array": attrib.isArrayType(),
            "role": KNOWN_ATTRIBS.get(attrib.name()),
        }
        if not attrib.isArrayType() and attrib.size() <= 9:
            entry["samples"] = [
                {
                    "joint": skeleton.names[i],
                    "value": _readable(geo.point(i).attribValue(attrib.name())),
                }
                for i in picks
            ]
        attribs.append(entry)
    return sorted(attribs, key=lambda a: a["name"])


def _bone_lengths(skeleton: Skeleton) -> numpy.ndarray:
    """부모가 있는 조인트의 부모까지 거리. 전부 numpy 한 번에."""
    has_parent = skeleton.parents >= 0
    if not has_parent.any():
        return numpy.zeros(0, dtype=numpy.float64)
    child = skeleton.positions[has_parent]
    parent = skeleton.positions[skeleton.parents[has_parent]]
    return numpy.linalg.norm(child - parent, axis=1)


def _length_stats(lengths: numpy.ndarray) -> dict[str, Any]:
    if not lengths.size:
        return {"count": 0}
    return {
        "count": int(lengths.size),
        "min": float(lengths.min()),
        "max": float(lengths.max()),
        "mean": float(lengths.mean()),
        "total": float(lengths.sum()),
    }


@tool()
def list_joints(path: str, pattern: str = "*", limit: int = 200) -> dict[str, Any]:
    """List joints with hierarchy info: name, parent, depth, child count, world position.

    Args:
        path: SOP node path that outputs the skeleton.
        pattern: Name pattern (Houdini glob), e.g. arm_*, *_L. Default all.
        limit: Max joints returned. Max 400.
    """
    node, _, skeleton = skeleton_at(path)
    limit = max(1, min(int(limit), MAX_JOINTS_LISTED))

    depths = skeleton.depths()
    children = skeleton.children()
    matched = [
        i for i, name in enumerate(skeleton.names) if hou.text.patternMatch(pattern, name)
    ]

    joints = [
        {
            "name": skeleton.names[i],
            "index": i,
            "parent": (
                skeleton.names[int(skeleton.parents[i])]
                if 0 <= skeleton.parents[i] < skeleton.count
                else None
            ),
            "depth": int(depths[i]),
            "children": len(children[i]),
            "position": [round(float(v), 6) for v in skeleton.positions[i]],
        }
        for i in matched[:limit]
    ]
    return {
        "path": node.path(),
        "comment": node.comment(),
        "pattern": pattern,
        "total": skeleton.count,
        "matched": len(matched),
        "returned": len(joints),
        "truncated": len(matched) > len(joints),
        "joints": joints,
    }


@tool()
def joint_info(path: str, joint: str) -> dict[str, Any]:
    """Detail for one joint: chain to root, world position, rotation matrix, children, bone length.

    Args:
        path: SOP node path that outputs the skeleton.
        joint: Joint name; look it up with list_joints.
    """
    node, _, skeleton = skeleton_at(path)
    index = skeleton.index_of(joint)
    children = skeleton.children()
    parent = int(skeleton.parents[index])

    result: dict[str, Any] = {
        "path": node.path(),
        "comment": node.comment(),
        "name": joint,
        "index": index,
        "parent": skeleton.names[parent] if 0 <= parent < skeleton.count else None,
        "chain_to_root": skeleton.chain_to_root(index),
        "children": [skeleton.names[c] for c in children[index]],
        "descendants": len(skeleton.descendants(index, inclusive=False)),
        "depth": int(skeleton.depths()[index]),
        "position": [float(v) for v in skeleton.positions[index]],
    }

    if 0 <= parent < skeleton.count:
        offset = skeleton.positions[index] - skeleton.positions[parent]
        result["bone_length"] = float(numpy.linalg.norm(offset))
        result["offset_from_parent"] = [float(v) for v in offset]

    if skeleton.transforms is not None:
        matrix = skeleton.transforms[index].astype(numpy.float64)
        result["transform"] = [[float(v) for v in row] for row in matrix]
        result["determinant"] = float(numpy.linalg.det(matrix))
        result["axis_lengths"] = [
            float(v) for v in numpy.linalg.norm(matrix, axis=1)
        ]
    return result


@tool()
@undoable("Pose joints")
def pose_joints(
    path: str,
    poses: Sequence[dict[str, Any]],
    comment: str,
    name: str | None = None,
    space: Literal["local", "world"] = "local",
    display: bool = False,
) -> dict[str, Any]:
    """Rotate or translate joints; descendants follow via FK.

    Fills one line per joint in a single kinefx::rigpose node. Joints are selected by
    name (`@name=<joint>`), so reordering points upstream still hits the same joint.
    Rotation pivots at the joint position. The node stays editable with viewport handles.

    space:
        local  Rotate/translate in the joint's own axes (rigpose default). Recommended.
        world  Rotate about world X, Y, Z and translate in world directions. Local values
               are computed from the pose at call time, so call again if the upstream
               pose changes.

    Args:
        path: SOP node path that outputs the skeleton. Needs a transform attribute.
        poses: Pose list. Each item has these keys:
            joint     - Joint name.
            rotate    - [rx, ry, rz] in degrees, XYZ order. Default 0.
            translate - [tx, ty, tz]. Default 0.
        comment: What this pose is, in English. E.g. "Bend elbow 45 degrees".
        name: Node name. Default "pose"; name it by role.
        space: "local" or "world" (see above).
        display: True moves the display/render flags to the result node. Default
            False leaves the currently displayed node alone.

    Returns:
        The rigpose node info plus applied slots, moved/rotated joint counts and the
        joints moved most.
    """
    require_comment(comment)
    if space not in ("local", "world"):
        raise ValueError(f"space must be 'local' or 'world': {space!r}")
    node, _, skeleton = skeleton_at(path)
    if not poses:
        raise ValueError(
            "poses is empty. Specify at least one joint, "
            'e.g. [{"joint": "mid", "rotate": [0, 0, 45]}]'
        )
    if skeleton.transforms is None:
        raise ValueError(
            f"{path} has no transform attribute, so joint axes are unknown. "
            f"Pass a node downstream of a kinefx::rigdoctor with Initialize Transforms on."
        )

    depths = skeleton.depths()
    entries = [_normalize_pose(skeleton, spec) for spec in poses]
    entries.sort(key=lambda entry: int(depths[entry["index"]]))
    if space == "world":
        _to_local(skeleton, entries)

    before = skeleton.positions.copy()
    before_rot = orthonormal(skeleton.transforms)
    rigpose = build(node, "kinefx::rigpose", comment, name=name or "pose", display=display)
    rigpose.parm("transformations").set(len(entries))
    applied: list[dict[str, Any]] = []
    for slot, entry in enumerate(entries):
        rigpose.parm(f"group{slot}").set(f"@name={entry['joint']}")
        rigpose.parmTuple(f"r{slot}").set(entry["local_rotate"])
        rigpose.parmTuple(f"t{slot}").set(entry["local_translate"])
        applied.append(
            {
                "joint": entry["joint"],
                "slot": slot,
                "rotate": list(entry["local_rotate"]),
                "translate": list(entry["local_translate"]),
                "affected_joints": len(skeleton.descendants(entry["index"])),
            }
        )

    posed = read_skeleton(geometry_of(rigpose), rigpose.path())
    moved = numpy.linalg.norm(posed.positions - before, axis=1)
    turned = (
        rotation_angles(orthonormal(posed.transforms), before_rot)
        if posed.transforms is not None and posed.count == skeleton.count
        else numpy.zeros(posed.count)
    )
    return {
        **node_brief(rigpose),
        "source": node.path(),
        "space": space,
        "applied": applied,
        "moved_joints": int((moved > 1e-6).sum()),
        "rotated_joints": int((turned > 1e-4).sum()),
        "max_joint_move": float(moved.max()) if moved.size else 0.0,
        "joints_moved_most": [
            {"name": posed.names[i], "distance": float(moved[i])}
            for i in numpy.argsort(-moved)[:5]
            if moved[i] > 1e-6
        ],
    }


def _to_local(skeleton: Skeleton, entries: list[dict[str, Any]]) -> None:
    """월드 축 회전·이동을 rigpose(pre-multiply)의 로컬 값으로 바꾼다.

    행벡터 규약에서 조인트 월드 회전 W 에 월드 회전 Rw 를 더하면 W' = W·Rw 이고,
    pre-multiply 는 W' = D·W 이므로 D = W·Rw·Wᵀ 다. 이동은 조인트 자기 회전 전의
    축으로 들어가므로 t_local = t_world·Wᵀ 다(실측으로 확인). 얕은 조인트부터 적용하며
    자손의 월드 회전을 갱신해 둔다: W_d' = W_d·W_jᵀ·D·W_j.
    """
    world = orthonormal(skeleton.transforms)
    for entry in entries:
        index = entry["index"]
        joint_rot = world[index]
        rx, ry, rz = entry["rotate"]
        spin = numpy.array(hou.hmath.buildRotate((rx, ry, rz), "xyz").asTuple()).reshape(4, 4)[:3, :3]
        delta = joint_rot @ spin @ joint_rot.T
        entry["local_translate"] = tuple(
            float(v) for v in numpy.asarray(entry["translate"]) @ joint_rot.T
        )
        matrix = hou.Matrix4(
            [
                [float(delta[r][c]) if r < 3 and c < 3 else float(r == c) for c in range(4)]
                for r in range(4)
            ]
        )
        entry["local_rotate"] = tuple(float(v) for v in matrix.extractRotates(rotate_order="xyz"))
        change = joint_rot.T @ delta @ joint_rot
        for child in skeleton.descendants(index):
            world[child] = world[child] @ change


def _normalize_pose(skeleton: Skeleton, spec: dict[str, Any]) -> dict[str, Any]:
    joint = str(spec.get("joint", "")).strip()
    if not joint:
        raise ValueError(
            'Every item in poses needs a joint, e.g. {"joint": "mid", '
            '"rotate": [0, 0, 45]}'
        )
    index = skeleton.index_of(joint)
    rotate = _triple(spec.get("rotate"), joint, "rotate")
    translate = _triple(spec.get("translate"), joint, "translate")
    return {
        "joint": joint,
        "index": index,
        "rotate": rotate,
        "translate": translate,
        "local_rotate": rotate,
        "local_translate": translate,
    }


def _triple(value: Any, joint: str, field: str) -> tuple[float, float, float]:
    if value is None:
        return (0.0, 0.0, 0.0)
    if len(value) != 3:
        raise ValueError(
            f"{field} of joint {joint!r} must be 3 values. "
            f"Got: {list(value)} ({len(value)} values)"
        )
    return tuple(float(v) for v in value)  # type: ignore[return-value]


@tool()
def compare_poses(
    path: str, reference: str, limit: int = 20, mapping: dict[str, str] | None = None
) -> dict[str, Any]:
    """Compare paired joints of two skeletons at one frame: how far apart are they.

    Use after posing to see what moved and by how much. Joints pair by identical name
    by default (joint counts may differ); pass mapping when naming differs. For
    per-frame results between rigs of different proportions use retarget_report.

    Args:
        path: SOP path of the skeleton to compare.
        reference: SOP path of the reference skeleton, usually the bind pose.
        limit: Max most-moved joints shown. Max 100.
        mapping: {joint on path: joint on reference}. Default pairs same names.
    """
    node, _, current = skeleton_at(path)
    ref_node, _, ref = skeleton_at(reference)
    limit = max(1, min(int(limit), 100))

    ref_index = {name: i for i, name in enumerate(ref.names)}
    if mapping:
        shared = [(current.index_of(mine), ref.index_of(theirs)) for mine, theirs in mapping.items()]
    else:
        shared = [
            (i, ref_index[name]) for i, name in enumerate(current.names) if name in ref_index
        ]
    if not shared:
        raise ValueError(
            f"{path} and {reference} share no joint names. "
            f"Pass mapping as {{joint on path: joint on reference}} or compare the names "
            f"of both with list_joints."
        )

    mine = numpy.array([i for i, _ in shared])
    theirs = numpy.array([j for _, j in shared])
    offsets = current.positions[mine] - ref.positions[theirs]
    distance = numpy.linalg.norm(offsets, axis=1)

    rotation = None
    if current.transforms is not None and ref.transforms is not None:
        # 회전 차이는 R_cur * R_ref^T 의 트레이스로 각도를 낸다. 스케일은 걷는다.
        rotation = rotation_angles(
            orthonormal(current.transforms[mine]), orthonormal(ref.transforms[theirs])
        )

    order = numpy.argsort(-distance)[:limit]
    return {
        "path": node.path(),
        "reference": ref_node.path(),
        "shared_joints": len(shared),
        "paired_by": "mapping" if mapping else "name",
        "only_here": [n for n in current.names if n not in ref_index][:limit],
        "only_in_reference": [
            n for n in ref.names if n not in set(current.names)
        ][:limit],
        "max_distance": float(distance.max()),
        "mean_distance": float(distance.mean()),
        "moved_joints": int((distance > 1e-6).sum()),
        "max_rotation_degrees": float(rotation.max()) if rotation is not None else None,
        "largest_differences": [
            {
                "name": current.names[int(mine[i])],
                "distance": float(distance[i]),
                "offset": [float(v) for v in offsets[i]],
                "rotation_degrees": (
                    float(rotation[i]) if rotation is not None else None
                ),
            }
            for i in order
            if distance[i] > 1e-6 or (rotation is not None and rotation[i] > 1e-4)
        ],
    }


def _readable(value: Any) -> Any:
    """튜플을 JSON 으로 낼 수 있게 풀고 소수점을 줄인다."""
    if isinstance(value, (tuple, list)):
        return [round(float(v), 6) if isinstance(v, (int, float)) else v for v in value]
    if isinstance(value, float):
        return round(value, 6)
    return value
