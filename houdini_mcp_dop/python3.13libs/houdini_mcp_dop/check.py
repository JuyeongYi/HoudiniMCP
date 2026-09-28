"""돌리기 전에 무엇이 빠졌는지 찾는 툴.

시뮬은 한 번 돌리는 데 몇 분에서 몇 시간이 걸린다. 소스가 안 붙어 있거나
충돌체가 빠진 것을 20분 뒤에 아는 것이 이 팩이 막으려는 일이다.

여기서 보는 것은 **쿡 없이 알 수 있는 것**뿐이다. 네트워크 연결, 파라미터가
가리키는 경로, 프레임 범위, 노드 에러. 실제로 터지는지는 `test_simulation`
이 저해상도로 돌려 본다. 둘을 이 순서로 쓰는 것이 이 팩이 권하는 흐름이다.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool

from ._common import (
    chain_nodes,
    is_solver,
    require_dopnet,
    solver_nodes,
    solver_of,
)
from ._recipes import (
    PAIR_CHECKED,
    SOURCE_KINDS,
    SOURCE_NODES,
    base_name,
    compatible_solvers,
    input_by_label,
    recipes,
)

# 소스 지오메트리를 가리키는 파라미터 이름들. 오브젝트 타입마다 다르다.
_SOURCE_PARMS = (
    "soppath", "geopath", "source_path", "objpath", "displaysoppath", "constraintsoppath",
    "constraintpath",
)
# 비어 있으면 경고할 것. objpath 처럼 선택인 것은 뺀다.
_REQUIRED_SOURCE_PARMS = ("soppath", "geopath", "displaysoppath")

# 충돌체 없이 돌아가도 이상하지 않은 솔버. 경고를 내지 않는다.
# 가스 계열(스모크·파이로·유체 컨테이너)은 컨테이너 자체가 경계라 바닥이 없어도
# 된다. 강체·천·모래는 부딪힐 것이 없으면 계속 떨어지므로 경고를 낸다.
_NO_COLLIDER_NEEDED = (
    "staticsolver",
    "popsolver",
    "ripplesolver",
    "filamentsolver",
    "smokesolver",
    "pyrosolver",
    "smokesolver_sparse",
    "pyrosolver_sparse",
    "fluidsolver",
)


def _issue(level: str, message: str, fix: str, where: str | None = None) -> dict[str, Any]:
    entry = {"level": level, "message": message, "fix": fix}
    if where:
        entry["node"] = where
    return entry


def _check_chain(net: hou.Node, chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """출력까지 이어져 있는가. 안 이어진 노드는 시뮬에 참여하지 않는다."""
    issues: list[dict[str, Any]] = []
    if net.displayNode() is None:
        issues.append(
            _issue(
                "error",
                "출력 노드가 없습니다. 시뮬 체인의 끝이 없으면 아무것도 풀리지 않습니다.",
                f"create_node('{net.path()}', 'output', ...) 로 만들고 디스플레이 플래그를 켜세요.",
            )
        )
        return issues

    in_chain = {node.path() for node in chain}
    orphans = [
        node
        for node in net.children()
        if isinstance(node, hou.DopNode) and node.path() not in in_chain
    ]
    for node in orphans:
        issues.append(
            _issue(
                "warning",
                f"{node.name()} ({node.type().name()}) 가 출력으로 이어지지 않아 "
                "시뮬에 참여하지 않습니다.",
                "connect_nodes 로 체인에 물리거나, 필요 없으면 delete_node 하세요.",
                node.path(),
            )
        )
    return issues


def _check_solvers(net: hou.Node, chain: list[hou.DopNode]) -> tuple[list[dict[str, Any]], list[hou.DopNode]]:
    solvers = solver_nodes(net)
    issues: list[dict[str, Any]] = []
    if not solvers:
        issues.append(
            _issue(
                "error",
                "체인에 솔버가 하나도 없습니다. 오브젝트만 있으면 아무 일도 일어나지 않습니다.",
                f"add_dop_object('{net.path()}', '<source>', 'rbdobject', ...) 로 "
                "오브젝트와 솔버를 함께 넣으세요.",
            )
        )
    for solver in solvers:
        if solver.isBypassed():
            issues.append(
                _issue(
                    "error",
                    f"{solver.name()} 이 바이패스돼 있습니다. 이 솔버는 아무것도 풀지 않습니다.",
                    "set_flags 로 bypass 를 끄세요.",
                    solver.path(),
                )
            )
        if not [n for n in solver.inputs() if n is not None]:
            issues.append(
                _issue(
                    "error",
                    f"{solver.name()} 에 오브젝트가 하나도 연결돼 있지 않습니다.",
                    "add_dop_object 로 오브젝트를 넣거나 connect_nodes 로 이으세요.",
                    solver.path(),
                )
            )
    return issues, solvers


def _check_sources(chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """소스 경로 파라미터가 실제 노드를 가리키고 그 노드가 비어 있지 않은가."""
    issues: list[dict[str, Any]] = []
    for node in chain:
        for parm_name in _SOURCE_PARMS:
            parm = node.parm(parm_name)
            if parm is None:
                continue
            value = parm.evalAsString().strip()
            if not value:
                if parm_name in _REQUIRED_SOURCE_PARMS and not _fed_by_source(node):
                    issues.append(
                        _issue(
                            "warning",
                            f"{node.name()} 의 {parm_name} 가 비어 있습니다. "
                            "이 오브젝트는 지오메트리 없이 시작합니다.",
                            "set_parms 로 소스 SOP 경로를 거세요.",
                            node.path(),
                        )
                    )
                continue
            target = hou.node(value)
            if target is None:
                issues.append(
                    _issue(
                        "error",
                        f"{node.name()} 의 {parm_name} 가 없는 노드를 가리킵니다: {value}",
                        "set_parms 로 올바른 경로를 거세요. find_nodes 로 찾을 수 있습니다.",
                        node.path(),
                    )
                )
                continue
            issues.extend(_check_source_geometry(node, parm_name, target))
    return issues


def _check_source_geometry(node: hou.DopNode, parm_name: str, target: hou.Node) -> list[dict[str, Any]]:
    """소스 SOP 을 쿡해서 실제로 지오메트리가 나오는지 본다."""
    if not isinstance(target, hou.SopNode):
        return []
    try:
        target.cook()
    except hou.Error as exc:
        return [
            _issue(
                "error",
                f"{node.name()} 의 소스 {target.path()} 가 쿡되지 않습니다: {exc}",
                "소스 SOP 의 에러를 먼저 고치세요. node_errors 로 볼 수 있습니다.",
                node.path(),
            )
        ]
    geo = target.geometry()
    if geo is None or (geo.pointCount() == 0 and geo.primCount() == 0):
        return [
            _issue(
                "error",
                f"{node.name()} 의 소스 {target.path()} 가 비어 있습니다 "
                "(점 0, 프림 0). 시뮬에 들어갈 것이 없습니다.",
                "소스 SOP 이 실제로 지오메트리를 내는지 geometry_stats 로 확인하세요.",
                node.path(),
            )
        ]
    return []


def _check_colliders(net: hou.Node, solvers: list[hou.DopNode], chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """충돌체가 필요해 보이는데 없는가. 강체가 바닥 없이 떨어지는 일이 흔하다."""
    needs = [
        solver
        for solver in solvers
        if solver.type().name().split("::", 1)[0] not in _NO_COLLIDER_NEEDED
    ]
    if not needs:
        return []
    has_collider = any(
        node.type().name() in ("staticobject", "terrainobject") for node in chain
    )
    if has_collider:
        return []
    return [
        _issue(
            "warning",
            "충돌체(staticobject)가 없습니다. "
            f"{', '.join(s.name() for s in needs)} 가 부딪힐 것이 없어 계속 떨어집니다.",
            f"add_dop_object('{net.path()}', '<ground /obj geo>', 'staticobject', ...) "
            "로 바닥을 넣으세요.",
        )
    ]


def _fed_by_source(object_node: hou.Node) -> bool:
    """오브젝트의 솔버에 소스 노드(Volume/POP/Vellum Source)가 물려 있는가."""
    kind = SOURCE_KINDS.get(object_node.type().name())
    if kind is None:
        return False
    solver, _ = solver_of(object_node)
    if solver is None:
        return False
    node_type, needle = SOURCE_NODES[kind]
    index = input_by_label(solver, needle)
    if index is None or index >= len(solver.inputs()) or solver.inputs()[index] is None:
        return False
    stack = [solver.inputs()[index]]
    seen: set[str] = set()
    while stack:
        node = stack.pop()
        if node.path() in seen:
            continue
        seen.add(node.path())
        if base_name(node.type().name()) == base_name(node_type):
            return True
        stack.extend(n for n in node.inputs() if n is not None)
    return False


def _object_nodes(chain: list[hou.DopNode]) -> list[hou.DopNode]:
    return [node for node in chain if "object" in node.type().name() and not is_solver(node)]


def _check_pairs(chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """오브젝트와 솔버의 짝. 스모크는 파이로/스모크 솔버, FLIP 은 FLIP 솔버 ..."""
    issues: list[dict[str, Any]] = []
    for node in _object_nodes(chain):
        object_type = node.type().name()
        if object_type not in PAIR_CHECKED:
            continue
        solver, _ = solver_of(node)
        allowed = sorted(compatible_solvers(object_type))
        if solver is None:
            issues.append(
                _issue(
                    "error",
                    f"{node.name()}({object_type}) 가 어느 솔버에도 이어져 있지 않습니다.",
                    f"{' 또는 '.join(allowed)} 의 첫 입력에 물리세요. add_dop_object 가 자동으로 잇습니다.",
                    node.path(),
                )
            )
            continue
        if base_name(solver.type().name()) not in allowed:
            issues.append(
                _issue(
                    "error",
                    f"{node.name()}({object_type}) 가 {solver.name()}({solver.type().name()}) 에 "
                    f"물려 있습니다. 이 오브젝트는 {', '.join(allowed)} 로만 풀립니다.",
                    "짝이 맞는 솔버로 바꾸세요. dop_recipes 에서 짝을 확인할 수 있습니다.",
                    node.path(),
                )
            )
    return issues


def _check_sim_sources(chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """소스가 있어야 무언가 생기는 오브젝트(스모크·POP)에 소스가 물려 있는가."""
    issues: list[dict[str, Any]] = []
    for node in _object_nodes(chain):
        object_type = node.type().name()
        kind = SOURCE_KINDS.get(object_type)
        if kind not in ("volume", "pop") or _fed_by_source(node):
            continue
        popobject_initial = object_type == "popobject" and node.parm("initial_geo") is not None             and node.parm("initial_geo").evalAsString().strip()
        if popobject_initial:
            continue
        issues.append(
            _issue(
                "warning",
                f"{node.name()}({object_type}) 의 솔버에 소스가 없습니다. "
                + ("컨테이너가 비어 있는 채로 풀립니다." if kind == "volume" else "파티클이 생기지 않습니다."),
                f"add_sim_source(dopnet, '<source SOP>', '{node.name()}', ...) 로 "
                f"{SOURCE_NODES[kind][0]} 를 무세요.",
                node.path(),
            )
        )
    return issues


def _readback_nodes(net: hou.Node) -> list[hou.SopNode]:
    """이 dopnet 을 읽는 DOP Import 계열 SOP 들."""
    found = []
    for type_name in ("dopimport", "dopimport::2.0", "dopimportfield", "dopimportfield::2.0", "dopio"):
        node_type = hou.nodeType(hou.sopNodeTypeCategory(), type_name)
        for sop in node_type.instances() if node_type else ():
            doppath = sop.parm("doppath")
            target = hou.node(doppath.evalAsString()) if doppath is not None else None
            if target is not None and target.path() == net.path():
                found.append(sop)
    return found


def _check_readback(net: hou.Node, chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    """되읽기 노드가 오브젝트 종류에 맞는가. 컨테이너를 fetch 로 읽으면 빈 결과다."""
    table = recipes()
    containers = {
        node.path(): node for node in _object_nodes(chain)
        if table.get(node.type().name(), {}).get("readback") == "fields"
    }
    if not containers:
        return []
    issues: list[dict[str, Any]] = []
    for sop in _readback_nodes(net):
        if base_name(sop.type().name()) != "dopimport":
            continue
        parm = sop.parm("objpattern")
        raw = parm.unexpandedString() if parm is not None else ""
        pattern = parm.evalAsString() if parm is not None else ""
        for path, node in containers.items():
            if path in raw or node.name() in pattern:
                issues.append(
                    _issue(
                        "warning",
                        f"{sop.path()} 가 DOP Import(fetch)로 {node.name()}({node.type().name()}) 를 "
                        "읽습니다. 컨테이너는 지오메트리가 없어 빈 결과가 나옵니다.",
                        "DOP Import Fields(dopimportfield, defobj=오브젝트 이름)로 필드를 읽으세요. "
                        "add_dop_object 는 컨테이너에 이것을 만듭니다.",
                        sop.path(),
                    )
                )
    return issues


def _check_timing(net: hou.Node, solvers: list[hou.DopNode]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    start = int(net.evalParm("startframe"))
    playbar = [int(v) for v in hou.playbar.frameRange()]
    if start < playbar[0]:
        issues.append(
            _issue(
                "warning",
                f"시뮬 시작 프레임({start})이 플레이바 시작({playbar[0]})보다 앞섭니다. "
                "플레이바를 스크럽해도 첫 프레임을 볼 수 없습니다.",
                f"set_parms('{net.path()}', {{'startframe': {playbar[0]}}}) 또는 "
                "set_frame_range 로 맞추세요.",
            )
        )
    substeps = int(net.evalParm("substep"))
    if substeps <= 1 and any(
        "rigidbody" in s.type().name() or "bullet" in s.type().name() for s in solvers
    ):
        issues.append(
            _issue(
                "info",
                "서브스텝이 1입니다. 빠르게 움직이는 강체가 얇은 충돌체를 통과할 수 있습니다.",
                f"관통이 보이면 set_parms('{net.path()}', {{'substep': 2}}) 로 올리세요.",
            )
        )
    return issues


def _check_node_messages(chain: list[hou.DopNode]) -> list[dict[str, Any]]:
    issues: list[dict[str, Any]] = []
    for node in chain:
        for text in node.errors():
            issues.append(
                _issue("error", f"{node.name()}: {text}", "노드 에러를 고친 뒤 다시 돌리세요.", node.path())
            )
        for text in node.warnings():
            issues.append(
                _issue("warning", f"{node.name()}: {text}", "경고를 확인하세요.", node.path())
            )
    return issues


@tool()
def validate_simulation(dopnet: str) -> dict[str, Any]:
    """돌리기 전에 시뮬 셋업을 점검하고, 무엇이 빠졌고 어떻게 고치는지 돌려준다.

    쿡 없이 알 수 있는 것만 본다.

    - 출력 노드가 있는가, 체인에 안 이어진 노드가 있는가
    - 솔버가 있는가, 바이패스돼 있지 않은가, 오브젝트가 물려 있는가
    - 소스 경로 파라미터가 실제 노드를 가리키는가, 그 노드가 비어 있지 않은가
    - 오브젝트와 솔버의 짝이 맞는가(스모크↔파이로/스모크, FLIP↔FLIP, Vellum↔Vellum, POP↔POP)
    - 스모크·POP 오브젝트의 솔버에 소스가 물려 있는가
    - 되읽기 노드가 오브젝트 종류에 맞는가(컨테이너를 DOP Import fetch 로 읽지 않는가)
    - 충돌체가 필요해 보이는데 없는가
    - 시작 프레임이 플레이바와 맞는가, 서브스텝이 충분한가
    - 체인의 노드에 에러·경고가 붙어 있는가

    실제로 터지는지는 여기서 알 수 없다. 이걸 통과한 뒤
    `test_simulation` 으로 저해상도 몇 프레임을 돌려 보는 것이 이 팩이 권하는
    순서다.

    Args:
        dopnet: DOP 네트워크 경로.
    """
    net = require_dopnet(dopnet)
    chain = chain_nodes(net)

    issues: list[dict[str, Any]] = []
    issues.extend(_check_chain(net, chain))
    solver_issues, solvers = _check_solvers(net, chain)
    issues.extend(solver_issues)
    issues.extend(_check_sources(chain))
    issues.extend(_check_pairs(chain))
    issues.extend(_check_sim_sources(chain))
    issues.extend(_check_readback(net, chain))
    issues.extend(_check_colliders(net, solvers, chain))
    issues.extend(_check_timing(net, solvers))
    issues.extend(_check_node_messages(chain))

    errors = [i for i in issues if i["level"] == "error"]
    warnings = [i for i in issues if i["level"] == "warning"]
    notes = [i for i in issues if i["level"] == "info"]

    objects_in_chain = [
        {"path": node.path(), "type": node.type().name(), "comment": node.comment()}
        for node in _object_nodes(chain)
    ]

    next_steps: list[str] = []
    if errors:
        next_steps.append("errors 를 먼저 고치세요. 지금 돌리면 아무것도 나오지 않습니다.")
    elif warnings:
        next_steps.append("warnings 를 확인한 뒤 test_simulation 으로 시험 주행하세요.")
    else:
        next_steps.append(
            f"셋업에 빠진 것이 없습니다. test_simulation('{net.path()}', 1, 10) 으로 "
            "저해상도 시험 주행을 하세요."
        )

    return {
        "dopnet": net.path(),
        "ok": not errors,
        "counts": {"errors": len(errors), "warnings": len(warnings), "info": len(notes)},
        "errors": errors,
        "warnings": warnings,
        "info": notes,
        "solvers": [{"path": s.path(), "type": s.type().name()} for s in solvers],
        "objects": objects_in_chain,
        "chain_length": len(chain),
        "next_steps": next_steps,
    }
