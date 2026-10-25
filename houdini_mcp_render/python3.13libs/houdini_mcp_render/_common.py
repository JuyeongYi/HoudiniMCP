"""Houdini helpers shared by the render pack. No tools here.

Path expansion and the `$HFS/bin` lookup are in `_paths` (copied from base - packs do not import each other).

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from pathlib import Path

import hou

MAX_TEXT = 1200
"""Length at which a log line is cut so that it does not swallow the response."""


def require_node(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


def require_lop(path: str) -> hou.LopNode:
    """Get a LOP node. Otherwise tell where to look."""
    node = require_node(path)
    if not isinstance(node, hou.LopNode):
        raise ValueError(
            f"{path} is not a LOP node (category={node.type().category().name()}). "
            f"Pass a LOP path under /stage, e.g. /stage/karmarendersettings1"
        )
    return node


def lop_stage(node: hou.LopNode):
    """The USD stage a LOP node produces.

    Forces a cook. A LOP that has not been cooked has an empty stage, which would lead to a
    wrong diagnosis that there are no lights.
    """
    try:
        node.cook(force=False)
    except hou.OperationFailed as exc:
        raise RuntimeError(
            f"Could not cook {node.path()}: {str(exc).splitlines()[0][:MAX_TEXT]}. "
            f"See the cause with node_errors."
        ) from exc
    stage = node.stage()
    if stage is None:
        raise RuntimeError(
            f"Could not read the stage of {node.path()}. First check that the "
            f"node cooks, with cook_node."
        )
    return stage


def writable_dir(path: Path) -> tuple[bool, str]:
    """Whether the directory of the output path is writable. Returns (possible, reason)."""
    parent = path.parent
    if parent.exists():
        if not parent.is_dir():
            return False, f"{parent} is not a directory."
        return True, "It already exists."
    # The USD Render ROP's mkpath (husk --make-output-path) creates it. We only check that it is a place that can be created.
    for ancestor in parent.parents:
        if ancestor.exists():
            return True, f"It will be created under {ancestor}."
    return False, f"No parent directory exists under which {parent} could be created."


def clip(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[:limit] + "…"
