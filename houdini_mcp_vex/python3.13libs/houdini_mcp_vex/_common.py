"""이 팩이 쓰는 경로 헬퍼. 툴은 없다.

팩은 서로 완전히 독립이어야 한다(CLAUDE.md 툴 팩
분리 규칙) - `houdini_mcp_base` 를 import 하지 않는다. 원본은
`houdini_mcp_base/paths.py` 에 있고 실측 메모도 거기가 더 자세하다. 여기서는
이 팩이 실제로 쓰는 만큼만 옮겼다 - vcc 의 `-I`(include 디렉토리)와 OpenCL
`kernelfile` 파라미터를 풀고 확인하는 데 쓴다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/text.html
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

import hou

MAX_SIBLINGS = 8
"""없는 디렉토리를 알릴 때 보여 줄 같은 곳의 다른 이름 수."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")


def _normalize(raw: str | Path) -> str:
    """구분자를 슬래시로. hou.text.expandString 이 역슬래시를 이스케이프로
    읽어 경로를 망가뜨리므로(실측, houdini_mcp_base/paths.py 참고) 전개 전에
    반드시 거친다.
    """
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def expand(raw: str | Path) -> str:
    """Houdini 변수를 푼다. 예외를 던지지 않는다 - 모르는 변수는 빈 문자열이 된다."""
    text = _normalize(raw)
    return hou.text.expandString(text) if text else ""


def to_path(raw: str | Path) -> Path:
    """파일시스템에 넘길 전개판."""
    return Path(expand(raw))


def unresolved_vars(raw: str | Path) -> list[str]:
    """빈 문자열로 풀리는 변수 이름들. 비어 있으면 전부 풀린다."""
    names: list[str] = []
    for match in _VAR.finditer(_normalize(raw)):
        name = match.group(1) or match.group(2)
        if name in names:
            continue
        if hou.text.expandString(f"${name}") == "":
            names.append(name)
    return names


def require_dir(raw: str | Path) -> Path:
    """있는 디렉토리의 전개판. 없으면 무엇이 문제인지 알려 준다."""
    resolved = to_path(raw)
    if resolved.is_dir():
        return resolved

    missing = unresolved_vars(raw)
    if missing:
        listed = ", ".join(f"${name}" for name in missing)
        raise ValueError(
            f"No such directory: {resolved.as_posix()}. "
            f"{listed} expanded to an empty string and vanished from the path. Check the variable names."
        )
    if resolved.exists():
        raise ValueError(f"{resolved.as_posix()} is a file, not a directory.")

    hint = ""
    parent = resolved.parent
    if parent.is_dir():
        siblings = sorted(p.name for p in parent.iterdir())[:MAX_SIBLINGS]
        if siblings:
            hint = f" Entries in the same directory: {', '.join(siblings)}"
    raise ValueError(f"No such directory: {resolved.as_posix()}.{hint}")


def hfs_bin(name: str) -> Path | None:
    """`$HFS/bin` 의 실행 파일. 없으면 None.

    shutil.which 가 Windows 의 PATHEXT 를 봐서 `.exe` 를 찾아 준다. 확장자를
    손으로 붙이지 않는다.
    """
    hfs = expand("$HFS")
    if not hfs:
        return None
    found = shutil.which(name, path=str(Path(hfs) / "bin"))
    return Path(found) if found else None


def help_zip(name: str) -> Path | None:
    """`$HFS/houdini/help` 아래의 도움말 zip. 없으면 None.

    Args:
        name: zip 파일 이름. 예: "vex.zip", "expressions.zip"
    """
    hfs = expand("$HFS")
    if not hfs:
        return None
    candidate = Path(hfs) / "houdini" / "help" / name
    return candidate if candidate.is_file() else None
