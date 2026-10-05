"""환경변수로 정하는 노출 정책 - 읽기 전용, 툴·팩 차단, 미리 올리기 패턴.

값은 Houdini 패키지 JSON(`packages/houdini_mcp.json` 의 env)에서 정한다. 패키지 JSON 의 값은
셸에서 넣은 같은 이름의 환경변수를 덮어쓰고, 빈 문자열("")은 변수를 아예 지운다(실측,
Houdini 22.0.368). 그래서 쓰지 않는 변수는 JSON 에 빈 값으로 두지 말고 항목을 빼 둔다.

패턴은 쉼표로 가른 glob 이다(fnmatchcase - `*`, `?`, `[...]`, 대소문자 구분). 정규식이 아닌 이유:

  - 패키지 JSON 은 값 안의 `$이름` 을 변수로 전개한다. `^sop$` 같은 정규식은 `$` 에서 깨진다.
  - glob 은 전체 일치가 기본이라 `dop` 은 dop 만, `dop*` 은 dop 계열 전체를 잡는다. 정규식의
    search/fullmatch 혼동이나 `.` 이 아무 글자를 잡는 문제가 없다.
  - 저장소의 다른 패턴 인자(find_nodes, list_parms)도 와일드카드다.

팩 패턴은 전체 이름(houdini_mcp_sop)과 짧은 키(sop) 양쪽에 맞춘다.

규칙:
  - 거부(HOUDINI_MCP_DISABLE_PACKAGES)가 미리 올리기(HOUDINI_MCP_PRELOAD)보다 우선한다.
  - 상시 로드 팩(base)과 코어 툴(houdini_mcp)은 막지 않는다. 패턴이 맞으면 경고만 남긴다.
  - 읽기 전용(HOUDINI_MCP_READ_ONLY)은 씬을 바꾸는 툴(@undoable)과 파일·프로세스·세션을
    바꾸는 툴(@tool(writes=True))을 올리지 않는다.

이 모듈은 레지스트리처럼 순수 파이썬이다(hou·mcp 를 import 하지 않는다).
"""

from __future__ import annotations

import fnmatch
import os
from typing import Iterable

from .envflag import env_flag

PRELOAD_ENV = "HOUDINI_MCP_PRELOAD"
DISABLE_PACKAGES_ENV = "HOUDINI_MCP_DISABLE_PACKAGES"
DISABLE_TOOLS_ENV = "HOUDINI_MCP_DISABLE_TOOLS"
READ_ONLY_ENV = "HOUDINI_MCP_READ_ONLY"

CORE_PACKAGE = "houdini_mcp"
"""코어 툴(get_entries 등)이 사는 패키지. 정책으로 막지 않는다 - 막으면 팩을 올릴 길이 없다."""

def read_only() -> bool:
    return env_flag(READ_ONLY_ENV)


def patterns(env: str) -> list[str]:
    """쉼표로 가른 glob 목록. 비어 있으면 []."""
    raw = os.environ.get(env, "")
    return [item.strip() for item in raw.split(",") if item.strip()]


def first_match(pats: Iterable[str], *names: str) -> str | None:
    """names 중 하나에라도 맞는 첫 패턴. 없으면 None."""
    for pattern in pats:
        if any(fnmatch.fnmatchcase(name, pattern) for name in names if name):
            return pattern
    return None


def unmatched(pats: Iterable[str], names: Iterable[str]) -> list[str]:
    """어느 이름에도 맞지 않는 패턴. 오타가 조용히 묻히지 않게 경고하는 데 쓴다."""
    pool = [name for name in names if name]
    return [p for p in pats if not any(fnmatch.fnmatchcase(name, p) for name in pool)]


def package_block_reason(package: str, key: str) -> str | None:
    """팩을 거부하는 이유. 막지 않으면 None. 상시 로드 여부는 호출하는 쪽이 본다."""
    pattern = first_match(patterns(DISABLE_PACKAGES_ENV), package, key)
    if pattern is None:
        return None
    return f"disabled by {DISABLE_PACKAGES_ENV} (pattern {pattern!r})"


def preload_pattern(package: str, key: str) -> str | None:
    return first_match(patterns(PRELOAD_ENV), package, key)


def tool_block_reason(name: str, *, package: str, undoable: bool, writes: bool) -> str | None:
    """툴을 올리지 않는 이유. 올리면 None."""
    if package == CORE_PACKAGE:
        return None
    pattern = first_match(patterns(DISABLE_TOOLS_ENV), name)
    if pattern is not None:
        return f"disabled by {DISABLE_TOOLS_ENV} (pattern {pattern!r})"
    if read_only() and (undoable or writes):
        what = "changes the scene" if undoable else "writes files or changes the session"
        return f"this session is read-only ({READ_ONLY_ENV}=1) and the tool {what}"
    return None
