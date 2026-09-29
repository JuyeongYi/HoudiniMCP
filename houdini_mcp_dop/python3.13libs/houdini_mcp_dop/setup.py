"""시뮬레이션 네트워크를 짓는 툴 — dopnet, 오브젝트, 힘, 그리고 레시피 표 조회.

기존 구현의 `setup_pyro_sim()` 같은 매크로는 노드 열 개를 만들고 경로 하나만
돌려준다. 무엇을 왜 만들었는지 모르면 모델은 고칠 수 없다. 여기서는 만든
노드마다 역할과 건 파라미터를 붙여 돌려주고, 다음에 무엇을 하면 되는지를
`next_steps` 로 준다.

조립은 `doptoolutils` 의 셸프 매크로를 부르지 않고 직접 한다(셸프 문맥을
요구해 MCP 에서 실패한다 - 실측). 오브젝트 타입별 솔버·소스·되읽기 방식은
`_recipes` 의 표를 따르고, 그 표를 `dop_recipes` 로 미리 볼 수 있다.

소스 연결(Volume Source / POP Source / Vellum Source)은 `sources.add_sim_source`
가 한다.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import (
    chain_nodes,
    create_in,
    described,
    find_solver,
    input_summary,
    require_comment,
    require_dop_node,
    require_dopnet,
    require_sop,
    require_source_object,
    set_comment,
    set_parms,
    set_parms_or_discard,
    solver_merge,
    solver_nodes,
    wire_into_input,
)
from ._recipes import FORCE_INPUTS, base_name, dop_type_exists, input_by_label, recipes

# 시뮬 입력으로 쓰는 널 SOP 의 이름. 원본 SOP 을 직접 가리키지 않고 이 널을
# 가리키면, 나중에 사이에 수정 SOP 을 끼워 넣어도 시뮬이 따라온다.
TO_DOPS = "TO_DOPS"


def _to_dops_null(source: hou.ObjNode) -> tuple[hou.SopNode, bool]:
    """원본 오브젝트의 디스플레이 SOP 뒤에 시뮬 입력용 널을 둔다. 있으면 그대로 쓴다."""
    existing = source.node(TO_DOPS)
    if existing is not None:
        return existing, False

    display = source.displayNode()
    null = source.createNode("null", TO_DOPS)
    null.setFirstInput(display)
    set_comment(null, "Geometry handed to the DOP network")
    # 표시 플래그는 원래 노드에 둔다. 널은 원본 체인 끝에 붙는 연결점일 뿐이라
    # 사용자가 보던 것을 바꿀 이유가 없다.
    try:
        null.moveToGoodPosition()
    except hou.Error:
        pass
    return null, True


def _object_name(dop_object: hou.DopNode) -> str:
    """DOP 오브젝트 노드가 만드는 시뮬 오브젝트 이름. 타입마다 파라미터 이름이 다르다."""
    for parm_name in ("object_name", "objname"):
        parm = dop_object.parm(parm_name)
        if parm is not None:
            return parm.evalAsString()
    return dop_object.name()


def _readback_parent(source: hou.ObjNode | None, dop_object: hou.DopNode) -> tuple[hou.ObjNode, bool]:
    """되읽기 SOP 을 둘 오브젝트. 원본이 없으면 dopnet 옆에 geo 를 만든다."""
    if source is not None:
        return source, False
    parent = dop_object.dopNetNode().parent()
    name = f"{dop_object.name()}_result"
    existing = parent.node(name)
    if existing is not None:
        return existing, False
    geo = create_in(parent, "geo", name, f"Reads {dop_object.name()} back from the simulation")
    return geo, True


def _finish_sop(node: hou.SopNode, display: bool) -> None:
    """배치하고, display 면 표시 플래그를 옮긴다.

    원본 오브젝트 안에 되읽기를 넣을 때는 옮기지 않는다 - 사용자가 보던 노드를 그대로
    둔다. 되읽기 전용으로 새로 만든 오브젝트면 그 노드가 유일하므로 표시한다.
    """
    if display:
        node.setDisplayFlag(True)
        node.setRenderFlag(True)
    try:
        node.moveToGoodPosition()
    except hou.Error:
        pass


def _dop_import(parent: hou.ObjNode, dop_object: hou.DopNode, display: bool) -> hou.SopNode:
    """지오메트리를 가진 오브젝트(강체·천·FLIP 파티클·POP)를 되읽는 DOP Import SOP.

    `dopobjscreatedby` 표현식으로 이 DOP 노드가 만든 오브젝트만 가져온다.
    오브젝트 이름을 하드코딩하면 rbdpackedobject 처럼 여러 개를 만드는 노드에서 깨진다.
    """
    node = parent.createNode("dopimport", f"{dop_object.name()}_import")
    node.parm("doppath").set(dop_object.dopNetNode().path())
    node.parm("importstyle").set("fetch")
    node.parm("pointvels").set("instant")
    node.parm("addtoexistingvel").set(False)
    node.parm("adddopobjectpath").set(True)
    node.parm("objpattern").set(f'`dopobjscreatedby("{dop_object.path()}")`')
    set_comment(node, f"Read {dop_object.name()} back from the simulation")
    _finish_sop(node, display)
    return node


def _dop_import_fields(parent: hou.ObjNode, dop_object: hou.DopNode, display: bool) -> hou.SopNode:
    """필드만 가진 컨테이너(스모크·파이로)를 되읽는 DOP Import Fields SOP.

    컨테이너는 geometry() 가 None 이라 fetch 로는 빈 결과가 나온다(실측).
    DOP Import Fields 는 기본 목록(density, vel, temperature, heat, fuel ...)을
    오브젝트 이름(defobj)으로 가져온다.
    """
    node = parent.createNode("dopimportfield", f"{dop_object.name()}_fields")
    node.parm("doppath").set(dop_object.dopNetNode().path())
    node.parm("defobj").set(_object_name(dop_object))
    set_comment(node, f"Read {dop_object.name()} fields back from the simulation")
    _finish_sop(node, display)
    return node


def _wire_into_solver(
    dopnet: hou.Node, dop_object: hou.DopNode, solver: hou.DopNode, merge_objects: bool
) -> tuple[hou.DopNode | None, bool]:
    """오브젝트를 솔버에 잇는다. 여러 오브젝트를 합치는 솔버면 merge 를 거친다."""
    if not merge_objects:
        solver.setFirstInput(dop_object)
        return None, False

    upstream = solver.inputs()
    merge = upstream[0] if upstream and upstream[0] is not None else None
    if merge is None or merge.type().name() != "merge":
        merge = create_in(dopnet, "merge", f"{solver.name()}_objects", f"Objects fed into {solver.name()}")
        if upstream and upstream[0] is not None:
            merge.setNextInput(upstream[0])
        solver.setFirstInput(merge)
        merge.setNextInput(dop_object)
        return merge, True

    merge.setNextInput(dop_object)
    return merge, False


@tool()
@undoable("Create DOP network")
def create_dopnet(
    parent: str,
    name: str,
    comment: str,
    gravity: float = -9.81,
    start_frame: int | None = None,
    substeps: int | None = None,
    cache_size_mb: int | None = None,
) -> dict[str, Any]:
    """빈 DOP 네트워크를 만들고 중력·머지·출력을 이어 돌려준다.

    셸프의 "Create New Simulation" 과 같은 구조지만 만든 노드마다 역할을 붙여
    돌려준다. 구조는 `<solver_merge> -> gravity -> output(display)` 이고, 솔버는
    `add_dop_object` 가 solver_merge 로 물린다. 어떤 오브젝트 타입이 어떤 솔버와
    짝인지는 `dop_recipes` 로 먼저 볼 수 있다.

    Args:
        parent: dopnet 을 담을 네트워크. 보통 /obj.
        name: dopnet 이름. 무엇을 시뮬하는지 드러나게. 예: castle_collapse_sim.
        comment: 이 시뮬이 무엇을 위한 것인지. 필수. 씬에 저장되므로 영어로.
        gravity: 중력 가속도 Y 성분. 0 이면 중력 노드를 만들지 않는다.
        start_frame: 시뮬 시작 프레임. 생략하면 dopnet 기본값(1).
        substeps: 프레임당 서브스텝. 생략하면 1. 관통이 생기면 올린다.
        cache_size_mb: 시뮬 메모리 캐시 상한(MB). 생략하면 기본값(5000).
    """
    require_comment(comment)
    container = hou.node(parent)
    if container is None:
        raise ValueError(f"그런 네트워크가 없습니다: {parent}. DOP 네트워크는 보통 /obj 아래에 만듭니다.")
    if container.childTypeCategory() != hou.objNodeTypeCategory():
        raise ValueError(
            f"{parent} 안에는 dopnet 을 만들 수 없습니다 "
            f"(자식 카테고리: {container.childTypeCategory().name()}). /obj 를 주세요."
        )

    dopnet = container.createNode("dopnet", node_name=name)
    set_comment(dopnet, comment)
    # 시뮬 컨테이너 자체는 뷰포트에 그릴 것이 없다. 결과는 되읽기 SOP 으로 본다.
    dopnet.setDisplayFlag(False)
    applied = set_parms(
        dopnet, {"startframe": start_frame, "substep": substeps, "cachemaxsize": cache_size_mb}
    )
    created: list[dict[str, Any]] = [described(dopnet, "Simulation container", applied or None)]

    output = dopnet.displayNode() or dopnet.createNode("output", "sim_output")
    set_comment(output, "End of the simulation chain")
    merge = create_in(dopnet, "merge", "solver_merge", "Merges every solver")
    merge.parm("affectortype").set("mutual")
    created.append(described(merge, "Solver merge — every solver hangs off this", {"affectortype": "mutual"}))

    tail: hou.DopNode = merge
    if gravity:
        force = create_in(dopnet, "gravity", "gravity_force", f"Gravity {gravity} on Y")
        force.parmTuple("force").set((0.0, gravity, 0.0))
        # uniquedataname 을 꺼야 오브젝트마다 중력이 따로 붙지 않는다.
        force.parm("uniquedataname").set(0)
        force.setNextInput(merge)
        tail = force
        created.append(described(force, "Global gravity", {"force": [0.0, gravity, 0.0]}))

    output.setInput(0, tail)
    created.append(described(output, "Simulation output (display node)"))
    dopnet.layoutChildren()

    return {
        "path": dopnet.path(),
        "created": created,
        "chain": [node.path() for node in chain_nodes(dopnet)],
        "next_steps": [
            "dop_recipes() 로 오브젝트 타입과 솔버·소스·되읽기 방식을 확인하세요",
            f"add_dop_object('{dopnet.path()}', '<object_type>', '<comment>', source_object=...) "
            f"로 시뮬할 것을 넣으세요. 충돌체는 object_type='staticobject'",
            f"validate_simulation('{dopnet.path()}') 로 빠진 것을 확인한 뒤 "
            f"test_simulation 으로 몇 프레임 돌려 보세요",
        ],
    }


@tool()
def dop_recipes(object_type: str | None = None) -> dict[str, Any]:
    """DOP 오브젝트 타입별 레시피 표 — 솔버 짝, 소스를 받는 파라미터, 소스 노드, 되읽기 방식.

    `add_dop_object` 와 `add_sim_source` 가 이 표를 그대로 따른다. 틀리고 나서
    배우지 말고 먼저 본다. `exists` 는 이 Houdini 설치본에 그 타입이 실제로 있는지다
    (doptoolutils 표에는 설치본에 없는 이름도 있다).

    열의 뜻:
    - solver / alt_solvers: 붙는 솔버와, 대신 붙여도 되는 솔버.
    - source_parms: 원본 SOP 경로를 거는 오브젝트 파라미터. 비어 있으면 소스가
      오브젝트가 아니라 `add_sim_source` 로 들어간다(스모크·POP).
    - sim_source: add_sim_source 가 만드는 소스 노드와 솔버 입력 라벨.
    - readback: fetch(DOP Import), fields(DOP Import Fields), none(되읽지 않음).
    - force_input: POP·가스 힘을 무는 솔버 입력 라벨. 없으면 힘은 출력 체인에 둔다.

    Args:
        object_type: 한 타입만 볼 때. 예: smokeobject, flipobject, vellumobject.
            생략하면 전부.
    """
    table = recipes()
    if object_type is not None:
        row = table.get(object_type)
        if row is None:
            raise ValueError(
                f"{object_type!r} 는 레시피 표에 없습니다. 있는 타입: {', '.join(sorted(table))}. "
                f"표에 없는 타입도 add_dop_object(solver_type=...) 로 넣을 수 있습니다."
            )
        table = {object_type: row}
    rows = []
    for name, row in sorted(table.items()):
        rows.append(
            {
                "object_type": name,
                "exists": dop_type_exists(name),
                "solver_exists": dop_type_exists(row["solver"]),
                **row,
            }
        )
    return {
        "count": len(rows),
        "recipes": rows,
        "notes": [
            "Pyro: smokeobject_sparse(자동 리사이즈) 또는 smokeobject + pyrosolver. "
            "소스는 add_sim_source 로 Volume Source 를 Sourcing 입력에 문다",
            "FLIP: flipobject(soppath=flipsource SOP 출력) + flipsolver::2.0. "
            "계속 흘리려면 add_sim_source 로 surface 를 min 으로 소싱한다",
            "Vellum: vellumobject 는 soppath 가 없다 — 지오메트리는 displaysoppath, "
            "제약은 constraintsoppath(add_dop_object 의 constraints_sop)",
            "POP: popobject + popsolver::2.0, 입자는 add_sim_source 의 POP Source 가 낸다",
        ],
    }


@tool()
@undoable("Add DOP object")
def add_dop_object(
    dopnet: str,
    object_type: str,
    comment: str,
    source_object: str | None = None,
    name: str | None = None,
    solver_type: str | None = None,
    parms: dict[str, Any] | None = None,
    constraints_sop: str | None = None,
    create_import: bool = True,
) -> dict[str, Any]:
    """오브젝트를 시뮬에 편입시키고 솔버·되읽기까지 이은 뒤, 만든 것을 전부 설명해 돌려준다.

    타입별로 무엇을 하는지는 `dop_recipes` 의 표를 따른다.

    1. 소스 파라미터가 있는 타입(강체·충돌체·천·FLIP·Vellum 등)은 원본 오브젝트
       안에 `TO_DOPS` 널을 두고 그 경로를 건다(soppath, Vellum 은 displaysoppath).
    2. 짝이 되는 솔버를 찾거나 만들어 잇는다. 오브젝트를 합치는 솔버면 merge 를 거친다.
    3. 솔버를 dopnet 의 solver_merge 에 문다.
    4. 결과를 되읽는 SOP 을 만든다: 지오메트리를 가진 오브젝트는 DOP Import(fetch),
       스모크·파이로 컨테이너는 DOP Import Fields. 충돌체는 만들지 않는다.

    스모크 컨테이너와 POP 오브젝트는 소스를 오브젝트가 아니라 `add_sim_source` 로
    받는다. 그래서 source_object 는 선택이고, 주면 되읽기 SOP 을 그 안에 둔다.

    Args:
        dopnet: DOP 네트워크 경로. 예: /obj/castle_collapse_sim.
        object_type: DOP 오브젝트 타입. dop_recipes 의 object_type 중 하나.
            rbdobject(강체), staticobject(충돌체), rbdpackedobject(패킹된 조각),
            smokeobject_sparse(파이로), flipobject(FLIP), vellumobject(벨럼),
            popobject(파티클) 등.
        comment: 이 오브젝트가 시뮬에서 무슨 역할인지. 필수. 영어로.
            예: "Tower blocks, active rigid bodies".
        source_object: 시뮬에 넣을 /obj 아래 geo 노드. 예: /obj/falling_box.
            소스 파라미터가 있는 타입에는 필수. FLIP 이면 flipsource SOP 을,
            Vellum 이면 Vellum Constraints 의 지오메트리 출력을 디스플레이로 둔 geo.
        name: DOP 노드 이름. 역할이 드러나게. 예: tower_blocks_rbd.
        solver_type: 표와 다른 솔버를 쓸 때만. 예: bulletrbdsolver, smokesolver::2.0.
        parms: DOP 오브젝트 노드에 걸 파라미터. 예: {"divsize": 0.05}. 벡터는 리스트.
        constraints_sop: vellumobject 전용. Vellum Constraints 의 제약 출력 SOP 경로
            (constraintsoppath 에 건다). 예: /obj/flag/OUT_constraints.
        create_import: 결과를 SOP 으로 되읽는 노드를 만들지. 충돌체는 자동으로 끈다.
    """
    require_comment(comment)
    net = require_dopnet(dopnet)

    table = recipes()
    recipe = table.get(object_type)
    if recipe is None and solver_type is None:
        raise ValueError(
            f"{object_type!r} 에 어떤 솔버가 붙는지 모릅니다. solver_type 을 함께 주거나, "
            f"아는 타입을 쓰세요: {', '.join(sorted(table))}. dop_recipes() 로 표를 볼 수 있습니다."
        )
    if not dop_type_exists(object_type):
        hint = " FLIP 은 flipobject 입니다." if object_type == "flipfluidobject" else ""
        raise ValueError(
            f"{object_type!r} 는 이 Houdini 설치본에 없는 DOP 타입입니다.{hint} "
            f"dop_recipes() 에서 exists=True 인 타입을 쓰세요."
        )
    chosen_solver = solver_type or recipe["solver"]
    merge_objects = True if recipe is None else recipe["merge_objects"]
    role = "DOP object" if recipe is None else recipe["role"]
    source_parms = ["soppath"] if recipe is None else recipe["source_parms"]
    readback = "fetch" if recipe is None else recipe["readback"]
    if constraints_sop is not None and object_type != "vellumobject":
        raise ValueError("constraints_sop 은 vellumobject 에만 씁니다. 다른 타입이면 빼고 부르세요.")

    source = require_source_object(source_object) if source_object else None
    created: list[dict[str, Any]] = []
    dop_object = create_in(net, object_type, name, comment)
    is_passive = object_type in ("staticobject", "terrainobject")

    wanted: dict[str, Any] = {"active": 0 if is_passive else None}
    live_source_parms = [p for p in source_parms if dop_object.parm(p) is not None]
    null, made_null = None, False
    if live_source_parms:
        if source is None:
            dop_object.destroy()
            raise ValueError(
                f"{object_type} 는 {', '.join(live_source_parms)} 로 원본 지오메트리를 받습니다. "
                f"source_object 에 /obj 아래 geo 경로를 주세요."
            )
        null, made_null = _to_dops_null(source)
        if made_null:
            created.append(described(null, "Geometry handed to the simulation"))
        for parm_name in live_source_parms:
            wanted[parm_name] = null.path()
        wanted["usetransform"] = 1
        wanted["objpath"] = source.path()
    if constraints_sop is not None:
        wanted["constraintsoppath"] = require_sop(constraints_sop, "constraints_sop").path()

    # 오브젝트 타입마다 있는 파라미터가 다르다. 없는 것은 조용히 건너뛴다.
    applied = set_parms(
        dop_object,
        {k: v for k, v in wanted.items() if v is not None and dop_object.parm(k) is not None},
    )
    if parms:
        applied.update(set_parms_or_discard(dop_object, parms, null if made_null else None))
    created.append(described(dop_object, role, applied))

    solver = find_solver(net, chosen_solver)
    reused_solver = solver is not None
    if solver is None:
        solver = create_in(
            net, chosen_solver, f"{base_name(chosen_solver)}_solver", f"Solver for {object_type} objects"
        )
        created.append(described(solver, f"Solver driving {object_type}"))

    merge, made_merge = _wire_into_solver(net, dop_object, solver, merge_objects)
    if made_merge and merge is not None:
        created.append(described(merge, f"Collects objects for {solver.name()}"))

    top = solver_merge(net)
    if top is None:
        raise ValueError(
            f"{net.path()} 에 솔버를 모을 merge 노드가 없습니다. create_dopnet 으로 만든 "
            f"네트워크가 아니라면 merge 를 직접 만들어 출력에 이은 뒤 다시 부르세요."
        )
    if solver.path() not in [n.path() for n in top.inputs() if n is not None]:
        top.setNextInput(solver)

    import_node = None
    if create_import and readback != "none":
        parent, made_parent = _readback_parent(source, dop_object)
        if made_parent:
            created.append(described(parent, "Holds the simulation read-back"))
        if readback == "fields":
            import_node = _dop_import_fields(parent, dop_object, display=made_parent)
            created.append(described(import_node, "Simulation fields read back into SOPs"))
        else:
            import_node = _dop_import(parent, dop_object, display=made_parent)
            created.append(described(import_node, "Simulation result read back into SOPs"))

    net.layoutChildren()

    next_steps = []
    if recipe and recipe["sim_source"]:
        next_steps.append(
            f"add_sim_source('{net.path()}', '<source SOP>', '{dop_object.name()}', ...) 로 "
            f"{recipe['sim_source']['node_type']} 를 {solver.name()} 의 "
            f"'{recipe['sim_source']['solver_input']}' 입력에 무세요"
        )
    if object_type == "vellumobject" and constraints_sop is None:
        next_steps.append(
            "constraints_sop 을 주지 않았습니다. Vellum Constraints 의 두 번째 출력(제약)을 널로 "
            "빼서 constraintsoppath 에 걸지 않으면 천이 제약 없이 흩어집니다"
        )
    if live_source_parms == [] and source_parms and "soppath" in source_parms:
        next_steps.append(
            f"{object_type} 에는 soppath 가 없습니다. list_parms 로 소스를 받는 파라미터를 확인해 직접 거세요"
        )
    if is_passive:
        next_steps.append("정적 오브젝트는 결과를 되읽을 것이 없어 되읽기 노드를 만들지 않았습니다")
    next_steps += [
        f"validate_simulation('{net.path()}') 로 빠진 연결과 솔버 짝을 확인하세요",
        f"test_simulation('{net.path()}', 1, 10) 으로 저해상도 시험 주행을 하세요",
    ]
    if import_node is not None:
        next_steps.append(f"결과는 {import_node.path()} 에서 geometry_stats 로 봅니다")

    return {
        "dopnet": net.path(),
        "object": dop_object.path(),
        "sim_object_name": _object_name(dop_object),
        "solver": solver.path(),
        "solver_reused": reused_solver,
        "readback": readback if create_import else "none",
        "created": created,
        "chain": [node.path() for node in chain_nodes(net)],
        "next_steps": next_steps,
    }


def _pick_force_solver(net: hou.Node, target_solver: str | None, force_type: str) -> hou.DopNode:
    """POP·가스 힘을 물 솔버. 주지 않았으면 힘 입력이 있는 솔버가 하나일 때 그것."""
    if target_solver:
        return require_dop_node(target_solver)
    candidates = [s for s in solver_nodes(net) if base_name(s.type().name()) in FORCE_INPUTS]
    if len(candidates) == 1:
        return candidates[0]
    listed = ", ".join(s.path() for s in candidates) or "(없음)"
    raise ValueError(
        f"{force_type} 는 솔버 입력에 무는 힘입니다. target_solver 로 솔버를 고르세요. "
        f"힘 입력이 있는 솔버: {listed}. 솔버가 없으면 add_dop_object 로 먼저 만드세요."
    )


@tool()
@undoable("Add DOP force")
def add_dop_force(
    dopnet: str,
    force_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, Any] | None = None,
    affect_objects: str | None = None,
    target_solver: str | None = None,
) -> dict[str, Any]:
    """힘 노드를 알맞은 자리에 끼워 넣고 무엇이 바뀌었는지 돌려준다.

    자리는 힘의 종류가 정한다.

    - DOP 힘(gravity, windforce, drag, fan, uniformforce ...)은 솔버 뒤 출력 체인에
      놓여 모든 오브젝트에 데이터로 붙는다. create_dopnet 의 중력과 같은 자리다.
    - POP 힘(popforce, popwind, popdrag ...)과 가스 마이크로솔버(gas*)는 솔버의
      입력에 문다: popsolver 는 소스 뒤 체인, vellumsolver 는 Particle Forces,
      flipsolver 는 Particle Velocity, pyrosolver 는 Velocity Update(sparse 는 Forces).
      솔버가 여럿이면 target_solver 로 고른다.

    Args:
        dopnet: DOP 네트워크 경로.
        force_type: 힘 노드 타입. DOP 힘: gravity, windforce, drag, fan, pointforce,
            vortexforce, magnetforce, uniformforce. POP 힘: popforce, popwind, popdrag,
            popattract. 가스: gasturbulence 등. list_node_types('Dop', 'pop*') 로 찾는다.
        comment: 이 힘이 무엇을 하는지. 필수. 영어로. 예: "Side wind pushing the smoke east".
        name: 노드 이름. 예: side_wind.
        parms: 힘 노드 파라미터. 벡터는 리스트나 성분 이름으로. 예: {"wind": [3, 0, 0]}
            (popwind), {"forcex": 5.0}. 이름이 틀리면 가까운 이름과 성분을 알려 준다.
        affect_objects: 출력 체인 힘이 받을 오브젝트 이름 패턴. 생략하면 전부. 예: "tower_*".
        target_solver: POP·가스 힘을 물 솔버 경로. 솔버 입력 힘에만 쓴다.
    """
    require_comment(comment)
    net = require_dopnet(dopnet)
    solver_input = force_type.startswith(("pop", "gas")) or target_solver is not None

    if solver_input:
        solver = _pick_force_solver(net, target_solver, force_type)
        needle = FORCE_INPUTS.get(base_name(solver.type().name()))
        index = input_by_label(solver, needle) if needle else None
        if index is None:
            labels = ", ".join(f"{i}:{label}" for i, label in enumerate(solver.inputLabels()))
            raise ValueError(
                f"{solver.path()}({solver.type().name()}) 에는 {force_type} 를 물 입력을 모릅니다. "
                f"입력 라벨: {labels}. POP 힘은 popsolver/vellumsolver/flipsolver 에, "
                f"DOP 힘은 target_solver 없이 출력 체인에 넣으세요."
            )
        force = create_in(net, force_type, name, comment)
        applied = set_parms_or_discard(force, parms) if parms else {}
        wiring = wire_into_input(net, solver, index, force, f"{solver.name()}_forces")
        net.layoutChildren()
        return {
            "dopnet": net.path(),
            "created": [described(force, f"{force_type} on {solver.name()} input {index}", applied)],
            "wired": wiring,
            "solver_inputs": input_summary(solver),
            "chain": [node.path() for node in chain_nodes(net)],
            "next_steps": [
                f"list_parms('{force.path()}') 로 세기를 조절할 파라미터를 확인하세요",
                f"test_simulation('{net.path()}', 1, 10) 으로 힘이 먹었는지 확인하세요",
            ],
        }

    output = net.displayNode()
    if output is None:
        raise ValueError(
            f"{net.path()} 에 출력 노드가 없습니다. 시뮬 체인의 끝(디스플레이 플래그가 켜진 노드)을 먼저 만드세요."
        )
    upstream = output.inputs()
    tail = upstream[0] if upstream and upstream[0] is not None else None
    if tail is None:
        raise ValueError(
            f"{output.path()} 에 입력이 연결돼 있지 않습니다. 먼저 add_dop_object 로 솔버를 이은 뒤 힘을 추가하세요."
        )

    force = create_in(net, force_type, name, comment)
    applied = set_parms_or_discard(force, parms) if parms else {}
    if affect_objects is not None and force.parm("group") is not None:
        force.parm("group").set(affect_objects)
        applied["group"] = affect_objects
    if force.parm("uniquedataname") is not None:
        # 오브젝트마다 같은 이름의 힘 데이터를 하나씩만 붙인다.
        force.parm("uniquedataname").set(0)

    force.setNextInput(tail)
    output.setInput(0, force)
    net.layoutChildren()

    return {
        "dopnet": net.path(),
        "created": [described(force, f"{force_type} applied to the whole simulation", applied)],
        "inserted_between": [tail.path(), output.path()],
        "chain": [node.path() for node in chain_nodes(net)],
        "next_steps": [
            f"list_parms('{force.path()}') 로 세기를 조절할 파라미터를 확인하세요",
            f"test_simulation('{net.path()}', 1, 10) 으로 힘이 먹었는지 확인하세요",
        ],
    }
