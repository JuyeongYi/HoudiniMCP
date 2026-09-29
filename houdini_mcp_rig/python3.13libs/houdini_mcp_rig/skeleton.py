"""스켈레톤을 만들고 읽고 포즈를 건다.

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
    """조인트 목록으로 KineFX 스켈레톤을 만든다.

    Houdini 의 Skeleton SOP 은 뷰포트에서 클릭으로 조인트를 놓게 돼 있어 MCP 에서
    쓸 수 없다. 이 툴은 같은 결과(점 + 폴리라인 + name + transform)를 코드로
    만든다. 만들어진 파이썬 SOP 은 사람이 읽고 고칠 수 있다.

    조인트 이름은 역할이 드러나게 짓는다. joint1, joint2 가 아니라 hips, spine,
    upper_arm_L 처럼. 나중에 이 리그를 쓰는 사람이 이름만 보고 알아야 한다.

    Args:
        parent: 스켈레톤을 만들 부모 네트워크. 보통 /obj 아래 geo 노드.
        joints: 조인트 목록. 각각 다음 키를 갖는다.
            name     - 조인트 이름 (영어). 반드시 유일해야 한다.
            position - 월드 위치 [x, y, z].
            parent   - 부모 조인트 이름. 루트는 생략하거나 null.
        comment: 이 스켈레톤이 무엇인지 영어로. 예: Three joint test skeleton
        name: 노드 이름. 생략하면 Houdini 가 정한다.
        display: True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는
            노드를 바꾸지 않는다.
    """
    require_comment(comment)
    specs = _normalize_joints(joints)

    network = hou.node(parent)
    if network is None:
        raise ValueError(
            f"그런 네트워크가 없습니다: {parent}. "
            f"/obj 아래 geo 노드 경로를 주세요. 예: /obj/character"
        )
    if network.childTypeCategory() != hou.sopNodeTypeCategory():
        raise ValueError(
            f"{parent} 안에는 SOP 을 만들 수 없습니다 "
            f"({network.childTypeCategory().name()} 네트워크입니다). "
            f"/obj 아래 geo 노드 경로를 주세요."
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
            "joints 가 비어 있습니다. 최소한 루트 조인트 하나는 있어야 합니다. "
            '예: [{"name": "root", "position": [0, 0, 0]}]'
        )

    order: dict[str, int] = {}
    for index, spec in enumerate(joints):
        joint_name = str(spec.get("name", "")).strip()
        if not joint_name:
            raise ValueError(
                f"{index}번째 조인트에 name 이 없습니다. 역할이 드러나는 영어 이름을 "
                f"주세요. 예: hips, spine, upper_arm_L"
            )
        if joint_name in order:
            raise ValueError(
                f"조인트 이름 {joint_name!r} 가 두 번 나옵니다. 이름은 유일해야 "
                f"캡처와 리타깃이 조인트를 찾을 수 있습니다."
            )
        order[joint_name] = index

    out: list[dict[str, Any]] = []
    for index, spec in enumerate(joints):
        position = spec.get("position")
        if position is None or len(position) != 3:
            raise ValueError(
                f"조인트 {spec.get('name')!r} 의 position 은 [x, y, z] 세 개여야 "
                f"합니다. 받은 것: {position!r}"
            )
        parent_name = spec.get("parent")
        if parent_name in (None, ""):
            parent_index = None
        else:
            if parent_name not in order:
                raise ValueError(
                    f"조인트 {spec.get('name')!r} 의 부모 {parent_name!r} 가 목록에 "
                    f"없습니다. 있는 이름: {', '.join(order)}"
                )
            if order[parent_name] == index:
                raise ValueError(
                    f"조인트 {spec.get('name')!r} 가 자기 자신을 부모로 가리킵니다."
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
    """스켈레톤 전체를 한눈에 — 조인트 수, 루트, 깊이, 본 길이, 어트리뷰트.

    조인트를 하나씩 나열하지 않고 구조만 준다. 목록이 필요하면 list_joints 를,
    리그가 맞는지 알고 싶으면 validate_rig 를 쓰세요.

    attributes=True 면 점 어트리뷰트마다 타입·크기·KineFX 역할과 조인트 이름을 붙인
    값 예시(attribute_details)를 준다. KineFX 스켈레톤에 무엇이 붙어 있는지는 어느
    노드를 거쳤느냐에 따라 다르다 — `transform` 이 있는지, `parent_idx` 가 켜져
    있는지, 캡처 관련 어트리뷰트가 붙었는지를 값까지 보고 다음 단계를 정한다.

    Args:
        path: 스켈레톤을 내보내는 SOP 노드 경로.
        attributes: 점 어트리뷰트의 역할과 값 예시까지 줄지.
        limit: attributes=True 일 때 어트리뷰트마다 보여줄 조인트 수. 최대 40.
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
    NAME_ATTRIB: "조인트 이름",
    TRANSFORM_ATTRIB: "월드 회전/스케일 matrix3",
    PARENT_ATTRIB: "부모 점 번호 (kinefx::rigdoctor 가 켠다)",
    "localtransform": "부모 기준 로컬 4x4",
    "rest_transform": "레스트 포즈 로컬 변환 (리타깃·rigpose 가 쓴다)",
    "mapping": "리타깃 매핑 (kinefx::mappoints 가 단다)",
    "P": "조인트의 월드 위치",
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
    """조인트를 계층 정보와 함께 나열한다.

    이름·부모·깊이·자식 수·월드 위치를 준다. 이름만으로는 어느 조인트가 어디에
    붙어 있는지 알 수 없기 때문이다.

    Args:
        path: 스켈레톤을 내보내는 SOP 노드 경로.
        pattern: 이름 패턴. Houdini 글로브를 쓴다. 예: arm_*, *_L
        limit: 돌려줄 조인트 수 상한. 최대 400.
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
    """조인트 하나를 자세히 — 계층 경로, 월드 위치, 회전행렬, 자식, 본 길이.

    Args:
        path: 스켈레톤을 내보내는 SOP 노드 경로.
        joint: 조인트 이름. list_joints 로 확인한다.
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
    """조인트를 돌리거나 옮긴다. 자손이 FK 로 함께 따라온다.

    KineFX 표준 노드 `kinefx::rigpose` 하나에 조인트마다 한 줄씩 채운다. 조인트는
    이름(`@name=<조인트>`)으로 고르므로 위쪽에서 점 순서가 바뀌어도 같은 조인트를
    잡는다. 회전은 조인트 위치를 피벗으로 돈다. 만들어진 노드는 사람이 뷰포트
    핸들로 이어서 고칠 수 있다.

    space:
        local  조인트 자기 축으로 돌리고 옮긴다(rigpose 의 기본 동작). 권장.
        world  월드 X, Y, Z 축으로 돌리고 월드 방향으로 옮긴다. 툴을 부를 때의
               포즈로 로컬 값을 계산해 넣으므로, 위쪽 포즈가 바뀌면 다시 불러야 한다.

    Args:
        path: 스켈레톤을 내보내는 SOP 노드 경로. transform 어트리뷰트가 있어야 한다.
        poses: 포즈 목록. 각각 다음 키를 갖는다.
            joint     - 조인트 이름.
            rotate    - [rx, ry, rz] 도 단위, XYZ 순서. 생략하면 0.
            translate - [tx, ty, tz]. 생략하면 0.
        comment: 이 포즈가 무엇인지 영어로. 예: Bend elbow 45 degrees
        name: 노드 이름. 생략하면 pose. 역할이 드러나게 짓는다.
        space: local 또는 world. 위 설명 참고.
        display: True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는
            노드를 바꾸지 않는다.
    """
    require_comment(comment)
    if space not in ("local", "world"):
        raise ValueError(f"space 는 local 또는 world 입니다: {space!r}")
    node, _, skeleton = skeleton_at(path)
    if not poses:
        raise ValueError(
            "poses 가 비어 있습니다. 최소한 조인트 하나는 지정하세요. "
            '예: [{"joint": "mid", "rotate": [0, 0, 45]}]'
        )
    if skeleton.transforms is None:
        raise ValueError(
            f"{path} 에 transform 어트리뷰트가 없어 조인트 축을 알 수 없습니다. "
            f"kinefx::rigdoctor 의 Initialize Transforms 를 켠 노드를 주세요."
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
            'poses 의 각 항목에는 joint 가 있어야 합니다. 예: {"joint": "mid", '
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
            f"조인트 {joint!r} 의 {field} 는 값 3개여야 합니다. "
            f"받은 것: {list(value)} ({len(value)}개)"
        )
    return tuple(float(v) for v in value)  # type: ignore[return-value]


@tool()
def compare_poses(
    path: str, reference: str, limit: int = 20, mapping: dict[str, str] | None = None
) -> dict[str, Any]:
    """두 스켈레톤의 짝지은 조인트가 얼마나 벌어졌는지 한 프레임에서 비교한다.

    포즈를 걸고 나서 무엇이 얼마나 움직였는지 확인할 때 쓴다. 기본은 같은 이름으로
    짝을 짓기 때문에 조인트 수가 달라도 된다. 이름 체계가 다르면 mapping 을 준다.
    비율이 다른 리그 사이의 리타깃 결과를 프레임별로 재려면 retarget_report 를 쓴다.

    Args:
        path: 비교할 스켈레톤 SOP 경로.
        reference: 기준이 되는 스켈레톤 SOP 경로. 보통 바인드 포즈.
        limit: 많이 움직인 조인트를 몇 개까지 보여줄지. 최대 100.
        mapping: {path 쪽 조인트: reference 쪽 조인트}. 생략하면 같은 이름끼리.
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
            f"{path} 와 {reference} 에 같은 이름의 조인트가 하나도 없습니다. "
            f"mapping 에 {{이쪽 조인트: 기준 조인트}} 를 주거나 list_joints 로 양쪽 이름을 "
            f"비교하세요."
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
