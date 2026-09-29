r"""Path helpers (no tools; not listed in TOOL_MODULES).

`houdini_mcp_base.paths` 에서 이 팩이 쓰는 부분만 복사했다. 팩은 서로 독립이라
다른 툴 팩을 import 하지 않는다(코드 중복은 허용, 툴 중복은 불허). 규칙과 실측은
base 쪽 모듈 docstring 과 같다 — 요점만 남긴다.

- 원문(`$HIP/geo/wall.$F4.bgeo.sc`)이 정본이다. 노드 파라미터에는 원문을
  (`to_parm`), 파일시스템과 HOM 에는 전개판(`to_path`)을 넘긴다.
- `hou.text.expandString` 은 예외를 던지지 않는다. **모르는 변수는 조용히 빈
  문자열이 된다.** 쓰기 전에 `require_resolved` 로 막는다.
- `expandString` 은 역슬래시를 이스케이프로 읽는다. 그래서 전개 전에 os.sep 을
  슬래시로 바꾼다(`_normalize`).
- `$FPS` `$FSTART` `$FEND` 는 프레임 토큰이 아니다. `$F` 로 시작한다고 시퀀스로
  보지 않는다.
- `Path("$HIP/geo")` 는 변수를 모른다. 원문을 Path 로 만들어 mkdir 하지 않는다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/text.html
"""

from __future__ import annotations

import glob as globmod
import os
import re
import shutil
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

import hou

MAX_SEQUENCE_FILES = 5000
"""시퀀스 하나에서 셀 파일 수 상한. 캐시 디렉토리를 통째로 훑지 않기 위해서."""

# --------------------------------------------------------------------------
# 토큰
# --------------------------------------------------------------------------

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
"""프레임·타일마다 값이 달라지는 토큰 전부. 글롭으로 바꿔 실제 파일을 센다."""

_UDIM_GLOB = "[0-9]" * 4

CONTEXT_VARS = frozenset(
    {"SF", "ST", "SFPS", "TIMESTEP", "SNOBJ", "OBJ", "OBJID", "OBJNAME", "DOPNET"}
)
"""쿡 문맥 안에서만 값이 있는 변수. 밖에서는 빈 문자열이라 모르는 변수와 구별되지 않는다."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


# --------------------------------------------------------------------------
# 원문 / 전개판
# --------------------------------------------------------------------------


def _normalize(raw: str | Path) -> str:
    """구분자를 슬래시로, 앞뒤 공백을 걷는다. 전개 전에 반드시 거친다."""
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
    """노드 파라미터에 넣을 원문. 변수는 그대로, 구분자는 슬래시.

    역슬래시가 든 경로를 ROP 파라미터에 넣으면 쓰기가 실패한다(실측).
    """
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


# --------------------------------------------------------------------------
# 시퀀스
# --------------------------------------------------------------------------


def has_sequence_token(raw: str | Path) -> bool:
    return SEQUENCE_TOKENS.search(_normalize(raw)) is not None


def sequence_glob(raw: str | Path) -> str:
    """시퀀스 토큰을 글롭 와일드카드로 바꾼 전개판 패턴.

    토큰 치환이 전개보다 먼저다. 전개를 먼저 하면 `$F4` 가 현재 프레임 숫자로
    굳는다.
    """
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


# --------------------------------------------------------------------------
# 응답과 검사
# --------------------------------------------------------------------------


def file_stat(path: Path) -> dict[str, Any]:
    """존재·크기·수정시각. 없으면 exists=False 만."""
    try:
        info = path.stat()
    except OSError:
        return {"exists": False}
    return {
        "exists": True,
        "bytes": info.st_size,
        "modified": datetime.fromtimestamp(info.st_mtime, timezone.utc)
        .astimezone()
        .isoformat(timespec="seconds"),
    }


def _vars_hint(raw: str | Path) -> str:
    names = unresolved_vars(raw)
    if not names:
        return ""
    listed = ", ".join(f"${name}" for name in names)
    return f" {listed} expanded to an empty string and vanished from the path. Check the variable names."


def require_resolved(raw: str | Path) -> None:
    """모든 변수가 풀리는지. 쓰기 전에 부른다 - 안 풀리면 엉뚱한 곳에 쓴다."""
    hint = _vars_hint(raw)
    if hint:
        raise ValueError(f"Cannot resolve the path: {to_parm(raw)}.{hint}")


def require_absent(target: Path, overwrite: bool, what: str = "file") -> None:
    """이미 있는 것을 말없이 덮어쓰지 않는다."""
    if target.exists() and not overwrite:
        raise ValueError(
            f"The {what} already exists: {target.as_posix()}. Pass overwrite=True to "
            f"replace it (existing work is never overwritten silently)."
        )


def ensure_parent(target: Path) -> None:
    """전개판의 부모 디렉토리를 만든다. 원문을 Path 로 만들어 mkdir 하지 않는다."""
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise ValueError(
            f"Could not create the output directory: {target.parent.as_posix()} ({exc}). "
            f"Check that the path is writable."
        ) from exc


def prepare_output(
    raw: str | Path, overwrite: bool, frame: float | None = None
) -> Path:
    """출력 경로를 확정하고 부모 디렉토리를 만든다. 전개판을 돌려준다."""
    require_resolved(raw)
    target = to_path(raw, frame)
    if not target.name:
        raise ValueError(
            f"No file name in {to_parm(raw)!r}. Pass a file path, not a directory."
        )
    require_absent(target, overwrite)
    ensure_parent(target)
    return target


# --------------------------------------------------------------------------
# $HFS
# --------------------------------------------------------------------------


def hfs_bin(name: str) -> Path | None:
    """`$HFS/bin` 의 실행 파일. 없으면 None. PATHEXT 는 shutil.which 가 본다."""
    hfs = expand("$HFS")
    if not hfs:
        return None
    found = shutil.which(name, path=str(Path(hfs) / "bin"))
    return Path(found) if found else None


def require_hfs_bin(name: str) -> Path:
    found = hfs_bin(name)
    if found is None:
        raise RuntimeError(
            f"{name} not found in $HFS/bin ({expand('$HFS') or '$HFS not set'}). "
            f"Check that the Houdini installation is intact."
        )
    return found


def run_hfs_tool(
    name: str, args: Sequence[str], timeout: float = 60.0
) -> dict[str, Any]:
    """`$HFS/bin` 의 CLI 를 돌려 결과를 돌려준다. 예외를 던지지 않는다.

    출력은 UTF-8 로 읽는다. 로케일 기본 코덱(한국어 Windows 는 cp949)으로 읽으면
    디코딩에서 깨진다.
    """
    exe = hfs_bin(name)
    if exe is None:
        return {"available": False, "reason": f"{name} is not in $HFS/bin."}
    try:
        proc = subprocess.run(
            [str(exe), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        return {"available": True, "ok": False, "error": str(exc)}
    return {
        "available": True,
        "ok": proc.returncode == 0,
        "returncode": proc.returncode,
        "stdout": proc.stdout,
        "stderr": proc.stderr.strip()[:2000],
    }
