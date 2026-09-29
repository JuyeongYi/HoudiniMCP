"""MotionClip — 스켈레톤 애니메이션을 한 덩어리로 다룬다.

KineFX 애니메이션은 SOP 스켈레톤이 시간에 따라 바뀌는 것이다. 그것을 한 번에
들고 다니는 형식이 MotionClip 이다. 소유권은 이 팩이다(데이터가 SOP 스켈레톤이라서).
CHOP 채널 분석은 `houdini_mcp_chop` 이 맡는다.

실측(Houdini 22.0.368):

- `kinefx::motionclip` 의 출력은 **샘플마다 packed 프림 하나**다. 프림 어트리뷰트
  `time`(초)을 갖고, 안에 그 시점의 스켈레톤(P·name·transform)이 들어 있다.
  detail 에는 `clipinfo` 딕셔너리(range 초 단위, rate)가 붙는다.
- `framerange` 에는 `$FSTART`/`$FEND` 식이 걸려 있어 값만 넣으면 무시된다.
  식을 지우고 넣는다(`_output.set_values`).
- 범위를 주지 않으면 재생 범위 전체(기본 1~240)를 샘플링한다.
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
"""motionclip_info 가 읽는 샘플 수 상한. 넘으면 고르게 솎아 읽는다."""

MOVE_EPSILON = 1e-4


def _clip_samples(geo: hou.Geometry, path: str) -> tuple[list[hou.Prim], numpy.ndarray]:
    """MotionClip 의 packed 프림과 시간 배열. MotionClip 이 아니면 알려 주고 실패한다."""
    if geo.findPrimAttrib("time") is None or geo.findGlobalAttrib(CLIPINFO_ATTRIB) is None:
        hint = (
            "스켈레톤이라면 skeleton_to_motionclip 으로 먼저 MotionClip 을 만드세요."
            if geo.findPointAttrib(NAME_ATTRIB) is not None
            else "kinefx::motionclip 노드의 출력을 주세요."
        )
        raise ValueError(
            f"{path} 는 MotionClip 이 아닙니다(프림 어트리뷰트 time 이나 detail clipinfo 가 "
            f"없습니다). {hint}"
        )
    prims = [p for p in geo.prims() if isinstance(p, hou.PackedPrim)]
    if not prims:
        raise ValueError(f"{path} 의 MotionClip 에 샘플(packed 프림)이 없습니다.")
    times = numpy.array([float(p.attribValue("time")) for p in prims])
    order = numpy.argsort(times)
    return [prims[i] for i in order], times[order]


def summarize_clip(path: str, limit: int = 10) -> dict[str, Any]:
    """MotionClip 을 읽어 샘플·범위·조인트별 움직임을 요약한다."""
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
                f"{path} 의 샘플마다 조인트 수가 다릅니다({skeleton.count} vs "
                f"{sample.pointCount()}). MotionClip 의 Use First Frame for Topology 를 켜세요."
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
    """MotionClip 을 요약한다 — 샘플 수, 프레임 범위, 루트 이동, 가장 많이 움직이는 조인트.

    샘플을 하나씩 보내지 않는다. 클립이 몇 프레임이고, 어느 조인트가 얼마나
    움직이며(첫 샘플 기준 최대 이동·회전), 루트가 얼마나 이동하는지를 준다.
    움직이지 않는 조인트 수로 애니메이션이 제대로 들어왔는지 바로 알 수 있다.

    Args:
        path: kinefx::motionclip 처럼 MotionClip 을 내는 SOP 경로.
            스켈레톤을 주면 skeleton_to_motionclip 을 먼저 쓰라고 알려 준다.
        limit: 가장 많이 움직이는 조인트를 몇 개까지 보여줄지. 최대 50.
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
    """애니메이션 스켈레톤을 MotionClip 으로 굽는다(kinefx::motionclip) 그리고 요약한다.

    MotionClip 은 애니메이션 전체를 지오메트리 한 덩어리로 들고 다닌다. 블렌드·
    시퀀스·리타임 같은 KineFX 모션 노드의 입력이 된다.

    범위를 주지 않으면 입력의 clipinfo(FBX 로 들여온 애니메이션에 붙는다) 범위를
    쓴다. 둘 다 없으면 재생 범위 전체를 쿡하지 않고 범위를 달라고 되묻는다.

    Args:
        path: 애니메이션 스켈레톤 SOP 경로. 예: import_character 의 <name>_animated_pose.
        comment: 이 클립이 무엇인지 영어로. 예: Walk cycle clip for retarget
        frame_range: [start, end] 또는 [start, end, step]. step 이 1 이 아니면 샘플
            레이트를 씬 fps / step 으로 건다.
        name: 노드 이름. 생략하면 Houdini 가 정한다. 역할이 드러나게 짓는다.
        display: True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는
            노드를 바꾸지 않는다.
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
                f"frame_range 가 없고 {path} 에 clipinfo 도 없습니다. 재생 범위 전체"
                f"({hou.playbar.frameRange()[0]:g}~{hou.playbar.frameRange()[1]:g})를 쿡하지 "
                f"않고 멈춥니다. [start, end] 를 주세요."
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
