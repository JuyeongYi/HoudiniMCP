"""Disk-output helpers (ROP path and frame-range handling; no tools here).

디스크 출력 헬퍼. 툴은 없다 - TOOL_MODULES 에 넣지 않는다.

팩은 서로 독립이라(`CLAUDE.md` "팩은 서로 완전히 독립이다") base 의 `rop.py`,
`paths.py` 를 import 하지 않고 이 팩이 쓰는 부분만 옮겨 왔다. 코드 중복은 허용이다.

실측(Houdini 22.0.368)으로 확인한 것이 전제다.

- ROP 의 `f1`/`f2` 에는 `$FSTART`/`$FEND` 식이 걸려 있다. 식을 지우지 않고 값을
  넣으면 식이 이긴다. `kinefx::motionclip` 의 `framerange` 도 마찬가지였다.
- `hou.text.expandString` 은 역슬래시를 이스케이프로 읽고, 모르는 변수를 조용히
  빈 문자열로 만든다. 그래서 슬래시로 바꾼 뒤 전개하고, 풀리지 않는 변수를 막는다.
- 파라미터에는 원문(`$HIP/...`)을 건다. 씬을 옮겨도 풀리게 하려는 것이다.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any, Sequence

import hou

FRAME_PARMS = ("f1", "f2", "f3")
"""ROP 의 프레임 범위 파라미터. 기본값이 식이라 지우고 써야 한다."""

_VAR = re.compile(r"\$\{([A-Za-z_][A-Za-z0-9_]*)\}|\$([A-Za-z_][A-Za-z0-9_]*)")
_FRAME_VAR = re.compile(r"(?:SF|FF|F)\d*")


def to_parm(raw: str) -> str:
    """노드 파라미터에 넣을 원문. 변수는 그대로 두고 구분자만 슬래시로 바꾼다.

    역슬래시가 든 경로를 ROP 파라미터에 넣으면 쓰기가 실패한다(base 실측).
    """
    text = str(raw).strip()
    if os.sep != "/":
        text = text.replace(os.sep, "/")
    return text


def expand(raw: str) -> Path:
    """파일시스템에 넘길 전개판."""
    return Path(hou.text.expandString(to_parm(raw)))


def require_resolved(raw: str, what: str) -> None:
    """빈 문자열로 풀리는 변수가 있으면 막는다. 그대로 두면 루트 같은 엉뚱한 곳에 쓴다."""
    missing: list[str] = []
    for match in _VAR.finditer(to_parm(raw)):
        name = match.group(1) or match.group(2)
        if _FRAME_VAR.fullmatch(name) or name in missing:
            continue
        if hou.text.expandString(f"${name}") == "":
            missing.append(name)
    if missing:
        raise ValueError(
            f"The {what} path {raw!r} uses {', '.join('$' + n for n in missing)}, which "
            f"does not resolve (it expands to an empty string). Pass an absolute path or a "
            f"$HIP-relative path."
        )


def has_frame_expressions(node: hou.Node, names: Sequence[str] = FRAME_PARMS[:2]) -> bool:
    """프레임 범위 파라미터에 식($FSTART 등)이 걸려 있는지."""
    for name in names:
        parm = node.parm(name)
        if parm is None:
            continue
        try:
            parm.expression()
        except hou.OperationFailed:
            continue
        return True
    return False


def set_values(node: hou.Node, values: dict[str, float]) -> None:
    """식을 지우고 값을 건다. 식을 남기면 넣은 값이 무시된다(실측)."""
    for name, value in values.items():
        parm = node.parm(name)
        if parm is None:
            raise ValueError(
                f"{node.type().name()} has no parameter {name}. Check the node type."
            )
        parm.deleteAllKeyframes()
        parm.set(value)


def parse_range(frame_range: Sequence[float] | None) -> tuple[float, float, float] | None:
    """[start, end] 또는 [start, end, step] 을 검사해서 튜플로."""
    if frame_range is None:
        return None
    values = [float(v) for v in frame_range]
    if len(values) == 2:
        values.append(1.0)
    if len(values) != 3:
        raise ValueError(
            f"frame_range must be [start, end] or [start, end, step]: {list(frame_range)}"
        )
    start, end, step = values
    if end < start:
        raise ValueError(f"frame_range end ({end:g}) is before start ({start:g}).")
    if step <= 0:
        raise ValueError(f"frame_range step must be greater than 0: {step:g}")
    return start, end, step


def set_range(rop: hou.Node, frames: tuple[float, float, float]) -> dict[str, Any]:
    """ROP 의 f1/f2/f3 에 범위를 건다. 식을 먼저 지운다."""
    set_values(rop, dict(zip(FRAME_PARMS, frames)))
    return {"start": frames[0], "end": frames[1], "step": frames[2]}


def file_report(raw: str) -> dict[str, Any]:
    """쓴 파일이 실제로 있는지. 있다고 말하기 전에 디스크를 본다."""
    path = expand(raw)
    exists = path.is_file()
    return {
        "file": to_parm(raw),
        "resolved": path.as_posix(),
        "exists": exists,
        "bytes": path.stat().st_size if exists else 0,
    }
