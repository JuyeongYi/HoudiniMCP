"""Shared helpers for the CHOP pack (node/track resolution, bulk sample reads, build, analysis). No tools here.

네 가지를 모아 뒀다.

1. **노드·트랙·파라미터 해석** — 경로를 받아 CHOP 과 트랙을 꺼낸다. 쿡을
   강제하고, 실패하면 노드 에러를 그대로 전한다.
2. **벌크 샘플 읽기** — `hou.Track.allSamples()` 한 번으로 튜플을 받아 numpy 로
   꽂는다. 실측으로 240샘플에 파이썬 루프의 1/360 이다. 지오메트리와 달리
   바이트 버퍼 경로(`*AsString` 류)는 CHOP 에 없으므로 `numpy.asarray` 가
   유일한 벌크 경로다.
3. **조립과 리포트** — CHOP 을 만들어 잇고, 쿡해서 채널 요약을 돌려준다.
4. **분석** — 이 팩의 존재 이유. 샘플 목록 대신 통계·튐·정지 구간·루프 판정·
   스파크라인을 낸다. 전부 numpy 한두 줄이다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import difflib
from typing import Any, Sequence

import hou
import numpy

SPARKLINE_POINTS = 48
"""스파크라인 기본 점 수. 모델이 읽을 수 있는 선에서 모양이 남는 크기."""

SPIKE_THRESHOLD = 6.0
"""튐 판정 기본 문턱. 인접 샘플 차이의 MAD 대비 몇 배까지 정상으로 볼지."""

LOOP_TOLERANCE = 0.01
"""루프 판정 기본 허용치. 값 범위 대비 비율이다."""

INTERPOLATIONS = ("constant", "linear", "cubic", "bezier", "ease")
"""키에 걸 보간. Houdini 는 보간을 `linear()` 같은 채널 식으로 표현한다.

transfer 와 bake 가 같이 쓴다. 한쪽에 두고 import 하면 모듈 격리가 깨진다 —
register_pack 이 모듈을 하나씩 따로 읽는 이유가 없어진다.
"""


# --------------------------------------------------------------------------
# 노드·트랙·파라미터 해석
# --------------------------------------------------------------------------


def require_node(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check the parent network first with list_children."
        )
    return node


def require_chop(path: str) -> hou.ChopNode:
    """CHOP 노드를 얻는다. 아니면 무엇을 주면 되는지 알려 주고 실패한다."""
    node = require_node(path)
    if not isinstance(node, hou.ChopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a CHOP. "
            f"Pass a CHOP path, e.g. /obj/motion/noise_shake. "
            f'If no CHOP network exists yet, create one first with create_node(node_type="chopnet").'
        )
    return node


def require_chop_parent(path: str) -> hou.Node:
    """CHOP 을 담을 수 있는 네트워크인지 확인한다."""
    node = require_node(path)
    if node.childTypeCategory() != hou.chopNodeTypeCategory():
        raise ValueError(
            f"Cannot create CHOPs inside {path} "
            f"(it is a {node.childTypeCategory().name()} network). "
            f'Create a CHOP network with create_node(node_type="chopnet") and pass its path.'
        )
    return node


def resolve_parm(ref: str) -> hou.Parm:
    """`/obj/box/tx` 또는 `/obj/box:tx` 형태의 참조를 파라미터로 푼다.

    CHOP 채널 이름이 `node:parm` 꼴을 쓰기 때문에 둘 다 받는다.
    """
    if not ref.startswith("/"):
        raise ValueError(
            f"A parameter reference must be an absolute path: {ref!r}. "
            f"Append the parameter name to the node path, e.g. /obj/box/tx."
        )
    candidate = ref.rsplit(":", 1)
    path = "/".join(candidate) if len(candidate) == 2 else ref

    parm = hou.parm(path)
    if parm is not None:
        return parm

    tuple_parm = hou.parmTuple(path)
    if tuple_parm is not None:
        components = ", ".join(p.path() for p in tuple_parm)
        raise ValueError(
            f"{ref!r} is a vector parameter. Pass a component path instead: {components}"
        )

    node_path, _, parm_name = path.rpartition("/")
    node = hou.node(node_path)
    if node is None:
        raise ValueError(
            f"Node {node_path!r} from {ref!r} was not found. "
            f"Check the node path first with find_nodes."
        )
    names = sorted(p.name() for p in node.parms())
    raise ValueError(
        f"{node_path} has no parameter {parm_name!r}. "
        f"Check with list_parms. Some existing ones: {', '.join(names[:12])}"
    )


def cooked_tracks(node: hou.ChopNode, output_index: int = 0) -> tuple[hou.Track, ...]:
    """CHOP 을 쿡해서 트랙을 꺼낸다.

    `tracks()` 는 기본으로 쿡하고, 쿡이 실패하면 예외를 던진다. 여기서 그것을
    노드 에러와 함께 다시 던져 모델이 무엇을 고쳐야 하는지 알게 한다.
    """
    try:
        return tuple(node.tracks(output_index))
    except hou.Error as exc:
        detail = " ".join(node.errors()) or str(exc)
        raise ValueError(
            f"{node.path()} ({node.type().name()}) failed to cook: {detail} "
            f"Fix the parameters and input connections, then call again."
        ) from exc


def pick_tracks(
    node: hou.ChopNode, channels: Sequence[str] | None, output_index: int = 0
) -> list[hou.Track]:
    """이름으로 트랙을 고른다. 생략하면 전부. 없는 이름은 있는 목록을 알려 준다."""
    tracks = cooked_tracks(node, output_index)
    if not tracks:
        raise ValueError(
            f"{node.path()} has no channels. Check that its input is connected "
            f"and that the scope parameter does not filter out every channel."
        )
    if channels is None:
        return list(tracks)

    by_name = {track.name(): track for track in tracks}
    picked = []
    for name in channels:
        track = by_name.get(name)
        if track is None:
            raise ValueError(
                f"{node.path()} has no channel {name!r}. "
                f"Available channels: {', '.join(by_name) or '(none)'}"
            )
        picked.append(track)
    return picked


def track_values(track: hou.Track) -> numpy.ndarray:
    """트랙의 모든 샘플을 numpy 배열로.

    `allSamples()` 는 파이썬 float 튜플을 준다 — 지오메트리의 `*AsString` 같은
    바이트 버퍼 경로가 CHOP 에는 없다. 그래도 C++ 호출 한 번이라 샘플마다
    `evalAtSample` 을 부르는 것보다 실측 360배 빠르다.
    """
    return numpy.asarray(track.allSamples(), dtype=numpy.float64)


def frame_axis(node: hou.ChopNode, count: int) -> tuple[float, float]:
    """샘플 인덱스를 프레임으로 옮기는 (시작 프레임, 간격).

    `samplesToFrame` 은 선형이므로 두 번만 불러 기울기를 얻는다. 샘플마다
    부르면 그것 자체가 파이썬 루프다.
    """
    start = float(node.samplesToFrame(0))
    if count < 2:
        return start, 1.0
    return start, float(node.samplesToFrame(1)) - start


def frame_of(index: float, start: float, step: float) -> float:
    """샘플 인덱스 하나를 프레임으로."""
    return round(float(start + index * step), 6)


def frames_of(indices: numpy.ndarray, start: float, step: float) -> list[float]:
    """샘플 인덱스 배열을 프레임 목록으로."""
    return [frame_of(index, start, step) for index in indices]


# --------------------------------------------------------------------------
# 조립과 리포트
# --------------------------------------------------------------------------


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Say in English what this node is for, "
            "concretely, e.g. 'Lag camera shake, 0.2s attack'."
        )


def set_comment(node: hou.Node, comment: str) -> None:
    """코멘트를 달고 네트워크 뷰에 보이게 한다."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def set_parms(node: hou.Node, parms: dict[str, Any]) -> None:
    """값이 None 인 것은 건너뛴다. 벡터는 parmTuple 로 건다."""
    for name, value in parms.items():
        if value is None:
            continue
        parm = node.parm(name)
        if parm is not None:
            parm.set(value)
            continue
        tuple_parm = node.parmTuple(name)
        if tuple_parm is None:
            names = sorted(p.name() for p in node.parms())
            close = difflib.get_close_matches(name, names, n=5)
            hint = f" Similar names: {', '.join(close)}." if close else ""
            raise ValueError(
                f"{node.type().name()} has no parameter {name!r}.{hint} "
                f"See the full list with list_parms."
            )
        tuple_parm.set(tuple(value))


def build(
    parent: hou.Node,
    node_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, Any] | None = None,
    inputs: Sequence[hou.ChopNode] = (),
) -> hou.ChopNode:
    """CHOP 네트워크 안에 노드를 만들어 잇는다.

    코멘트를 달고 네트워크 뷰에 보이게 하며, 디스플레이 플래그를 새 노드로
    옮긴다. 새 노드가 체인의 끝이 되기 때문이다. CHOP 에는 렌더 플래그가 없다.
    """
    require_comment(comment)
    try:
        node = parent.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} CHOP in {parent.path()}. "
            f"Check with list_node_types that it is a type in the CHOP category. ({exc})"
        ) from exc

    for index, upstream in enumerate(inputs):
        node.setInput(index, upstream)

    set_comment(node, comment)
    if parms:
        set_parms(node, parms)

    try:
        node.moveToGoodPosition()
    except hou.Error:
        # 배치는 결과에 영향이 없다. 실패해도 툴을 실패시키지 않는다.
        pass
    node.setDisplayFlag(True)
    return node


def channel_brief(node: hou.ChopNode, track: hou.Track) -> dict[str, Any]:
    """채널 한 줄 요약. 목록에 실을 만큼만 — 전체 분석은 channel_stats 다."""
    values = track_values(track)
    brief: dict[str, Any] = {"name": track.name(), "samples": int(values.size)}
    if values.size:
        finite = values[numpy.isfinite(values)]
        brief.update(
            {
                "first": float(values[0]),
                "last": float(values[-1]),
                "min": float(finite.min()) if finite.size else None,
                "max": float(finite.max()) if finite.size else None,
                "std": float(finite.std()) if finite.size else None,
            }
        )
        if finite.size != values.size:
            brief["non_finite"] = int(values.size - finite.size)
    return brief


def node_report(
    node: hou.ChopNode, extra: dict[str, Any] | None = None, output_index: int = 0
) -> dict[str, Any]:
    """만든 노드를 쿡해서 채널 요약과 함께 돌려준다.

    조작 툴이 `{"ok": true}` 대신 돌려주는 것이 이것이다. 모델이 필터가 실제로
    먹었는지 std 를 보고 알 수 있어야 한다.
    """
    tracks = cooked_tracks(node, output_index)
    count = tracks[0].numSamples() if tracks else 0
    start, step = frame_axis(node, count)
    return {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "sample_rate": float(node.sampleRate()),
        "samples": int(count),
        "frame_range": [start, round(start + max(count - 1, 0) * step, 6)],
        "channel_count": len(tracks),
        "channels": [channel_brief(node, track) for track in tracks],
        "warnings": list(node.warnings()),
        **(extra or {}),
    }


# --------------------------------------------------------------------------
# 분석 — 이 팩의 존재 이유
# --------------------------------------------------------------------------


def sparkline(values: numpy.ndarray, points: int = SPARKLINE_POINTS) -> list[float]:
    """등간격으로 추린 배열. 모양만 남기고 크기를 줄인다."""
    if values.size <= points:
        return [round(float(v), 6) for v in values]
    index = numpy.linspace(0, values.size - 1, points).round().astype(numpy.int64)
    return [round(float(v), 6) for v in values[index]]


def spike_indices(
    values: numpy.ndarray, threshold: float = SPIKE_THRESHOLD
) -> tuple[numpy.ndarray, numpy.ndarray]:
    """튄 샘플의 인덱스와 그 점수.

    인접 샘플 차이의 중앙값 절대편차(MAD)를 기준으로 본다. 평균·표준편차를
    쓰면 튐 자체가 기준을 끌어올려 스스로를 가려버린다. 상수에 가까운 채널은
    MAD 가 0 이 되므로 평균 편차로 떨어진다.

    기준에는 **바닥을 깔아야 한다.** 선형에 가까운 채널은 MAD 가 부동소수점
    오차 수준(1e-17)까지 내려가고, 그러면 아무 의미 없는 마지막 자리 오차가
    전부 튐으로 잡힌다 — 실측으로 확인한 오검출이다. 신호 크기의 1e-9 보다
    작은 변화는 수치적으로 의미가 없으므로 거기서 끊는다.

    차이 j 가 크면 샘플 j+1 에서 값이 뛴 것이다. 그래서 인덱스를 하나 민다.
    """
    if values.size < 3:
        return numpy.empty(0, dtype=numpy.int64), numpy.empty(0)

    diff = numpy.diff(values)
    deviation = numpy.abs(diff - numpy.median(diff))
    mad = 1.4826 * float(numpy.median(deviation))
    # MAD 가 정확히 0 이면(절반 이상이 같은 간격) 평균 편차로 떨어진다. 평균은
    # 튐 자체에 끌려 올라가므로 최후의 수단으로만 쓴다.
    floor = 1e-9 * max(float(numpy.abs(values).max()), 1.0)
    scale = max(mad if mad > 0.0 else float(deviation.mean()), floor)

    score = deviation / scale
    hits = numpy.flatnonzero(score > threshold)
    return hits + 1, score[hits]


def still_runs(
    values: numpy.ndarray, tolerance: float, min_length: int = 3
) -> list[tuple[int, int]]:
    """변화가 허용치 이하인 연속 구간의 (시작, 끝) 샘플 인덱스.

    `numpy.diff` 로 낸 불리언 배열의 경계만 찾는다. 파이썬으로 샘플을 훑지
    않는다.
    """
    if values.size < 2:
        return []
    flat = numpy.abs(numpy.diff(values)) <= tolerance
    if not flat.any():
        return []

    # 경계에 0 을 덧대면 상승/하강 엣지가 구간의 시작과 끝이 된다.
    padded = numpy.concatenate(([False], flat, [False]))
    edges = numpy.flatnonzero(padded[1:] != padded[:-1])
    runs = []
    for begin, end in zip(edges[0::2], edges[1::2]):
        # diff 인덱스 begin..end-1 이 평평하다 = 샘플 begin..end 가 같은 값이다.
        if end - begin + 1 >= min_length:
            runs.append((int(begin), int(end)))
    return runs


def loop_verdict(
    values: numpy.ndarray, tolerance: float = LOOP_TOLERANCE
) -> dict[str, Any]:
    """루프가 되는지 실제 값으로 판정한다.

    두 가지를 본다. 값이 제자리로 돌아오는가(위치 연속), 그리고 들어오는
    기울기와 나가는 기울기가 같은가(속도 연속). 값만 맞고 기울기가 다르면
    이어 붙인 자리에서 꺾여 보인다.

    허용치는 값 범위에 대한 비율이다. 진폭이 100 인 채널과 0.01 인 채널에
    같은 절대값을 들이대면 한쪽은 언제나 통과하고 한쪽은 언제나 실패한다.
    """
    if values.size < 3:
        return {
            "loops": False,
            "reason": "Fewer than 3 samples; cannot judge.",
        }

    finite = values[numpy.isfinite(values)]
    if finite.size != values.size:
        return {
            "loops": False,
            "reason": f"{values.size - finite.size} NaN/inf samples found. "
            f'Locate them with channel_stats(sections=["spikes"]).',
        }

    span = float(values.max() - values.min())
    scale = span if span > 0.0 else max(abs(float(values[0])), 1.0)

    value_gap = float(abs(values[-1] - values[0]))
    slope_in = float(values[1] - values[0])
    slope_out = float(values[-1] - values[-2])
    slope_gap = abs(slope_out - slope_in)

    value_ratio = value_gap / scale
    slope_ratio = slope_gap / scale
    value_ok = value_ratio <= tolerance
    slope_ok = slope_ratio <= tolerance

    reasons = []
    if not value_ok:
        reasons.append(
            f"Last value differs from the first by {value_gap:.6g} "
            f"({value_ratio * 100:.2f}% of the value range)"
        )
    if not slope_ok:
        reasons.append(
            f"Incoming slope {slope_in:.6g} and outgoing slope {slope_out:.6g} "
            f"differ ({slope_ratio * 100:.2f}% of the value range)"
        )

    return {
        "loops": value_ok and slope_ok,
        "value_continuous": value_ok,
        "slope_continuous": slope_ok,
        "first": float(values[0]),
        "last": float(values[-1]),
        "value_gap": value_gap,
        "value_gap_ratio": value_ratio,
        "slope_in": slope_in,
        "slope_out": slope_out,
        "slope_gap": slope_gap,
        "slope_gap_ratio": slope_ratio,
        "tolerance": tolerance,
        "reason": "; ".join(reasons)
        or "First and last samples are continuous in both value and slope.",
    }


def analyze(
    values: numpy.ndarray,
    start_frame: float,
    frame_step: float,
    *,
    spike_threshold: float = SPIKE_THRESHOLD,
    still_tolerance: float | None = None,
    still_min_frames: int = 3,
    loop_tolerance: float = LOOP_TOLERANCE,
    sparkline_points: int = SPARKLINE_POINTS,
) -> dict[str, Any]:
    """채널 하나의 전체 분석. 샘플 목록은 돌려주지 않는다."""
    count = int(values.size)
    result: dict[str, Any] = {"samples": count}
    if count == 0:
        result["reason"] = "No samples. Check the input and the frame range."
        return result

    finite_mask = numpy.isfinite(values)
    non_finite = int(count - int(finite_mask.sum()))
    result["non_finite"] = {
        "count": non_finite,
        "nan": int(numpy.isnan(values).sum()),
        "inf": int(numpy.isinf(values).sum()),
        "frames": frames_of(
            numpy.flatnonzero(~finite_mask)[:20], start_frame, frame_step
        ),
    }

    finite = values[finite_mask]
    if finite.size == 0:
        result["reason"] = "All samples are NaN/inf. Check the upstream nodes."
        return result

    # NaN 을 끼워 넣고 nanargmin 으로 찾으면 비유한 샘플을 건너뛴 위치가 나온다.
    safe = numpy.where(finite_mask, values, numpy.nan)
    quantiles = numpy.quantile(finite, [0.05, 0.5, 0.95])
    result["stats"] = {
        "min": float(finite.min()),
        "max": float(finite.max()),
        "mean": float(finite.mean()),
        "std": float(finite.std()),
        "range": float(finite.max() - finite.min()),
        "p05": float(quantiles[0]),
        "median": float(quantiles[1]),
        "p95": float(quantiles[2]),
        "min_frame": frame_of(int(numpy.nanargmin(safe)), start_frame, frame_step),
        "max_frame": frame_of(int(numpy.nanargmax(safe)), start_frame, frame_step),
    }
    result["first"] = float(values[0])
    result["last"] = float(values[-1])
    result["total_change"] = float(values[-1] - values[0])
    result["path_length"] = float(numpy.abs(numpy.diff(finite)).sum())

    hits, scores = spike_indices(values, spike_threshold)
    result["spikes"] = {
        "count": int(hits.size),
        "threshold": spike_threshold,
        "frames": frames_of(hits[:20], start_frame, frame_step),
        "values": [round(float(values[i]), 6) for i in hits[:20]],
        "jumps": [round(float(values[i] - values[i - 1]), 6) for i in hits[:20]],
        "scores": [round(float(s), 3) for s in scores[:20]],
    }

    span = float(finite.max() - finite.min())
    tolerance = (
        still_tolerance
        if still_tolerance is not None
        else max(span * 1e-4, 1e-12)
    )
    runs = still_runs(values, tolerance, max(int(still_min_frames), 2))
    still_samples = sum(end - begin + 1 for begin, end in runs)
    result["still"] = {
        "tolerance": tolerance,
        "range_count": len(runs),
        "sample_fraction": round(still_samples / count, 6),
        "ranges": [
            [
                frame_of(begin, start_frame, frame_step),
                frame_of(end, start_frame, frame_step),
            ]
            for begin, end in runs[:20]
        ],
    }

    result["loop"] = loop_verdict(values, loop_tolerance)
    result["sparkline"] = sparkline(values, sparkline_points)
    return result


# --------------------------------------------------------------------------
# ROP 출력 — export_channels 가 쓴다
# --------------------------------------------------------------------------
#
# `houdini_mcp_base.rop` 의 부분 복사다(결정 1 — 팩은 base 를 import 하지
# 않는다). 이 팩은 채널 ROP(chopoutput 파라미터) 하나만 포그라운드로 누르면
# 되므로 백그라운드 hython 실행(`launch`)은 옮기지 않았다.

FRAME_PARMS = ("f1", "f2", "f3")
"""ROP 의 프레임 범위 파라미터. 기본값이 $FSTART/$FEND 식이라 지우고 써야 한다."""


def ensure_rop(parent: str, node_type: str, name: str, comment: str) -> hou.RopNode:
    """이름이 같은 ROP 이 있으면 다시 쓰고, 없으면 만든다.

    같은 작업을 다시 구울 때마다 노드가 쌓이지 않게 한다. 남은 ROP 은 사람이
    버튼으로 같은 작업을 다시 돌릴 수 있는 기록이기도 하다.
    """
    network = hou.node(parent)
    if network is None:
        raise ValueError(f"No such network: {parent}")
    existing = network.node(name)
    if existing is not None:
        if existing.type().name() != node_type:
            raise ValueError(
                f"{existing.path()} is a {existing.type().name()}, not {node_type}, "
                f"so it cannot be reused. Pass a different name."
            )
        existing.setComment(comment)
        existing.setGenericFlag(hou.nodeFlag.DisplayComment, True)
        return existing
    rop = network.createNode(node_type, name)
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    try:
        rop.moveToGoodPosition()
    except hou.Error:
        pass
    return rop


def set_range(
    rop: hou.RopNode, start: float | None, end: float | None, step: float = 1.0
) -> dict[str, Any]:
    """프레임 범위를 건다. start 가 없으면 현재 프레임 하나만(trange 끔).

    `f1`/`f2`/`f3` 의 기본 식($FSTART/$FEND)을 먼저 지운다. 지우지 않으면
    값을 넣어도 식이 이긴다.
    """
    trange = rop.parm("trange")
    if start is None:
        if trange is not None:
            trange.set(0)
        return {"mode": "current_frame", "frame": hou.frame()}
    if end is None:
        end = start
    if end < start:
        raise ValueError(f"end ({end:g}) is before start ({start:g}).")
    if step <= 0:
        raise ValueError(f"step must be greater than 0: {step:g}")
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()  # 기본 식($FSTART 등)을 지운다. 안 지우면 값이 무시된다.
        parm.set(float(value))
    return {"mode": "range", "start": start, "end": end, "step": step}
