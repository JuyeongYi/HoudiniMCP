"""Validate a Copernicus network: cook errors, type mismatches and unconnected inputs.

    validate_cop_network  이미 지은 copnet 을 훑어 에러·경고·연결 안 된 입력·타입 불일치를 모은다

계기(감사 COP-1, 2026-09-28): COP 은 커넥터가 Mono/RGB/RGBA/UV/ID 등으로 타입이
갈리므로, 만들기 전에 포트 이름·데이터 타입을 보는 전용 툴(`cop_node_ports`)이
이 팩에 있었다. 감사 D3(2026-09-29, 툴 하나에 개념 하나)에서 base
`node_type_info` 가 임시 노드를 놓아 포트를 읽는 경로를 COP 을 포함한 모든
컨텍스트로 넓혀 `ports`(이름·데이터 타입)를 함께 내도록 고쳤으므로 여기서는
지운다 - `node_type_info(category="Cop", type_name=...)` 를 쓴다. `rop_image`
처럼 `hou.CopNode` 가 아닌 타입(copnet 안에 두는 ROP)은 이미지 포트 데이터
타입이 없어 `ports` 가 비거나 없을 수 있다 - `validate_cop_network` 의 안내를
본다.

`hou.CopNode.isInputCompatible(idx, other_node, other_idx)` 가 Houdini 자체의
호환 판정(Mono -> RGB 확장 등)을 그대로 준다. 문자열로 타입 이름을 직접 비교하지
않는 이유다 - 그러면 정상 연결도 불일치로 잘못 잡는다(실측, houdini 22.0.368).

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

_UNTYPED_PROXIES = ("input", "output")
"""isInputCompatible 이 같은 타입에도 False 를 주는 노드 타입(validate_cop_network 참고)."""


def _require_cop_network(path: str) -> hou.Node:
    net = hou.node(path)
    if net is None:
        raise ValueError(f"No such node: {path}")
    try:
        child_category = net.childTypeCategory()
    except AttributeError:
        child_category = None
    if child_category is None or child_category.name() != "Cop":
        raise ValueError(
            f"{path} is not a COP network ({net.type().name()}). Pass a copnet path, "
            f"e.g. /img/tex: the network that contains the nodes, not a single node."
        )
    return net


@tool()
def validate_cop_network(path: str, cook: bool = True) -> dict[str, Any]:
    """Scan a copnet and report wiring mistakes. COP nodes nested in subnets/blocks are checked recursively.

    Checks:
    - Cook errors and warnings of every node (`cook=True` cooks first for fresh state).
    - Connections with mismatched data types, using Houdini's own
      `isInputCompatible`. Automatic conversions such as Mono -> RGB pass; only
      real mismatches such as Geometry -> Mono are flagged.
    - Unconnected inputs, reported as information only (some inputs such as
      `mask` or `size_ref` are often left empty).
    - `rop_image` ROPs inside a copnet are not image COPs: only errors, warnings
      and empty inputs are checked. `output`/`input` nodes also skip only the type
      check (Houdini's answer is wrong for them). `node_type_info(category="Cop",
      type_name="rop_image")` likewise has no image data types in `ports`; to write
      files use `export_cop_layers`.
    - `nodes` lists the node paths that were actually inspected.

    Args:
        path: copnet path, e.g. "/img/tex".
        cook: If True, cook the children first to get current errors. If False,
            only the last cooked (cached) state is read: faster but may be stale.
    """
    net = _require_cop_network(path)
    # 직속 자식만이 아니라 subnet/block 처럼 사용자가 실제로 만든 중첩 네트워크
    # 안의 COP 노드도 본다(감사 지적: 조용히 건너뛰면 ok=True 가 거짓 안전을 준다).
    # recurse_in_locked_nodes=False 가 중요하다 - worleynoise 같은 원자적 COP
    # 노드도 내부적으로 opencl/input/output 서브네트워크를 갖지만(잠겨 있다,
    # isEditable()==False), 그건 구현 디테일이지 사용자가 이은 노드가 아니다.
    # 실측(Houdini 22.0.368): recurse_in_locked_nodes=True 로 두면 worleynoise
    # 하나가 3개 노드로 부풀어 node_count 가 틀어진다.
    # 타입 이름 "input"/"output" 인 노드(subnet 인터페이스 프록시 "inputs"/"outputs",
    # 그리고 사용자가 놓는 Cop/output·Cop/input)는 **타입 대조만** 건너뛴다.
    # 실측(Houdini 22.0.368): 이 노드들은 inputNames() 가 비어 있는데도 연결을
    # 물고 있고, 같은 타입(RGBA -> RGBA, RGB -> Output)조차 isInputCompatible 이
    # False 를 돌려준다 - 대조하면 거짓 type_mismatch 가 난다. 에러·경고는 그대로
    # 모은다(노드를 통째로 빼면 최상위 Output 노드의 쿡 에러가 사라진다 - 감사 지적).
    nodes = [
        child for child in net.allSubChildren(recurse_in_locked_nodes=False)
        if child.type().category().name() == "Cop"
    ]
    if not nodes:
        raise ValueError(f"{path} contains no COP nodes.")

    issues: list[dict[str, Any]] = []
    disconnected: list[dict[str, Any]] = []

    for node in nodes:
        # Cop 카테고리의 `rop_image` 는 hou.RopNode 다 - inputDataTypes()/
        # isInputCompatible 이 없다(실측 AttributeError). 쿡(=렌더 위험)과 타입
        # 대조는 하지 않고 에러·경고와 빈 입력만 본다.
        is_cop = isinstance(node, hou.CopNode)
        if cook and is_cop:
            try:
                node.cook()
            except hou.OperationFailed:
                pass
        for message in node.errors():
            issues.append({"node": node.path(), "kind": "error", "detail": message})
        for message in node.warnings():
            issues.append({"node": node.path(), "kind": "warning", "detail": message})

        check_types = is_cop and node.type().name() not in _UNTYPED_PROXIES
        input_names = list(node.inputNames())
        input_types = list(node.inputDataTypes()) if is_cop else []
        connected: set[int] = set()
        for conn in node.inputConnections():
            idx = conn.inputIndex()
            connected.add(idx)
            if not check_types:
                continue
            source = conn.inputNode()
            out_idx = conn.outputIndex()
            if not isinstance(source, hou.CopNode) or node.isInputCompatible(idx, source, out_idx):
                continue
            source_types = list(source.outputDataTypes())
            source_type = source_types[out_idx] if out_idx < len(source_types) else "?"
            dest_type = input_types[idx] if idx < len(input_types) else "?"
            dest_name = input_names[idx] if idx < len(input_names) else str(idx)
            issues.append({
                "node": node.path(),
                "kind": "type_mismatch",
                "input_index": idx,
                "input_name": dest_name,
                "input_type": dest_type,
                "source": source.path(),
                "source_output": out_idx,
                "source_type": source_type,
                "detail": (
                    f"{node.path()} input {idx} ({dest_name}, {dest_type}) is wired to "
                    f"{source.path()}:{out_idx} ({source_type}) but the types do not match. "
                    f"Check both nodes' connector types with node_type_info(category=\"Cop\", type_name=...) "
                    f"and reconnect compatible ones."
                ),
            })
        for idx, name in enumerate(input_names):
            if idx in connected:
                continue
            disconnected.append({
                "node": node.path(),
                "input_index": idx,
                "input_name": name,
                "data_type": input_types[idx] if idx < len(input_types) else "?",
            })

    return {
        "network": net.path(),
        "cooked": cook,
        "node_count": len(nodes),
        "nodes": [node.path() for node in nodes],
        "ok": not issues,
        "issues": issues,
        "disconnected_inputs": disconnected,
    }
