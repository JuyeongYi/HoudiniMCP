"""무엇이 잘못됐는지 알아내는 툴들.

노드를 만들고 연결했는데 결과가 안 나올 때, 지금까지는 뷰포트를 보고 짐작하는
수밖에 없었다. 에러는 노드에 붙어 있으므로 읽으면 된다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import time
from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import MAX_TEXT, messages, require, walk
from .context import collect_referenced

MAX_NODES = 500

_messages = messages
"""analyze·explain 이 예전 이름으로 쓴다."""


@tool()
def node_errors(path: str) -> dict[str, Any]:
    """노드 하나의 에러와 경고를 읽기만 한다. 쿡하지 않는다 - 가장 가벼운 확인.

    쿡하지 않은 노드는 메시지가 비어 있을 수 있다(cook_count 가 0). 그럴 때는
    cook_node 로 쿡해서 본다. 쿡 시간·시간 의존 여부까지 보려면 cook_node(cook=False)
    (메시지도 함께 준다), 씬 전체에서 에러 난 노드를 찾으려면 find_error_nodes.

    Args:
        path: 노드 경로.
    """
    node = require(path)
    result: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
    }
    count = getattr(node, "cookCount", None)
    if count is not None:
        try:
            result["cook_count"] = count()
            result["cooked"] = count() > 0
        except hou.OperationFailed:
            pass
    result.update(messages(node))
    if "errors" not in result and "warnings" not in result:
        result["clean"] = True
        if result.get("cooked") is False:
            result["note"] = "한 번도 쿡되지 않아 메시지가 없을 수 있습니다. cook_node 로 쿡해 보세요."
    return result


@tool()
def find_error_nodes(root: str = "/", depth: int = 4) -> dict[str, Any]:
    """범위 안에서 에러나 경고가 붙은 노드를 찾는다. 씬이 이상한데 어디가 문제인지 모를 때 먼저 부른다.

    기본 범위는 씬 전체(/obj, /out, /stage, /mat ...)다. 느리면 root 를 좁힌다.

    Args:
        root: 훑기 시작할 경로. 예: "/", "/obj/castle", "/stage"
        depth: 하위 네트워크를 몇 단계까지 따라 들어갈지.
    """
    scope = require(root)
    found = []
    scanned = 0
    for node, _level in walk(scope, depth, MAX_NODES):
        scanned += 1
        found_messages = messages(node)
        if found_messages:
            found.append({
                "path": node.path(),
                "type": node.type().name(),
                "comment": node.comment(),
                **found_messages,
            })
    return {
        "root": scope.path(),
        "scanned": scanned,
        "problem_count": len(found),
        "nodes": found,
        "truncated": scanned >= MAX_NODES,
    }


def _cook_state(node: hou.Node) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for key, attr in (
        ("cook_count", "cookCount"),
        # 걸린 시간은 lastCookTime() 이다(밀리초). cookTime 은 이 HOM 에 없다(실측 확인).
        ("last_cook_ms", "lastCookTime"),
        ("needs_cook", "needsToCook"),
        ("time_dependent", "isTimeDependent"),
        ("bypassed", "isBypassed"),
        ("hard_locked", "isHardLocked"),
    ):
        method = getattr(node, attr, None)
        if method is None:
            continue
        try:
            out[key] = method()
        except hou.OperationFailed:
            pass
    return out


@tool()
def cook_node(path: str, force: bool = False, cook: bool = True) -> dict[str, Any]:
    """노드를 쿡해서 실제로 계산되는지 확인한다. cook=False 면 쿡하지 않고 쿡 상태만 본다.

    에러·경고 메시지만 필요하면 node_errors 가 더 가볍다(쿡하지 않는다).

    에러는 쿡해야 드러나는 경우가 많다. 무거운 노드면 오래 걸릴 수 있다. 쿡 횟수·
    마지막 쿡 시간·시간 의존 여부도 함께 준다.

    Args:
        path: 노드 경로.
        force: 이미 쿡된 노드도 다시 쿡한다.
        cook: False 면 쿡하지 않고 지금 상태(쿡 횟수, 걸린 시간, 에러)만 읽는다.
    """
    node = require(path)
    result: dict[str, Any] = {"path": node.path(), "type": node.type().name(), "comment": node.comment()}
    if cook:
        started = time.time()
        try:
            node.cook(force=force)
        except hou.OperationFailed as exc:
            result["cook_failed"] = str(exc).splitlines()[0][:MAX_TEXT]
        result["seconds"] = round(time.time() - started, 3)
    result.update(_cook_state(node))
    result.update(messages(node))

    getter = getattr(node, "geometry", None)
    if getter is not None and cook:
        try:
            geo = getter()
        except hou.OperationFailed:
            geo = None
        if geo is not None:
            result["points"] = geo.pointCount()
            result["prims"] = geo.primCount()
    return result


def _has_flags(node: hou.Node) -> bool:
    return any(getattr(node, attr, None) is not None for attr in ("isDisplayFlagSet", "isRenderFlagSet"))


def _flagged(node: hou.Node) -> bool:
    for attr in ("isDisplayFlagSet", "isRenderFlagSet"):
        method = getattr(node, attr, None)
        if method is None:
            continue
        try:
            if method():
                return True
        except hou.OperationFailed:
            pass
    return False


@tool()
@undoable("Delete unused nodes")
def delete_unused(parent: str, keep: list[str] | None = None, dry_run: bool = True) -> dict[str, Any]:
    """결과에 기여하지 않는 노드를 찾고, dry_run=False 면 지운다. 기본은 목록만 준다.

    시행착오로 만든 노드가 네트워크에 남아 있을 때 정리용이다. 남기는 것:

    - display·render 플래그가 걸린 노드와 그 입력 조상
    - 씬 어디서든 참조하는 노드와 그 조상 - Object Merge(objpath), ch() 식, 노드 경로
      파라미터로 가리키는 것. 입력 연결만 보면 이것들을 지운다.
      씬이 커서 이 검사가 상한에 걸리면 결과에 scan_truncated 가 붙고 dry_run=False 는 거절된다.
    - keep 에 준 이름

    플래그 개념이 없는 네트워크(matnet/VOP, /out 의 ROP, 대부분의 LOP·DOP)는 거절한다 -
    "결과"가 무엇인지 알 수 없어 전부 지우게 된다.

    Args:
        parent: 정리할 네트워크 경로. 예: /obj/castle
        keep: 무조건 남길 노드 이름들.
        dry_run: True(기본)면 지우지 않고 지울 목록만 돌려준다. 확인한 뒤 False 로 다시 부른다.
    """
    network = require(parent)
    children = list(network.children())
    if children and not any(_has_flags(child) for child in children):
        raise ValueError(
            f"{network.path()} ({network.childTypeCategory().name()} 네트워크)의 노드에는 "
            f"display/render 플래그가 없어 무엇이 결과인지 알 수 없습니다. 이런 네트워크는 "
            f"자동으로 정리하지 않습니다 - network_overview 와 node_references 로 보고 "
            f"delete_node 로 하나씩 지우세요."
        )
    protected: set[str] = set(keep or [])
    unknown_keep = [name for name in protected if network.node(name) is None]

    anchors = [child for child in children if _flagged(child)]
    if not anchors:
        raise ValueError(
            f"{network.path()} 에 display/render 플래그가 걸린 노드가 없습니다. 결과가 무엇인지 "
            f"정할 수 없어 아무것도 지우지 않습니다. set_flags 로 결과 노드를 먼저 지정하세요."
        )

    # 씬 전체에서 이 네트워크의 노드를 가리키는 참조(objpath, ch(), 노드 경로 파라미터).
    referenced, scan_truncated = collect_referenced(network)
    if scan_truncated and not dry_run:
        raise ValueError(
            "씬이 커서 역참조 검사가 상한에서 멈췄습니다. 이 네트워크의 노드를 가리키는 참조를 "
            "다 확인하지 못했으므로 지우지 않습니다. dry_run=True 로 목록을 보고 "
            "node_references(direction='used_by') 로 확인한 뒤 delete_node 로 하나씩 지우거나, "
            "남길 노드를 keep 에 넣으세요."
        )
    seeds = anchors + [child for child in children if child.path() in referenced or child.name() in protected]

    alive: set[str] = set()
    for seed in seeds:
        alive.add(seed.name())
        try:
            for ancestor in seed.inputAncestors():
                if ancestor.parent() == network:
                    alive.add(ancestor.name())
        except hou.OperationFailed:
            pass

    doomed = [child for child in children if child.name() not in alive]
    result: dict[str, Any] = {
        "parent": network.path(),
        "dry_run": dry_run,
        "kept": sorted(alive),
        "kept_by_reference": sorted(
            c.name() for c in children if c.path() in referenced and c not in anchors
        ),
        "removed" if not dry_run else "would_remove": [
            {"name": c.name(), "type": c.type().name(), "comment": c.comment()} for c in doomed
        ],
        "count": len(doomed),
    }
    if unknown_keep:
        result["unknown_keep"] = unknown_keep
    if scan_truncated:
        result["scan_truncated"] = True
        result["warning"] = (
            "씬이 커서 역참조 검사를 끝까지 하지 못했습니다. 목록의 노드 중 다른 곳에서 "
            "참조하는 것이 있을 수 있습니다. dry_run=False 는 거절됩니다."
        )
    if dry_run:
        result["note"] = "지우지 않았습니다. 목록이 맞으면 dry_run=False 로 다시 부르세요. Undo 로도 되돌릴 수 있습니다."
        return result
    for child in doomed:
        child.destroy()
    return result
