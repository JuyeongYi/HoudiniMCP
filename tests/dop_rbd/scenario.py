"""houdini_mcp_dop_rbd 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/sop 이 쓰는 방식과 같다.

여기서 확인하는 것.

  - 조각(부피·질량·얇기·이웃 거리)과 제약(종류·강도·조각별 연결 수)을 실제
    지오메트리에서 읽는다는 것.
  - rbd_piece_stats 가 제약 종류를 'glue' 로 뭉개지 않고 실제 constraint_name
    값을 쓴다는 것(2026-09-28 감사 RBD-01).
  - SOP 레벨 "RBD Bullet Solver"(rbdbulletsolver)는 확정 결정대로 거절된다는 것.
  - rbd_sim_report 가 프레임별로 이동·제약 변화를 읽는다는 것.

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다.
"""

from __future__ import annotations

import json
import sys
import traceback

MARKER = "DOPRBDTEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_dop_rbd", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}

    geo = hou.node("/obj").createNode("geo", node_name="rbd_regression")

    box = geo.createNode("box", node_name="source_box")
    box.parmTuple("size").set((2, 2, 2))

    scatter = geo.createNode("scatter", node_name="fracture_points")
    scatter.setInput(0, box)
    scatter.parm("npts").set(6)

    frac = geo.createNode("voronoifracture", node_name="fracture_pieces")
    frac.setInput(0, box)
    frac.setInput(1, scatter)

    assemble = geo.createNode("assemble", node_name="assemble_pieces")
    assemble.setInput(0, frac)
    assemble.setDisplayFlag(True)
    assemble.cook(force=True)

    # 프레임에 따라 조각이 서서히 아래로 떨어지는 '가짜 시뮬' — 실제 dopnet 없이
    # rbd_sim_report 의 프레임별 이동 감지를 검증한다.
    fall = geo.createNode("attribwrangle", node_name="fake_fall_sim")
    fall.setInput(0, assemble)
    fall.parm("class").set(2)  # Run Over: Points
    fall.parm("snippet").set('@P.y -= 0.05 * max(@Frame - 1, 0);')
    fall.setDisplayFlag(True)

    connect = geo.createNode("connectadjacentpieces", node_name="piece_constraints")
    connect.setInput(0, assemble)

    # RBD Constraint Properties 를 실제로 쓴다 - 조각을 입력 0, 제약 지오메트리
    # (connectadjacentpieces 출력)를 입력 1 에 물리고 **출력 1**("Constraint
    # Geometry")을 읽는다. 기본 파라미터만으로도(UI 페인트 없이) constraint_name
    # ="Glue" 와 strength 가 그 출력에 실제로 실린다(실측, Houdini 22.0.368) -
    # 이전 버전의 "파라미터만으로는 안 채워진다"·"point name 이 지워진다" 주장은
    # 입력 1 을 비워 둔 채 측정한 오류였다(리뷰로 정정, 2026-09-29).
    props = geo.createNode("rbdconstraintproperties", node_name="glue_constraint_properties")
    props.setInput(0, assemble)
    props.setInput(1, connect)
    props.cook(force=True)
    CONSTRAINT_OUTPUT = 1  # Constraint Geometry

    # 조각 연결(point name)이 없는 단계 — constraint_name 은 있어도 point name 이
    # 없는 경우를 rbd_constraint_stats 가 죽지 않고 넘기는지 검증한다.
    props_no_names = geo.createNode("attribdelete", node_name="strip_piece_names")
    props_no_names.setInput(0, props, CONSTRAINT_OUTPUT)
    props_no_names.parm("ptdel").set("name")
    props_no_names.cook(force=True)

    # 프레임이 지날수록 제약이 끊기는 '가짜 시뮬' — broken 카운트 경로를 검증한다.
    breaking = geo.createNode("attribwrangle", node_name="fake_breaking_constraints")
    breaking.setInput(0, props, CONSTRAINT_OUTPUT)
    breaking.parm("class").set(1)  # Run Over: Primitives
    breaking.parm("snippet").set(
        'int drop = min(@numprim - 1, int(@Frame - 1));\n'
        'if (@primnum < drop) removeprim(0, @primnum, 1);'
    )
    breaking.cook(force=True)

    # 이름을 바꾼 hard 제약("wall_hard")과 glue 를 합친 지오메트리 -
    # rbdconstraintproperties 는 hard_constraintname 으로 이름을 바꿀 수 있다(실측).
    # 이름이 glue/hard/soft 가 아니어도 cfm/erp 로 hard 로 추정해야 하고, 최상위
    # strength 는 hard 프림에 생기는 기본값 0 없이 glue 프림만으로 재야 한다.
    props_hard = geo.createNode("rbdconstraintproperties", node_name="renamed_hard_properties")
    props_hard.setInput(0, assemble)
    props_hard.setInput(1, connect)
    props_hard.parm("constrainttype").set("hard")
    props_hard.parm("hard_constraintname").set("wall_hard")
    merged_constraints = geo.createNode("merge", node_name="merge_glue_and_hard")
    merged_constraints.setInput(0, props, CONSTRAINT_OUTPUT)
    merged_constraints.setInput(1, props_hard, CONSTRAINT_OUTPUT)
    merged_constraints.cook(force=True)

    # --- rbd_piece_stats ----------------------------------------------------
    # connectadjacentpieces 의 출력은 point name(조각 연결)은 있지만
    # constraint_name(제약 종류)은 없다 - rbd_piece_stats 의 constraints 인자가
    # 원래 겨냥하는 단계다. 종류까지 실측하려면 아래 rbd_constraint_stats 처럼
    # RBD Constraint Properties 이후 단계를 준다.
    piece_stats = run(
        "rbd_piece_stats",
        path=assemble.path(),
        constraints=connect.path(),
        constraints_output=0,
        density=1000.0,
        sliver_volume=0.01,
        output=0,
        limit=5,
    )
    out["piece_stats"] = {
        "pieces": piece_stats["pieces"],
        "constraints_types": piece_stats["constraints"].get("types"),
        "unconstrained_count": piece_stats["constraints"]["unconstrained_count"],
        "hints": piece_stats["hints"],
    }

    # --- rbd_constraint_stats ------------------------------------------------
    constraint_stats = run(
        "rbd_constraint_stats", path=props.path(), output=CONSTRAINT_OUTPUT, limit=5,
    )
    out["constraint_stats"] = {
        "constraints": constraint_stats["constraints"],
        "type_attribute": constraint_stats["type_attribute"],
        "by_type": constraint_stats["by_type"],
        "strength_attribute": constraint_stats["strength_attribute"],
        "params_by_type": constraint_stats["params_by_type"],
        "per_piece_distribution": (
            constraint_stats["per_piece"]["distribution"]
            if constraint_stats["per_piece"] is not None else None
        ),
        "per_piece_is_none": constraint_stats["per_piece"] is None,
    }

    # point name 이 없는 제약 지오메트리에서도 죽지 않고 나머지(종류)는 돌려줘야
    # 한다 - per_piece 만 None 이 된다.
    constraint_stats_no_names = run(
        "rbd_constraint_stats", path=props_no_names.path(), output=0, limit=5,
    )
    out["constraint_stats_no_names"] = {
        "per_piece": constraint_stats_no_names["per_piece"],
        "by_type": constraint_stats_no_names["by_type"],
        "hints": constraint_stats_no_names["hints"],
    }

    # --- rbd_sim_report --------------------------------------------------
    sim_report = run(
        "rbd_sim_report",
        path=fall.path(),
        start=1,
        end=6,
        constraints_output=None,
        moved_threshold=0.05,
        output=0,
        limit=5,
    )
    out["sim_report"] = {
        "frame_count": len(sim_report["frames"]),
        "last_max_disp": sim_report["frames"][-1]["max_disp_m"],
        "warnings": sim_report["warnings"],
    }

    # 조각과 제약을 서로 다른 SOP 에서 읽는다 - dopnet·dopimport 는 출력이 하나뿐
    # 이라 실제 워크플로에서는 제약을 DOP Import(Geometry Data Path=
    # ConstraintGeometry)로 따로 가져온다. 여기서는 그 자리를 끊기는 가짜 제약이
    # 대신한다.
    sim_report_break = run(
        "rbd_sim_report",
        path=fall.path(),
        start=1,
        end=6,
        constraints=breaking.path(),
        constraints_output=0,
        moved_threshold=1e9,  # 이동은 안 보고 제약 끊김만 본다.
        output=0,
        limit=5,
    )
    out["sim_report_break"] = {
        "constraints_by_frame": [row["constraints"] for row in sim_report_break["frames"]],
        "broken_last": sim_report_break["frames"][-1]["broken"],
        "constraints_path": sim_report_break["constraints_path"],
        "expected_constraints_path": breaking.path(),
    }

    merged_stats = run(
        "rbd_constraint_stats", path=merged_constraints.path(), output=0, limit=5,
    )
    out["constraint_stats_merged"] = {
        "by_type": merged_stats["by_type"],
        "inferred": {
            name: entry["inferred_type"] for name, entry in merged_stats["params_by_type"].items()
        },
        "hard_params": sorted(merged_stats["params_by_type"].get("wall_hard", {})),
        "strength_scope": merged_stats["strength_scope"],
        "strength": merged_stats["strength"],
        "glue_strength": merged_stats["params_by_type"].get("Glue", {}).get("strength"),
    }

    # --- SOP 레벨 RBD Bullet Solver 는 거절한다(확정 결정) ---------------------
    try:
        rejected_solver = geo.createNode("rbdbulletsolver", node_name="unsupported_sop_solver")
        call["rbd_piece_stats"](path=rejected_solver.path())
        out["sop_solver_rejected_message"] = ""
    except Exception as exc:
        out["sop_solver_rejected_message"] = str(exc)

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
