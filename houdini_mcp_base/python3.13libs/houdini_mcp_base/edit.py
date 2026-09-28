"""네트워크 종류와 무관하게 쓰는 노드 생성·조작·연결 툴.

OBJ / SOP / DOP / COP / LOP 어디서나 같은 방식으로 동작한다. 특정 컨텍스트에만
의미가 있는 툴은 그 컨텍스트 전용 팩(houdini_mcp_sop 등)에 둔다.

씬을 바꾸는 툴이다. 툴 호출 하나가 Undo 하나가 되도록 `@undoable` 로 감싼다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import _ports
from ._common import geo_summary, messages, require, require_comment, suggest
from ._common import set_comment as _set_comment
from .parmset import ParmValue, apply_parms


def _type_failure(parent: hou.Node, node_type: str, exc: Exception) -> ValueError:
    """타입을 못 만들었을 때 비슷한 타입과 다음 호출을 알려 준다."""
    category = parent.childTypeCategory()
    if category is None:
        return ValueError(f"{parent.path()} 는 안에 노드를 둘 수 있는 네트워크가 아닙니다. ({exc})")
    types = category.nodeTypes()
    base_names = {name.split("::")[-2] if "::" in name else name for name in types}
    by_label = {t.description().lower(): name for name, t in types.items() if not t.hidden()}
    close = suggest(node_type, list(types) + sorted(base_names))
    close += [by_label[label] for label in suggest(node_type.lower(), by_label)]
    close = list(dict.fromkeys(close))[:5]
    listed = f" 비슷한 타입: {', '.join(close)}." if close else ""
    return ValueError(
        f"{parent.path()} ({category.name()} 네트워크) 안에 {node_type!r} 노드를 만들지 "
        f"못했습니다.{listed} 하려는 일로 찾으려면 "
        f"list_node_types(category={category.name()!r}, query='<하려는 일 키워드>') 를 부르세요. "
        f"({str(exc).strip()})"
    )


def _first_geometry(node: hou.Node) -> dict[str, Any] | None:
    getter = getattr(node, "geometry", None)
    if getter is None:
        return None
    try:
        geo = getter()
    except hou.OperationFailed as exc:
        return {"unavailable": str(exc).splitlines()[0][:300]}
    return geo_summary(geo) if geo is not None else None


MAX_REPORT_CHANNELS = 32
"""CHOP 리포트에 실을 채널 수 상한. 나머지는 houdini_mcp_chop 의 list_channels 로 본다."""


def _chop_report(node: hou.Node) -> dict[str, Any]:
    """CHOP 을 쿡해서 채널 요약(이름·샘플 수·처음/끝·최소/최대·표준편차)을 낸다.

    CHOP 에는 지오메트리가 없어 점 수 비교가 비어 버린다. houdini_mcp_chop 의
    list_channels 와 같은 모양으로 채널 한 줄씩을 준다(팩 독립 - 코드를 복사했다).
    """
    import numpy

    report: dict[str, Any] = {}
    try:
        tracks = tuple(node.tracks())
    except hou.Error as exc:
        report["cook_failed"] = " ".join(node.errors()) or str(exc).splitlines()[0][:300]
        report.update(messages(node))
        return report
    count = tracks[0].numSamples() if tracks else 0
    start = float(node.samplesToFrame(0))
    step = float(node.samplesToFrame(1)) - start if count > 1 else 1.0
    channels = []
    for track in tracks[:MAX_REPORT_CHANNELS]:
        values = numpy.asarray(track.allSamples(), dtype=numpy.float64)
        brief: dict[str, Any] = {"name": track.name(), "samples": int(values.size)}
        if values.size:
            finite = values[numpy.isfinite(values)]
            brief.update({
                "first": float(values[0]),
                "last": float(values[-1]),
                "min": float(finite.min()) if finite.size else None,
                "max": float(finite.max()) if finite.size else None,
                "std": float(finite.std()) if finite.size else None,
            })
            if finite.size != values.size:
                brief["non_finite"] = int(values.size - finite.size)
        channels.append(brief)
    report.update({
        "sample_rate": float(node.sampleRate()),
        "samples": int(count),
        "frame_range": [start, round(start + max(count - 1, 0) * step, 6)],
        "channel_count": len(tracks),
        "channels": channels,
    })
    if len(tracks) > MAX_REPORT_CHANNELS:
        report["channels_truncated"] = (
            f"채널 {len(tracks)}개 중 {MAX_REPORT_CHANNELS}개만 실었습니다. "
            f"전체는 houdini_mcp_chop 의 list_channels 로 보세요."
        )
    report.update(messages(node))
    return report


def _report(node: hou.Node) -> dict[str, Any]:
    """쿡한 뒤 입력(전)과 결과(후)를 비교한 요약. 에러도 함께. CHOP 이면 채널 요약."""
    if isinstance(node, hou.ChopNode):
        return _chop_report(node)
    inputs = [n for n in node.inputs() if n is not None]
    before = _first_geometry(inputs[0]) if inputs else None
    cook_failed = None
    try:
        node.cook(force=True)
    except hou.OperationFailed as exc:
        cook_failed = str(exc).splitlines()[0][:400]
    after = _first_geometry(node)
    report: dict[str, Any] = {"before": before, "after": after}
    if before and after and "points" in before and "points" in after:
        report["delta"] = {k: after[k] - before[k] for k in ("points", "prims", "vertices")}
    if cook_failed:
        report["cook_failed"] = cook_failed
    report.update(messages(node))
    return report


@tool()
@undoable("Create node")
def create_node(
    parent: str,
    node_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, ParmValue] | None = None,
    inputs: list[str | None] | None = None,
    report: bool = False,
    display: bool = False,
) -> dict[str, Any]:
    """네트워크 안에 노드를 만든다. 파라미터·입력 연결·결과 확인까지 한 번에 한다.

    comment 는 생략할 수 없다. 나중에 이 씬을 여는 사람(사람이든 모델이든)이
    노드가 왜 있는지 알 수 있어야 하기 때문이다. 코멘트는 네트워크 뷰에도 표시된다.

    name 은 무엇을 하는 노드인지 드러나게 짓는다. box1, geo2 같은 기본 이름은
    나중에 그래프를 읽을 수 없게 만든다. 좋은 예: wall_body, merlon_points,
    copy_merlons. 노드 이름과 코멘트는 씬 파일에 저장되고 Houdini UI 에 그대로
    뜨므로 영어로 쓴다.

    **원자적이다.** parms 나 inputs 가 실패하면 만든 노드를 지우고 실패한다 -
    고쳐서 다시 불러도 name_bricks1 같은 중복이 쌓이지 않는다.

    SOP 을 하나 놓을 때는 `inputs` 로 잇고 `display=True` 로 표시 플래그를 옮기고
    `report=True` 로 쿡 결과를 받으면 네 번 부르던 것(create → connect → set_flags →
    explain)이 한 번이 된다. 타입 이름을 모르면 `list_node_types(query=...)`,
    파라미터 이름을 모르면 `node_type_info` 를 먼저 본다.

    네트워크 종류를 가리지 않는다 - CHOP 네트워크도 `node_type="chopnet"` 으로 만들고
    (샘플레이트·프레임 범위는 scene_info), 그 안에 CHOP 을 `report=True` 로 놓으면
    쿡한 채널 요약이 온다. 포트에 타입이 있는 VOP/COP 을 이름으로 잇는 것은
    `connect_nodes` 가 한다.

    Args:
        parent: 부모 네트워크 경로. 예: /obj, /obj/geo1
        node_type: 노드 타입 이름. 예: geo, box, merge, copytopoints
        comment: 이 노드가 무엇을 위한 것인지. 필수. 씬 파일에 저장되고 다른
            도구에서도 읽히므로 영어로 쓴다. 예: "Wall body, 20 x 4 x 1.2"
        name: 노드 이름. 역할이 드러나게, 영어로. 생략하면 Houdini 가 정한다.
        parms: 만들자마자 걸 파라미터. 벡터는 리스트로 통째로 줄 수 있고, 메뉴는
            토큰·라벨·인덱스를 받는다. 예: {"size": [2, 1, 2], "ty": 1.5, "type": "poly"}
        inputs: 입력에 꽂을 노드 경로들. 번호 순서대로, 비울 자리는 null.
            예: ["/obj/geo1/wall_body", null, "/obj/geo1/points"]
        report: True 면 쿡해서 입력(전)과 결과(후)의 점·프림 수, 바운딩 박스, 에러를 준다.
            CHOP 노드면 대신 채널 요약(이름·샘플 수·처음/끝·최소/최대·std)을 준다.
        display: True 면 표시·렌더 플래그를 이 노드로 옮긴다(SOP 등 플래그가 있는 노드).
    """
    comment = require_comment(comment)
    parent_node = require(parent)
    try:
        node = parent_node.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise _type_failure(parent_node, node_type, exc) from exc

    try:
        _set_comment(node, comment)
        applied = apply_parms(node, parms) if parms else {"applied": [], "warnings": []}
        connected = _connect_inputs(node, inputs or [])
        # 표시 플래그가 없는 노드(Driver ROP, VOP)면 여기서 실패한다. 노드를 남기지
        # 않도록 되돌림 구간 안에 둔다.
        flags = _move_display(node) if display else None
    except Exception as exc:
        created = node.path()
        node.destroy()
        raise ValueError(f"{exc} — 노드를 만들지 않았습니다({created} 는 지웠습니다). 고쳐서 다시 부르세요.") from exc

    result: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
    }
    if applied["applied"]:
        result["parms"] = applied["applied"]
    if applied["warnings"]:
        result["warnings"] = applied["warnings"]
    if connected:
        result["inputs"] = connected
    if flags is not None:
        result["flags"] = flags
    if report:
        result["report"] = _report(node)
    return result


def _connect_inputs(node: hou.Node, inputs: list[str | None]) -> list[str | None]:
    connected: list[str | None] = []
    for index, source in enumerate(inputs):
        if source is None or source == "":
            connected.append(None)
            continue
        source_node = require(source)
        try:
            node.setInput(index, source_node)
        except hou.OperationFailed as exc:
            raise ValueError(
                f"{source} 를 {node.path()} 의 입력 {index} 에 잇지 못했습니다({exc}). "
                f"node_type_info 로 입력 수와 라벨을 확인하세요."
            ) from exc
        connected.append(source_node.path())
    return connected


def _move_display(node: hou.Node) -> dict[str, bool]:
    changed: dict[str, bool] = {}
    for key, setter in (("display", "setDisplayFlag"), ("render", "setRenderFlag")):
        method = getattr(node, setter, None)
        if method is None:
            continue
        method(True)
        changed[key] = True
    if not changed:
        raise ValueError(
            f"{node.path()} ({node.type().category().name()}) 에는 표시 플래그가 없습니다. "
            f"display=False 로 다시 부르세요."
        )
    return changed


@tool()
@undoable("Set comment")
def set_comment(path: str, comment: str) -> dict[str, str]:
    """노드 코멘트를 바꾼다.

    노드의 역할이 달라졌으면 코멘트도 따라 고친다.

    Args:
        path: 노드 경로.
        comment: 새 코멘트. 씬에 저장되므로 영어로 쓴다.
    """
    comment = require_comment(comment)
    node = require(path)
    _set_comment(node, comment)
    return {"path": node.path(), "comment": node.comment()}


@tool()
@undoable("Delete node")
def delete_node(path: str) -> dict[str, str]:
    """노드를 지운다.

    Args:
        path: 지울 노드 경로.
    """
    node = require(path)
    deleted = node.path()
    node.destroy()
    return {"deleted": deleted}


@tool()
@undoable("Rename node")
def rename_node(path: str, name: str) -> dict[str, str]:
    """노드 이름을 바꾼다.

    무엇을 하는 노드인지 드러나게 짓는다. box1, geo2 같은 기본 이름은 나중에
    그래프를 읽을 수 없게 만든다.

    Args:
        path: 노드 경로.
        name: 새 이름. 역할이 드러나게, 영어로.
    """
    node = require(path)
    node.setName(name, unique_name=True)
    return {"path": node.path(), "name": node.name()}


@tool()
@undoable("Set parameters")
def set_parms(path: str, parms: dict[str, ParmValue]) -> dict[str, Any]:
    """노드 파라미터를 건다. 건 뒤 실제로 들어간 값을 돌려준다.

    먼저 전부 검증하고 그다음에 건다 - 이름 하나가 틀려 절반만 걸리는 일이 없다.

    - 벡터는 리스트로 통째로(`{"t": [0, 1, 0]}`) 주거나 성분 이름(`tx`)으로 준다.
    - 메뉴는 토큰(`"poly"`), 라벨(`"Polygon"`), 0부터 센 인덱스를 모두 받는다.
      틀리면 쓸 수 있는 값을 알려 준다.
    - USD 속성 이름(`inputs:intensity`)도 그대로 받는다.
    - 버튼은 `press_button`, 램프는 `set_ramp` 로 건다. 멀티파라미터 개수는
      그 개수 파라미터(예: `remap`)에 정수로 건다.
    - 식이나 키프레임이 걸린 파라미터는 값이 무시될 수 있어 warnings 로 알린다.

    Args:
        path: 노드 경로.
        parms: 이름과 값. 예: {"sizex": 2.0, "t": [0, 1.5, 0], "type": "poly", "group": "0-3"}
    """
    node = require(path)
    if not parms:
        raise ValueError("parms 가 비어 있습니다. 예: {\"sizex\": 2.0}")
    result = apply_parms(node, parms)
    out: dict[str, Any] = {"path": node.path(), "applied": result["applied"]}
    if result["warnings"]:
        out["warnings"] = result["warnings"]
    return out


Port = int | str
"""포트 번호(0부터) 또는 이름. 이름은 node_info 의 ports 에 있는 name(또는 label)."""


@tool()
@undoable("Connect nodes")
def connect_nodes(
    source: str, target: str, input_index: Port = 0, output_index: Port = 0
) -> dict[str, Any]:
    """source 의 출력을 target 의 입력에 잇는다. 포트는 번호나 **이름**으로 준다.

    네트워크 종류를 가리지 않는다. 셰이더(VOP)나 Copernicus COP 처럼 입력이 많고
    포트에 데이터 타입이 있는 노드는 이름으로 거는 편이 안전하다(`base_color`,
    `specular_roughness`, `source`). 이런 노드는 잇기 전에 Houdini 자체의 호환 판정
    (`isInputCompatible`)으로 타입을 검사한다.

    - Houdini 가 변환하지 못하는 조합(surface 출력 -> float 입력, COP ID -> Mono)은
      **잇지 않고** 거절하며 무엇을 끼워야 하는지 알려 준다.
    - Houdini 가 알아서 변환하거나 시그니처를 바꾸는 조합(float -> color, mtlxadd 등)은
      잇고 `type_check.converted=True` 로 알린다.

    새로 만드는 노드라면 `create_node(inputs=[...])` 로 만들면서 잇는 편이 호출이 적다.
    포트 이름·타입·지금 이어진 것은 `node_info` 의 `ports`, 만들기 전이면
    `node_type_info` 의 `ports` 로 본다.

    Args:
        source: 출력 쪽 노드 경로.
        target: 입력 쪽 노드 경로.
        input_index: target 의 입력. 0부터 센 번호 또는 입력 이름(라벨도 받는다).
            예: 1, "base_color", "input2"
        output_index: source 의 출력. 번호 또는 이름. MaterialX 노드는 대개 "out".
    """
    source_node = require(source)
    target_node = require(target)
    to_index = _ports.resolve_input(target_node, input_index)
    from_index = _ports.resolve_output(source_node, output_index)
    to_name = _ports.port_name(_ports.port_list(target_node, "inputNames"), to_index)
    from_name = _ports.port_name(_ports.port_list(source_node, "outputNames"), from_index)

    check = _ports.type_check(target_node, to_index, source_node, from_index)
    if check is not None and not check["compatible"]:
        raise ValueError(_ports.mismatch_message(
            target_node, to_name or str(to_index), source_node, from_name or str(from_index), check
        ))
    try:
        target_node.setInput(to_index, source_node, from_index)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"{source} 를 {target} 의 입력 {input_index!r} 에 잇지 못했습니다({exc}). "
            f"node_info 의 ports 로 입력 이름과 개수를 확인하세요."
        ) from exc
    result: dict[str, Any] = {
        "source": source_node.path(),
        "target": target_node.path(),
        "input_index": to_index,
        "input_name": to_name,
        "output_index": from_index,
        "output_name": from_name,
    }
    if check is not None:
        # 시그니처가 따라 바뀌는 노드(mtlxadd)는 이은 뒤의 타입이 실제 타입이다.
        after = _ports.port_list(target_node, "inputDataTypes")
        if to_index < len(after):
            check["to_type"] = after[to_index]
        result["type_check"] = check
        if check["converted"]:
            result["note"] = (
                f"타입이 다릅니다({check['from_type']} -> {check['to_type']}). Houdini 가 변환하거나 "
                f"노드 시그니처를 바꿔 받는 조합입니다. 의도한 것이 아니면 변환 노드를 사이에 넣으세요."
            )
    errors = [e.strip()[:400] for e in target_node.errors() if e.strip()][:5]
    if errors:
        result["errors"] = errors
    return result


@tool()
@undoable("Disconnect input")
def disconnect_input(path: str, input_index: Port = 0) -> dict[str, Any]:
    """노드의 입력 하나를 끊는다. 번호나 이름으로 준다.

    셰이더(VOP)처럼 입력과 같은 이름의 파라미터가 있는 노드는 끊고 나면 그 파라미터 값이
    쓰인다. 그 값을 `value_now_in_effect` 로 돌려준다.

    주의: merge 처럼 입력 개수가 가변인 노드는 하나를 끊으면 **뒤 입력이 앞으로
    당겨진다.** 여러 개를 끊을 때 작은 번호부터 끊으면 엉뚱한 입력이 사라진다.
    반드시 **큰 번호부터** 끊고, 끝나면 node_info 로 확인한다.

    Args:
        path: 노드 경로.
        input_index: 끊을 입력. 0부터 센 번호 또는 입력 이름. 예: 1, "base_color"
    """
    node = require(path)
    index = _ports.resolve_input(node, input_index)
    name = _ports.port_name(_ports.port_list(node, "inputNames"), index)
    removed = None
    for connection in node.inputConnections():
        if connection.inputIndex() == index:
            source = connection.inputNode()
            removed = source.path() if source is not None else "(subnet input)"
            break
    node.setInput(index, None)
    result: dict[str, Any] = {
        "path": node.path(),
        "input_index": index,
        "input_name": name,
        "disconnected_from": removed,
    }
    if name and _ports.is_typed(node):
        parm_tuple = node.parmTuple(name)
        if parm_tuple is not None:
            values = list(parm_tuple.eval())
            result["value_now_in_effect"] = values[0] if len(values) == 1 else values
    return result


@tool()
@undoable("Set flags")
def set_flags(
    path: str,
    display: bool | None = None,
    render: bool | None = None,
    bypass: bool | None = None,
    template: bool | None = None,
) -> dict[str, bool]:
    """노드 플래그를 건다. 준 것만 바뀐다.

    플래그는 컨텍스트마다 있는 것이 다르다. 그 노드에 없는 플래그를 주면 무엇이
    없는지 알려주고 아무것도 바꾸지 않는다. 쿡 결과를 굳히는 락은 `set_node_lock` 이다.

    Args:
        path: 노드 경로.
        display: 뷰포트 표시 플래그.
        render: 렌더 플래그.
        bypass: 바이패스 플래그.
        template: 템플릿(회색 참고 표시) 플래그.
    """
    node = require(path)
    wanted = {"display": display, "render": render, "bypass": bypass, "template": template}
    setters = {
        "display": "setDisplayFlag",
        "render": "setRenderFlag",
        "bypass": "bypass",
        "template": "setTemplateFlag",
    }
    missing = [
        key for key, value in wanted.items()
        if value is not None and getattr(node, setters[key], None) is None
    ]
    if missing:
        raise ValueError(
            f"{path} ({node.type().category().name()}) 에는 {', '.join(missing)} 플래그가 없습니다. "
            f"node_info 의 flags 로 있는 플래그를 확인하세요."
        )
    changed: dict[str, bool] = {}
    for key, value in wanted.items():
        if value is None:
            continue
        getattr(node, setters[key])(value)
        changed[key] = value
    if not changed:
        raise ValueError("display, render, bypass, template 중 적어도 하나는 줘야 합니다.")
    return changed


@tool()
@undoable("Set node lock")
def set_node_lock(
    path: str, hard: bool | None = None, soft: bool | None = None
) -> dict[str, Any]:
    """노드의 쿡 결과를 굳힌다(하드/소프트 락). 파라미터 잠금은 lock_parm, HDA 잠금은 set_hda_editable.

    **하드 락**은 지금 쿡 결과를 노드 안에 통째로 저장한다. 입력을 바꿔도
    결과가 변하지 않고, 씬 파일에도 그 지오메트리가 들어가 파일이 커진다.
    무거운 계산 결과를 굳혀 두거나, 입력 없이 결과만 남길 때 쓴다.

    **소프트 락**은 결과를 저장하지 않고 다시 쿡하지 않게만 한다. 씬 파일이
    커지지 않는 대신, 씬을 다시 열면 결과가 없다.

    둘 다 파라미터 잠금(`lock_parm`)과는 다르다. 그쪽은 값이 바뀌는 것을
    막고, 이쪽은 결과가 다시 계산되는 것을 막는다. HDA 내용물의 잠금(정의와
    맞춰 두기 / 편집 가능하게 풀기)은 houdini_mcp_hda 의 `set_hda_editable` 이다.

    Args:
        path: 노드 경로. 락을 지원하는 것은 대개 SOP 이다.
        hard: 하드 락을 걸거나 푼다.
        soft: 소프트 락을 걸거나 푼다.
    """
    if hard is None and soft is None:
        raise ValueError("hard 나 soft 중 적어도 하나는 줘야 합니다.")
    node = require(path)

    changed: dict[str, bool] = {}
    for key, value, setter in (("hard", hard, "setHardLocked"), ("soft", soft, "setSoftLocked")):
        if value is None:
            continue
        method = getattr(node, setter, None)
        if method is None:
            raise ValueError(
                f"{path} 는 {key} 락을 지원하지 않습니다. "
                f"(이 노드는 {node.type().category().name()} 입니다. 락은 대개 "
                f"SOP 에서 쓸 수 있습니다.)"
            )
        try:
            method(value)
        except hou.OperationFailed as exc:
            raise ValueError(
                f"{path} 에 {key} 락을 걸지 못했습니다 ({exc}). 노드가 쿡될 수 "
                f"있는 상태인지 cook_node 로 먼저 확인하세요."
            ) from exc
        changed[key] = value

    state: dict[str, Any] = {"path": node.path(), "comment": node.comment(), "changed": changed}
    for key, getter in (("hard_locked", "isHardLocked"), ("soft_locked", "isSoftLocked")):
        method = getattr(node, getter, None)
        if method is not None:
            state[key] = bool(method())
    return state


@tool()
@undoable("Layout children")
def layout_children(path: str) -> dict[str, Any]:
    """네트워크 안 노드들을 보기 좋게 정렬한다.

    툴로 노드를 여럿 만들면 자리가 겹치므로, 만든 뒤 한 번 불러 주면 좋다.

    Args:
        path: 네트워크 경로.
    """
    node = require(path)
    node.layoutChildren()
    return {"path": node.path(), "child_count": len(node.children())}


@tool()
@undoable("Copy node")
def copy_node(path: str, parent: str | None = None, name: str | None = None) -> dict[str, Any]:
    """노드를 복제한다. 파라미터와 내부 네트워크까지 함께 복사된다.

    Args:
        path: 복사할 노드 경로.
        parent: 붙여 넣을 네트워크. 생략하면 원본과 같은 부모.
        name: 새 이름. 역할이 드러나게, 영어로. 생략하면 Houdini 가 정한다.
    """
    source = require(path)
    target = require(parent) if parent else source.parent()
    if target is None:
        raise ValueError(f"{path} 의 부모를 찾지 못했습니다. parent 를 지정하세요.")

    copies = target.copyItems([source])
    if not copies:
        raise ValueError(f"{path} 를 복사하지 못했습니다.")
    copy = copies[0]
    if name:
        copy.setName(name, unique_name=True)
    return {"source": source.path(), "path": copy.path(), "name": copy.name(), "comment": copy.comment()}


@tool()
@undoable("Reorder inputs")
def reorder_inputs(path: str, order: list[int]) -> dict[str, Any]:
    """노드의 입력 순서를 바꾼다.

    merge 처럼 입력 순서가 결과에 영향을 주는 노드에서 쓴다. order 는 새 순서로
    나열한 현재 입력 번호다. 예를 들어 [1, 0, 2] 는 앞의 두 입력을 맞바꾼다.

    Args:
        path: 노드 경로.
        order: 새 순서. 현재 입력 번호를 원하는 순서대로.
    """
    node = require(path)
    current = list(node.inputs())
    if sorted(order) != list(range(len(current))):
        raise ValueError(
            f"order 는 0..{len(current) - 1} 을 한 번씩 써야 합니다. 받은 값: {order}"
        )

    rearranged = [current[i] for i in order]
    # 전부 끊고 새 순서로 다시 꽂는다. merge 처럼 입력이 가변인 노드는 중간을
    # 끊으면 뒤가 당겨지므로, 부분 교체가 아니라 통째로 다시 배선해야 한다.
    for index in range(len(current)):
        node.setInput(index, None)
    for index, source in enumerate(rearranged):
        if source is not None:
            node.setInput(index, source)
    return {
        "path": node.path(),
        "inputs": [n.path() if n else None for n in node.inputs()],
    }


def _node_shapes() -> list[str] | None:
    """네트워크 에디터가 아는 노드 모양 이름. UI 가 없으면 None."""
    if not hou.isUIAvailable():
        return None
    for tab in hou.ui.paneTabs():
        if tab.type() == hou.paneTabType.NetworkEditor:
            try:
                return list(tab.nodeShapes())
            except hou.Error:
                return None
    return None


@tool()
@undoable("Set node appearance")
def set_node_appearance(
    path: str,
    color: list[float] | None = None,
    position: list[float] | None = None,
    shape: str | None = None,
) -> dict[str, Any]:
    """네트워크 뷰에서의 노드 색·위치·모양을 정한다.

    그래프를 사람이 읽기 쉽게 정리할 때 쓴다. 결과 지오메트리에는 영향이 없다.
    모양 이름이 틀리면 네트워크 에디터가 아는 모양 목록을 주고 거절한다(GUI 세션).

    Args:
        path: 노드 경로.
        color: RGB 0~1 세 값. 예: [0.9, 0.3, 0.3]
        position: 네트워크 뷰 좌표 두 값. 예: [3.0, -2.0]
        shape: 노드 모양 이름. 예: circle, oval, rect, bulge, cloud
    """
    node = require(path)
    changed: dict[str, Any] = {}

    if color is not None:
        if len(color) != 3 or not all(0.0 <= c <= 1.0 for c in color):
            raise ValueError(f"color 는 0~1 사이 RGB 세 값이어야 합니다: {color}")
        node.setColor(hou.Color(tuple(color)))
        changed["color"] = list(color)

    if position is not None:
        if len(position) != 2:
            raise ValueError(f"position 은 두 값이어야 합니다: {position}")
        node.setPosition(hou.Vector2(tuple(position)))
        changed["position"] = list(position)

    if shape is not None:
        known = _node_shapes()
        if known is not None and shape not in known:
            raise ValueError(f"그런 노드 모양이 없습니다: {shape!r}. 쓸 수 있는 것: {', '.join(known)}")
        try:
            node.setUserData("nodeshape", shape)
        except hou.OperationFailed as exc:
            raise ValueError(f"모양을 바꾸지 못했습니다: {shape} ({exc})") from exc
        changed["shape"] = shape
        if known is None:
            changed["shape_note"] = "UI 가 없어 모양 이름을 검증하지 못했습니다."

    if not changed:
        raise ValueError("color, position, shape 중 적어도 하나는 줘야 합니다.")
    return {"path": node.path(), **changed}


def _brief(node: hou.Node) -> dict[str, Any]:
    return {"path": node.path(), "type": node.type().name(), "comment": node.comment()}


@tool()
def get_selection() -> dict[str, Any]:
    """지금 사용자가 네트워크 뷰에서 고른 노드들.

    "이거 고쳐 줘" 처럼 대상이 생략된 요청을 받을 때 무엇을 가리키는지 확인한다.
    """
    selected = hou.selectedNodes()
    return {"count": len(selected), "nodes": [_brief(n) for n in selected]}


@tool()
@undoable("Set selection")
def set_selection(
    paths: list[str] | None = None,
    pattern: str | None = None,
    root: str = "/obj",
    node_type: str | None = None,
    clear_existing: bool = True,
) -> dict[str, Any]:
    """네트워크 뷰의 선택을 바꾼다 - 경로 목록으로, 또는 패턴·타입으로 골라서.

    작업한 노드를 사용자에게 짚어 보여줄 때 쓴다. `paths` 와 `pattern` 중 하나를 준다
    (둘 다 주면 합친다). 무엇이 골라질지 미리 보고 싶으면 `find_nodes` 를 먼저
    부른다 - 이 툴은 바로 선택까지 바꾼다. `paths=[]` 에 clear_existing=True 면
    선택을 모두 비운다.

    결과의 `selected` 는 경로 문자열이 아니라 노드 요약(path/type/comment)
    딕셔너리 목록이다.

    Args:
        paths: 고를 노드 경로들. 빈 목록이면 아무것도 새로 고르지 않는다(선택 지우기).
        pattern: 노드 이름 패턴. `*` 는 한 단계, `**` 는 재귀. 예: "*wall*", "**/*merlon*"
        root: pattern 검색을 시작할 네트워크 경로.
        node_type: pattern 결과를 타입으로 한 번 더 거른다. 버전 접미사는 무시한다.
            예: box, copytopoints
        clear_existing: 기존 선택을 지우고 새로 고른다.
    """
    if paths is None and not pattern:
        raise ValueError(
            "paths 나 pattern 중 하나는 줘야 합니다. 예: set_selection(paths=['/obj/geo1/box1']) "
            "또는 set_selection(pattern='*wall*', root='/obj/geo1'). "
            "선택을 비우려면 set_selection(paths=[])."
        )
    nodes = [require(path) for path in (paths or [])]
    if pattern:
        matched = list(require(root).glob(pattern))
        if node_type:
            # 버전 접미사(box::2.0)가 붙은 타입도 같은 것으로 본다.
            matched = [n for n in matched if n.type().name().split("::", 1)[0] == node_type]
        seen = {n.path() for n in nodes}
        nodes += [n for n in matched if n.path() not in seen]

    if clear_existing:
        hou.clearAllSelected()
    for node in nodes:
        node.setSelected(True)
    result: dict[str, Any] = {"count": len(nodes), "selected": [_brief(n) for n in nodes]}
    if pattern:
        result.update({"pattern": pattern, "root": root, "node_type": node_type})
    return result
