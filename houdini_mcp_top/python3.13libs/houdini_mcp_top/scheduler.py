"""Inspect TOP schedulers: which scheduler runs work items and how many run concurrently.

    list_schedulers  Per scheduler node: type, whether default, slot settings, number of jobs running and waiting now

The first place to look when a cook is slow. The local scheduler's default slots are 1/4 of
the CPU count, so with many work items most of them queue in a waiting state.

Measured (Houdini 22.0.368): localscheduler's `maxprocsmenu` is 0=CPU 1/4, -1=CPU-1,
1=`maxprocs` set directly. The pdg scheduler object's `max_cpu_slots` is the actually
computed slot count (8 on 32 cores). A pdg scheduler exists only after at least one cook (or generate).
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
"""Parameters to include if a scheduler has them. Missing ones are skipped (farm schedulers use different names)."""

SLOT_MENU = {0: "1/4 of CPU count", -1: "CPU count - 1", 1: "set explicitly via maxprocs"}


def _network(path: str) -> hou.TopNode:
    node = _pdg.top_node(path)
    if _pdg.is_network(node):
        return node
    parent = node.parent()
    if isinstance(parent, hou.TopNode) and _pdg.is_network(parent):
        return parent
    raise ValueError(f"No TOP network found from {path}. Pass a topnet path.")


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
    """The topscheduler parameter value (relative or absolute path) as a node."""
    if not value:
        return None
    return owner.node(value) or hou.node(value)


def _schedulers(network: hou.TopNode) -> list[hou.TopNode]:
    """The scheduler nodes in a network. Descends only into networks (topnet, TOP subnet).

    Does not flatten with `allSubChildren()`. If a locked TOP HDA contains its own scheduler,
    internal schedulers the user cannot edit also end up as lines (measured 22.0.368:
    localscheduler1 and inprocessscheduler1 inside labs::archive_project, three schedulers
    inside labs::ml_cv_rop_synthetic_data). Same criterion as `_pdg.work_nodes`.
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
    """List each scheduler of a TOP network: type, default flag, slot settings, and running / queued work item counts.

    Look here first when cooks are slow. `slots` is the concurrency PDG actually
    computed (only available after at least one cook); `cooking` / `queued` are the
    current work-item counts of the nodes using that scheduler. Nodes that
    override the scheduler are listed in `nodes`.

    Change scheduler settings with the base set_parms (e.g. maxprocsmenu=1, maxprocs=4).

    Args:
        topnet: TOP network path. A TOP node path inside it also works and selects its network.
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
            except Exception:  # noqa: BLE001 - before a cook there is no pdg scheduler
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
        result["hint"] = "No scheduler nodes. Create a localscheduler with create_node and set it on the topnet's topscheduler parameter."
    return result
