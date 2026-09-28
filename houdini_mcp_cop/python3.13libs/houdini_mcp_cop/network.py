"""COP 네트워크의 구조를 짓기 전/후에 확인한다.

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
        raise ValueError(f"그런 노드가 없습니다: {path}")
    try:
        child_category = net.childTypeCategory()
    except AttributeError:
        child_category = None
    if child_category is None or child_category.name() != "Cop":
        raise ValueError(
            f"{path} 는 COP 네트워크가 아닙니다({net.type().name()}). copnet 경로를 주세요. "
            f"예: /img/tex. 노드 하나가 아니라 그것을 담은 네트워크를 줘야 합니다."
        )
    return net


@tool()
def validate_cop_network(path: str, cook: bool = True) -> dict[str, Any]:
    """copnet 하나를 훑어 연결 실수를 모아 알린다. subnet/block 안에 중첩된 COP
    노드도 재귀적으로 본다(직속 자식만 보면 한 단계 아래가 깨져 있어도 ok=True 가
    나올 수 있다).

    본다:
    - 각 노드의 쿡 에러·경고 (`cook=True` 면 먼저 쿡해서 최신 상태로 만든다)
    - 데이터 타입이 맞지 않는 연결 - `isInputCompatible` 로 Houdini 자체 판정을
      쓴다. Mono -> RGB 같은 자동 변환은 통과시키고, Geometry -> Mono 처럼 실제로
      안 되는 것만 잡는다
    - 연결되지 않은 입력 - 필수인지는 알 수 없어 정보로만 준다(`mask`, `size_ref`
      처럼 비어 있어도 되는 입력이 흔하다)
    - copnet 안의 `rop_image`(ROP) 는 이미지 COP 이 아니라 타입 대조 없이 에러·경고와
      빈 입력만 본다. `output`/`input` 노드도 타입 대조만 건너뛴다(Houdini 판정이 틀린다).
      같은 이유로 `node_type_info(category="Cop", type_name="rop_image")` 의 `ports` 에도
      이미지 데이터 타입은 안 붙는다 - 파일로 굽는 것은 `export_cop_layers` 를 쓴다
    - `nodes` 에 실제로 본 노드 경로를 준다

    `dcc-mcp-houdini` 의 같은 이름 툴과 달리 캐시된 에러만 읽지 않고 실제로
    타입을 대조한다(설계 문서 참고).

    Args:
        path: copnet 경로. 예: "/img/tex"
        cook: True 면 검사 전에 자식 노드를 쿡해 최신 에러를 받는다. False 면
            마지막으로 쿡된 상태(캐시)만 본다 - 빠르지만 오래된 에러일 수 있다.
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
        raise ValueError(f"{path} 안에 COP 노드가 없습니다.")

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
                    f"{node.path()} 입력 {idx}({dest_name}, {dest_type}) 에 "
                    f"{source.path()}:{out_idx}({source_type}) 를 이었는데 타입이 맞지 않습니다. "
                    f"node_type_info(category=\"Cop\", type_name=...) 로 두 노드의 커넥터 타입을 "
                    f"맞는 것끼리 다시 이으세요."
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
