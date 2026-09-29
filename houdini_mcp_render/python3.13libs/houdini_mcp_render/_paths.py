r"""Path helpers. No tools.

houdini_mcp_base.paths 에서 이 팩이 쓰는 부분만 복사했다. 팩은 서로 import 하지
않는다(팩 독립 원칙 - 코드 중복은 허용한다). 규칙과 실측 근거는 base 의 paths
모듈 docstring 과 같다. 요점만:

- 원문(`$HIP/render/beauty.$F4.exr`)이 정본이다. 노드 파라미터에는 원문을 건다
  (`to_parm`). 파일시스템을 만질 때만 전개판을 만든다(`to_path`).
- `hou.text.expandString` 은 역슬래시를 이스케이프로 읽는다. 전개 전에 os.sep 을
  슬래시로 바꾼다.
- 모르는 변수는 조용히 빈 문자열이 된다. 쓰기 전에 `require_resolved` 로 막는다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/text.html
"""

from __future__ import annotations

import glob as globmod
import os
import re
import shutil
from pathlib import Path

import hou

MAX_SEQUENCE_FILES = 5000
MAX_SIBLINGS = 8

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""프레임마다 값이 달라지는 변수. `$F` `$F4` `$FF` `$SF` `${F4}`."""

UDIM_TOKENS = re.compile(r"<UDIM>|<udim>|%\(UDIM\)d")
"""네 자리 타일 번호(1001~)로 풀리는 자리표시자."""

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

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """구분자를 슬래시로. expandString 이 역슬래시를 이스케이프로 읽기 때문이다."""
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


def has_sequence_token(raw: str | Path) -> bool:
    return SEQUENCE_TOKENS.search(_normalize(raw)) is not None


def sequence_glob(raw: str | Path) -> str:
    """시퀀스 토큰을 글롭 와일드카드로 바꾼 전개판 패턴. UDIM 은 네 자리 숫자만."""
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


def _vars_hint(raw: str | Path) -> str:
    names = unresolved_vars(raw)
    if not names:
        return ""
    listed = ", ".join(f"${name}" for name in names)
    return f" {listed} is empty and vanished from the path. Check the variable names."


def require_file(raw: str | Path, frame: float | None = None) -> Path:
    """있는 파일의 전개판. 없으면 무엇이 문제인지 알려 준다."""
    resolved = to_path(raw, frame)
    if resolved.is_file():
        return resolved
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a directory, not a file.")
    hint = _vars_hint(raw)
    if not hint:
        parent = resolved.parent
        if parent.is_dir():
            siblings = sorted(p.name for p in parent.iterdir())[:MAX_SIBLINGS]
            if siblings:
                hint = f" Files in the same directory: {', '.join(siblings)}"
        else:
            hint = f" The directory itself does not exist: {parent.as_posix()}"
    raise ValueError(f"No such file: {resolved.as_posix()}.{hint}")


def require_resolved(raw: str | Path) -> None:
    """모든 변수가 풀리는지. 쓰기 전에 부른다 - 안 풀리면 엉뚱한 곳에 쓴다."""
    hint = _vars_hint(raw)
    if hint:
        raise ValueError(f"Cannot resolve path: {to_parm(raw)}.{hint}")


def hfs_bin(name: str) -> Path | None:
    """`$HFS/bin` 의 실행 파일. 없으면 None. PATHEXT 는 shutil.which 가 본다."""
    hfs = expand("$HFS")
    if not hfs:
        return None
    found = shutil.which(name, path=str(Path(hfs) / "bin"))
    return Path(found) if found else None


def require_hfs_bin(name: str) -> Path:
    """`$HFS/bin` 의 실행 파일. 없으면 무엇을 확인할지 알려 준다."""
    found = hfs_bin(name)
    if found is None:
        raise RuntimeError(
            f"{name} not found in $HFS/bin ({expand('$HFS') or '$HFS not set'}). "
            f"Check that the Houdini installation is intact."
        )
    return found
