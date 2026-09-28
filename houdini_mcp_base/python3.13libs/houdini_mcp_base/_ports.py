"""노드 입출력 포트 - 이름·라벨·데이터 타입·연결을 한 모양으로 읽고, 이름으로 번호를 푼다. 툴이 아니다.

node_info / node_type_info / network_graph / connect_nodes / disconnect_input 이 함께 쓴다.
포트는 네트워크 종류를 가리지 않는다. 데이터 타입은 VOP·COP(Copernicus) 노드에만 있다
(`inputDataTypes` 는 hou.VopNode·hou.CopNode 에만 있다 - SOP/LOP/CHOP 에는 없다).

실측 (Houdini 22.0.368)
- `hou.NodeConnection` 의 이름이 헷갈린다. `inputNode()` 가 값을 내보내는 쪽이고,
  `inputName()` 은 **그 쪽의 출력** 이름("out", "output1"), `outputName()` 이 **이 노드의
  입력** 이름("base_color", "input2")이다.
- 서브넷의 간접 입력에 이어진 연결은 `inputNode()` 가 None 이고 `inputName()` 이
  hou.ObjectWasDeleted 를 던진다.
- `isInputCompatible(idx, other, other_idx, allow_conversions)` 가 Houdini 자체의 호환
  판정이다. allow_conversions=True 면 Houdini 가 알아서 바꿔 주는 조합(float -> color,
  시그니처가 따라 바뀌는 mtlxadd 등)도 True 다. False 면 이어도 "Input data type does
  not match" 쿡 에러가 난다(mtlxstandard_surface 의 surface 출력 -> float 입력,
  worleynoise 의 id(ID) -> blur 의 source(Mono)).
- COP 의 `input`/`output` 프록시와 VOP 의 `subnetconnector`/`subinput` 은 타입 목록이
  비어 있다. 타입을 모르면 검사하지 않는다(문자열 비교로 정상 연결을 잘못 잡지 않게).
- `rop_image` 는 Cop 카테고리지만 hou.RopNode 라 데이터 타입이 없다.
"""

from __future__ import annotations

from typing import Any

import hou

MAX_PORTS = 64
"""한 번에 읽어 줄 포트 수 상한. MaterialX 셰이더는 입력이 40개를 넘는다."""


def port_list(node: hou.Node, method: str) -> list[Any]:
    """포트 목록 메서드(inputNames, outputDataTypes ...)를 안전하게 부른다. 없으면 []."""
    getter = getattr(node, method, None)
    if getter is None:
        return []
    try:
        return list(getter())
    except hou.Error:
        return []


def is_typed(node: hou.Node) -> bool:
    """포트에 데이터 타입이 있는 노드인지(VOP, Copernicus COP)."""
    return hasattr(node, "inputDataTypes")


def _source_output_name(connection: hou.NodeConnection) -> str | None:
    try:
        return connection.inputName()
    except hou.Error:
        return None


def ports(node: hou.Node, connections: bool = True) -> dict[str, Any]:
    """입력·출력 포트 목록. 포트마다 index, name, label, (타입이 있으면) data_type.

    connections 면 입력마다 connected_from(노드 경로)·from_output(그 쪽 출력 이름)을 붙인다.
    """
    typed = is_typed(node)
    in_names = port_list(node, "inputNames")
    in_labels = port_list(node, "inputLabels")
    in_types = port_list(node, "inputDataTypes") if typed else []
    out_names = port_list(node, "outputNames")
    out_labels = port_list(node, "outputLabels")
    out_types = port_list(node, "outputDataTypes") if typed else []

    wired: dict[int, dict[str, Any]] = {}
    if connections:
        for connection in node.inputConnections():
            source = connection.inputNode()
            wired[connection.inputIndex()] = {
                "connected_from": source.path() if source is not None else "(subnet input)",
                "from_output": _source_output_name(connection) if source is not None else None,
                "from_output_index": connection.outputIndex(),
            }
    # merge 처럼 입력이 가변인 노드는 inputNames 가 이어진 수만큼만 늘어난다.
    count = max([len(in_names)] + [index + 1 for index in wired])

    inputs = []
    for index in range(min(count, MAX_PORTS)):
        entry: dict[str, Any] = {
            "index": index,
            "name": in_names[index] if index < len(in_names) else f"input{index + 1}",
            "label": in_labels[index] if index < len(in_labels) else "",
        }
        if typed:
            entry["data_type"] = in_types[index] if index < len(in_types) else None
        if index in wired:
            entry.update(wired[index])
        inputs.append(entry)

    outputs = []
    for index, name in enumerate(out_names[:MAX_PORTS]):
        entry = {
            "index": index,
            "name": name,
            "label": out_labels[index] if index < len(out_labels) else "",
        }
        if typed:
            entry["data_type"] = out_types[index] if index < len(out_types) else None
        outputs.append(entry)

    result: dict[str, Any] = {"typed": typed, "inputs": inputs, "outputs": outputs}
    if count > MAX_PORTS or len(out_names) > MAX_PORTS:
        result["truncated"] = f"포트가 {MAX_PORTS}개를 넘어 앞의 {MAX_PORTS}개만 실었습니다."
    if not typed and node.type().category().name() == "Cop":
        result["note"] = (
            f"{node.type().name()} 는 Cop 카테고리지만 이미지 COP 이 아니라 {type(node).__name__} 입니다"
            f"(copnet 안에 두는 ROP 등). 타입이 붙은 이미지 포트가 없어 data_type 이 없습니다. "
            f"COP 결과를 파일로 굽는 것은 houdini_mcp_cop 의 export_cop_layers 를 쓰세요."
        )
    return result


def resolve_input(node: hou.Node, port: int | str) -> int:
    """입력 번호나 이름(또는 라벨)을 번호로. 없으면 무엇이 있는지 알려 준다."""
    if isinstance(port, int):
        if port < 0:
            raise ValueError(f"입력 번호는 0 이상이어야 합니다: {port}")
        return port
    if isinstance(port, str) and port.strip().lstrip("-").isdigit():
        return resolve_input(node, int(port))
    names = port_list(node, "inputNames")
    if port in names:
        return names.index(port)
    labels = port_list(node, "inputLabels")
    lowered = port.lower()
    for index, label in enumerate(labels[: max(len(names), 1)]):
        if label.lower() == lowered:
            return index
    close = [n for n in names if lowered in n.lower()][:8]
    hint = f" 비슷한 것: {', '.join(close)}." if close else ""
    raise ValueError(
        f"{node.path()} 에 {port!r} 이라는 입력이 없습니다.{hint} "
        f"있는 입력: {', '.join(names[:MAX_PORTS]) or '(없음)'}. "
        f"node_info(path={node.path()!r}) 의 ports 로 이름·타입을 먼저 보세요."
    )


def resolve_output(node: hou.Node, port: int | str) -> int:
    """출력 번호나 이름(또는 라벨)을 번호로."""
    if isinstance(port, int):
        if port < 0:
            raise ValueError(f"출력 번호는 0 이상이어야 합니다: {port}")
        return port
    if isinstance(port, str) and port.strip().lstrip("-").isdigit():
        return resolve_output(node, int(port))
    names = port_list(node, "outputNames")
    if port in names:
        return names.index(port)
    labels = port_list(node, "outputLabels")
    lowered = port.lower()
    for index, label in enumerate(labels[: len(names)]):
        if label.lower() == lowered:
            return index
    raise ValueError(
        f"{node.path()} 에 {port!r} 이라는 출력이 없습니다. "
        f"쓸 수 있는 출력: {', '.join(names) or '(없음)'}. MaterialX 노드는 대개 'out' 이다."
    )


def port_name(names: list[str], index: int) -> str | None:
    return names[index] if 0 <= index < len(names) else None


def type_check(
    target: hou.Node, input_index: int, source: hou.Node, output_index: int
) -> dict[str, Any] | None:
    """VOP/COP 연결의 데이터 타입 판정. 타입이 없는 노드면 None.

    {"from_type", "to_type", "compatible", "converted"}. compatible 이 False 면 이어도
    쿡 에러가 나는 조합이다. converted 는 Houdini 가 알아서 변환·시그니처 전환을 하는 조합.
    """
    if not (is_typed(target) and is_typed(source)) or not hasattr(target, "isInputCompatible"):
        return None
    to_types = port_list(target, "inputDataTypes")
    from_types = port_list(source, "outputDataTypes")
    to_type = to_types[input_index] if input_index < len(to_types) else None
    from_type = from_types[output_index] if output_index < len(from_types) else None
    if not to_type or not from_type:
        # 타입이 비어 있는 프록시(COP input/output, VOP subnetconnector)는 판정하지 않는다.
        return None
    try:
        exact = bool(target.isInputCompatible(input_index, source, output_index))
        loose = exact or bool(
            target.isInputCompatible(input_index, source, output_index, allow_conversions=True)
        )
    except (hou.Error, TypeError):
        return None
    return {"from_type": from_type, "to_type": to_type, "compatible": loose, "converted": loose and not exact}


def mismatch_message(target: hou.Node, to_input: str, source: hou.Node, from_output: str, check: dict[str, Any]) -> str:
    """타입이 맞지 않아 잇지 않았을 때 다음에 무엇을 할지."""
    if target.type().category().name() == "Cop":
        fix = (
            "source 의 다른 출력 중 타입이 맞는 것을 output_index 로 고르거나(node_info 의 ports), "
            "사이에 변환 COP(예: idtomono, monotorgb, mono, channelsplit)을 넣으세요."
        )
    else:
        fix = (
            "타입이 맞는 출력을 고르거나, 사이에 변환 노드(mtlxconvert, mtlxseparate3c, "
            "mtlxcombine3 등)를 넣으세요."
        )
    return (
        f"{source.path()} 의 출력 {from_output!r}({check['from_type']}) 는 {target.path()} 의 입력 "
        f"{to_input!r}({check['to_type']}) 에 이을 수 없습니다 - Houdini 가 변환하지 못하는 조합이라 "
        f"이으면 쿡 에러가 납니다. 잇지 않았습니다. {fix}"
    )
