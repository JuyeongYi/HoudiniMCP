"""이미 있는 SOP 을 검사하는 툴 — 메시 유효성, 쿡 전후 비교.

이 팩의 조작 툴은 자기가 만든 노드만 전후를 비교해 준다. base 의
create_node 나 사람이 만든 노드는 그 리포트가 없다. 여기 툴은 **어떤 SOP
이든** 다시 쿡해서 같은 모양의 리포트를 낸다. 둘 다 읽기 전용이다 — 씬에
노드를 만들지 않는다.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from ._common import OWNERS, prim_type_counts, require_sop, snapshot
from ._mesh import mesh_metrics, mesh_notes

DEFAULT_TOLERANCE = 1e-4
"""겹친 점·퇴화 판정 거리. 게임 에셋 크기(미터 단위)에서 눈에 안 보이는 틈."""


def _output_geometry(node: hou.SopNode, output: int) -> hou.Geometry:
    """쿡하고 output 번 출력의 지오메트리를 꺼낸다. 실패는 다음 행동과 함께 알린다."""
    outputs = max(1, node.type().maxNumOutputs())
    if not 0 <= output < outputs:
        raise ValueError(
            f"{node.path()} 의 출력은 {outputs}개입니다 (0 ~ {outputs - 1}). "
            f"output 을 그 범위에서 주세요."
        )
    try:
        node.cook(force=True)
    except hou.Error as exc:
        detail = " ".join(node.errors()) or str(exc)
        raise ValueError(
            f"{node.path()} 쿡에 실패했습니다: {detail} sop_report 로 에러와 입력을 "
            f"확인하고 파라미터를 고친 뒤 다시 부르세요."
        ) from exc
    geo = node.geometry(output) if output else node.geometry()
    if geo is None:
        raise ValueError(
            f"{node.path()} 의 {output}번 출력에서 지오메트리를 읽지 못했습니다. "
            f"입력이 연결돼 있는지 확인하세요."
        )
    return geo


@tool()
def mesh_report(
    path: str, tolerance: float = DEFAULT_TOLERANCE, output: int = 0
) -> dict[str, Any]:
    """메시가 온전한지 검사한다 — 열린 에지·비다양체·뒤집힌 면·퇴화 프림·겹친 점.

    읽기 전용이다. 씬에 노드를 만들지 않고 지오메트리 사본에 SOP verb 를 돌려
    계산한다. 불리언 전에 입체가 닫혔는지, 구멍을 메운 뒤 정말 메워졌는지,
    익스포트 전에 메시가 깨끗한지 확인할 때 쓴다.

    에지 검사는 닫힌 폴리곤만 본다. 커브·볼륨·패킹 프림은 skipped_prims 로 센다.
    문제 에지는 samples 에 "p3-7" 모양으로 몇 개 준다 — create_group 의 pattern 이나
    bevel 의 group 에 그대로 넣을 수 있다.

    Args:
        path: 검사할 SOP 노드 경로.
        tolerance: 이 거리 안의 점은 겹친 것으로 본다. 면적이 tolerance² 이하인
            면은 퇴화로 본다.
        output: 다중 출력 SOP 의 몇 번 출력을 볼지. 보통 0.
    """
    if tolerance <= 0.0:
        raise ValueError(f"tolerance 는 0 보다 커야 합니다: {tolerance}")
    node = require_sop(path)
    geo = _output_geometry(node, output)
    metrics = mesh_metrics(geo, tolerance)
    result: dict[str, Any] = {
        "path": node.path(),
        "comment": node.comment(),
        "output": output,
        "prim_types": prim_type_counts(geo),
        **metrics,
    }
    notes = mesh_notes(metrics)
    result["clean"] = not notes
    if notes:
        result["notes"] = notes
    return result


@tool()
def sop_report(
    path: str, compare_to: str | None = None, output: int = 0
) -> dict[str, Any]:
    """기존 SOP 을 다시 쿡해서 입력 대비 전후를 비교한다.

    이 팩의 조작 툴이 돌려주는 전후 리포트를, 아무 SOP 에나 낸다. base 의
    create_node 로 만든 노드나 사람이 만든 노드, 파라미터를 바꾼 뒤의 노드를
    검증할 때 쓴다. 점·프림·정점 수의 변화, 바운딩 박스, 추가·삭제된 어트리뷰트와
    그룹, 쿡 에러·경고를 준다. 쿡이 실패해도 예외 대신 errors 를 담아 돌려준다.

    before 는 compare_to 를 주면 그 노드, 아니면 첫 입력이다. 입력이 없는 생성
    노드면 before 는 null 이다.

    Args:
        path: 볼 SOP 노드 경로.
        compare_to: 비교 기준 SOP 경로. 생략하면 path 의 첫 입력.
        output: 다중 출력 SOP 의 몇 번 출력을 볼지. 보통 0.
    """
    node = require_sop(path)
    reference = _reference(node, compare_to)

    result: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "output": output,
        "display": bool(node.isDisplayFlagSet()),
        "compare_to": reference.path() if reference is not None else None,
    }

    try:
        geo = _output_geometry(node, output)
    except ValueError as exc:
        result.update(
            {
                "cook_ok": False,
                "errors": list(node.errors()) or [str(exc)],
                "warnings": list(node.warnings()),
                "notes": [
                    "쿡이 실패했습니다. errors 를 보고 set_parms 로 파라미터를 고치거나 "
                    "입력 연결을 확인한 뒤 sop_report 를 다시 부르세요. 노드를 새로 "
                    "만들지 마세요."
                ],
            }
        )
        return result

    after = snapshot(geo)
    after_layout = _layout(geo)
    result.update({"cook_ok": True, "after": after, "warnings": list(node.warnings())})

    if reference is not None:
        ref_geo = reference.geometry()
        try:
            reference.cook()
            ref_geo = reference.geometry()
        except hou.Error:
            pass
        if ref_geo is not None:
            before = snapshot(ref_geo)
            result["before"] = before
            result["delta"] = {
                key: after[key] - before[key] for key in ("points", "prims", "vertices")
            }
            result["changes"] = _layout_changes(_layout(ref_geo), after_layout)
    else:
        result["before"] = None
        result["attributes"] = {k: v for k, v in after_layout.items() if k != "groups"}
        result["groups"] = after_layout["groups"]

    notes: list[str] = []
    if not node.isDisplayFlagSet():
        display = node.parent().displayNode() if hasattr(node.parent(), "displayNode") else None
        notes.append(
            f"{node.name()} 에 디스플레이 플래그가 없습니다"
            f"{f' (지금은 {display.name()})' if display is not None else ''}. "
            f"뷰포트로 확인하려면 set_flags 로 디스플레이를 옮기세요."
        )
    if after["points"] == 0:
        notes.append("결과에 점이 없습니다. 그룹 패턴이나 입력을 확인하세요.")
    if notes:
        result["notes"] = notes
    return result


def _reference(node: hou.SopNode, compare_to: str | None) -> hou.SopNode | None:
    if compare_to:
        try:
            return require_sop(compare_to)
        except ValueError as exc:
            raise ValueError(f"compare_to: {exc}") from exc
    inputs = [n for n in node.inputs() if n is not None]
    return inputs[0] if inputs else None


def _layout(geo: hou.Geometry) -> dict[str, Any]:
    """owner 별 어트리뷰트 이름과 그룹 이름. 전후 비교에 쓴다."""
    getters = {
        "point": geo.pointAttribs,
        "prim": geo.primAttribs,
        "vertex": geo.vertexAttribs,
        "detail": geo.globalAttribs,
    }
    layout: dict[str, Any] = {owner: sorted(a.name() for a in getters[owner]()) for owner in OWNERS}
    layout["groups"] = {
        "point": sorted(g.name() for g in geo.pointGroups()),
        "prim": sorted(g.name() for g in geo.primGroups()),
        "edge": sorted(g.name() for g in geo.edgeGroups()),
        "vertex": sorted(g.name() for g in geo.vertexGroups()),
    }
    return layout


def _layout_changes(before: dict[str, Any], after: dict[str, Any]) -> dict[str, Any]:
    """추가·삭제된 어트리뷰트와 그룹만 추린다. 바뀐 것이 없으면 빈 dict."""
    changes: dict[str, Any] = {}
    for owner in OWNERS:
        added = sorted(set(after[owner]) - set(before[owner]))
        removed = sorted(set(before[owner]) - set(after[owner]))
        if added or removed:
            changes.setdefault("attributes", {})[owner] = {"added": added, "removed": removed}
    for kind in ("point", "prim", "edge", "vertex"):
        added = sorted(set(after["groups"][kind]) - set(before["groups"][kind]))
        removed = sorted(set(before["groups"][kind]) - set(after["groups"][kind]))
        if added or removed:
            changes.setdefault("groups", {})[kind] = {"added": added, "removed": removed}
    return changes

