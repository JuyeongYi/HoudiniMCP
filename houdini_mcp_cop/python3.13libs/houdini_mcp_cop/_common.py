"""Small helpers used only inside the COP pack (ROP reuse, frame range, name sanitizing). No tools here.

Packs are fully independent of each other, so `houdini_mcp_base` is not imported (repository rule).
`ensure_rop`/`set_range` here were copied from `houdini_mcp_base/rop.py`, only the parts this
pack needs - that one is a general version with background execution, and this one handles only
a single `image` ROP, so it is much smaller. The repository rule allows code duplication
(only MCP tool duplication is forbidden).

What is here is not a tool - this module is not put in `TOOL_MODULES`.
"""

from __future__ import annotations

import re
from typing import Any

import hou

FRAME_PARMS = ("f1", "f2", "f3")
"""Frame-range parameters of a ROP. Their default is a $FSTART/$FEND expression, so it must be cleared before writing."""

_FRAME_TOKEN = re.compile(r"\$\{?F\d*\}?", re.IGNORECASE)
"""The spot where the frame number goes in a file name. If absent when baking several frames, the last
frame overwrites the earlier ones. The full token regex of base/paths.py (including UDIM and printf)
has no use here, so only $F is looked at."""

_NAME_BAD_CHARS = re.compile(r"[^A-Za-z0-9_]+")


def has_frame_token(text: str) -> bool:
    return bool(_FRAME_TOKEN.search(text))


def sanitize_name(label: str) -> str:
    """Tidy a COP output name so it can be used as a Houdini node name.

    Houdini does not accept a node name that starts with a digit, so a prefix is added.
    """
    cleaned = _NAME_BAD_CHARS.sub("_", label).strip("_") or "layer"
    if cleaned[0].isdigit():
        cleaned = f"o_{cleaned}"
    return cleaned


def ensure_rop(parent: str, node_type: str, name: str, comment: str) -> hou.RopNode:
    """Reuse a ROP with the same name if it exists, otherwise create one.

    Keeps `image1`, `image2` from piling up each time the same output is exported again.
    (Behaves the same as `ensure_rop` in base/rop.py.)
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
    """Set the frame range. If start is absent, bake only the current frame.

    First clear the default expression ($FSTART/$FEND) of `f1`/`f2`/`f3`. If not cleared,
    the expression wins even when a value is set (measured, same as base/rop.py).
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
        parm.deleteAllKeyframes()  # Clear the default expression ($FSTART etc.).
        parm.set(float(value))
    return {"mode": "range", "start": start, "end": end, "step": step}


def frame_list(start: float, end: float, step: float, limit: int) -> list[float]:
    frames: list[float] = []
    frame = start
    while frame <= end + 1e-6 and len(frames) < limit:
        frames.append(round(frame, 6))
        frame += step
    return frames
