"""DOP 레벨 소스 연결 — SOP 에서 만든 소스를 시뮬 오브젝트에 먹인다.

파이로·FLIP·파티클·Vellum 은 컨테이너를 만든 것만으로는 아무 일도 일어나지 않는다.
소스가 솔버의 **소싱 입력**에 물려야 한다. 이 모듈의 툴 하나가 그것만 한다 —
블랙박스 매크로가 아니라 "소스 노드 하나를 만들고 어디에 물었는지"를 돌려준다.

| 대상 오브젝트 | 소스 노드 | 솔버 입력(라벨로 찾는다) |
|---|---|---|
| smokeobject(_sparse) | Volume Source(`volumesource`) | Sourcing |
| flipobject | Volume Source(Source FLIP 과 같은 행) | Sourcing |
| popobject | POP Source(`popsource::2.0`) | Sources |
| vellumobject | Vellum Source(`vellumsource`) | Post-Solve |

실측(Houdini 22.0.368):

- Volume Source 의 필드 행은 multiparm 이다: `numvolumes`, 행마다 `rank#`(scalar/
  vector), `volume#`(SOP 볼륨 이름), `vfield#`(DOP 필드), `voperator#`(copy/add/sub/
  mul/div/max/min/average/guide/blend/none), 마스크 `sopmask#`/`sopsdf#`.
  초기화 메뉴(`initialize`)의 Source Smoke 프리셋은 density/temperature/v→vel 을 전부
  add 로, Source FLIP 은 surface 를 min 으로 건다. 여기서는 프리셋 대신 행을 직접
  채워, 무엇을 걸었는지 그대로 돌려준다.
- pyrosource(Volume Scatter) → volumerasterizeattributes 가 density/temperature(float
  VDB)와 v(vector VDB)를 낸다. 이것을 soppath 로 주면 pyrosolver::2.0 의 density 가
  프레임마다 오른다. flipsource SOP 은 surface VDB 하나와 점 속도 v 를 낸다.
- POP Source 와 Vellum Source 는 **입력이 없는** 노드라 기존 입력과는 merge 로 합친다.
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import (
    create_in,
    described,
    input_summary,
    require_comment,
    require_dopnet,
    require_object_node,
    require_sop,
    set_parms_or_discard,
    solver_of,
    wire_into_input,
)
from ._recipes import (
    DEFAULT_OPS,
    FLIP_FIELD_DEFAULTS,
    SOURCE_KINDS,
    SOURCE_NODES,
    VECTOR_FIELDS,
    VOLUME_FIELD_DEFAULTS,
    input_by_label,
)

VolumeOp = Literal["copy", "add", "sub", "mul", "div", "max", "min", "average", "guide", "blend", "none"]


def _sop_volumes(sop: hou.SopNode) -> dict[str, str]:
    """SOP 이 내는 볼륨 이름 -> scalar/vector. 이름 없는 볼륨은 뺀다."""
    geo = sop.geometry()
    if geo is None:
        return {}
    has_name = geo.findPrimAttrib("name") is not None
    found: dict[str, str] = {}
    for prim in geo.prims():
        if not isinstance(prim, (hou.Volume, hou.VDB)):
            continue
        name = prim.attribValue("name") if has_name else ""
        if not name:
            continue
        rank = "scalar"
        if isinstance(prim, hou.VDB) and prim.dataType() == hou.vdbData.Vector3:
            rank = "vector"
        # Houdini 볼륨으로 쪼갠 벡터(v.x v.y v.z)는 하나의 벡터로 본다.
        stem, _, comp = name.rpartition(".")
        if comp in ("x", "y", "z") and stem:
            found[stem] = "vector"
            continue
        found[name] = rank
    return found


def _volume_rows(
    sop: hou.SopNode,
    kind: str,
    fields_map: dict[str, str] | None,
    op: str | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Volume Source 에 채울 행과, 매핑되지 않은 SOP 볼륨."""
    volumes = _sop_volumes(sop)
    defaults = FLIP_FIELD_DEFAULTS if kind == "flip" else VOLUME_FIELD_DEFAULTS
    if fields_map is None:
        mapping = {name: defaults[name] for name in volumes if name in defaults}
    else:
        mapping = dict(fields_map)
    missing = [name for name in mapping if name not in volumes]
    if missing or not mapping:
        present = ", ".join(f"{n}({r})" for n, r in volumes.items()) or "(볼륨 없음)"
        raise ValueError(
            f"{sop.path()} 에 소스로 쓸 볼륨이 없습니다"
            f"{' — 없는 이름: ' + ', '.join(missing) if missing else ''}. 있는 볼륨: {present}. "
            f"파이로는 pyrosource → volumerasterizeattributes 로 density/temperature/v 볼륨을, "
            f"FLIP 은 flipsource 로 surface 볼륨을 만든 뒤 그 SOP 을 주세요. "
            f"이름이 다르면 fields_map 으로 {{'SOP 볼륨': 'DOP 필드'}} 를 주세요."
        )
    rows = []
    for volume, field in mapping.items():
        rank = "vector" if volumes[volume] == "vector" or field in VECTOR_FIELDS else "scalar"
        row_op = op or DEFAULT_OPS[kind].get(field, "add")
        row: dict[str, Any] = {"volume": volume, "field": field, "rank": rank, "op": row_op}
        if kind == "flip" and field == "vel" and "surface" in volumes:
            # FLIP 속도는 소스 SDF 안쪽에만 건다(Source Ocean Layer 프리셋과 같은 마스크).
            row["sopmask"] = "surface"
        rows.append(row)
    unmapped = [name for name in volumes if name not in mapping]
    return rows, unmapped


def _fill_volume_source(node: hou.DopNode, sop: hou.SopNode, rows: list[dict[str, Any]]) -> None:
    node.parm("input").set("sop")
    node.parm("soppath").set(sop.path())
    node.parm("numvolumes").set(len(rows))
    for index, row in enumerate(rows, start=1):
        node.parm(f"rank{index}").set(row["rank"])
        node.parm(f"volume{index}").set(row["volume"])
        node.parm(f"vfield{index}").set(row["field"])
        node.parm(f"voperator{index}").set(row["op"])
        if row.get("sopmask"):
            node.parm(f"sopmask{index}").set(row["sopmask"])
            node.parm(f"sopsdf{index}").set(1)


@tool()
@undoable("Add simulation source")
def add_sim_source(
    dopnet: str,
    source_sop: str,
    target_object: str,
    comment: str,
    fields_map: dict[str, str] | None = None,
    op: VolumeOp | None = None,
    name: str | None = None,
    constraints_sop: str | None = None,
    parms: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """SOP 소스를 DOP 오브젝트의 솔버 소싱 입력에 문다. 만든 노드와 걸린 필드 행을 돌려준다.

    대상 오브젝트 타입이 소스 노드를 정한다(`dop_recipes` 의 sim_source 열).

    - smokeobject(_sparse): Volume Source. SOP 볼륨 → 파이로 필드(density,
      temperature, flame, fuel, v→vel ...)를 op 로 더한다(기본 add).
    - flipobject: Volume Source. surface → surface 를 min(기본), v → vel 은
      surface 안쪽만 copy.
    - popobject: POP Source(soppath). 방출 방식은 parms 로(emittype, constantrate).
    - vellumobject: Vellum Source(soppath, constraintpath). 계속 흘릴 때 쓴다 —
      처음 한 번만 넣을 거면 add_dop_object 의 source_object/constraints_sop 이면 된다.

    솔버 입력은 라벨로 찾는다. 입력에 이미 무언가 있으면 잃지 않게 체인하거나 merge 한다.

    Args:
        dopnet: DOP 네트워크 경로.
        source_sop: 소스 SOP 경로. 파이로는 volumerasterizeattributes 출력, FLIP 은
            flipsource 출력, POP 은 방출할 표면·점, Vellum 은 Vellum Constraints 의
            지오메트리 출력. 예: /obj/emitter/OUT_source.
        target_object: 소스를 받을 DOP 오브젝트 노드 이름이나 경로. 예: smoke_container.
        comment: 이 소스가 무엇인지. 필수. 영어로. 예: "Burning sphere feeding the pyro".
        fields_map: 볼륨 소스 전용. {SOP 볼륨 이름: DOP 필드 이름}. 생략하면 SOP 에 있는
            볼륨 중 알려진 이름(density, temperature, flame, fuel, burn, heat, v, surface)을 쓴다.
        op: 볼륨 소스 전용. 모든 행에 걸 연산. 생략하면 파이로는 add, FLIP surface 는 min.
        name: 소스 노드 이름. 예: sphere_fuel_source.
        constraints_sop: vellumobject 전용. Vellum Constraints 의 제약 출력 SOP 경로.
        parms: 소스 노드에 더 걸 파라미터. 예: {"emittype": "surface", "constantrate": 5000}.
    """
    require_comment(comment)
    net = require_dopnet(dopnet)
    target = require_object_node(net, target_object)
    object_type = target.type().name()
    kind = SOURCE_KINDS.get(object_type)
    if kind is None:
        supported = ", ".join(f"{t}({k})" for t, k in SOURCE_KINDS.items())
        raise ValueError(
            f"{target.path()}({object_type}) 에는 add_sim_source 로 소스를 물리지 않습니다. "
            f"지원하는 대상: {supported}. 강체·충돌체는 add_dop_object 의 source_object 로 넣습니다."
        )
    if kind not in ("volume", "flip") and (fields_map or op):
        raise ValueError(f"fields_map/op 는 볼륨 소스(스모크·FLIP)에만 씁니다. {object_type} 이면 빼세요.")
    if constraints_sop and kind != "vellum":
        raise ValueError("constraints_sop 은 vellumobject 대상에만 씁니다.")

    solver, _ = solver_of(target)
    if solver is None:
        raise ValueError(
            f"{target.path()} 가 어느 솔버에도 이어져 있지 않습니다. add_dop_object 로 넣었는지, "
            f"validate_simulation 으로 체인을 확인하세요."
        )
    node_type, needle = SOURCE_NODES[kind]
    index = input_by_label(solver, needle)
    if index is None:
        labels = ", ".join(f"{i}:{label}" for i, label in enumerate(solver.inputLabels()))
        raise ValueError(
            f"{solver.path()}({solver.type().name()}) 에서 '{needle}' 입력을 찾지 못했습니다. "
            f"입력 라벨: {labels}. 솔버 짝이 맞는지 validate_simulation 으로 확인하세요."
        )

    sop = require_sop(source_sop, "source_sop")
    rows: list[dict[str, Any]] = []
    unmapped: list[str] = []
    if kind in ("volume", "flip"):
        rows, unmapped = _volume_rows(sop, kind, fields_map, op)

    node = create_in(net, node_type, name, comment)
    applied: dict[str, Any] = {"soppath": sop.path()}
    if kind in ("volume", "flip"):
        _fill_volume_source(node, sop, rows)
    else:
        node.parm("soppath").set(sop.path())
    if kind == "vellum" and constraints_sop:
        constraint_node = require_sop(constraints_sop, "constraints_sop")
        node.parm("constraintpath").set(constraint_node.path())
        applied["constraintpath"] = constraint_node.path()
    if parms:
        applied.update(set_parms_or_discard(node, parms))

    wiring = wire_into_input(net, solver, index, node, f"{solver.name()}_sources")
    net.layoutChildren()

    result: dict[str, Any] = {
        "dopnet": net.path(),
        "target": target.path(),
        "kind": kind,
        "created": [described(node, f"{kind} source for {target.name()}", applied)],
        "wired": wiring,
        "solver_inputs": input_summary(solver),
        "next_steps": [
            f"test_simulation('{net.path()}', 1, 10) 으로 소스가 먹는지 보세요 — "
            + ("summary.field_trend 의 필드 max 가 올라가야 합니다" if kind == "volume"
               else "summary.element_trend 의 점 수가 늘어야 합니다"),
        ],
    }
    if rows:
        result["fields"] = rows
    if unmapped:
        result["unmapped_volumes"] = unmapped
        result["next_steps"].append(
            f"SOP 볼륨 {', '.join(unmapped)} 는 매핑하지 않았습니다. 필요하면 fields_map 으로 다시 부르세요"
        )
    if "created" in result and wiring.get("merge"):
        result["created"].append({"path": wiring["merge"], "type": "merge", "role": "Merges solver inputs"})
    return result
