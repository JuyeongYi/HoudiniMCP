"""Path helpers. No tools; not listed in TOOL_MODULES.

`houdini_mcp_base.paths` 에서 이 팩이 쓰는 부분만 복사해 왔다. 팩은 서로
독립이라 다른 팩을 import 하지 않는다(코드 중복은 허용한다). 규칙의 근거와
실측 기록은 base 쪽 docstring 에 있다. 요점만 옮긴다.

- 원문(`$HIP/data/P.npy`)이 정본이다. 파일시스템을 만지는 순간에만 전개한다.
- `hou.text.expandString` 은 모르는 변수를 조용히 빈 문자열로 바꾼다.
  쓰기 전에 `require_resolved` 로 막는다.
- expandString 은 역슬래시를 이스케이프로 읽는다. 전개 전에 os.sep 을
  슬래시로 바꾼다.
- `Path("$HIP/x")` 로 mkdir 하면 현재 디렉토리에 `$HIP` 폴더가 생긴다.
  부모 디렉토리는 전개판으로 만든다.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import hou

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


def expand(raw: str | Path) -> str:
    """Houdini 변수·`~` 를 푼다. 예외를 던지지 않는다."""
    text = _normalize(raw)
    return hou.text.expandString(text) if text else ""


def to_path(raw: str | Path) -> Path:
    """파일시스템과 HOM 에 넘길 전개판."""
    return Path(expand(raw))


def to_parm(raw: str | Path) -> str:
    """원문. 변수는 그대로, 구분자는 슬래시."""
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


def require_resolved(raw: str | Path) -> None:
    """모든 변수가 풀리는지. 쓰기 전에 부른다 - 안 풀리면 엉뚱한 곳에 쓴다."""
    names = unresolved_vars(raw)
    if names:
        listed = ", ".join(f"${name}" for name in names)
        raise ValueError(
            f"Cannot resolve path: {to_parm(raw)}. {listed} expanded to an empty string "
            f"and vanished from the path. Check the variable names."
        )


def ensure_parent(target: Path) -> None:
    """전개판의 부모 디렉토리를 만든다."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(
            f"Could not create the output directory: {target.parent.as_posix()} ({exc}) "
            f"Check that the path is writable."
        ) from exc


def describe(raw: str | Path) -> dict[str, Any]:
    """툴 응답에 넣을 경로 묶음. `path` 가 정본, `resolved` 는 이 기계에서 본 자리."""
    resolved = to_path(raw)
    entry: dict[str, Any] = {
        "path": to_parm(raw),
        "resolved": resolved.as_posix(),
        "exists": resolved.exists(),
    }
    missing = unresolved_vars(raw)
    if missing:
        entry["unresolved"] = missing
    return entry
