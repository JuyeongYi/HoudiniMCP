"""Exposes the three answer types of TypeSafe (System One) as three tools.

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
    "state is empty. Put in the values the judgment is based on. If they still have to be "
    "measured, measure them first with a tool such as image_info or geometry_stats and pass the result."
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
            "questions is empty. Pass an array of strings, in English, saying what to judge. "
            "A single question is fine."
        )
    if len(questions) > MAX_QUESTIONS:
        raise ValueError(
            f"{len(questions)} questions given; one request takes at most {MAX_QUESTIONS}. "
            f"Split them into several calls."
        )
    cleaned = [str(question).strip() for question in questions]
    if any(not question for question in cleaned):
        raise ValueError(
            "A question is empty. Write what to judge as one English sentence each. "
            "Do not assert unverified premises; point at what in state to look at."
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
    """Ask yes/no questions about facts you already measured and get the probability of "yes". Several at once.

    Use it to check whether a condition holds. The answer is a single probability with no
    confidence. Near 0.5 means **"even odds"**, not "moderate"; use `ask_score` to measure
    a degree.

    For several labels that can be true at the same time, send one question per label in
    one call. If exactly one label must be chosen, `ask_choice` fits better.

    **Do not build an unverified premise into the question.** Asking "This frame jumps. Is
    it flicker?" returns 0.76 even for frames that do not jump (measured). Tell the model
    to compare and let it judge.

    Args:
        state: The basis for judging; only values you already measured. With several parts,
            pass a named object whose key names say what each is,
            e.g. {"frame_brightness": [...], "shot_intent": "..."}.
        questions: Yes/no questions, in English, at most 16. They cannot see each other, so
            each must read on its own, e.g. ["Compare frame 12 in `frame_brightness` with
            the frames around it. Is it an unintended flicker: a jump `shot_intent` does
            not call for?"].
        model: Model name to use. Default: the SDK default.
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
            "noul carries no confidence. Near 0.5 means yes and no are about equally likely, "
            "not 'moderate'. To measure a degree use ask_score."
        ),
    }


@tool(affinity=AFFINITY_ANY)
def ask_choice(
    state: dict[str, Any] | str,
    questions: list[str],
    options: dict[str, str],
    model: str | None = None,
) -> dict[str, Any]:
    """Have the model pick one of fixed options based on measured facts and get the probability distribution.

    Questions sent together share the **same options**; batching several targets judged by
    the same criteria costs one round trip. Use separate calls for different criteria.

    Options must be **mutually exclusive**, each with a description of what it means. If the
    answer may be none of them, add a "not applicable" option. Offering only one direction
    leaves failures in the opposite direction nowhere to go and confidence collapses
    (measured: only "too dark" and no "too bright" gave 0.37).

    Confidence is how concentrated the probability is. Low does not mean wrong, it means
    the evidence is split. `action` is a suggestion derived from that band
    (act / review / ask).

    Args:
        state: The basis for judging; only values you already measured.
        questions: What to pick, in English, at most 16. Each question points at what in
            state to look at.
        options: {"option name": "what that option means"}, at least two, in English; shared
            by all questions, e.g. {"looks_intended": "The statistics match the described
            shot.", "too_dark": "Darker than the shot intends.", "blown_out": "Brighter than
            the shot intends, up to clipped highlights."}.
        model: Model name to use. Default: the SDK default.
    """
    state, questions = _check(state, questions)
    if not isinstance(options, dict) or len(options) < 2:
        raise ValueError(
            'options must be {"option": "what it means"} with at least two entries. '
            "For a single yes/no use ask_noul; to measure a degree use ask_score."
        )
    empty = [name for name, meaning in options.items() if not str(meaning).strip()]
    if empty:
        raise ValueError(
            f"Options with an empty description: {', '.join(map(str, empty[:5]))}. "
            f"A name alone does not say what it means. Write one sentence each."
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
            "Confidence is how concentrated the probability is. Low means the evidence is split, "
            "not that the answer is wrong. action is a suggestion: act = use as is, review = "
            "check by eye, ask = measure more or revisit the options."
        ),
    }


@tool(affinity=AFFINITY_ANY)
def ask_score(
    state: dict[str, Any] | str,
    questions: list[str],
    levels: list[str],
    model: str | None = None,
) -> dict[str, Any]:
    """Measure a degree from measured facts and get the position on a level scale plus the probability distribution.

    Use it for "how much" questions. The answer is a value between level indices (0..3 for
    four levels). Being probability-weighted it can fall between levels, e.g. 1.37.

    Questions sent together share the **same levels**, as when ranking several targets;
    only values measured on the same scale are comparable.

    **Write each level as a sentence describing the situation.** Bare names such as
    "low/medium/high" give no criterion and the answer wobbles. Give levels from lowest to
    highest.

    Args:
        state: The basis for judging; only values you already measured.
        questions: What to measure the degree of, in English, at most 16,
            e.g. ["How much rework does this render need before a shot review?"].
        levels: Descriptions from the lowest level to the highest, at least two, in English;
            shared by all questions, e.g. ["Nothing to fix: the frames can be used as they
            are.", "Cosmetic: one or two frames need a re-render.", "The exposure of the
            whole sequence has to be redone.", "Unusable: the pixels are broken or nothing
            was rendered."].
        model: Model name to use. Default: the SDK default.
    """
    state, questions = _check(state, questions)
    if not isinstance(levels, (list, tuple)) or len(levels) < 2:
        raise ValueError(
            "levels must be an array ordered from the lowest to the highest level, with at least two entries. "
            "To pick a single option use ask_choice; for yes/no use ask_noul."
        )
    if any(not str(level).strip() for level in levels):
        raise ValueError(
            "A level is empty. Write a sentence describing the situation of each level. "
            'Bare names such as "low/medium/high" give no criterion and the answer wobbles.'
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
            f"score is a value from 0 (first level) to {len(criteria) - 1} (last level); being "
            "probability-weighted it can fall between levels. Only compare values measured "
            "with the same levels."
        ),
    }
