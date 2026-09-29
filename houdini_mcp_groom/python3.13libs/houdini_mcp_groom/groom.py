"""Groom-chain 3-stream (Guides / Skin / Skin VDB) wiring validation.

Houdini 그룸 노드(Guide Groom, Guide Process, Hair Clump, Guide Mask, Hair Gen ...)는
입력과 출력에 같은 스트림을 들고 다닌다. 규칙은 하나다:

    **세 스트림을 체인 아래로 그대로 넘긴다. 상류에서 다시 먹이지 않는다.**

앞 노드 출력 0/1/2 가 다음 노드 입력 0/1/2 로 이어져야 한다. 스킨이나 VDB 를 매번
원본(Object Merge 등)이나 더 위의 그룸 노드에서 끌어오면, 중간 노드가 스킨·VDB 에
심은 변경이 하류에서 사라진다. 사이에 일반 노드(wrangle, null ...)가 끼는 것은
괜찮다 — 그 노드의 입력 0 을 따라 올라간다.

스트림은 **입출력 라벨**로 알아본다(Houdini 22 실측). 입력 번호가 아니라 라벨을 보므로
Hair Gen(0=Rest Skin, 1=Guides)처럼 순서가 다른 노드도 같은 규칙으로 검사한다.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from ._common import node_entry

# 라벨(소문자) -> 스트림. Houdini 22 의 guideinit/guidegroom/guideprocess/hairclump/
# guidemask/guidepartition/guideadvect/reguide/hairgen/guidedeform/haircardgen 에서 확인.
_STREAMS = {
    "guides": "curves",
    "hair curves": "curves",
    "curves to be deformed": "curves",
    "deformed curves": "curves",
    "skin": "skin",
    "rest skin": "skin",
    "rest skin or points": "skin",
    "source skin": "skin",
    "skin vdb": "skin_vdb",
    "deformed skin": "animated_skin",
    "animated skin": "animated_skin",
    "animated skin or points": "animated_skin",
}

MAX_HOPS = 256
"""스트림을 거슬러 올라갈 때 지나는 일반 노드 수 상한(순환 방지)."""


def _stream(label: str) -> str | None:
    return _STREAMS.get(label.strip().lower())


def _input_streams(node: hou.Node) -> dict[int, str]:
    """입력 번호 -> 스트림. 라벨이 스트림이 아니면 뺀다."""
    labels = node.inputLabels()
    return {i: s for i, label in enumerate(labels) if (s := _stream(label))}


def _output_streams(node: hou.Node) -> dict[int, str]:
    """출력 번호 -> 스트림."""
    try:
        labels = node.outputLabels()
    except hou.Error:
        return {}
    return {i: s for i, label in enumerate(labels) if (s := _stream(label))}


def _is_source(node: hou.Node) -> bool:
    """커브 스트림을 내보내는 그룸 노드인가 (다른 노드가 스트림을 받아 갈 수 있는가)."""
    return "curves" in _output_streams(node).values()


def _is_consumer(node: hou.Node) -> bool:
    """커브 입력과 다른 스트림 입력을 함께 받는 그룸 노드인가."""
    streams = list(_input_streams(node).values())
    return "curves" in streams and len(streams) >= 2


def _incoming(node: hou.Node, index: int) -> tuple[hou.Node | None, int, str | None] | None:
    """입력 index 에 꽂힌 (상류 노드, 상류 출력 번호, 서브넷 입력 표시)."""
    for conn in node.inputConnections():
        if conn.inputIndex() != index:
            continue
        item = conn.inputItem()
        if isinstance(item, hou.SubnetIndirectInput):
            return None, 0, f"subnet input {item.number()}"
        return conn.inputNode(), conn.outputIndex(), None
    return None


def _trace(node: hou.Node, index: int) -> dict[str, Any]:
    """입력 index 의 스트림을 거슬러 올라가 출처를 찾는다.

    그룸 노드를 만나면 멈춘다. 일반 노드는 입력 0 을 따라 계속 올라간다.
    """
    via: list[str] = []
    hop = _incoming(node, index)
    if hop is None:
        return {"connected": False}
    for _ in range(MAX_HOPS):
        upstream, out_index, indirect = hop
        if upstream is None:
            return {"connected": True, "source": None, "origin": indirect, "via": via}
        if _is_source(upstream):
            return {
                "connected": True,
                "source": upstream,
                "output_index": out_index,
                "stream": _output_streams(upstream).get(out_index),
                "via": via,
            }
        via.append(upstream.path())
        hop = _incoming(upstream, 0)
        if hop is None:
            return {"connected": True, "source": None, "origin": upstream.path(), "via": via}
    return {"connected": True, "source": None, "origin": "cycle or too deep", "via": via}


def _fix(upstream: hou.Node, out_index: int, node: hou.Node, in_index: int) -> str:
    return (
        f"connect_nodes(source='{upstream.path()}', target='{node.path()}', "
        f"output_index={out_index}, input_index={in_index})"
    )


def _check(node: hou.Node) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """그룸 노드 하나의 입력 스트림을 검사한다."""
    inputs = _input_streams(node)
    labels = node.inputLabels()
    primary = next(i for i, s in inputs.items() if s == "curves")
    head = _trace(node, primary)
    upstream = head.get("source")
    violations: list[dict[str, Any]] = []

    def violation(kind: str, severity: str, index: int, message: str, fix: str | None) -> str:
        violations.append({
            "node": node.path(),
            "input": index,
            "input_label": labels[index],
            "kind": kind,
            "severity": severity,
            "message": message,
            "fix": fix,
        })
        return kind

    entry = node_entry(node)
    streams: list[dict[str, Any]] = []

    if upstream is not None and head.get("stream") != "curves":
        # 커브 입력이 상류 그룸 노드의 Skin/VDB 출력에서 왔다.
        status = violation(
            "crossed_output", "error", primary,
            f"The curve input ({labels[primary]}) of {node.path()} is wired to output "
            f"{head['output_index']} ({head.get('stream')}) of {upstream.path()}.",
            _fix(upstream, 0, node, primary),
        )
        upstream = None
    else:
        status = "ok" if upstream is not None else "head"
    streams.append(_stream_entry(primary, labels[primary], "curves", head, status))
    entry["role"] = "chain" if upstream is not None else "head"
    entry["upstream"] = upstream.path() if upstream is not None else None

    # hou.Node 는 같은 노드라도 매번 다른 파이썬 객체라 경로로 비교한다.
    ancestors = {n.path() for n in upstream.inputAncestors()} if upstream is not None else set()
    carried = _output_streams(upstream) if upstream is not None else {}
    for index, stream in inputs.items():
        if index == primary:
            continue
        found = _trace(node, index)
        if upstream is None:
            status = "head"
        else:
            expected = next((o for o, s in carried.items() if s == stream), None)
            source = found.get("source")
            same = source is not None and source.path() == upstream.path()
            if expected is None:
                # 상류가 이 스트림을 내보내지 않는다 — 어디서 받든 규칙 밖이다.
                status = "external" if found["connected"] else "unconnected"
            elif not found["connected"]:
                status = violation(
                    "missing", "warning", index,
                    f"{upstream.path()} emits {stream} on output {expected} but input "
                    f"{index} ({labels[index]}) of {node.path()} is empty.",
                    _fix(upstream, expected, node, index),
                )
            elif same and found["output_index"] == expected:
                status = "ok"
            elif same:
                status = violation(
                    "crossed_output", "error", index,
                    f"Input {index} ({labels[index]}) of {node.path()} is wired to output "
                    f"{found['output_index']} of {upstream.path()}; it must be output {expected}.",
                    _fix(upstream, expected, node, index),
                )
            elif source is not None and source.path() in ancestors:
                status = violation(
                    "refed_from_upstream", "error", index,
                    f"{labels[index]} of {node.path()} skips the preceding groom node "
                    f"{upstream.path()} and comes from {source.path()} further up, so changes "
                    f"intermediate nodes made to {stream} are lost.",
                    _fix(upstream, expected, node, index),
                )
            elif source is not None:
                status = violation(
                    "foreign_chain", "warning", index,
                    f"{labels[index]} of {node.path()} comes from {source.path()} in a "
                    f"different chain than the curves. Unless intended, take it from {upstream.path()}.",
                    _fix(upstream, expected, node, index),
                )
            else:
                status = violation(
                    "refed_from_source", "error", index,
                    f"{labels[index]} of {node.path()} is re-fed from the original "
                    f"{found.get('origin')} instead of the groom chain. Take output "
                    f"{expected} of {upstream.path()} instead.",
                    _fix(upstream, expected, node, index),
                )
        streams.append(_stream_entry(index, labels[index], stream, found, status))

    entry["streams"] = streams
    return entry, violations


def _stream_entry(
    index: int, label: str, stream: str, found: dict[str, Any], status: str
) -> dict[str, Any]:
    source = found.get("source")
    return {
        "input": index,
        "label": label,
        "stream": stream,
        "connected": found["connected"],
        "source": source.path() if source is not None else found.get("origin"),
        "output_index": found.get("output_index"),
        "via": found.get("via", []),
        "status": status,
    }


def _collect(node: hou.Node) -> tuple[str, list[hou.Node]]:
    """검사할 그룸 노드를 모은다: 노드면 그 노드와 상류, 네트워크면 자식 전부."""
    if isinstance(node, hou.SopNode) and (_is_consumer(node) or not node.children()):
        candidates = [node, *node.inputAncestors()]
        mode = "upstream"
    else:
        candidates = list(node.children())
        mode = "network"
    grooms = [n for n in candidates if isinstance(n, hou.SopNode) and _is_consumer(n)]
    # 상류부터 — 조상이 적은 노드가 앞에 온다.
    grooms.sort(key=lambda n: len(n.inputAncestors()))
    return mode, grooms


@tool()
def groom_chain_info(path: str) -> dict[str, Any]:
    """Validate the Guides/Skin/Skin VDB 3-stream wiring of a groom chain and report violations.

    Rule: pass outputs 0/1/2 of the previous groom node straight to inputs 0/1/2 of the
    next one. Re-feeding skin/VDB from the original or from a groom node further up
    discards changes made by intermediate nodes. Plain nodes in between are followed up
    through input 0 (other inputs of Switch/Merge are not inspected). Each violation
    carries a `connect_nodes` call in `fix` that repairs it.

    Args:
        path: A groom node path (that node and its whole upstream chain are checked) or
            the path of a network containing groom nodes (e.g. /obj/groom; all groom
            nodes inside are checked).
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No node at {path}. Check the groom network with list_children first."
        )
    mode, grooms = _collect(node)
    entries: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []
    for groom in grooms:
        entry, found = _check(groom)
        entries.append(entry)
        violations.extend(found)

    result: dict[str, Any] = {
        "path": path,
        "mode": mode,
        "groom_nodes": entries,
        "violations": violations,
        "errors": sum(1 for v in violations if v["severity"] == "error"),
        "warnings": sum(1 for v in violations if v["severity"] == "warning"),
        "ok": not violations,
    }
    if not grooms:
        result["hint"] = (
            "No groom node (a node taking Guides and Skin inputs together) found. "
            "Pass a groom node path or the network containing it (/obj/<groom>)."
        )
    elif violations:
        result["hint"] = "Apply the fix call of each violation so the streams come from the directly preceding groom node."
    return result
