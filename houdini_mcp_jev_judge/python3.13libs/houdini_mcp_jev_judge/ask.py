"""TypeSafe (System One) call gate and shared helpers (no tools).

This is the only pack that uses an external API. So two things must be kept.

1. **Gate.** It is called only when `ENABLE_TYPESAFE_API=1` and `TYPESAFE_API_KEY` are present.
   Both are declared through the `env` of the Houdini package JSON (`packages/houdini_mcp_jev_judge.json`).
   Without them nothing is sent and the setup method is explained.
2. **Call from a worker thread.** If a network round trip occupies the main thread, Houdini
   freezes in the meantime. This pack's tools are set to affinity "any", and only the pieces
   that need `hou` are handed to run_in_main_thread.

The model is not made to invent facts. Only values we have already measured go into state.
Questions and state are written in English - Jev's main training language is English, and the
documentation says CJK has lower accuracy.

Docs: https://docs.typesafe.ai/llms.txt
"""

from __future__ import annotations

import logging
import os
from typing import Any

ENV_ENABLE = "ENABLE_TYPESAFE_API"
ENV_KEY = "TYPESAFE_API_KEY"

ON = "1"
"""On/off environment variables use only 0/1 - same rule as the core (houdini_mcp/envflag.py). Packs do not import core helpers."""

DEFAULT_TIMEOUT = 30.0
"""Limit of one call (seconds). A judgement takes around 150ms, so this is generous."""

NOISY_LOGGERS = ("typesafe_sdk",)
"""Loggers that print one request line per call at INFO. They would flood the Houdini console."""

NOISY_PREFIXES = ("httpx", "httpcore")
"""HTTP layer loggers. Matched by prefix instead of fixing the name.

The SDK vendors httpx, so the actual logger name was `httpx2` (measured). If the name is
hard-coded, the console quietly gets flooded again when the SDK changes versions."""

ENV_VERBOSE = "HOUDINI_MCP_TYPESAFE_VERBOSE"
"""If 1, leave those logs as they are. Use only when you need to look into the communication."""

SETUP = (
    f"Set {ENV_ENABLE}=1 and {ENV_KEY} in the Houdini environment and restart Houdini. "
    f"Copy packages/houdini_mcp_jev_judge.json.example to packages/houdini_mcp_jev_judge.json "
    f"and fill in the key (that file is not committed to git). Create a key at "
    f"console.typesafe.ai."
)


def quiet_http_logs() -> None:
    """Raise the request logs of the SDK and the HTTP layer to WARNING.

    Otherwise two lines pile up in the Houdini console per judgement. Failures already reach the
    model as exceptions, so nothing is lost by dropping the INFO lines. To look into it, use HOUDINI_MCP_TYPESAFE_VERBOSE=1.

    Call it **after** reading typesafe_sdk. The vendored httpx logger is created then.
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
    """Check the settings and the SDK and return the client class."""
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
    """The SDK answer as a plain dict. For Choice/Score it also includes probabilities and confidence."""
    entry: dict[str, Any] = {"type": getattr(answer, "type", None)}
    for field in ("noul", "choice", "score", "confidence", "probabilities", "legend"):
        value = getattr(answer, field, None)
        if value is not None:
            entry[field] = value
    return entry


def ask(state: Any, questions: dict[str, Any], model: str | None = None) -> dict[str, Any]:
    """Send the questions in one go and return the answers as a dict.

    The questions cannot see each other and are evaluated in parallel against the same state. So
    sending them bundled is cheaper and faster (parallel questions in the docs).
    """
    sdk = require_client()
    try:
        with sdk.TypeSafeClient(timeout=DEFAULT_TIMEOUT, model=model) as client:
            response = client.system_one(state=state, questions=questions)
    except Exception as exc:  # noqa: BLE001 - the SDK has many exception kinds. Pass the message through as is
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
    """Turn confidence into an action. The three-band pattern of the docs.

    act    - an answer that can be used as is
    review - an answer that is better looked at once by a person or a reasoning model
    ask    - the evidence is insufficient. Measure more or ask
    """
    if confidence is None:
        return "review"
    if confidence >= act:
        return "act"
    if confidence >= review:
        return "review"
    return "ask"
