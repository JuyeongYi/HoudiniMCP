"""Small helpers used only inside the COP pack (ROP reuse, frame range, name sanitizing). No tools here.

팩은 서로 완전히 독립이라 `houdini_mcp_base` 를 import 하지 않는다(저장소 규칙).
여기 있는 `ensure_rop`/`set_range` 는 `houdini_mcp_base/rop.py` 에서 이 팩에
필요한 부분만 복사했다 - 그쪽은 백그라운드 실행까지 갖춘 범용 버전이고, 여기는
`image` ROP 하나만 다루므로 훨씬 작다. 코드 중복은 저장소 규칙이 허용한다
(MCP 툴 중복만 금지).

여기 있는 것은 툴이 아니다 - `TOOL_MODULES` 에 이 모듈을 넣지 않는다.
"""

from __future__ import annotations

import re
from typing import Any

import hou

FRAME_PARMS = ("f1", "f2", "f3")
"""ROP 의 프레임 범위 파라미터. 기본값이 $FSTART/$FEND 식이라 지우고 써야 한다."""

_FRAME_TOKEN = re.compile(r"\$\{?F\d*\}?", re.IGNORECASE)
"""파일 이름에 프레임 번호가 들어가는 자리. 여러 프레임을 구울 때 없으면 마지막
프레임이 앞의 것을 덮어쓴다. base/paths.py 의 전체 토큰 정규식(UDIM·printf 까지)은
여기서 쓸 일이 없어 $F 만 본다."""

_NAME_BAD_CHARS = re.compile(r"[^A-Za-z0-9_]+")


def has_frame_token(text: str) -> bool:
    return bool(_FRAME_TOKEN.search(text))


def sanitize_name(label: str) -> str:
    """COP 출력 이름을 Houdini 노드 이름으로 쓸 수 있게 다듬는다.

    숫자로 시작하면 Houdini 가 노드 이름으로 받지 않으므로 접두사를 붙인다.
    """
    cleaned = _NAME_BAD_CHARS.sub("_", label).strip("_") or "layer"
    if cleaned[0].isdigit():
        cleaned = f"o_{cleaned}"
    return cleaned


def ensure_rop(parent: str, node_type: str, name: str, comment: str) -> hou.RopNode:
    """이름이 같은 ROP 이 있으면 다시 쓰고, 없으면 만든다.

    같은 출력을 다시 내보낼 때마다 `image1`, `image2` 가 쌓이지 않게 한다.
    (base/rop.py 의 `ensure_rop` 과 동작이 같다.)
    """
    network = hou.node(parent)
    if network is None:
        raise ValueError(f"No such network: {parent}")
    existing = network.node(name)
    if existing is not None:
        if existing.type().name() != node_type:
            raise ValueError(
                f"{existing.path()} is a {existing.type().name()}, not {node_type}, "
                f"so it cannot be reused. Pass a different name."
            )
        existing.setComment(comment)
        existing.setGenericFlag(hou.nodeFlag.DisplayComment, True)
        return existing
    rop = network.createNode(node_type, name)
    rop.setComment(comment)
    rop.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    rop.moveToGoodPosition()
    return rop


def set_range(rop: hou.RopNode, start: float | None, end: float | None, step: float = 1.0) -> dict[str, Any]:
    """프레임 범위를 건다. start 가 없으면 현재 프레임 하나만 굽는다.

    `f1`/`f2`/`f3` 의 기본 식($FSTART/$FEND)을 먼저 지운다. 지우지 않으면 값을
    넣어도 식이 이긴다(실측, base/rop.py 와 같다).
    """
    trange = rop.parm("trange")
    if start is None:
        if trange is not None:
            trange.set(0)
        return {"mode": "current_frame", "frame": hou.frame(), "start": hou.frame(), "end": hou.frame(), "step": 1.0}
    if end is None:
        end = start
    if end < start:
        raise ValueError(f"end ({end:g}) is before start ({start:g}).")
    if step <= 0:
        raise ValueError(f"step must be greater than 0: {step:g}")
    if trange is not None:
        trange.set(1)
    for parm_name, value in zip(FRAME_PARMS, (start, end, step)):
        parm = rop.parm(parm_name)
        if parm is None:
            continue
        parm.deleteAllKeyframes()  # 기본 식($FSTART 등)을 지운다.
        parm.set(float(value))
    return {"mode": "range", "start": start, "end": end, "step": step}


def frame_list(start: float, end: float, step: float, limit: int) -> list[float]:
    frames: list[float] = []
    frame = start
    while frame <= end + 1e-6 and len(frames) < limit:
        frames.append(round(frame, 6))
        frame += step
    return frames
