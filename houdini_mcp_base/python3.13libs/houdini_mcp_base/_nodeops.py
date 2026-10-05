"""base 의 편집 툴들이 함께 쓰는 노드 조작 헬퍼(툴 없음).

edit.py(create_node 등)와 build.py(create_network)가 같은 규칙으로 노드를 만들고·잇고·보고한다.
툴 모듈끼리 import 하면 한쪽이 깨질 때 다른 쪽도 등록되지 않으므로 여기에 모았다.
"""

from __future__ import annotations

from typing import Any

import hou

from . import _ports
from ._common import geo_summary, messages, require, suggest


def type_failure(parent: hou.Node, node_type: str, exc: Exception) -> ValueError:
    """타입을 못 만들었을 때 비슷한 타입과 다음 호출을 알려 준다."""
    category = parent.childTypeCategory()
    if category is None:
        return ValueError(f"{parent.path()} is not a network that can contain nodes. ({exc})")
    types = category.nodeTypes()
    base_names = {name.split("::")[-2] if "::" in name else name for name in types}
    by_label = {t.description().lower(): name for name, t in types.items() if not t.hidden()}
    close = suggest(node_type, list(types) + sorted(base_names))
    close += [by_label[label] for label in suggest(node_type.lower(), by_label)]
    close = list(dict.fromkeys(close))[:5]
    listed = f" Similar types: {', '.join(close)}." if close else ""
    return ValueError(
        f"Could not create a {node_type!r} node in {parent.path()} ({category.name()} network)."
        f"{listed} To search by purpose call "
        f"list_node_types(category={category.name()!r}, query='<keyword for what you want>'). "
        f"({str(exc).strip()})"
    )


def first_geometry(node: hou.Node) -> dict[str, Any] | None:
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


def chop_report(node: hou.Node) -> dict[str, Any]:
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
            f"Showing {MAX_REPORT_CHANNELS} of {len(tracks)} channels. "
            f"Use list_channels (chop package) for all of them."
        )
    report.update(messages(node))
    return report


def node_report(node: hou.Node) -> dict[str, Any]:
    """쿡한 뒤 입력(전)과 결과(후)를 비교한 요약. 에러도 함께. CHOP 이면 채널 요약."""
    if isinstance(node, hou.ChopNode):
        return chop_report(node)
    inputs = [n for n in node.inputs() if n is not None]
    before = first_geometry(inputs[0]) if inputs else None
    cook_failed = None
    try:
        node.cook(force=True)
    except hou.OperationFailed as exc:
        cook_failed = str(exc).splitlines()[0][:400]
    after = first_geometry(node)
    report: dict[str, Any] = {"before": before, "after": after}
    if before and after and "points" in before and "points" in after:
        report["delta"] = {k: after[k] - before[k] for k in ("points", "prims", "vertices")}
    if cook_failed:
        report["cook_failed"] = cook_failed
    report.update(messages(node))
    return report


def connect_inputs(node: hou.Node, inputs: list[str | None]) -> list[str | None]:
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
                f"Could not connect {source} to input {index} of {node.path()} ({exc}). "
                f"Check the input count and labels with node_type_info."
            ) from exc
        connected.append(source_node.path())
    return connected


def move_display(node: hou.Node) -> dict[str, bool]:
    changed: dict[str, bool] = {}
    for key, setter in (("display", "setDisplayFlag"), ("render", "setRenderFlag")):
        method = getattr(node, setter, None)
        if method is None:
            continue
        method(True)
        changed[key] = True
    if not changed:
        raise ValueError(
            f"{node.path()} ({node.type().category().name()}) has no display flag. "
            f"Call again with display=False."
        )
    return changed


def connect_one(
    source_node: hou.Node, target_node: hou.Node, input_index: int | str, output_index: int | str
) -> dict[str, Any]:
    """source 의 출력을 target 의 입력에 잇고 결과를 돌려준다. 못 이으면 ValueError.

    포트는 번호나 이름. VOP/COP 처럼 타입이 있는 포트는 Houdini 의 호환성 검사
    (isInputCompatible)를 먼저 해서, 변환할 수 없는 조합은 잇지 않고 무엇을 끼울지 알려 준다.
    """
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
    except hou.Error as exc:  # OperationFailed, InvalidInput(번호가 범위 밖) 등
        raise ValueError(
            f"Could not connect {source_node.path()} to input {input_index!r} of {target_node.path()} "
            f"({str(exc).strip() or type(exc).__name__}). Check input names and count with `ports` "
            f"in node_info."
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
                f"Types differ ({check['from_type']} -> {check['to_type']}). Houdini converts it or "
                f"changes the node signature to accept it. If unintended, insert a conversion node between them."
            )
    errors = [e.strip()[:400] for e in target_node.errors() if e.strip()][:5]
    if errors:
        result["errors"] = errors
    return result


def current_input(node: hou.Node, index: int) -> tuple[hou.Node | None, int]:
    """입력 하나에 지금 무엇이(어느 출력이) 물려 있는지. 되돌리기용."""
    for connection in node.inputConnections():
        if connection.inputIndex() == index:
            return connection.inputNode(), connection.outputIndex()
    return None, 0

