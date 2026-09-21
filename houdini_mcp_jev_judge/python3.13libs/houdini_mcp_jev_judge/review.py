"""결과물을 해석하는 툴 - 수치는 우리가 재고, 의도인지 문제인지는 물어본다.

고정 문턱값이 틀리는 자리를 맡는다. `image_info` 는 평균이 0.02 면 "거의 검다"
라고 하지만, 밤 장면은 원래 그렇다. `image_sequence_report` 는 이웃 대비 2배면
깜빡임이라고 하지만, 폭발 프레임은 원래 튄다. 그 판정에는 **샷의 의도**가
필요하고, 그것은 수치에 없다.

여기 툴은 사실을 새로 만들지 않는다. `image_info` / `image_sequence_report` 가
이미 낸 수치를 그대로 받아 판정만 한다. 그래서 렌더 팩을 import 하지 않는다.
"""

from __future__ import annotations

from typing import Any

from houdini_mcp import AFFINITY_ANY, tool

from . import ask

MAX_FLICKER_QUESTIONS = 16
"""한 번에 물어볼 의심 프레임 수. 질문은 병렬이라 늘려도 느려지지 않지만 토큰은 든다."""

VERDICTS = {
    "looks_intended": (
        "The statistics match what the described shot should look like. "
        "A dark night shot with low means, or a bright emissive shot with high maxima, belongs here."
    ),
    "too_dark": (
        "The image is darker than the described shot intends: the subject would be hard to read. "
        "Not for shots that are meant to be dark or silhouetted."
    ),
    "blown_out": (
        "Highlights are clipped or values are so high that detail is lost, beyond what the shot intends."
    ),
    "empty_frame": (
        "Nothing was rendered: colour channels are flat at one value, or alpha is empty, "
        "so the camera saw no geometry."
    ),
    "corrupt": (
        "The pixels are broken rather than merely wrong: NaN or infinite values are present."
    ),
}


@tool(affinity=AFFINITY_ANY)
def judge_render(stats: dict[str, Any], intent: str, model: str | None = None) -> dict[str, Any]:
    """렌더 결과 통계가 의도한 그림인지 판정한다. 고정 문턱값 대신 샷 의도로 가른다.

    `image_info` 가 돌려준 것을 그대로 `stats` 에 넣고, 이 샷이 어떤 그림이어야
    하는지를 `intent` 에 적는다. 돌아오는 것은 선택지 하나와 선택지별 확률,
    그리고 신뢰도다. 신뢰도가 낮으면 그대로 쓰지 말고 눈으로 본다.

    수치는 이 툴이 만들지 않는다. 사실은 `image_info`, 판단만 여기서 한다.

    Args:
        stats: `image_info` 의 응답(또는 같은 모양의 dict). 채널별 min/max/평균,
            NaN·Inf 개수, 해상도가 들어 있으면 된다.
        intent: 이 샷이 어떤 그림이어야 하는지. 영어로 쓴다.
            예: "Night shot of a castle lit only by moonlight; the silhouette should read."
        model: 쓸 모델 이름. 생략하면 SDK 기본값.
    """
    if not isinstance(stats, dict) or not stats:
        raise ValueError(
            "stats 가 비어 있습니다. image_info 의 응답을 그대로 넣으세요."
        )
    if not intent or not intent.strip():
        raise ValueError(
            "intent 가 비어 있습니다. 이 샷이 어떤 그림이어야 하는지 영어로 한 줄 적어 주세요. "
            '예: "Night shot lit only by moonlight; the silhouette should read."'
        )

    sdk = ask.require_client()
    state = {"shot_intent": intent.strip(), "image_statistics": stats}
    questions = {
        "verdict": sdk.Choice(
            instructions=(
                "Judge the rendered frame described by `image_statistics` against `shot_intent`. "
                "Decide what the statistics say about the frame, not whether the shot idea is good."
            ),
            criteria=VERDICTS,
        ),
        # verdict 와 겹치지 않게, 의도와 무관한 기술적 결함만 따로 묻는다.
        "defect": sdk.Noul(
            instructions=(
                "Do `image_statistics` show a technical defect that makes the frame unusable "
                "no matter what the shot intends: NaN or infinite pixels, an empty alpha channel, "
                "or a single flat colour across the whole frame?"
            ),
        ),
    }
    result = ask.ask(state, questions, model=model)
    verdict = result["answers"].get("verdict", {})
    confidence = verdict.get("confidence")
    return {
        "verdict": verdict.get("choice"),
        "confidence": confidence,
        "action": ask.action_for(confidence),
        "probabilities": verdict.get("probabilities"),
        "defect_probability": result["answers"].get("defect", {}).get("noul"),
        "intent": intent.strip(),
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            "action 은 신뢰도 구간에서 나온 제안입니다. act 면 그대로 쓰고, review 면 "
            "image_preview 로 눈으로 보고, ask 면 판단 근거가 부족한 것입니다. "
            "defect_probability 는 의도와 무관한 기술적 결함(NaN·빈 알파·단색)의 확률입니다."
        ),
    }


@tool(affinity=AFFINITY_ANY)
def judge_flicker(
    frames: list[dict[str, Any]],
    suspects: list[float],
    intent: str,
    model: str | None = None,
) -> dict[str, Any]:
    """밝기가 튄 프레임이 깜빡임인지, 샷에서 의도한 변화인지 프레임마다 판정한다.

    `image_sequence_report` 가 잡은 의심 프레임을 그대로 `suspects` 에 넣는다.
    폭발·페이드·조명 컷은 정상적으로 밝기가 튀므로, 비율만으로는 갈리지 않는다.

    의심 프레임마다 질문 하나를 만들어 한 번에 보낸다. 질문끼리는 서로를 보지
    못하고 같은 수열을 본다.

    Args:
        frames: 프레임별 밝기. [{"frame": 12, "mean": 0.31}, ...] 모양이면 된다.
            `image_sequence_report` 의 frames 를 그대로 넣어도 된다.
        suspects: 판정할 프레임 번호들. 최대 16개.
        intent: 이 구간에서 무엇이 일어나야 하는지. 영어로.
            예: "The castle explodes at frame 24; dust rises afterwards."
        model: 쓸 모델 이름. 생략하면 SDK 기본값.
    """
    if not frames:
        raise ValueError("frames 가 비어 있습니다. image_sequence_report 의 결과를 넣으세요.")
    if not suspects:
        raise ValueError(
            "suspects 가 비어 있습니다. 판정할 프레임 번호를 주세요. "
            "image_sequence_report 의 flicker 목록을 그대로 쓰면 됩니다."
        )
    if len(suspects) > MAX_FLICKER_QUESTIONS:
        raise ValueError(
            f"프레임이 {len(suspects)}개입니다. 한 번에 {MAX_FLICKER_QUESTIONS}개까지 "
            f"물어봅니다. 나눠서 부르세요."
        )
    if not intent or not intent.strip():
        raise ValueError(
            "intent 가 비어 있습니다. 이 구간에서 무엇이 일어나야 하는지 영어로 적어 주세요."
        )

    sdk = ask.require_client()
    state = {"shot_intent": intent.strip(), "frame_brightness": frames}
    questions = {
        f"frame_{frame:g}": sdk.Noul(
            instructions=(
                f"In `frame_brightness`, the frame numbered {frame:g} differs in brightness from its "
                f"neighbours. Given `shot_intent`, is that change an unintended flicker or render "
                f"artifact, rather than a change the shot calls for?"
            ),
        )
        for frame in suspects
    }
    result = ask.ask(state, questions, model=model)
    verdicts = []
    for frame in suspects:
        probability = result["answers"].get(f"frame_{frame:g}", {}).get("noul")
        verdicts.append(
            {
                "frame": frame,
                "unintended_probability": probability,
                # Noul 은 신뢰도를 주지 않는다. 0.5 부근은 "반반"이라는 뜻이다.
                "reading": (
                    "unintended"
                    if probability is not None and probability >= 0.7
                    else "intended"
                    if probability is not None and probability <= 0.3
                    else "unclear"
                ),
            }
        )
    return {
        "frames_judged": len(verdicts),
        "verdicts": verdicts,
        "unintended": [v["frame"] for v in verdicts if v["reading"] == "unintended"],
        "unclear": [v["frame"] for v in verdicts if v["reading"] == "unclear"],
        "intent": intent.strip(),
        "model": result["model"],
        "usage": result["usage"],
    }
