"""팩 전체가 쓰는 헬퍼 1 — 노드 해석과 조립, dopnet 구조 읽기.

쿡된 시뮬의 상태를 읽는 쪽은 `_state.py`, 오브젝트 타입별 레시피 표는
`_recipes.py`, 경로·ROP 은 `_paths.py` / `_rop.py` 에 있다. 이 파일을 가른 기준은
**씬을 만지는가** 다.

1. **노드 해석과 조립** — dopnet 경로를 받아 검증하고, 노드를 만들어 잇고
   코멘트를 단다. 파라미터 이름이 틀리면 가까운 이름과 벡터 성분을 알려 준다.
2. **dopnet 구조 읽기** — 출력까지 실제로 이어진 노드가 무엇인지, 오브젝트가
   어느 솔버에 물려 있는지. dopnet 안에 있어도 체인 밖이면 시뮬에 참여하지 않는다.

실측(Houdini 22.0.368): `doptoolutils` 의 셋업 매크로(`genericConvertToDopObject`)는
셸프 툴 문맥(`hou.shelves.runningTool()`, `hou.ui`)을 요구해 MCP 에서 rbd·flip
계열이 실패한다. 그래서 조립은 우리가 직접 하고 doptoolutils 에서는 데이터만 읽는다.
"""

from __future__ import annotations

import difflib
from typing import Any

import hou

from ._recipes import base_name, solver_rank

# --------------------------------------------------------------------------
# 노드 해석
# --------------------------------------------------------------------------


def require_dopnet(path: str) -> hou.Node:
    """DOP 네트워크(dopnet)를 얻는다. 아니면 무엇을 주면 되는지 알려 준다."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check /obj with list_children, or create it first with create_dopnet."
        )
    if node.childTypeCategory() != hou.dopNodeTypeCategory():
        hint = ""
        if "solver" in node.type().name():
            hint = (
                " SOP-level solvers (Pyro/Vellum/FLIP/RBD Bullet Solver SOP) are not "
                "supported here. Build a DOP network with create_dopnet instead."
            )
        raise ValueError(
            f"{path} is not a DOP network "
            f"(child category: {node.childTypeCategory().name()}). "
            f"Pass a dopnet path under /obj, e.g. /obj/rbd_sim.{hint}"
        )
    return node


def require_dop_node(path: str) -> hou.DopNode:
    """dopnet 안의 DOP 노드 하나를 얻는다."""
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}. Check the dopnet contents with list_children.")
    if not isinstance(node, hou.DopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a DOP node. "
            f"Pass a node path inside a dopnet."
        )
    return node


def require_object_node(dopnet: hou.Node, target: str) -> hou.DopNode:
    """dopnet 안의 DOP 오브젝트 노드를 경로나 이름으로 얻는다."""
    node = hou.node(target) if target.startswith("/") else dopnet.node(target)
    if node is None or not isinstance(node, hou.DopNode) or "object" not in node.type().name():
        objects = [
            f"{child.name()}({child.type().name()})"
            for child in dopnet.children()
            if isinstance(child, hou.DopNode) and "object" in child.type().name()
        ]
        raise ValueError(
            f"{target!r} is not a DOP object node in {dopnet.path()}. "
            f"Object nodes present: {', '.join(objects) or '(none - add one first with add_dop_object)'}."
        )
    return node


def require_source_object(path: str) -> hou.ObjNode:
    """시뮬에 넣을 원본 지오메트리 오브젝트(/obj 아래 geo)를 얻는다."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such object: {path}. "
            f"The source geometry must be a geo node under /obj, e.g. /obj/falling_box"
        )
    if node.childTypeCategory() != hou.sopNodeTypeCategory():
        raise ValueError(
            f"{path} contains no SOPs (child category: {node.childTypeCategory().name()}). "
            f"Pass the path of a Geometry object (a geo node under /obj)."
        )
    if node.displayNode() is None:
        raise ValueError(
            f"{path} has no display SOP, so there is no geometry to feed the sim. "
            f"Build geometry inside it, set the display flag, then call again."
        )
    return node


def require_sop(path: str, what: str) -> hou.SopNode:
    """SOP 노드 하나. 쿡해서 지오메트리가 나오는지도 본다."""
    node = hou.node(path)
    if node is None or not isinstance(node, hou.SopNode):
        kind = "no such node" if node is None else f"{node.type().category().name()} node"
        raise ValueError(
            f"{what} must be a SOP node path: {path} ({kind}). "
            f"e.g. /obj/emitter/OUT_source. Use find_nodes to locate one."
        )
    try:
        node.cook(force=False)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"{path} fails to cook: {exc}. Fix the SOP errors first (see node_errors)."
        ) from exc
    return node


def require_sim_object(dopnet: hou.Node, name: str) -> hou.DopObject:
    """시뮬레이션 오브젝트를 이름으로 찾는다. 없으면 있는 이름을 알려 준다."""
    sim = dopnet.simulation()
    found = sim.findObject(name)
    if found is None:
        existing = [obj.name() for obj in sim.objects()]
        raise ValueError(
            f"The sim in {dopnet.path()} has no object {name!r}. "
            f"Existing: {', '.join(existing) or '(none - not cooked yet, or no objects)'}. "
            f"If it has not cooked, advance one frame with step_simulation."
        )
    return found


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Say in English what this node is for, "
            "specifically, e.g. 'Falling box rigid body, 2kg'."
        )


def set_comment(node: hou.Node, comment: str) -> None:
    """코멘트를 달고 네트워크 뷰에 보이게 한다."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def _parm_suggestions(node: hou.Node, name: str) -> str:
    """틀린 파라미터 이름에 대한 안내. 가까운 이름과 벡터 성분을 함께 준다."""
    tuples = {pt.name(): pt for pt in node.parmTuples()}
    names = sorted(set(tuples) | {p.name() for p in node.parms()})
    close = difflib.get_close_matches(name, names, n=6, cutoff=0.5)
    parts = []
    if close:
        described = []
        for candidate in close:
            tuple_parm = tuples.get(candidate)
            if tuple_parm is not None and len(tuple_parm) > 1:
                components = ", ".join(p.name() for p in tuple_parm)
                described.append(f"{candidate}(vector - pass a list or set components {components})")
            else:
                described.append(candidate)
        parts.append(f"Close names: {', '.join(described)}.")
    parts.append("See list_parms for the full list.")
    return " ".join(parts)


def set_parms(node: hou.Node, parms: dict[str, Any]) -> dict[str, Any]:
    """값이 None 인 것은 건너뛴다. 벡터는 parmTuple 로 건다. 실제로 건 것을 돌려준다.

    메뉴 파라미터에 토큰을 주면 토큰으로, 토큰을 거부하는 정수 메뉴면 인덱스로
    다시 건다(File DOP 의 mode 가 그렇다 - 실측).
    """
    applied: dict[str, Any] = {}
    for name, value in parms.items():
        if value is None:
            continue
        parm = node.parm(name)
        if parm is not None:
            if isinstance(value, str) and parm.parmTemplate().type() == hou.parmTemplateType.Menu:
                set_menu(node, name, value)
            else:
                parm.set(value)
            applied[name] = value
            continue
        tuple_parm = node.parmTuple(name)
        if tuple_parm is None:
            raise ValueError(
                f"{node.type().name()} has no parameter {name!r}. "
                f"{_parm_suggestions(node, name)}"
            )
        if not isinstance(value, (list, tuple)):
            components = ", ".join(p.name() for p in tuple_parm)
            raise ValueError(
                f"{name!r} is a vector with {len(tuple_parm)} components. "
                f"Pass a list, or set the components by name: {components}"
            )
        tuple_parm.set(tuple(value))
        applied[name] = list(value)
    return applied


def set_parms_or_discard(node: hou.Node, parms: dict[str, Any], *also: hou.Node | None) -> dict[str, Any]:
    """방금 만든 노드에 parms 를 건다. 실패하면 그 노드(와 also)를 지우고 다시 던진다.

    `@undoable` 은 예외가 나도 되돌리지 않으므로, 이름이 틀린 파라미터 하나 때문에
    반쯤 만든 노드가 남아 고쳐 부를 때 side_wind1 같은 중복이 쌓인다(GUI 실측).
    """
    try:
        return set_parms(node, parms)
    except Exception:
        for leftover in (node, *also):
            if leftover is not None:
                leftover.destroy()
        raise


def set_menu(node: hou.Node, parm_name: str, token: str) -> None:
    """메뉴 파라미터를 토큰으로 건다. 토큰을 못 받는 정수 메뉴는 인덱스로 다시 건다."""
    parm = node.parm(parm_name)
    if parm is None:
        raise ValueError(
            f"{node.type().name()} has no parameter {parm_name!r}. "
            f"{_parm_suggestions(node, parm_name)}"
        )
    items = parm.parmTemplate().menuItems()
    usable = [item for item in items if item != "_separator_"]
    if token not in usable:
        raise ValueError(
            f"{token!r} is not valid for {parm_name}. Valid values: {', '.join(usable)}"
        )
    try:
        parm.set(token)
    except TypeError:
        parm.set(items.index(token))


def create_in(parent: hou.Node, node_type: str, name: str | None, comment: str) -> hou.Node:
    """네트워크 안에 노드를 만들고 코멘트를 단다."""
    try:
        node = parent.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} node in {parent.path()}. "
            f"Check with list_node_types that the type exists and that the name is not already taken. ({exc})"
        ) from exc
    set_comment(node, comment)
    return node


def described(node: hou.Node, role: str, parms: dict[str, Any] | None = None) -> dict[str, Any]:
    """만든 노드 하나를 설명으로. 셋업 툴이 블랙박스가 되지 않게 하는 장치다."""
    entry: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "role": role,
        "comment": node.comment(),
    }
    if parms:
        entry["key_parms"] = parms
    return entry


def wire_into_input(
    net: hou.Node, target: hou.Node, index: int, node: hou.Node, merge_name: str
) -> dict[str, Any]:
    """target 의 index 번 입력에 node 를 문다. 이미 무언가 있으면 잃지 않게 잇는다.

    - 비어 있으면 바로 문다.
    - merge 가 있으면 거기에 더한다.
    - node 가 입력을 받으면 기존 것을 node 의 첫 입력으로 체인한다.
    - 입력이 없는 노드(POP Source, Vellum Source)면 merge 를 새로 만든다.
    """
    upstream = target.inputs()[index] if index < len(target.inputs()) else None
    label = target.inputLabels()[index] if index < len(target.inputLabels()) else str(index)
    result: dict[str, Any] = {"into": target.path(), "input": index, "label": label}
    if upstream is None:
        target.setInput(index, node)
        result["how"] = "direct"
    elif upstream.type().name() == "merge":
        upstream.setNextInput(node)
        result["how"] = f"added to {upstream.path()}"
    elif node.type().maxNumInputs() > 0:
        node.setInput(0, upstream)
        target.setInput(index, node)
        result["how"] = f"chained after {upstream.path()}"
    else:
        merge = create_in(net, "merge", merge_name, f"Collects inputs for {target.name()} {label}")
        merge.setNextInput(upstream)
        merge.setNextInput(node)
        target.setInput(index, merge)
        result["how"] = f"merged with {upstream.path()} in {merge.path()}"
        result["merge"] = merge.path()
    return result


# --------------------------------------------------------------------------
# dopnet 구조 읽기
# --------------------------------------------------------------------------


def output_node(dopnet: hou.Node) -> hou.DopNode | None:
    """dopnet 의 디스플레이 노드. 시뮬 체인의 끝이다."""
    return dopnet.displayNode()


def chain_nodes(dopnet: hou.Node) -> list[hou.DopNode]:
    """디스플레이 노드로 실제로 흘러 들어가는 노드 전부.

    dopnet 안에 노드가 있어도 출력에 연결돼 있지 않으면 시뮬에 참여하지 않는다.
    """
    out = output_node(dopnet)
    if out is None:
        return []
    seen: dict[str, hou.DopNode] = {out.path(): out}
    stack = [out]
    while stack:
        node = stack.pop()
        for upstream in node.inputs():
            if upstream is None or upstream.path() in seen:
                continue
            seen[upstream.path()] = upstream
            stack.append(upstream)
    return list(seen.values())


def is_solver(node: hou.Node) -> bool:
    return "solver" in base_name(node.type().name())


def solver_nodes(dopnet: hou.Node) -> list[hou.DopNode]:
    """체인에 연결된 솔버 노드들. 머지 순서대로 정렬해 돌려준다."""
    solvers = [node for node in chain_nodes(dopnet) if is_solver(node)]
    return sorted(solvers, key=lambda n: solver_rank(n.type().name()))


def find_solver(dopnet: hou.Node, solver_type: str) -> hou.DopNode | None:
    """체인에서 같은 타입의 솔버를 찾는다. 버전 접미사(::2.0)는 무시한다."""
    base = base_name(solver_type)
    for node in chain_nodes(dopnet):
        if base_name(node.type().name()) == base:
            return node
    return None


def solver_of(object_node: hou.Node) -> tuple[hou.DopNode | None, int | None]:
    """오브젝트 노드가 흘러 들어가는 첫 솔버와 그 입력 번호. merge 를 건너 따라간다."""
    frontier = [object_node]
    seen = {object_node.path()}
    while frontier:
        node = frontier.pop(0)
        for downstream in node.outputs():
            if downstream.path() in seen:
                continue
            seen.add(downstream.path())
            if is_solver(downstream):
                for index, upstream in enumerate(downstream.inputs()):
                    if upstream is not None and upstream.path() == node.path():
                        return downstream, index
                return downstream, None
            frontier.append(downstream)
    return None, None


def solver_merge(dopnet: hou.Node) -> hou.DopNode | None:
    """솔버들을 모으는 최상위 merge 노드. create_dopnet 이 만든 것이다."""
    for node in chain_nodes(dopnet):
        if node.type().name() == "merge" and node.name().endswith("solver_merge"):
            return node
    # 이름이 바뀌었을 수 있다. 출력에서 가장 가까운 merge 를 쓴다.
    for node in chain_nodes(dopnet):
        if node.type().name() == "merge":
            return node
    return None


def input_summary(node: hou.Node) -> list[dict[str, Any]]:
    """입력 라벨과 연결. 솔버의 소스·힘 입력이 어디인지 모델이 여기서 본다."""
    inputs = node.inputs()
    return [
        {"index": i, "label": label, "path": inputs[i].path() if i < len(inputs) and inputs[i] else None}
        for i, label in enumerate(node.inputLabels())
    ]
