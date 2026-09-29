"""경로 헬퍼. 툴은 없다 - TOOL_MODULES 에 넣지 않는다.

`houdini_mcp_base.paths` 에서 이 팩이 쓰는 부분만 복사해 왔다. 팩은 서로 import
하지 않는다(팩 독립 규칙). 코드 중복은 허용하고, 대신 실측 규칙을 여기에도 적어
둔다. 어기면 조용히 틀린다 - 예외가 나지 않는다.

- 원문(`$HIP/sim/x.$SF.sim`)이 정본이다. 노드 파라미터에는 원문을 건다. 파일
  시스템을 만질 때만 전개판을 만든다.
- `hou.text.expandString` 은 모르는 변수를 조용히 빈 문자열로 만든다. `$SF` 도
  DOP 쿡 밖에서는 빈 문자열이라 모르는 변수와 구별되지 않으므로 CONTEXT_VARS 로
  뺀다.
- expandString 은 역슬래시를 이스케이프로 읽는다. 전개하기 전에 os.sep 을
  슬래시로 바꾼다.
- `Path("$HIP/sim")` 를 그대로 mkdir 하면 현재 디렉토리에 `$HIP` 폴더가 생긴다.
"""

from __future__ import annotations

import glob as globmod
import os
import re
import shutil
from pathlib import Path
from typing import Any

import hou

MAX_SEQUENCE_FILES = 5000
"""시퀀스 하나에서 셀 파일 수 상한. 캐시 디렉토리를 통째로 훑지 않기 위해서."""

_WORD_END = r"(?![A-Za-z0-9_])"

FRAME_TOKENS = re.compile(r"\$\{(?:SF|FF|F)\d*\}|\$(?:SF|FF|F)\d*" + _WORD_END)
"""프레임마다 값이 달라지는 변수. 뒤에 글자가 이어지면 다른 변수다($FPS)."""

PRINTF_TOKENS = re.compile(r"%0?\d*d")

SEQUENCE_TOKENS = re.compile(f"(?:{FRAME_TOKENS.pattern})|(?:{PRINTF_TOKENS.pattern})")

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""쿡 문맥 안에서만 값이 있는 변수. 밖에서는 빈 문자열이다."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """구분자를 슬래시로. expandString 이 역슬래시를 이스케이프로 읽기 때문이다."""
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def expand(raw: str | Path) -> str:
    """Houdini 변수를 푼다. 모르는 변수는 빈 문자열이 된다(Houdini 동작 그대로)."""
    text = _normalize(raw)
    return hou.text.expandString(text) if text else ""


def to_path(raw: str | Path) -> Path:
    """파일시스템과 HOM 에 넘길 전개판."""
    return Path(expand(raw))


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


def require_resolved(raw: str | Path) -> None:
    """모든 변수가 풀리는지. 쓰기 전에 부른다 - 안 풀리면 엉뚱한 곳에 쓴다."""
    names = unresolved_vars(raw)
    if names:
        listed = ", ".join(f"${name}" for name in names)
        raise ValueError(
            f"Cannot resolve path: {to_parm(raw)}. {listed} expands to an empty string "
            f"and vanishes from the path. Check the variable name or pass an absolute path."
        )


def has_sequence_token(raw: str | Path) -> bool:
    return SEQUENCE_TOKENS.search(_normalize(raw)) is not None


def sequence_glob(raw: str | Path) -> str:
    """시퀀스 토큰을 `*` 로 바꾼 전개판 패턴. 토큰 사이 조각만 전개한다."""
    text = _normalize(raw)
    parts: list[str] = []
    last = 0
    for match in SEQUENCE_TOKENS.finditer(text):
        parts.append(globmod.escape(expand(text[last : match.start()])))
        parts.append("*")
        last = match.end()
    parts.append(globmod.escape(expand(text[last:])))
    return "".join(parts)


def resolve_files(raw: str | Path, limit: int = MAX_SEQUENCE_FILES) -> list[Path]:
    """참조 하나가 실제로 가리키는 파일들. 시퀀스면 있는 것만 센다."""
    if not has_sequence_token(raw):
        target = to_path(raw)
        return [target] if target.is_file() else []
    found: list[Path] = []
    for hit in globmod.iglob(sequence_glob(raw)):
        path = Path(hit)
        if path.is_file():
            found.append(path)
            if len(found) >= limit:
                break
    return sorted(found)


def describe(raw: str | Path) -> dict[str, Any]:
    """툴 응답에 넣을 경로 묶음. `path` 가 정본(원문)이다."""
    entry: dict[str, Any] = {"path": to_parm(raw)}
    if has_sequence_token(raw):
        files = resolve_files(raw)
        entry["sequence"] = True
        entry["pattern"] = Path(sequence_glob(raw)).as_posix()
        entry["file_count"] = len(files)
        entry["exists"] = bool(files)
    else:
        resolved = to_path(raw)
        entry["resolved"] = resolved.as_posix()
        entry["exists"] = resolved.exists()
    missing = unresolved_vars(raw)
    if missing:
        entry["unresolved"] = missing
    return entry


def require_hfs_bin(name: str) -> Path:
    """`$HFS/bin` 의 실행 파일. shutil.which 가 Windows 의 PATHEXT 를 봐 준다."""
    hfs = expand("$HFS")
    found = shutil.which(name, path=str(Path(hfs) / "bin")) if hfs else None
    if found is None:
        raise RuntimeError(
            f"{name} not found in $HFS/bin ({hfs or '$HFS is unset'}). "
            f"Check that the Houdini installation is intact."
        )
    return Path(found)
