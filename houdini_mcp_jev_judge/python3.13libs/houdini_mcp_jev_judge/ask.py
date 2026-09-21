"""TypeSafe(System One) 호출 게이트와 공통 헬퍼. 툴은 없다.

이 팩만 외부 API 를 쓴다. 그래서 두 가지를 꼭 지킨다.

1. **게이트.** `ENABLE_TYPESAFE_API=1` 과 `TYPESAFE_API_KEY` 가 있어야 부른다.
   둘 다 Houdini 패키지 JSON 의 `env` 로 선언한다(`packages/houdini_mcp_jev_judge.json`).
   없으면 아무것도 보내지 않고 설정 방법을 알려 준다.
2. **워커 스레드에서 부른다.** 네트워크 왕복이 메인 스레드를 잡으면 Houdini 가
   그동안 멈춘다. 이 팩의 툴은 affinity "any" 로 두고, `hou` 가 필요한 조각만
   run_in_main_thread 로 넘긴다.

모델에게 사실을 만들게 하지 않는다. state 에는 우리가 이미 측정한 값만 넣는다.
질문과 state 는 영어로 쓴다 - Jev 의 주 훈련 언어가 영어이고 CJK 는 정확도가
낮다고 문서에 적혀 있다.

문서: https://docs.typesafe.ai/llms.txt
"""

from __future__ import annotations

import os
from typing import Any

ENV_ENABLE = "ENABLE_TYPESAFE_API"
ENV_KEY = "TYPESAFE_API_KEY"

TRUE_VALUES = {"1", "true", "yes", "on"}

DEFAULT_TIMEOUT = 30.0
"""한 번 호출의 한도(초). 판정은 150ms 대라 넉넉하다."""

SETUP = (
    f"{ENV_ENABLE}=1 과 {ENV_KEY} 를 Houdini 환경에 넣고 다시 띄우세요. "
    f"packages/houdini_mcp_jev_judge.example.json 를 packages/houdini_mcp_jev_judge.json 으로 복사해 키를 "
    f"적으면 됩니다(그 파일은 git 에 올라가지 않습니다). 키는 console.typesafe.ai "
    f"에서 만듭니다."
)


def enabled() -> bool:
    return os.environ.get(ENV_ENABLE, "").strip().lower() in TRUE_VALUES


def require_client() -> Any:
    """설정과 SDK 를 확인하고 클라이언트 클래스를 돌려준다."""
    if not enabled():
        raise ValueError(f"TypeSafe 판정이 꺼져 있습니다. {SETUP}")
    if not os.environ.get(ENV_KEY, "").strip():
        raise ValueError(f"{ENV_KEY} 가 비어 있습니다. {SETUP}")
    try:
        import typesafe_sdk
    except ImportError as exc:
        raise ValueError(
            f"typesafe-sdk 가 Houdini 의 파이썬에 없습니다 ({exc}). "
            f'"$HFS/bin/hython" -m pip install typesafe-sdk 로 설치하세요.'
        ) from exc
    return typesafe_sdk


def _answer_dict(answer: Any) -> dict[str, Any]:
    """SDK 답을 평범한 dict 로. Choice/Score 는 확률과 신뢰도까지 담는다."""
    entry: dict[str, Any] = {"type": getattr(answer, "type", None)}
    for field in ("noul", "choice", "score", "confidence", "probabilities", "legend"):
        value = getattr(answer, field, None)
        if value is not None:
            entry[field] = value
    return entry


def ask(state: Any, questions: dict[str, Any], model: str | None = None) -> dict[str, Any]:
    """질문들을 한 번에 보내고 답을 dict 로 돌려준다.

    질문은 서로를 보지 못하고 같은 state 에 대해 병렬로 평가된다. 그래서 묶어
    보내는 편이 싸고 빠르다(문서의 parallel questions).
    """
    sdk = require_client()
    try:
        with sdk.TypeSafeClient(timeout=DEFAULT_TIMEOUT, model=model) as client:
            response = client.system_one(state=state, questions=questions)
    except Exception as exc:  # noqa: BLE001 - SDK 예외 종류가 많다. 메시지를 그대로 전한다
        raise ValueError(
            f"TypeSafe 호출이 실패했습니다: {type(exc).__name__}: {exc}. "
            f"키와 네트워크를 확인하세요."
        ) from exc
    answers = {key: _answer_dict(value) for key, value in response.answers.items()}
    usage = getattr(response, "usage", None)
    return {
        "model": getattr(response, "model", None),
        "answers": answers,
        "usage": {
            "input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
        }
        if usage is not None
        else None,
    }


def action_for(confidence: float | None, act: float = 0.8, review: float = 0.5) -> str:
    """신뢰도를 행동으로 옮긴다. 문서의 세 구간 패턴이다.

    act    - 그대로 써도 되는 답
    review - 사람이나 추론 모델이 한 번 보는 게 좋은 답
    ask    - 근거가 부족하다. 더 재거나 물어봐야 한다
    """
    if confidence is None:
        return "review"
    if confidence >= act:
        return "act"
    if confidence >= review:
        return "review"
    return "ask"
