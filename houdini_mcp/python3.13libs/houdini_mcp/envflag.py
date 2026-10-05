"""켬/끔 환경변수 읽기. 값은 `0` 과 `1` 만 쓴다(사용자 결정, 2026-10-06):

    "1"        켬
    "0"        끔
    없음·빈 값  기본값
    그 밖       기본값을 쓰고 INVALID 에 남긴다

로깅은 이 값을 읽은 뒤에야 설정되므로(ENABLE_HOUDINI_MCP_LOG 자체가 이것으로 읽힌다) 잘못된 값은
여기서 바로 알리지 못한다. 서버가 시작할 때 INVALID 를 경고로 낸다(server.HoudiniMCPServer.start).
다른 모듈을 import 하지 않는다 - logs 가 가장 먼저 이것을 쓴다.
"""

from __future__ import annotations

import os

INVALID: dict[str, str] = {}
"""0·1 이 아니어서 기본값으로 읽은 변수 -> 들어 있던 값."""


def env_flag(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    if raw == "1":
        return True
    if raw == "0":
        return False
    INVALID[name] = raw
    return default


def invalid_messages() -> list[str]:
    """INVALID 를 사람이 읽을 경고 문장으로. 서버 시작 때 낸다."""
    return [
        f"{name}={raw!r} is not 0 or 1, so the default is used. Set it to 0 or 1."
        for name, raw in sorted(INVALID.items())
    ]
