"""TOP 네트워크의 스케줄러 - 무엇이 워크아이템을 돌리고, 몇 개를 동시에 돌리는지.

    list_schedulers  스케줄러 노드마다 종류, 기본 여부, 슬롯 설정, 지금 도는·대기 중인 작업 수

쿡이 느릴 때 먼저 볼 곳이다. 로컬 스케줄러의 기본 슬롯은 CPU 수의 1/4 이라
워크아이템이 많으면 대부분 대기 상태로 줄을 선다.

실측 (Houdini 22.0.368): localscheduler 의 `maxprocsmenu` 는 0=CPU 1/4, -1=CPU-1,
1=`maxprocs` 직접 지정. pdg 스케줄러 객체의 `max_cpu_slots` 가 실제로 계산된 슬롯
수다(32 코어에서 8). pdg 스케줄러는 한 번이라도 쿡(또는 generate)해야 생긴다.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from . import _pdg

KEY_PARMS = (
    "maxprocsmenu",
    "maxprocs",
    "local_single",
    "pdg_usemaxtasks",
    "pdg_maxtasks",
    "pdg_waitforfailures",
    "pdg_workingdir",
    "tempdirmenu",
    "local_enabletimeout",
    "local_maxtime",
    "local_maximumretries",
    "hythonbin",
)
"""스케줄러마다 있으면 싣는 파라미터. 없는 것은 건너뛴다(팜 스케줄러는 이름이 다르다)."""

SLOT_MENU = {0: "CPU 수의 1/4", -1: "CPU 수 - 1", 1: "maxprocs 직접 지정"}


def _network(path: str) -> hou.TopNode:
    node = _pdg.top_node(path)
    if _pdg.is_network(node):
        return node
    parent = node.parent()
    if isinstance(parent, hou.TopNode) and _pdg.is_network(parent):
        return parent
    raise ValueError(f"{path} 에서 TOP 네트워크를 찾지 못했습니다. topnet 경로를 주세요.")


def _parm_values(node: hou.Node) -> dict[str, Any]:
    values: dict[str, Any] = {}
    for name in KEY_PARMS:
        parm = node.parm(name)
        if parm is None:
            continue
        try:
            values[name] = parm.eval()
        except hou.OperationFailed:
            continue
    return values


def _resolve_scheduler(owner: hou.Node, value: str) -> hou.Node | None:
    """topscheduler 파라미터 값(상대·절대 경로)을 노드로."""
    if not value:
        return None
    return owner.node(value) or hou.node(value)


def _schedulers(network: hou.TopNode) -> list[hou.TopNode]:
    """네트워크 안의 스케줄러 노드. 네트워크(topnet, TOP subnet)로만 내려간다.

    `allSubChildren()` 으로 펼치지 않는다. 잠긴 TOP HDA 가 안에 자기 스케줄러를 품고
    있으면 사용자가 고칠 수 없는 내부 스케줄러까지 줄로 잡힌다(실측 22.0.368:
    labs::archive_project 안의 localscheduler1·inprocessscheduler1,
    labs::ml_cv_rop_synthetic_data 안의 스케줄러 셋). `_pdg.work_nodes` 와 같은 기준이다.
    """
    found: list[hou.TopNode] = []

    def walk(parent: hou.TopNode) -> None:
        for child in parent.children():
            if not isinstance(child, hou.TopNode):
                continue
            if child.isScheduler():
                found.append(child)
            elif _pdg.is_network(child):
                walk(child)

    walk(network)
    return found


@tool()
def list_schedulers(topnet: str) -> dict[str, Any]:
    """TOP 네트워크의 스케줄러마다 종류, 기본 여부, 슬롯 설정, 지금 도는·대기 작업 수를 준다.

    쿡이 느리면 먼저 본다. `slots` 는 PDG 가 실제로 계산한 동시 실행 수(한 번이라도
    쿡해야 나온다)이고, `cooking` / `queued` 는 이 스케줄러에 걸린 노드들의 지금
    워크아이템 수다. 노드마다 스케줄러를 따로 걸었으면 `nodes` 에 나온다.

    스케줄러 설정을 바꾸는 것은 base 의 set_parms 로 한다(예: maxprocsmenu=1, maxprocs=4).

    Args:
        topnet: TOP 네트워크 경로. 안의 TOP 노드 경로를 줘도 그 네트워크를 본다.
    """
    network = _network(topnet)
    default_parm = network.parm("topscheduler")
    default_node = _resolve_scheduler(network, default_parm.eval() if default_parm else "")
    context = _pdg.graph_context(network)

    schedulers = _schedulers(network)
    rows: dict[str, dict[str, Any]] = {}
    for sched in schedulers:
        parms = _parm_values(sched)
        row: dict[str, Any] = {
            "path": sched.path(),
            "type": sched.type().name(),
            "comment": sched.comment(),
            "default": default_node is not None and default_node.path() == sched.path(),
            "parms": parms,
            "nodes": [],
            "cooking": 0,
            "queued": 0,
            "slots": None,
        }
        if "maxprocsmenu" in parms:
            row["slot_mode"] = SLOT_MENU.get(parms["maxprocsmenu"], parms["maxprocsmenu"])
        if context is not None:
            try:
                pdg_sched = context.schedulerForName(sched.name())
            except Exception:  # noqa: BLE001 - 쿡 전에는 pdg 스케줄러가 없다
                pdg_sched = None
            slots = getattr(pdg_sched, "max_cpu_slots", None)
            if slots is not None:
                row["slots"] = slots
        rows[sched.path()] = row

    for node in _pdg.work_nodes(network):
        parm = node.parm("topscheduler")
        override = _resolve_scheduler(node, parm.eval() if parm else "")
        target = override or default_node
        if target is None or target.path() not in rows:
            continue
        row = rows[target.path()]
        if override is not None:
            row["nodes"].append(node.path())
        per = _pdg.counts(_pdg.pdg_items(node))
        row["cooking"] += per.get("cooking", 0)
        row["queued"] += per.get("scheduled", 0) + per.get("waiting", 0)

    result: dict[str, Any] = {
        "topnet": network.path(),
        "default_scheduler": default_node.path() if default_node else None,
        "cooking": _pdg.is_cooking(network),
        "schedulers": list(rows.values()),
    }
    if not rows:
        result["hint"] = "스케줄러 노드가 없습니다. create_node 로 localscheduler 를 만들고 topnet 의 topscheduler 에 거세요."
    return result
