"""FBX 캐릭터를 들여오고 내보낸다.

리깅·리타깃 작업 대부분은 FBX 캐릭터에서 시작해 FBX 캐릭터로 끝난다. File SOP 으로
.fbx 를 읽으면 스켈레톤과 캡처가 빠진 메시만 나오므로, KineFX 전용 노드를 쓴다.

실측(Houdini 22.0.368)으로 확인한 것:

- `kinefx::fbxcharacterimport` 는 출력이 셋이다 — 0 Rest Geometry(boneCapture 를
  가진 스킨), 1 Capture Pose(바인드 포즈 스켈레톤), 2 Animated Pose.
- **애니메이션만 든 FBX** 는 0·1 번 출력이 비고(노드 에러: "No shapes have been
  imported") 2번만 나온다. 에러로 끝내지 않고 무엇이 비었는지 알려 준다.
- Animated Pose 에는 `clipinfo` detail 딕셔너리가 붙는다. range 는 초 단위다.
- 이 스켈레톤들에는 `parent_idx` 가 없다. 계층은 폴리라인에서 읽는다.
- `kinefx::rop_fbxcharacteroutput`(SOP ROP)은 입력이 셋(스킨, 캡처 포즈, 애니
  포즈)이고, `f1`/`f2` 에 `$FSTART`/`$FEND` 식이 걸려 있다. `cliprangemode` 메뉴는
  useattrib / off(현재 프레임) / normal(범위) / on(범위만, 엄격)이다.
- Apprentice 라이선스는 FBX 내보내기를 막는다("FBX export is not supported in
  Houdini Apprentice"). 그 에러를 그대로 전한다.

디스크 출력은 ROP 으로만 한다(`CLAUDE.md`). ROP 은 이름과 코멘트를 달아 씬에 남긴다.
"""

from __future__ import annotations

import re
from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool, undoable

from . import _output
from ._common import (
    BONE_CAPTURE,
    bbox_dict,
    build,
    clip_info,
    node_brief,
    orthonormal,
    read_capture,
    read_skeleton,
    require_comment,
    require_sop,
    same_parent_hint,
    set_comment,
    weight_summary,
)

IMPORTER = "kinefx::fbxcharacterimport"
EXPORTER = "kinefx::rop_fbxcharacteroutput"

OUTPUT_ROLES = (
    (0, "rest_geometry", "rest geometry"),
    (1, "capture_pose", "capture pose"),
    (2, "animated_pose", "animated pose"),
)
"""fbxcharacterimport 의 출력 번호와 역할. 역할 이름이 만드는 null 의 이름 끝이 된다."""

MAX_NAMES = 20
MOVE_EPSILON = 1e-4


def _node_name(text: str) -> str:
    """파일 이름을 노드 이름으로 쓸 수 있게 다듬는다."""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", text).strip("_") or "character"
    return cleaned if not cleaned[0].isdigit() else f"char_{cleaned}"


def _require_file(raw: str, what: str) -> str:
    _output.require_resolved(raw, what)
    path = _output.expand(raw)
    if not path.is_file():
        siblings = []
        if path.parent.is_dir():
            siblings = sorted(p.name for p in path.parent.glob("*.fbx"))[:10]
        hint = f" 같은 폴더의 .fbx: {', '.join(siblings)}" if siblings else ""
        raise ValueError(
            f"{what} 파일이 없습니다: {raw} (풀린 경로 {path.as_posix()}).{hint} "
            f"경로를 확인해 다시 부르세요."
        )
    return _output.to_parm(raw)


def _sop_container(parent: str, base: str, comment: str) -> hou.Node:
    """SOP 을 만들 네트워크를 얻는다. /obj 같은 오브젝트 네트워크면 geo 를 하나 만든다."""
    network = hou.node(parent)
    if network is None:
        raise ValueError(
            f"그런 네트워크가 없습니다: {parent}. /obj 나 /obj 아래 geo 노드 경로를 주세요."
        )
    category = network.childTypeCategory()
    if category == hou.sopNodeTypeCategory():
        return network
    if category == hou.objNodeTypeCategory():
        container = network.createNode("geo", node_name=base)
        set_comment(container, comment)
        try:
            container.moveToGoodPosition()
        except hou.Error:
            pass
        return container
    raise ValueError(
        f"{parent} 는 {category.name() if category else '자식이 없는'} 네트워크입니다. "
        f"/obj 나 /obj 아래 geo 노드 경로를 주세요."
    )


@tool()
@undoable("Import FBX character")
def import_character(
    fbx_file: str,
    comment: str,
    parent: str = "/obj",
    name: str | None = None,
    animation_file: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """FBX 캐릭터(스킨 + 스켈레톤 + 애니메이션)를 KineFX 로 들여오고 세 출력을 검증한다.

    `kinefx::fbxcharacterimport` 를 놓고, 세 출력마다 역할이 드러나는 null 을 달아
    다른 툴이 경로 하나로 받을 수 있게 한다:

        <name>_rest_geometry   boneCapture 를 가진 스킨 메시
        <name>_capture_pose    바인드 포즈 스켈레톤
        <name>_animated_pose   애니메이션 스켈레톤 (clipinfo 로 범위를 안다)

    노드만 놓고 끝내지 않는다. 스킨 웨이트 요약, 조인트 수, 두 스켈레톤의 이름이
    맞는지, 애니메이션 프레임 범위와 실제로 움직이는 조인트 수를 돌려준다.
    애니메이션만 든 FBX 면 비어 있는 출력을 알려 주고 animated_pose 만 만든다.

    다음 단계: validate_rig(skeleton=capture_pose, skin=rest_geometry),
    deform_skin, retarget_skeleton, skeleton_to_motionclip.

    Args:
        fbx_file: 들여올 .fbx 경로. $HIP 같은 Houdini 변수를 써도 된다.
        comment: 이 캐릭터가 무엇인지 영어로. 예: Hero character from rigging dept
        parent: 만들 곳. /obj 면 geo 노드를 새로 만들고, geo 노드 경로면 그 안에 만든다.
        name: 노드 이름 앞머리. 생략하면 파일 이름에서 딴다. 역할이 드러나게 짓는다.
        animation_file: 애니메이션을 다른 .fbx 에서 가져올 때 그 경로. 생략하면
            fbx_file 의 애니메이션을 쓴다.
        display: True 면 표시·렌더 플래그를 rest 출력 널로 옮긴다. 기본 False - 지금 보이는
            노드를 바꾸지 않는다. parent 가 /obj 라 새 geo 를 만들 때는 그 안에 보던 노드가
            없으므로 늘 표시한다.
    """
    require_comment(comment)
    raw = _require_file(fbx_file, "FBX")
    anim_raw = _require_file(animation_file, "애니메이션 FBX") if animation_file else None
    base = _node_name(name or _output.expand(raw).stem)

    # /obj 를 주면 _sop_container 가 새 geo 를 만든다 - 그 안에는 사용자가 보던 노드가 없다.
    parent_node = hou.node(parent)
    fresh_container = (
        parent_node is not None and parent_node.childTypeCategory() == hou.objNodeTypeCategory()
    )
    network = _sop_container(parent, base, comment)
    importer = network.createNode(IMPORTER, node_name=f"{base}_import")
    set_comment(importer, comment)
    importer.parm("fbxfile").set(raw)
    if anim_raw:
        importer.parm("animfbxfile").set(anim_raw)
    try:
        importer.moveToGoodPosition()
    except hou.Error:
        pass
    try:
        importer.cook(force=True)
    except hou.Error:
        # 애니메이션만 든 파일은 0·1 번 출력 때문에 노드가 에러를 낸다. 출력별로 본다.
        pass

    present = {
        index: geo
        for index, _, _ in OUTPUT_ROLES
        if (geo := importer.geometry(index)) is not None and geo.pointCount()
    }
    if not present:
        raise ValueError(
            f"{raw} 에서 아무것도 읽지 못했습니다: {' '.join(importer.errors()) or '(에러 없음)'} "
            f"FBX 가 캐릭터(스킨·스켈레톤·애니메이션)를 담고 있는지 확인하세요."
        )

    display_index = 0 if 0 in present else min(present)
    nulls: dict[str, hou.SopNode] = {}
    for index, role, label in OUTPUT_ROLES:
        if index not in present:
            continue
        nulls[role] = build(
            importer,
            "null",
            f"{comment.strip()} ({label})",
            name=f"{base}_{role}",
            source_output=index,
            display=(display or fresh_container) and index == display_index,
        )

    report: dict[str, Any] = {
        "importer": node_brief(importer),
        "file": raw,
        "outputs": {role: node.path() for role, node in nulls.items()},
        "missing_outputs": [role for i, role, _ in OUTPUT_ROLES if i not in present],
        "importer_errors": list(importer.errors()),
    }
    issues: list[str] = []

    capture_skeleton = None
    if 1 in present:
        capture_skeleton = read_skeleton(present[1], nulls["capture_pose"].path())
        report["capture_pose"] = _skeleton_brief(capture_skeleton)
        if capture_skeleton.transforms is None:
            issues.append("capture_pose 에 transform 이 없습니다. kinefx::rigdoctor 로 초기화하세요.")

    if 0 in present:
        report["rest_geometry"] = _rest_brief(present[0], nulls["rest_geometry"].path(), issues)

    if 2 in present:
        report["animated_pose"] = _animation_brief(
            nulls["animated_pose"], present[2], capture_skeleton, issues
        )

    if report["missing_outputs"]:
        issues.append(
            f"비어 있는 출력: {', '.join(report['missing_outputs'])}. 애니메이션만 든 FBX 면 "
            f"정상입니다. 스킨이 필요하면 캐릭터 FBX 를 fbx_file 로, 이 파일을 "
            f"animation_file 로 주세요."
        )
    report["issues"] = issues
    return report


def _skeleton_brief(skeleton: Any) -> dict[str, Any]:
    return {
        "joints": skeleton.count,
        "roots": [skeleton.names[i] for i in skeleton.roots()][:MAX_NAMES],
        "max_depth": int(skeleton.depths().max()) if skeleton.count else 0,
        "has_transform": skeleton.transforms is not None,
        "hierarchy_source": skeleton.parent_source,
    }


def _rest_brief(geo: hou.Geometry, path: str, issues: list[str]) -> dict[str, Any]:
    brief: dict[str, Any] = {
        "points": int(geo.pointCount()),
        "prims": int(geo.primCount()),
        "bbox": bbox_dict(geo.boundingBox()),
        "skinned": geo.findPointAttrib(BONE_CAPTURE) is not None,
    }
    if brief["skinned"]:
        capture = read_capture(geo, path)
        brief["captured_joints"] = len(capture.joints)
        brief["weights"] = weight_summary(capture)
        if brief["weights"].get("unweighted_points"):
            issues.append(
                f"웨이트가 없는 점이 {brief['weights']['unweighted_points']}개 있습니다. "
                f"fix_weights 로 고치거나 validate_rig 로 자세히 보세요."
            )
    else:
        issues.append("rest_geometry 에 boneCapture 가 없습니다. 스킨되지 않은 메시입니다.")
    return brief


def _animation_brief(
    node: hou.SopNode, geo: hou.Geometry, capture: Any, issues: list[str]
) -> dict[str, Any]:
    skeleton = read_skeleton(geo, node.path())
    info = clip_info(geo)
    brief: dict[str, Any] = {**_skeleton_brief(skeleton), "clip": info}

    if capture is not None:
        mine, theirs = set(skeleton.names), set(capture.names)
        only_capture = sorted(theirs - mine)
        only_anim = sorted(mine - theirs)
        brief["only_in_capture_pose"] = only_capture[:MAX_NAMES]
        brief["only_in_animated_pose"] = only_anim[:MAX_NAMES]
        if only_capture:
            issues.append(
                f"capture_pose 의 조인트 {len(only_capture)}개가 animated_pose 에 없습니다. "
                f"디폼할 때 그 조인트는 바인드 포즈에 머뭅니다."
            )

    frames = info.get("frame_range") if info else None
    if frames and frames[1] > frames[0]:
        brief["animated_joints"] = _moving_joints(node, frames[0], (frames[0] + frames[1]) / 2)
    else:
        brief["animated_joints"] = 0
        issues.append("animated_pose 에 애니메이션 범위(clipinfo)가 없거나 한 프레임입니다.")
    return brief


def _moving_joints(node: hou.SopNode, first: float, second: float) -> int:
    """두 프레임 사이에 위치나 회전이 바뀐 조인트 수."""
    one = read_skeleton(node.geometryAtFrame(first), node.path())
    two = read_skeleton(node.geometryAtFrame(second), node.path())
    if one.count != two.count:
        return two.count
    moved = numpy.linalg.norm(two.positions - one.positions, axis=1) > MOVE_EPSILON
    if one.transforms is not None and two.transforms is not None:
        delta = numpy.abs(orthonormal(two.transforms) - orthonormal(one.transforms))
        moved |= delta.reshape(one.count, -1).max(axis=1) > MOVE_EPSILON
    return int(moved.sum())


# --------------------------------------------------------------------------
# 내보내기
# --------------------------------------------------------------------------


def _sources(
    path: str, capture_pose: str | None, animated_pose: str | None
) -> tuple[tuple[hou.SopNode, int], tuple[hou.SopNode, int], tuple[hou.SopNode, int], bool]:
    """스킨·캡처 포즈·애니 포즈 입력을 정한다. 마지막 값은 애니메이션이 있는지."""
    node = require_sop(path)
    if capture_pose is None:
        if node.type().maxNumOutputs() >= 3:
            # fbxcharacterimport, characterio 처럼 캐릭터 세 출력을 한 노드가 낸다.
            return (node, 0), (node, 1), (node, 2), True
        raise ValueError(
            f"{path} 는 출력이 하나인 노드입니다. capture_pose 에 바인드 포즈 스켈레톤을 "
            f"주세요(import_character 의 <name>_capture_pose). 애니메이션이 있으면 "
            f"animated_pose 도 주세요."
        )
    capture = require_sop(capture_pose)
    same_parent_hint(node, capture)
    if animated_pose is None:
        return (node, 0), (capture, 0), (capture, 0), False
    animated = require_sop(animated_pose)
    same_parent_hint(node, animated)
    return (node, 0), (capture, 0), (animated, 0), True


def _ensure_exporter(parent: hou.Node, name: str, comment: str) -> tuple[hou.SopNode, bool]:
    """이름이 같은 ROP 이 있으면 다시 쓰고, 없으면 만든다."""
    existing = parent.node(name)
    if existing is not None:
        if existing.type().name() != EXPORTER:
            raise ValueError(
                f"{existing.path()} 는 {existing.type().name()} 라 다시 쓸 수 없습니다. "
                f"name 을 다른 것으로 주세요."
            )
        set_comment(existing, comment)
        return existing, True
    rop = parent.createNode(EXPORTER, node_name=name)
    set_comment(rop, comment)
    try:
        rop.moveToGoodPosition()
    except hou.Error:
        pass
    return rop, False


@tool()
@undoable("Export FBX character")
def export_character_fbx(
    path: str,
    file: str,
    comment: str,
    frame_range: Sequence[float] | None = None,
    capture_pose: str | None = None,
    animated_pose: str | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """캐릭터(스킨 + 스켈레톤 + 애니메이션)를 FBX 로 내보낸다. ROP FBX Character Output 을 쓴다.

    `kinefx::rop_fbxcharacteroutput` 을 캐릭터 옆에 만들거나(같은 이름이 있으면 다시
    쓴다) 범위를 걸고 실행한다. ROP 은 씬에 남으므로 나중에 같은 출력을 버튼으로 다시
    돌릴 수 있다. 파일이 실제로 생겼는지 디스크에서 확인해 돌려준다.

    애니메이션을 내보낼 때는 frame_range 를 준다. 주지 않았는데 ROP 범위에
    $FSTART/$FEND 식이 걸려 있으면 전체 범위를 돌리지 않고 되묻는다 — 긴 범위를
    포그라운드로 돌면 Houdini 가 멈춘다. 1~2 프레임으로 먼저 시험하세요. 범위는
    import_character 나 motionclip_info 의 clip.frame_range 에서 얻는다.

    Args:
        path: 스킨 메시 SOP(boneCapture 를 가진 것). 또는 출력이 셋인 캐릭터 노드
            (fbxcharacterimport 등) — 그러면 capture_pose/animated_pose 없이 세 출력을 잇는다.
        file: 쓸 .fbx 경로. $HIP/export/hero.fbx 처럼.
        comment: 이 내보내기가 무엇인지 영어로. 예: Export retargeted walk for game
        frame_range: [start, end] 또는 [start, end, step]. 정적 캐릭터면 생략한다.
        capture_pose: 바인드 포즈 스켈레톤 SOP. path 가 출력 하나짜리면 필수.
        animated_pose: 애니메이션 스켈레톤 SOP. 생략하면 바인드 포즈 한 장을 내보낸다.
        name: ROP 노드 이름. 생략하면 fbx_character_out. 같은 이름이 있으면 다시 쓴다.
    """
    require_comment(comment)
    if _output.expand(file).suffix.lower() != ".fbx":
        raise ValueError(f"file 은 .fbx 로 끝나야 합니다: {file}")
    _output.require_resolved(file, "FBX")
    rest, capture, animated, is_animated = _sources(path, capture_pose, animated_pose)

    frames = _output.parse_range(frame_range)
    anim_geo = animated[0].geometry(animated[1])
    clip = clip_info(anim_geo)

    rop, reused = _ensure_exporter(rest[0].parent(), name or "fbx_character_out", comment)
    for index, (node, output) in enumerate((rest, capture, animated)):
        rop.setInput(index, node, output)
    raw = _output.to_parm(file)
    rop.parm("outputfilepath").set(raw)
    rop.parm("mkpath").set(1)

    if frames is not None:
        rop.parm("cliprangemode").set("normal")
        range_report: dict[str, Any] = _output.set_range(rop, frames)
    elif not is_animated:
        rop.parm("cliprangemode").set("off")
        range_report = {"mode": "current_frame", "frame": hou.frame()}
    elif _output.has_frame_expressions(rop):
        hint = f" 이 애니메이션의 clipinfo 범위는 {clip['frame_range']} 입니다." if clip and "frame_range" in clip else ""
        raise ValueError(
            f"frame_range 가 없습니다. {rop.path()} 의 범위는 $FSTART/$FEND 식이라 씬 전체를 "
            f"포그라운드로 돌게 됩니다.{hint} [start, end] 를 주세요 — 먼저 1~2 프레임으로 "
            f"시험하세요. (ROP 은 만들어 두었습니다.)"
        )
    else:
        rop.parm("cliprangemode").set("normal")
        range_report = {
            "start": rop.parm("f1").eval(),
            "end": rop.parm("f2").eval(),
            "step": rop.parm("f3").eval(),
            "note": "ROP 에 이미 걸린 값을 썼습니다.",
        }

    try:
        rop.render()
    except hou.Error as exc:
        detail = " ".join(rop.errors()) or str(exc)
        advice = (
            "Apprentice 라이선스는 FBX 내보내기를 막습니다. Indie 이상에서 같은 ROP 을 "
            "다시 실행하세요."
            if "Apprentice" in detail
            else "입력 연결(스킨·캡처 포즈·애니 포즈)과 경로를 확인하세요."
        )
        raise ValueError(
            f"{rop.path()} 가 FBX 를 쓰지 못했습니다: {detail} {advice} "
            f"(ROP 은 씬에 남겨 두었습니다.)"
        ) from exc

    written = _output.file_report(raw)
    capture_geo = capture[0].geometry(capture[1])
    return {
        **node_brief(rop),
        "reused": reused,
        "inputs": {
            "rest_geometry": f"{rest[0].path()}[{rest[1]}]",
            "capture_pose": f"{capture[0].path()}[{capture[1]}]",
            "animated_pose": f"{animated[0].path()}[{animated[1]}]",
        },
        "range": range_report,
        "clip": clip,
        "joints": read_skeleton(capture_geo, capture[0].path()).count if capture_geo else 0,
        "output": written,
        "errors": list(rop.errors()),
        "verify": "import_character 로 다시 읽어 조인트 수와 프레임 범위를 확인할 수 있습니다.",
    }
