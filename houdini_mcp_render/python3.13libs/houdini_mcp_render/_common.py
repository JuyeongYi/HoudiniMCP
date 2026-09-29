"""Houdini helpers shared by the render pack. No tools here.

경로 전개와 `$HFS/bin` 조회는 `_paths` 에 있다(base 에서 복사 - 팩은 서로 import 하지 않는다).

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from pathlib import Path

import hou

MAX_TEXT = 1200
"""로그 한 줄이 응답을 잡아먹지 않도록 자르는 길이."""


def require_node(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


def require_lop(path: str) -> hou.LopNode:
    """LOP 노드를 얻는다. 아니면 어디를 봐야 하는지 알려 준다."""
    node = require_node(path)
    if not isinstance(node, hou.LopNode):
        raise ValueError(
            f"{path} is not a LOP node (category={node.type().category().name()}). "
            f"Pass a LOP path under /stage, e.g. /stage/karmarendersettings1"
        )
    return node


def lop_stage(node: hou.LopNode):
    """LOP 노드가 만들어 내는 USD 스테이지.

    쿡을 강제한다. 쿡하지 않은 LOP 는 스테이지가 비어 있어서, 라이트가 없다는
    잘못된 진단을 내게 된다.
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
    """출력 경로의 디렉토리에 쓸 수 있는지. (가능한가, 이유) 를 돌려준다."""
    parent = path.parent
    if parent.exists():
        if not parent.is_dir():
            return False, f"{parent} is not a directory."
        return True, "It already exists."
    # USD Render ROP 의 mkpath(husk --make-output-path)가 만들어 준다. 만들 수 있는 자리인지만 본다.
    for ancestor in parent.parents:
        if ancestor.exists():
            return True, f"It will be created under {ancestor}."
    return False, f"No parent directory exists under which {parent} could be created."


def clip(text: str, limit: int = MAX_TEXT) -> str:
    return text if len(text) <= limit else text[:limit] + "…"
