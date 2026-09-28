"""노드 트리와 의존 관계를 한 번에 읽어 컨텍스트로 만드는 툴들.

`network_graph`(info 모듈)는 직접 연결(wire)만 본다. 하지만 Houdini 씬의 의존
관계는 그것만이 아니다. 실측해 보면 이렇다.

| 참조 방식 | inputConnections | inputAncestors(ref=True) | 이 모듈 |
|---|---|---|---|
| 직접 연결 | 잡힘 | 잡힘 | 잡힘 |
| Object Merge (`objpath1`) | 안 잡힘 | **안 잡힘** | 잡힘 |
| 파라미터 식 `ch("...")` | 안 잡힘 | **안 잡힘** | 잡힘 |

그래서 두 경로를 직접 훑는다.

  - 노드 참조 파라미터: `stringType() == NodeReference` 인 파라미터를
    `evalAsNodes()` 로 푼다. Object Merge, spare input, Fetch 등이 여기 걸린다.
  - 파라미터 식: 식 문자열에서 경로처럼 생긴 것을 뽑아 노드/파라미터로 푼다.

역방향(누가 나를 참조하나)을 알려 주는 API 는 없다(`dependents`, `references`,
`parmsReferencingThis` 모두 없음). 씬을 훑는 수밖에 없어서 범위를 받는다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import re
from typing import Any, Iterator, Literal

import hou

from houdini_mcp import tool

from ._common import require as _require_node
from ._common import walk as _common_walk

MAX_NODES = 400
"""한 번에 훑을 노드 수 상한. 큰 씬을 통째로 뱉으면 읽히지 않는다."""

MAX_SCAN = 3000
"""역방향 참조를 찾으려고 씬을 훑을 때의 상한. 목록으로 내지 않으므로 더 크다."""

_PATH_IN_EXPRESSION = re.compile(r"""["']([^"']*/[^"']*)["']""")
"""식 문자열 안에서 경로처럼 생긴 따옴표 구간."""


_require = _require_node


def _is_node_reference(parm: hou.Parm) -> bool:
    """노드 경로를 담는 문자열 파라미터인지."""
    template = parm.parmTemplate()
    string_type = getattr(template, "stringType", None)
    if string_type is None:
        return False
    try:
        return string_type() == hou.stringParmType.NodeReference
    except hou.OperationFailed:
        return False


def _resolve(owner: hou.Node, candidate: str) -> str | None:
    """경로 문자열을 노드 경로로 푼다. 파라미터 경로면 그 노드를 돌려준다.

    식 안의 상대 경로(`ch("../ctrl/scale")`, link_parms 의 기본값)는 식을 가진
    노드 기준이다. hou.parm/hou.node 는 hou.pwd() 기준이라 상대 경로를 놓치므로
    owner.parm/owner.node 로 푼다. 둘 다 절대 경로도 받는다.
    """
    try:
        parm = owner.parm(candidate)
    except hou.OperationFailed:
        parm = None
    if parm is not None:
        return parm.node().path()
    # 노드 경로이거나, 지금은 없는 파라미터를 가리키는 'node/parm' 이다. 뒤쪽은
    # 끊어진 채널 참조지만 노드는 여전히 식이 기대는 대상이라 지우면 안 된다.
    for path in (candidate, candidate.rsplit("/", 1)[0]):
        if not path:
            continue
        try:
            node = owner.node(path)
        except hou.OperationFailed:
            node = None
        if node is not None:
            return node.path()
    return None


def _references(node: hou.Node) -> Iterator[dict[str, Any]]:
    """이 노드가 참조하는 것들을 종류별로 낸다."""
    for connection in node.inputConnections():
        source = connection.inputNode()
        if source is None:
            # 서브넷의 간접 입력(부모의 입력 포트)에 이어진 연결이다. 노드가 아니다.
            continue
        yield {
            "kind": "input",
            "target": source.path(),
            "input_index": connection.inputIndex(),
            "output_index": connection.outputIndex(),
        }

    for parm in node.parms():
        if _is_node_reference(parm):
            raw = parm.evalAsString()
            if not raw:
                continue
            try:
                targets = parm.evalAsNodes()
            except hou.OperationFailed:
                targets = []
            if targets:
                for target in targets:
                    yield {
                        "kind": "parm",
                        "parm": parm.name(),
                        "target": target.path(),
                        "raw": raw,
                    }
            else:
                # 가리키는 대상이 없는 경우도 알려 준다. 끊어진 참조다.
                yield {"kind": "parm", "parm": parm.name(), "target": None, "raw": raw}

        try:
            expression = parm.expression()
        except hou.OperationFailed:
            continue
        seen: set[str] = set()
        for candidate in _PATH_IN_EXPRESSION.findall(expression):
            resolved = _resolve(node, candidate)
            if resolved is None or resolved in seen:
                continue
            seen.add(resolved)
            yield {
                "kind": "expression",
                "parm": parm.name(),
                "target": resolved,
                "expression": expression,
            }


def _walk(root: hou.Node, depth: int, limit: int = MAX_NODES) -> Iterator[tuple[hou.Node, int]]:
    """root 아래 노드를 깊이 제한을 두고 훑는다."""
    yield from _common_walk(root, depth, limit)


REFERENCE_SCAN_LIMIT = 10000
"""collect_referenced 가 훑는 노드 수 상한. 결과를 목록으로 내지 않으므로 MAX_SCAN 보다 크다."""


def collect_referenced(network: hou.Node) -> tuple[set[str], bool]:
    """씬 어디선가 입력 연결이 아닌 방식(노드 경로 파라미터, 식)으로 가리키는
    network 의 직속 자식 경로들과, 상한에 걸려 씬을 다 못 훑었는지 여부.
    delete_unused 가 참조되는 노드를 지키는 데 쓴다.

    역방향 API 가 없어 씬을 훑는다(REFERENCE_SCAN_LIMIT 까지). 잠긴 HDA 의 내부로는
    내려가지 않는다 - 바깥을 가리키는 값은 HDA 노드 자신의 (승격된) 파라미터에 있고,
    내부까지 훑으면 File Cache 같은 HDA 하나하나가 상한을 태운다.
    """
    prefix = network.path().rstrip("/") + "/"
    hits: set[str] = set()
    queue: list[tuple[hou.Node, int]] = [(child, 1) for child in hou.node("/").children()]
    scanned = 0
    while queue:
        if scanned >= REFERENCE_SCAN_LIMIT:
            return hits, True
        node, level = queue.pop(0)
        scanned += 1
        for ref in _references(node):
            if ref["kind"] == "input":
                continue
            target = ref.get("target")
            if not target or not target.startswith(prefix):
                continue
            child = target[len(prefix):].split("/", 1)[0]
            hits.add(prefix + child)
        if level >= 12 or node.isLockedHDA() or node.isInsideLockedHDA():
            continue
        queue.extend((child, level + 1) for child in node.children())
    return hits, False


Direction = Literal["uses", "used_by", "both"]


@tool()
def node_references(
    path: str, direction: Direction = "uses", root: str = "/", depth: int = 6
) -> dict[str, Any]:
    """노드의 의존 관계를 본다 - 무엇을 쓰는지(uses), 누가 이것을 쓰는지(used_by).

    직접 연결뿐 아니라 Object Merge 같은 노드 참조 파라미터와 파라미터 식까지
    포함한다. 노드가 왜 그 결과를 내는지, 지우면 무엇이 깨지는지 추적할 때 쓴다.

    used_by 는 Houdini 에 역방향 API 가 없어 root 아래를 훑는다. 넓게 잡으면 느리므로
    필요하면 root 를 좁힌다.

    Args:
        path: 노드 경로.
        direction: uses(이 노드가 참조하는 것) / used_by(이 노드를 참조하는 것) / both.
        root: used_by 를 찾을 때 훑을 범위. 기본은 씬 전체.
        depth: used_by 를 찾을 때 몇 단계까지 들어갈지.
    """
    node = _require(path)
    result: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "direction": direction,
    }
    if direction in ("uses", "both"):
        refs = list(_references(node))
        result["references"] = refs
        result["counts"] = {
            kind: sum(1 for r in refs if r["kind"] == kind)
            for kind in ("input", "parm", "expression")
        }
    if direction in ("used_by", "both"):
        target_path = node.path()
        scope = _require(root)
        found: list[dict[str, Any]] = []
        scanned = 0
        for other, _level in _walk(scope, depth, MAX_SCAN):
            scanned += 1
            if other.path() == target_path:
                continue
            for ref in _references(other):
                if ref.get("target") == target_path:
                    found.append({"path": other.path(), "comment": other.comment(), **ref})
        result["referenced_by"] = found
        result["referenced_by_count"] = len(found)
        result["scanned"] = scanned
        if scanned >= MAX_SCAN:
            result["truncated"] = f"{MAX_SCAN}개 노드까지만 훑었습니다. root 를 좁혀 다시 부르세요."
    return result


@tool()
def scene_context(path: str = "/obj", depth: int = 2) -> dict[str, Any]:
    """네트워크를 노드와 의존 관계까지 한 번에 훑어 컨텍스트로 만든다.

    씬이 어떻게 짜여 있는지 파악할 때 쓴다. network_graph 와 달리 간접 참조(Object
    Merge, 파라미터 식)도 포함한다. 요약(타입 분포, 고아, 문제 노드)만 필요하면
    network_overview 가 가볍다.

    Args:
        path: 시작 네트워크 경로.
        depth: 하위 네트워크를 몇 단계까지 따라 들어갈지.
    """
    root = _require(path)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    truncated = False

    for node, level in _walk(root, depth):
        entry: dict[str, Any] = {
            "path": node.path(),
            "name": node.name(),
            "type": node.type().name(),
            "comment": node.comment(),
            "depth": level,
            "children": len(node.children()),
        }
        # 어느 것이 결과인지 알 수 있게 표시 플래그를 함께 준다.
        for flag, getter in (("display", "isDisplayFlagSet"), ("render", "isRenderFlagSet")):
            method = getattr(node, getter, None)
            if method is None:
                continue
            try:
                if method():
                    entry[flag] = True
            except hou.OperationFailed:
                pass
        nodes.append(entry)

        for ref in _references(node):
            edges.append({"from": ref.get("target"), "to": node.path(), **ref})

    if len(nodes) >= MAX_NODES:
        truncated = True

    result: dict[str, Any] = {
        "root": root.path(),
        "node_count": len(nodes),
        "nodes": nodes,
        "edges": edges,
    }
    if truncated:
        result["truncated"] = (
            f"노드가 {MAX_NODES}개를 넘어 잘렸습니다. depth 를 줄이거나 하위 경로를 "
            f"지정해서 다시 부르세요."
        )
    return result
