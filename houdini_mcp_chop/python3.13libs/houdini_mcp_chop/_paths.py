r"""Path helpers (no tools; not in TOOL_MODULES). Errors here reach the model.

`houdini_mcp_base.paths` 의 부분 복사다. **팩은 서로 완전히 독립이다**
(CLAUDE.md 툴 팩 분리 규칙) — base 를 import 하지 않고
이 팩이 실제로 쓰는 함수만 그대로 옮겨 왔다. 원본의 실측 근거와 설명은 그쪽
docstring 에 있으니 짧게만 남긴다. 원본이 바뀌면 이 파일도 손으로 맞춰야
한다 - 코드 중복은 허용하지만 동작이 갈라지지 않게 조심한다.

이 팩이 쓰는 것만 옮겼다: `expand`/`to_path`/`to_parm`(원문 vs 전개판),
`ensure_parent`/`require_resolved`(쓰기 전 준비), `require_file`/`describe`
(읽기·응답), 그리고 시퀀스 감지(`has_sequence_token`/`sequence_glob`/
`resolve_files`) — describe 가 클립 시퀀스를 보고할 때 쓴다. `$HFS` 도구 실행,
`portable`/`collapse`, `require_dir`/`require_absent`/`prepare_output` 은 이
팩에서 쓰지 않아 옮기지 않았다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/text.html
"""

from __future__ import annotations

import glob as globmod
import os
import re
from pathlib import Path
from typing import Any

import hou

MAX_SEQUENCE_FILES = 5000
"""시퀀스 하나에서 셀 파일 수 상한."""

MAX_SIBLINGS = 8
"""없는 파일을 알릴 때 보여 줄 같은 디렉토리의 다른 이름 수."""

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""프레임마다 값이 달라지는 변수. `$F` `$F4` `$FF` `$SF` `${F4}`."""

UDIM_TOKENS = re.compile(r"<UDIM>|<udim>|%\(UDIM\)d")
TILE_TOKENS = re.compile(r"<UVTILE>|<uvtile>")
PRINTF_TOKENS = re.compile(r"%0?\d*d")

SEQUENCE_TOKENS = re.compile(
    "|".join(
        f"(?:{pattern.pattern})"
        for pattern in (UDIM_TOKENS, TILE_TOKENS, FRAME_TOKENS, PRINTF_TOKENS)
    )
)

_UDIM_GLOB = "[0-9]" * 4

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""쿡 문맥 안에서만 값이 있는 변수. 밖에서는 빈 문자열이라 모르는 변수와
구별되지 않는다."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """구분자를 슬래시로. expandString 이 역슬래시를 이스케이프로 읽는다(실측)."""
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def expand(raw: str | Path, frame: float | None = None) -> str:
    """Houdini 변수·백틱 식·`~` 를 푼다. 예외를 던지지 않는다.

    모르는 변수는 빈 문자열이 된다(Houdini 동작 그대로).

    Args:
        raw: 원문 경로.
        frame: 주면 그 프레임에서 푼다.
    """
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
    """노드 파라미터와 hscript 인자에 넣을 원문. 변수는 그대로, 구분자는 슬래시."""
    return _normalize(raw)


def has_sequence_token(raw: str | Path) -> bool:
    return SEQUENCE_TOKENS.search(_normalize(raw)) is not None


def sequence_glob(raw: str | Path) -> str:
    """시퀀스 토큰을 글롭 와일드카드로 바꾼 전개판 패턴."""
    text = _normalize(raw)
    parts: list[str] = []
    last = 0
    for match in SEQUENCE_TOKENS.finditer(text):
        parts.append(globmod.escape(expand(text[last : match.start()])))
        parts.append(_UDIM_GLOB if UDIM_TOKENS.fullmatch(match.group()) else "*")
        last = match.end()
    parts.append(globmod.escape(expand(text[last:])))
    return "".join(parts)


def resolve_files(
    raw: str | Path, limit: int = MAX_SEQUENCE_FILES
) -> tuple[list[Path], bool]:
    """참조 하나가 실제로 가리키는 파일들과, 시퀀스인지 여부."""
    if not has_sequence_token(raw):
        target = to_path(raw)
        return ([target] if target.is_file() else []), False

    found: list[Path] = []
    for hit in globmod.iglob(sequence_glob(raw)):
        path = Path(hit)
        if path.is_file():
            found.append(path)
            if len(found) >= limit:
                break
    return sorted(found), True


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
    """툴 응답에 넣을 경로 묶음. `path` 가 정본, `resolved` 는 이 기계의 실제 자리."""
    entry: dict[str, Any] = {"path": to_parm(raw)}
    if frame is None and has_sequence_token(raw):
        files, _ = resolve_files(raw)
        entry["sequence"] = True
        entry["pattern"] = Path(sequence_glob(raw)).as_posix()
        entry["file_count"] = len(files)
        entry["exists"] = bool(files)
    else:
        resolved = to_path(raw, frame)
        entry["resolved"] = resolved.as_posix()
        entry["exists"] = resolved.exists()
    missing_vars = unresolved_vars(raw)
    if missing_vars:
        entry["unresolved"] = missing_vars
    return entry


def _vars_hint(raw: str | Path) -> str:
    names = unresolved_vars(raw)
    if not names:
        return ""
    listed = ", ".join(f"${name}" for name in names)
    return f" {listed} is empty and vanished from the path. Check the variable names."


def _not_found(raw: str | Path, resolved: Path, subject: str) -> ValueError:
    """subject 는 "file" / "directory" 같은 명사다."""
    hint = _vars_hint(raw)
    if not hint:
        parent = resolved.parent
        if parent.is_dir():
            siblings = sorted(p.name for p in parent.iterdir())[:MAX_SIBLINGS]
            if siblings:
                hint = f" Other entries in that directory: {', '.join(siblings)}"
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


def require_resolved(raw: str | Path) -> None:
    """모든 변수가 풀리는지. 쓰기 전에 부른다 - 안 풀리면 엉뚱한 곳에 쓴다."""
    hint = _vars_hint(raw)
    if hint:
        raise ValueError(f"Cannot resolve the path: {to_parm(raw)}.{hint}")


def ensure_parent(target: Path) -> None:
    """전개판의 부모 디렉토리를 만든다."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(
            f"Could not create the output directory: {target.parent.as_posix()} ({exc}) "
            f"Check that the location is writable."
        ) from exc
