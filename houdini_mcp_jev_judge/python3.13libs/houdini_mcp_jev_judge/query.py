"""TypeSafe(System One) 의 세 가지 답을 그대로 툴 셋으로 연다.

입력도 출력도 구조가 정해져 있으므로 쓰임마다 툴을 둘 필요가 없다. 전에는
`judge_render`, `judge_flicker` 처럼 쓰임별 툴을 뒀는데 코드가 하는 일은 질문
문구를 짜는 것뿐이었고, 그것은 그 자리의 맥락을 아는 부르는 쪽이 더 잘한다.

    ask_noul    예/아니오. 답은 "예"의 확률이다. 신뢰도는 없다
    ask_choice  정해진 선택지 중 하나. 선택지별 확률과 신뢰도가 온다
    ask_score   순서가 있는 단계 위의 위치. 단계별 확률과 신뢰도가 온다

셋 다 질문을 **여러 개 받는다.** 한 요청에 실려 같은 `state` 에 대해 병렬로
평가되고, 질문끼리는 서로의 답을 보지 못한다. state 를 한 번만 보내므로 묶는
편이 싸다 - 깜빡임 질문 5개를 묶으면 0.53초에 입력 2,145 토큰, 낱개로 5번
부르면 2.79초에 9,109 토큰이었다(실측).

한 번에 묶는 질문은 기준을 공유한다 - `ask_choice` 는 같은 선택지로, `ask_score`
는 같은 단계로 여러 대상을 본다. 문서의 순위 매기기 패턴이 이 모양이다(같은
기준으로 잰 값이라야 서로 비교된다). 기준이 다르면 툴을 나눠 부른다.

## 질문을 쓰는 법 (성 파괴 씬 EXR 60프레임으로 실측)

1. **전제를 단정하지 않는다.** "이 프레임은 이웃과 밝기가 다르다. 깜빡임인가?"
   라고 물으면 밝기가 같은 프레임도 깜빡임 0.76 이 나온다. "이웃과 비교해 보라"고
   시키고 판단은 모델이 하게 두면 같은 데이터에서 0.16 으로 내려간다.
2. **숫자의 단위와 인코딩을 state 에 적는다.** 선형 평균 0.09 인 정상 낮 렌더가
   `too_dark` 0.83 으로 나왔다. "이 값은 씬 선형이고 디스플레이 값이 아니다"를
   넣자 `looks_intended` 0.98 이 됐다.
3. **선택지에 반대 방향과 "해당 없음"을 넣는다.** 어두움만 있고 밝음이 없으면
   밝은 실패에 갈 곳이 없어 신뢰도가 0.37 로 주저앉는다.
4. **질문 하나에 판단 하나.** 여러 질문이 같은 목록을 가리켜야 하면 그 목록을
   `state` 에 둔다. 질문은 서로의 선택지를 보지 못한다.
5. **영어로 쓴다.** Jev 의 주 훈련 언어다. state 의 키 이름도 영어로 둔다.
6. **우리가 이미 내린 결론은 넣지 않는다.** `image_info` 의 `diagnosis` 처럼 고정
   문턱값이 낸 답을 같이 주면 판정이 그쪽으로 끌려간다.
7. **state 의 키 이름이 무엇을 가리키는지 말하게 한다.** `image_statistics` 를
   `image_statistics_frame_30` 으로 바꾸고 질문에서도 그 프레임을 가리키자 같은
   데이터에서 신뢰도가 0.55 에서 0.78 로 올랐다. 한 프레임인지 시퀀스 전체인지
   모르면 모델이 그만큼을 덜어 낸다.

같은 입력이면 답도 거의 같다(3회 반복에 편차 ±0.02). 신뢰도가 흔들리면 모델이
아니라 state 나 선택지를 의심한다.

문서: https://docs.typesafe.ai/primitives.md
"""

from __future__ import annotations

from typing import Any

from houdini_mcp import AFFINITY_ANY, tool

from . import ask

MAX_QUESTIONS = 16
"""한 요청에 실을 질문 수. 병렬이라 느려지지 않지만 토큰은 질문마다 든다."""

YES = 0.7
NO = 0.3
"""Noul 을 읽는 경계. 사이는 "반반"이지 "중간 정도"가 아니다."""

STATE_HINT = (
    "state 가 비어 있습니다. 판단의 근거가 될 값을 넣으세요. 재야 하는 값이면 "
    "image_info 나 geometry_stats 같은 툴로 먼저 재고 그 결과를 넣습니다."
)


def _check(state: Any, questions: Any) -> tuple[Any, list[str]]:
    """state 와 질문 목록을 다듬는다. 질문 하나만 줘도 받는다."""
    if isinstance(state, str):
        state = state.strip()
    if not state:
        raise ValueError(STATE_HINT)
    if isinstance(questions, str):
        questions = [questions]
    if not isinstance(questions, (list, tuple)) or not questions:
        raise ValueError(
            "questions 가 비어 있습니다. 무엇을 판단할지 영어로 적은 문자열들의 배열을 "
            "주세요. 하나만 물어도 됩니다."
        )
    if len(questions) > MAX_QUESTIONS:
        raise ValueError(
            f"질문이 {len(questions)}개입니다. 한 요청에 {MAX_QUESTIONS}개까지 실습니다. "
            f"나눠서 부르세요."
        )
    cleaned = [str(question).strip() for question in questions]
    if any(not question for question in cleaned):
        raise ValueError(
            "빈 질문이 있습니다. 무엇을 판단할지 영어로 한 문장씩 적어 주세요. "
            "사실이 아닌 것을 전제로 단정하지 말고, state 의 무엇을 보라고 가리키세요."
        )
    return state, cleaned


def _ask_all(state: Any, questions: list[str], spec_of, model: str | None) -> dict[str, Any]:
    """질문들을 한 요청에 실어 보내고 순서대로 답을 돌려준다.

    질문 id 는 코드가 답을 찾는 이름일 뿐 모델에게 가지 않는다. 그래서 자리
    번호를 쓰고, 뜻은 질문 문장에 다 담는다.
    """
    result = ask.ask(
        state, {f"q{index}": spec_of(question) for index, question in enumerate(questions)}, model=model
    )
    return result


@tool(affinity=AFFINITY_ANY)
def ask_noul(
    state: dict[str, Any] | str,
    questions: list[str],
    model: str | None = None,
) -> dict[str, Any]:
    """재 놓은 사실을 근거로 예/아니오를 묻고 "예"의 확률을 받는다. 한 번에 여러 개.

    조건이 성립하는지 볼 때 쓴다. 답은 확률 하나뿐이고 신뢰도는 없다. 0.5 부근은
    **"반반"**이지 "중간 정도"가 아니다 - 정도를 재려면 `ask_score` 를 쓴다.

    라벨이 여럿이고 여러 개가 동시에 참일 수 있으면 라벨마다 질문을 하나씩 넣어
    한 번에 보낸다. 하나만 고르는 것이면 `ask_choice` 가 맞다.

    질문에 **사실이 아닌 것을 전제로 깔지 않는다.** "이 프레임은 튄다. 깜빡임인가?"
    라고 물으면 튀지 않는 프레임도 0.76 이 나온다(실측). 비교해 보라고 시키고
    판단은 모델이 하게 둔다.

    Args:
        state: 판단의 근거. 우리가 이미 잰 값만 담는다. 부분이 여럿이면 이름 붙인
            객체로 주고, 키 이름이 무엇인지 말하게 한다.
            예: {"frame_brightness": [...], "shot_intent": "..."}
        questions: 예/아니오로 답할 질문들. 영어로. 최대 16개. 서로를 보지 못하므로
            각각이 혼자 읽혀야 한다.
            예: ["Compare frame 12 in `frame_brightness` with the frames around it.
            Is it an unintended flicker: a jump `shot_intent` does not call for?"]
        model: 쓸 모델 이름. 생략하면 SDK 기본값.
    """
    state, questions = _check(state, questions)
    sdk = ask.require_client()
    result = _ask_all(state, questions, lambda q: sdk.Noul(instructions=q), model)

    answers = []
    for index, question in enumerate(questions):
        probability = result["answers"].get(f"q{index}", {}).get("noul")
        answers.append(
            {
                "question": question,
                "probability": probability,
                "reading": (
                    "unclear"
                    if probability is None
                    else "yes"
                    if probability >= YES
                    else "no"
                    if probability <= NO
                    else "unclear"
                ),
            }
        )
    return {
        "answers": answers,
        "yes": [entry["question"] for entry in answers if entry["reading"] == "yes"],
        "unclear": [entry["question"] for entry in answers if entry["reading"] == "unclear"],
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            "noul 은 신뢰도를 주지 않습니다. 0.5 부근은 '예일 확률과 아닐 확률이 비슷하다'는 "
            "뜻이지 '중간 정도'가 아닙니다. 정도를 재려면 ask_score 를 쓰세요."
        ),
    }


@tool(affinity=AFFINITY_ANY)
def ask_choice(
    state: dict[str, Any] | str,
    questions: list[str],
    options: dict[str, str],
    model: str | None = None,
) -> dict[str, Any]:
    """재 놓은 사실을 근거로 정해진 선택지 중 하나를 고르게 하고 확률 분포를 받는다.

    한 번에 묶는 질문은 **같은 선택지**를 쓴다. 같은 기준으로 여러 대상을 가를 때
    묶으면 왕복 하나로 끝난다. 기준이 다르면 나눠 부른다.

    선택지는 **서로 배타적**이어야 하고, 각각이 무엇을 뜻하는지 적어 준다. 답이
    선택지에 없을 수 있으면 "해당 없음"을 선택지로 넣는다. 한쪽 방향만 넣으면
    반대 방향의 실패가 갈 곳이 없어 신뢰도가 주저앉는다(실측: 어두움만 있고
    밝음이 없어 0.37).

    신뢰도는 확률이 한 곳에 몰린 정도다. 낮다고 틀린 것이 아니라 근거가 갈렸다는
    뜻이다. `action` 은 그 구간에서 나온 제안이다(act / review / ask).

    Args:
        state: 판단의 근거. 우리가 이미 잰 값만 담는다.
        questions: 무엇을 고를지. 영어로. 최대 16개. state 의 무엇을 보고 고를지
            질문마다 가리킨다.
        options: {"선택지 이름": "그 선택지가 뜻하는 것"} 둘 이상. 영어로 쓰고
            질문 전부에 같이 쓰인다.
            예: {"looks_intended": "The statistics match the described shot.",
            "too_dark": "Darker than the shot intends.",
            "blown_out": "Brighter than the shot intends, up to clipped highlights."}
        model: 쓸 모델 이름. 생략하면 SDK 기본값.
    """
    state, questions = _check(state, questions)
    if not isinstance(options, dict) or len(options) < 2:
        raise ValueError(
            'options 는 {"선택지": "그 선택지가 뜻하는 것"} 이고 둘 이상이어야 합니다. '
            "예/아니오 하나면 ask_noul 을, 정도를 재는 것이면 ask_score 를 쓰세요."
        )
    empty = [name for name, meaning in options.items() if not str(meaning).strip()]
    if empty:
        raise ValueError(
            f"설명이 빈 선택지가 있습니다: {', '.join(map(str, empty[:5]))}. "
            f"이름만으로는 무엇을 뜻하는지 모릅니다. 한 문장씩 적어 주세요."
        )

    sdk = ask.require_client()
    criteria = {str(name): str(meaning).strip() for name, meaning in options.items()}
    result = _ask_all(
        state, questions, lambda q: sdk.Choice(instructions=q, criteria=criteria), model
    )

    answers = []
    for index, question in enumerate(questions):
        answer = result["answers"].get(f"q{index}", {})
        confidence = answer.get("confidence")
        answers.append(
            {
                "question": question,
                "choice": answer.get("choice"),
                "confidence": confidence,
                "action": ask.action_for(confidence),
                "probabilities": answer.get("probabilities"),
            }
        )
    return {
        "answers": answers,
        "options": list(criteria),
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            "신뢰도는 확률이 한 곳에 몰린 정도입니다. 낮으면 틀린 것이 아니라 근거가 "
            "갈린 것입니다. action 은 제안입니다: act 면 그대로 쓰고, review 면 눈으로 "
            "확인하고, ask 면 더 재거나 선택지를 다시 보세요."
        ),
    }


@tool(affinity=AFFINITY_ANY)
def ask_score(
    state: dict[str, Any] | str,
    questions: list[str],
    levels: list[str],
    model: str | None = None,
) -> dict[str, Any]:
    """재 놓은 사실을 근거로 정도를 재고, 단계 위의 위치와 확률 분포를 받는다.

    "얼마나"를 물을 때 쓴다. 답은 단계 번호 사이의 값이다(단계가 넷이면 0~3).
    확률로 가중된 위치라 1.37 처럼 단계 사이에 놓일 수 있다.

    한 번에 묶는 질문은 **같은 단계**를 쓴다. 여러 대상의 순위를 매길 때가 그
    경우다 - 같은 잣대로 잰 값이라야 서로 비교된다.

    **단계는 어떤 상황인지 문장으로 적는다.** "낮음/중간/높음"처럼 이름만 두면
    기준이 없어 답이 흔들린다. 낮은 단계부터 높은 단계 순으로 준다.

    Args:
        state: 판단의 근거. 우리가 이미 잰 값만 담는다.
        questions: 무엇의 정도를 잴지. 영어로. 최대 16개.
            예: ["How much rework does this render need before a shot review?"]
        levels: 낮은 단계부터 높은 단계 순의 설명. 둘 이상. 영어로 쓰고 질문
            전부에 같이 쓰인다.
            예: ["Nothing to fix: the frames can be used as they are.",
            "Cosmetic: one or two frames need a re-render.",
            "The exposure of the whole sequence has to be redone.",
            "Unusable: the pixels are broken or nothing was rendered."]
        model: 쓸 모델 이름. 생략하면 SDK 기본값.
    """
    state, questions = _check(state, questions)
    if not isinstance(levels, (list, tuple)) or len(levels) < 2:
        raise ValueError(
            "levels 는 낮은 단계부터 높은 단계 순의 배열이어야 하고 둘 이상이어야 합니다. "
            "하나만 고르는 것이면 ask_choice 를, 예/아니오면 ask_noul 을 쓰세요."
        )
    if any(not str(level).strip() for level in levels):
        raise ValueError(
            "빈 단계가 있습니다. 각 단계가 어떤 상황인지 문장으로 적어 주세요. "
            '"낮음/중간/높음" 처럼 이름만 두면 기준이 없어 답이 흔들립니다.'
        )

    sdk = ask.require_client()
    criteria = [str(level).strip() for level in levels]
    result = _ask_all(
        state, questions, lambda q: sdk.Score(instructions=q, criteria=criteria), model
    )

    answers = []
    for index, question in enumerate(questions):
        answer = result["answers"].get(f"q{index}", {})
        confidence = answer.get("confidence")
        answers.append(
            {
                "question": question,
                "score": answer.get("score"),
                "confidence": confidence,
                "action": ask.action_for(confidence),
                "probabilities": answer.get("probabilities"),
                "legend": answer.get("legend"),
            }
        )
    return {
        "answers": answers,
        "levels": criteria,
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            f"score 는 0(첫 단계)부터 {len(criteria) - 1}(마지막 단계) 사이의 값이고, "
            "확률로 가중된 위치라 단계 사이에 놓일 수 있습니다. 같은 levels 로 잰 "
            "값끼리만 비교하세요."
        ),
    }
