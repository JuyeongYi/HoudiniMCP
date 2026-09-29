r"""Path helpers (no tools; not in TOOL_MODULES).

`houdini_mcp_base.paths` 에서 이 팩이 쓰는 부분만 복사했다. 팩은 서로 독립이라
(CLAUDE.md "팩은 서로 완전히 독립이다") base 를 import 하지 않는다. 코드 중복은
허용한다. 규칙의 근거(실측)는 base 쪽 모듈 docstring 에 있다. 요점만 옮긴다.

    노드 파라미터에 걸 것       to_parm(raw)    변수 보존, 슬래시
    파이썬 파일 조작, HOM 호출  to_path(raw)    전개한 Path
    툴 응답                     describe(raw)   둘 다

- `hou.text.expandString` 은 역슬래시를 이스케이프로 읽는다. 전개 전에 os.sep 을
  슬래시로 바꾼다(_normalize).
- 모르는 변수는 예외 없이 빈 문자열이 된다. unresolved_vars 가 그것을 잡는다.
- `Path("$HIP/x")` 는 변수를 모른다. 파일시스템에는 늘 전개판을 넘긴다.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import hou

MAX_SIBLINGS = 8
"""없는 파일을 알릴 때 보여 줄 같은 디렉토리의 다른 이름 수."""

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""프레임마다 값이 달라지는 변수. `$F` `$F4` `$FF` `$SF` `${F4}`."""

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""쿡 문맥 안에서만 값이 있는 변수. 밖에서는 빈 문자열이라 모르는 변수와
구별되지 않으므로 검사에서 뺀다."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """구분자를 슬래시로. 앞뒤 공백을 걷는다."""
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def expand(raw: str | Path, frame: float | None = None) -> str:
    """Houdini 변수·백틱 식·`~` 를 푼다. 예외를 던지지 않는다."""
    text = _normalize(raw)
    if not text:
        return ""
    if frame is None:
        return hou.text.expandString(text)
    return hou.text.expandStringAtFrame(text, float(frame))


def to_path(raw: str | Path, frame: float | None = None) -> Path:
    """파일시스템과 HOM 에 넘길 전개판."""
    return Path(expand(raw, frame))


def to_parm(raw: str | Path) -> str:
    """노드 파라미터에 넣을 원문. 변수는 그대로, 구분자는 슬래시."""
    return _normalize(raw)


def unresolved_vars(raw: str | Path) -> list[str]:
    """빈 문자열로 풀리는 변수 이름들. 비어 있으면 전부 풀린다."""
    names: list[str] = []
    for match in _VAR.finditer(_normalize(raw)):
        name = match.group(1) or match.group(2)
        if name in names or name in CONTEXT_VARS:
            continue
        if FRAME_TOKENS.fullmatch(f"${name}"):
            continue
        if hou.text.expandString(f"${name}") == "":
            names.append(name)
    return names


def describe(raw: str | Path, frame: float | None = None) -> dict[str, Any]:
    """툴 응답에 넣을 경로 묶음. `path` 가 정본(파라미터에 건 원문)이다.

    base 판과 달리 시퀀스 토큰은 다루지 않는다. 이 팩이 받는 경로는 USD 레이어
    하나다.
    """
    resolved = to_path(raw, frame)
    entry: dict[str, Any] = {
        "path": to_parm(raw),
        "resolved": resolved.as_posix(),
        "exists": resolved.exists(),
    }
    missing_vars = unresolved_vars(raw)
    if missing_vars:
        entry["unresolved"] = missing_vars
    return entry


def _vars_hint(raw: str | Path) -> str:
    names = unresolved_vars(raw)
    if not names:
        return ""
    listed = ", ".join(f"${name}" for name in names)
    return f" {listed} expanded to an empty string and vanished from the path. Check the variable names."


def _not_found(raw: str | Path, resolved: Path, subject: str) -> ValueError:
    """subject 는 명사구다("file")."""
    hint = _vars_hint(raw)
    if not hint:
        parent = resolved.parent
        if parent.is_dir():
            siblings = sorted(p.name for p in parent.iterdir())[:MAX_SIBLINGS]
            if siblings:
                hint = f" Other entries in the same directory: {', '.join(siblings)}"
        else:
            hint = f" The directory itself does not exist: {parent.as_posix()}"
    return ValueError(f"No such {subject}: {resolved.as_posix()}.{hint}")


def require_file(raw: str | Path, frame: float | None = None) -> Path:
    """있는 파일의 전개판. 없으면 무엇이 문제인지 알려 준다."""
    resolved = to_path(raw, frame)
    if resolved.is_file():
        return resolved
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a directory, not a file.")
    raise _not_found(raw, resolved, "file")
