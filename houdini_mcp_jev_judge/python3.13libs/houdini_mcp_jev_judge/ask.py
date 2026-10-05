"""TypeSafe (System One) call gate and shared helpers (no tools).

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

import logging
import os
from typing import Any

ENV_ENABLE = "ENABLE_TYPESAFE_API"
ENV_KEY = "TYPESAFE_API_KEY"

ON = "1"
"""켬/끔 환경변수는 0/1 만 쓴다 - 코어(houdini_mcp/envflag.py)와 같은 규칙. 팩은 코어 헬퍼를 import 하지 않는다."""

DEFAULT_TIMEOUT = 30.0
"""한 번 호출의 한도(초). 판정은 150ms 대라 넉넉하다."""

NOISY_LOGGERS = ("typesafe_sdk",)
"""호출마다 요청 한 줄씩을 INFO 로 찍는 로거. Houdini 콘솔이 이것으로 덮인다."""

NOISY_PREFIXES = ("httpx", "httpcore")
"""HTTP 계층 로거. 이름을 고정하지 않고 접두사로 잡는다.

SDK 가 httpx 를 벤더링해 넣어 실제 로거 이름이 `httpx2` 였다(실측). 이름을
박아 두면 SDK 가 판을 바꿀 때 조용히 다시 콘솔이 덮인다."""

ENV_VERBOSE = "HOUDINI_MCP_TYPESAFE_VERBOSE"
"""1 이면 그 로그를 그대로 둔다. 통신을 들여다봐야 할 때만 쓴다."""

SETUP = (
    f"Set {ENV_ENABLE}=1 and {ENV_KEY} in the Houdini environment and restart Houdini. "
    f"Copy packages/houdini_mcp_jev_judge.json.example to packages/houdini_mcp_jev_judge.json "
    f"and fill in the key (that file is not committed to git). Create a key at "
    f"console.typesafe.ai."
)


def quiet_http_logs() -> None:
    """SDK 와 HTTP 계층의 요청 로그를 WARNING 으로 올린다.

    판정 한 번에 두 줄씩 Houdini 콘솔에 쌓인다. 실패는 예외로 이미 모델에게
    가므로 INFO 줄은 잃을 것이 없다. 들여다봐야 하면 HOUDINI_MCP_TYPESAFE_VERBOSE=1.

    typesafe_sdk 를 읽은 **뒤에** 부른다. 벤더링된 httpx 로거는 그때 생긴다.
    """
    if os.environ.get(ENV_VERBOSE, "").strip() == ON:
        return
    names: set[str] = set(NOISY_LOGGERS) | set(NOISY_PREFIXES)
    for existing in list(logging.root.manager.loggerDict):
        head = existing.split(".")[0]
        if head.startswith(NOISY_PREFIXES):
            names.add(head)
    for name in names:
        logging.getLogger(name).setLevel(logging.WARNING)


def enabled() -> bool:
    return os.environ.get(ENV_ENABLE, "").strip() == ON


def require_client() -> Any:
    """설정과 SDK 를 확인하고 클라이언트 클래스를 돌려준다."""
    if not enabled():
        raise ValueError(f"TypeSafe judgment is disabled. {SETUP}")
    if not os.environ.get(ENV_KEY, "").strip():
        raise ValueError(f"{ENV_KEY} is empty. {SETUP}")
    try:
        import typesafe_sdk
    except ImportError as exc:
        raise ValueError(
            f"typesafe-sdk is not installed in Houdini's Python ({exc}). "
            f'Install it with "$HFS/bin/hython" -m pip install typesafe-sdk.'
        ) from exc
    quiet_http_logs()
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
            f"TypeSafe call failed: {type(exc).__name__}: {exc}. "
            f"Check the API key and the network."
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
