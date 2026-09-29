"""houdini_mcp_dop 회귀 시나리오. hython 안에서 돈다.

테스트(test_dop_tools.py)가 이 파일을 hython 서브프로세스로 띄우고, 마지막에
찍는 JSON 한 줄을 읽어 검사한다. tests/sop 과 같은 방식이다.

PYTHONPATH 에는 houdini_mcp(코어)와 houdini_mcp_dop 만 올린다. base 가 없어도
팩이 도는지가 여기서 함께 확인된다(팩 독립 규칙).

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다.

시뮬 다섯 종을 끝까지 조립해 실제로 돌린다: RBD, 파이로(sparse), FLIP, Vellum, POP.
"만들었다"가 아니라 **돌렸더니 무언가 일어났는가**(떨어졌다, density 가 올랐다,
파티클이 늘었다, 천이 움직였다)를 본다.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
import traceback
from pathlib import Path

MARKER = "DOPTEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""


def _hip_state() -> dict:
    """사용자 .hip 이 백그라운드 실행에 덮어써지지 않았는지 보려고 찍는 상태."""
    import hashlib

    import hou

    path = Path(hou.hipFile.path())
    return {
        "path": hou.hipFile.path(),
        "digest": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
        "mtime_ns": path.stat().st_mtime_ns if path.is_file() else None,
        "unsaved": hou.hipFile.hasUnsavedChanges(),
        "backup_dir": (path.parent / "backup").exists(),
    }


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_dop", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}
    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
            errors[f"{tool_name}#{len(errors)}"] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def fails(tool_name: str, **kwargs) -> str:
        """실패해야 하는 호출. 메시지를 돌려준다(다음 행동을 알려 주는지 본다)."""
        try:
            call[tool_name](**kwargs)
        except Exception as exc:
            return str(exc)
        return ""

    out: dict[str, object] = {"registered": sorted(registered)}
    tmp = Path(tempfile.mkdtemp(prefix="dop_test_"))
    obj = hou.node("/obj")

    # ================================================================ 레시피
    recipes = run("dop_recipes")
    rows = {row["object_type"]: row for row in recipes["recipes"]}
    out["recipes"] = {
        name: {k: rows[name][k] for k in ("solver", "readback", "source_parms", "exists")}
        for name in ("smokeobject", "smokeobject_sparse", "flipobject", "vellumobject",
                     "popobject", "rbdobject", "flipfluidobject")
        if name in rows
    }
    out["recipes_sim_source"] = {
        name: (rows[name]["sim_source"] or {}).get("node_type")
        for name in ("smokeobject_sparse", "flipobject", "popobject", "vellumobject")
    }
    run("dop_recipes", object_type="vellumobject")

    # ================================================================ RBD
    box_geo = obj.createNode("geo", "falling_box")
    box = box_geo.createNode("box", "box_body")
    box.parmTuple("t").set((0, 3, 0))
    box.setDisplayFlag(True)
    ground_geo = obj.createNode("geo", "ground")
    grid = ground_geo.createNode("grid", "ground_plane")
    grid.setDisplayFlag(True)

    net = run("create_dopnet", parent="/obj", name="rbd_sim", comment="Regression rigid body sim")
    rbd = net["path"]
    out["validate_empty"] = [e["message"] for e in run("validate_simulation", dopnet=rbd)["errors"]]
    added = run("add_dop_object", dopnet=rbd, object_type="rbdobject", comment="Falling box",
                source_object=box_geo.path(), name="box_rbd")
    out["rbd_readback"] = added["readback"]
    out["validate_no_ground"] = [w["message"] for w in run("validate_simulation", dopnet=rbd)["warnings"]]
    run("add_dop_object", dopnet=rbd, object_type="staticobject", comment="Ground collider",
        source_object=ground_geo.path(), name="ground_static")
    run("add_dop_force", dopnet=rbd, force_type="drag", comment="Light air drag", name="air_drag")
    out["bad_parm_message"] = fails(
        "add_dop_force", dopnet=rbd, force_type="uniformforce", comment="bad", name="bad_force",
        parms={"forc": [1, 0, 0]},
    )
    validated = run("validate_simulation", dopnet=rbd)
    out["rbd_validate_ok"] = validated["ok"]
    test = run("test_simulation", dopnet=rbd, start=1, end=8, resolution_factor=2.0)
    out["rbd_test"] = {
        "verdict": test["verdict"],
        "travel": test["summary"]["element_trend"]["box_rbd"]["travel"],
        "lowered": len(test["test_settings"]["lowered_parms"]),
    }
    step = run("step_simulation", dopnet=rbd, frames=3)
    out["rbd_step_frames"] = len(step["frames"])
    listed = run("list_dop_objects", dopnet=rbd)
    out["rbd_objects"] = sorted(o["name"] for o in listed["objects"])
    info = run("dop_object_info", dopnet=rbd, name="box_rbd", group_subdata=True)
    out["rbd_info"] = {
        "creator_comment": info["creator_comment"],
        "buckets": sorted(info["sub_data"]),
    }
    run("dop_object_info", dopnet=rbd, name="box_rbd")
    run("dop_relationships", dopnet=rbd)
    sim_info = run("simulation_info", dopnet=rbd)
    out["rbd_solver_inputs"] = [i["label"] for i in sim_info["solvers"][0]["inputs"]]
    run("sim_memory", dopnet=rbd)
    reset = run("reset_simulation", dopnet=rbd)
    out["reset_has_state"] = reset["initial_state"] is not None

    # 캐시: 포그라운드는 Dynamics ROP. 파이썬 setFrame 루프가 아니다.
    cache_dir = (tmp / "sim").as_posix()
    baked = run("write_sim_cache", dopnet=rbd, directory=cache_dir, start=1, end=5,
                comment="Bake regression rbd, frames 1-5")
    out["bake"] = {
        "rop": baked["rop"],
        "rop_type": hou.node(baked["rop"]).type().name(),
        "files": baked["files_written"],
        "frames": baked["frames_baked"],
        "first_error": baked["first_error_frame"],
        "summary_frames": baked["summary"]["frames"],
    }
    loaded = run("load_sim_cache", dopnet=rbd, comment="Read baked regression rbd")
    out["load"] = {"mode": loaded["mode"], "files": loaded["files_on_disk"]}
    status = run("sim_cache_status", dopnet=rbd, start=1, end=5)
    out["status_nodes"] = sorted(d["type"] for d in status["disk_caches"])
    off = run("load_sim_cache", dopnet=rbd, comment="Solve again", enable=False)
    out["load_off"] = off["mode"]

    # 백그라운드: 잡 파일 규약. 저장된 씬이어야 한다.
    hou.hipFile.save(str(tmp / "dop_regression.hip"))
    # 세션을 더럽힌 채로 띄운다. 사용자 .hip 은 그대로여야 하고 "저장 안 됨" 도 남아야 한다.
    hou.node("/obj").createNode("null", "unsaved_marker")
    hip_before = _hip_state()
    # $HIP 으로 건다: 백그라운드가 사본을 읽은 뒤 setName 으로 $HIP 을 되돌려야
    # tmp/bg 에 쓴다(되돌리지 못하면 잡 디렉토리 아래에 쓴다).
    bg = run("write_sim_cache", dopnet=rbd, directory="$HIP/bg", start=1, end=3,
             comment="Background bake", background=True)
    out["hip_untouched"] = {"before": hip_before, "after": _hip_state()}
    if bg is not None:
        job_file = Path(bg["job"]["job_file"])
        record = json.loads(job_file.read_text(encoding="utf-8")) if job_file.exists() else {}
        out["job"] = {"keys": sorted(record), "pack": record.get("pack"), "kind": record.get("kind")}
        deadline = time.time() + 120
        files = []
        while time.time() < deadline:
            files = list((tmp / "bg").glob("*.sim"))
            if len(files) >= 3:
                break
            time.sleep(2)
        out["bg_files"] = len(files)

    # ================================================================ 파이로(sparse)
    emitter = obj.createNode("geo", "pyro_emitter")
    sphere = emitter.createNode("sphere", "emit_shape")
    sphere.parm("type").set("poly")
    pyro_src = emitter.createNode("pyrosource", "scatter_source")
    pyro_src.setFirstInput(sphere)
    pyro_src.parm("mode").set(2)
    pyro_src.parm("attributes").set(3)
    for index, attr in enumerate(("density", "temperature", "v"), start=1):
        pyro_src.parm(f"attribute{index}").set(attr)
    raster = emitter.createNode("volumerasterizeattributes", "OUT_source")
    raster.setFirstInput(pyro_src)
    raster.parm("attributes").set("density temperature v")
    raster.setDisplayFlag(True)

    pyro = run("create_dopnet", parent="/obj", name="pyro_sim", comment="Regression pyro", gravity=0)["path"]
    container = run("add_dop_object", dopnet=pyro, object_type="smokeobject_sparse",
                    comment="Pyro container", name="smoke_container")
    out["pyro_add"] = {
        "readback": container["readback"],
        "import_types": [c["type"] for c in container["created"] if c["role"].startswith("Simulation")],
    }
    out["pyro_warn_before"] = [w["message"] for w in run("validate_simulation", dopnet=pyro)["warnings"]]
    source = run("add_sim_source", dopnet=pyro, source_sop=raster.path(), target_object="smoke_container",
                 comment="Sphere pyro source")
    out["pyro_source"] = {
        "fields": sorted((r["volume"], r["field"], r["rank"], r["op"]) for r in source["fields"]),
        "label": source["wired"]["label"],
    }
    out["pyro_warn_after"] = [w["message"] for w in run("validate_simulation", dopnet=pyro)["warnings"]]
    pyro_test = run("test_simulation", dopnet=pyro, start=1, end=5, resolution_factor=1.0)
    out["pyro_density"] = pyro_test["summary"]["field_trend"].get("smoke_container.density", {}).get("series")
    run("step_simulation", dopnet=pyro, frames=3)
    fields = run("list_dop_fields", dopnet=pyro, name="smoke_container")
    out["pyro_fields"] = sorted(f["name"] for f in fields["fields"])
    density = run("field_stats", dopnet=pyro, name="smoke_container", field="density", deep=True)
    out["pyro_density_stats"] = {"max": density["max"], "finite": density["finite"]}

    # ================================================================ FLIP
    flip_geo = obj.createNode("geo", "flip_emitter")
    tank = flip_geo.createNode("box", "tank_block")
    tank.parm("scale").set(0.5)
    flip_src = flip_geo.createNode("flipsource", "OUT_flip")
    flip_src.setFirstInput(tank)
    flip_src.setDisplayFlag(True)
    flip = run("create_dopnet", parent="/obj", name="flip_sim", comment="Regression FLIP")["path"]
    fluid = run("add_dop_object", dopnet=flip, object_type="flipobject", comment="FLIP liquid",
                source_object=flip_geo.path(), name="flip_fluid", parms={"particlesep": 0.1})
    out["flip_solver"] = hou.node(fluid["solver"]).type().name()
    flip_source = run("add_sim_source", dopnet=flip, source_sop=flip_src.path(), target_object="flip_fluid",
                      comment="Keep pouring from the block")
    out["flip_source"] = sorted((r["field"], r["op"]) for r in flip_source["fields"])
    out["flip_missing_extra"] = fails("test_simulation", dopnet=flip, start=1, end=2,
                                      extra_parms=["/obj/no_such/particlesep"])
    flip_test = run("test_simulation", dopnet=flip, start=1, end=6, resolution_factor=2.0,
                    extra_parms=[f"{flip_src.path()}/particlesep"])
    out["flip_points"] = flip_test["summary"]["element_trend"]["flip_fluid"]["points"]
    out["flip_lowered"] = sorted(e["parm"] for e in flip_test["test_settings"]["lowered_parms"])
    out["flip_sep_restored"] = hou.node(fluid["object"]).evalParm("particlesep")
    flip_full = run("test_simulation", dopnet=flip, start=1, end=8, resolution_factor=1.0)
    out["flip_points_full"] = flip_full["summary"]["element_trend"]["flip_fluid"]["points"]

    # ================================================================ Vellum
    cloth_geo = obj.createNode("geo", "flag_cloth")
    cloth_grid = cloth_geo.createNode("grid", "flag_sheet")
    cloth_grid.parmTuple("size").set((2, 2))
    cloth_grid.parm("orient").set("zx")
    cloth_grid.parmTuple("t").set((0, 2, 0))
    constraints = cloth_geo.createNode("vellumconstraints", "cloth_constraints")
    constraints.setFirstInput(cloth_grid)
    cloth_out = cloth_geo.createNode("null", "OUT_cloth")
    cloth_out.setInput(0, constraints, 0)
    constraint_out = cloth_geo.createNode("null", "OUT_constraints")
    constraint_out.setInput(0, constraints, 1)
    cloth_out.setDisplayFlag(True)
    vellum = run("create_dopnet", parent="/obj", name="vellum_sim", comment="Regression Vellum")["path"]
    vel_obj = run("add_dop_object", dopnet=vellum, object_type="vellumobject", comment="Flag cloth",
                  source_object=cloth_geo.path(), name="flag_vellum", constraints_sop=constraint_out.path())
    vel_node = hou.node(vel_obj["object"])
    out["vellum_parms"] = {
        "displaysoppath": vel_node.parm("displaysoppath").evalAsString(),
        "constraintsoppath": vel_node.parm("constraintsoppath").evalAsString(),
    }
    wind = run("add_dop_force", dopnet=vellum, force_type="popwind", comment="Wind on the flag",
               name="flag_wind", parms={"wind": [3, 0, 0]})
    out["vellum_wind"] = {"index": wind["wired"]["input"], "label": wind["wired"]["label"]}
    vellum_test = run("test_simulation", dopnet=vellum, start=1, end=6, resolution_factor=1.0)
    trend = vellum_test["summary"]["element_trend"]
    out["vellum_moved"] = {name: slot["moved"] for name, slot in trend.items()}
    out["vellum_points"] = next(iter(trend.values()))["points"] if trend else None

    # ================================================================ POP
    pop_geo = obj.createNode("geo", "pop_emitter")
    pop_grid = pop_geo.createNode("grid", "emit_surface")
    pop_grid.setDisplayFlag(True)
    pop = run("create_dopnet", parent="/obj", name="pop_sim", comment="Regression POP", gravity=0)["path"]
    particles = run("add_dop_object", dopnet=pop, object_type="popobject", comment="Sparks",
                    name="sparks")
    out["pop_readback_parent"] = hou.node(
        next(c["path"] for c in particles["created"] if c["type"].startswith("dopimport"))
    ).parent().path()
    pop_source = run("add_sim_source", dopnet=pop, source_sop=pop_grid.path(), target_object="sparks",
                     comment="Emit from the grid", parms={"emittype": "surface"})
    out["pop_source_label"] = pop_source["wired"]["label"]
    push = run("add_dop_force", dopnet=pop, force_type="popforce", comment="Push sparks along X",
               name="push_x", parms={"force": [2, 0, 0]})
    out["pop_force_how"] = push["wired"]["how"]
    pop_test = run("test_simulation", dopnet=pop, start=1, end=5, resolution_factor=2.0)
    out["pop_points"] = pop_test["summary"]["element_trend"]["sparks"]["points"]
    out["pop_verdict"] = pop_test["verdict"]

    # ================================================================ 진단
    wrong = run("create_dopnet", parent="/obj", name="wrong_pair", comment="Mismatched solver")["path"]
    run("add_dop_object", dopnet=wrong, object_type="smokeobject", comment="Smoke on FLIP solver",
        name="bad_smoke", solver_type="flipsolver::2.0", create_import=False)
    fetch = hou.node("/obj").createNode("geo", "bad_read").createNode("dopimport", "wrong_fetch")
    fetch.parm("doppath").set(wrong)
    fetch.parm("importstyle").set("fetch")
    fetch.parm("objpattern").set("bad_smoke")
    diag = run("validate_simulation", dopnet=wrong)
    out["diag_errors"] = [e["message"] for e in diag["errors"]]
    out["diag_warnings"] = [w["message"] for w in diag["warnings"]]
    out["sop_solver_message"] = fails("validate_simulation", dopnet=cloth_geo.path())
    out["flipfluid_message"] = fails(
        "add_dop_object", dopnet=wrong, object_type="flipfluidobject", comment="x",
        source_object=flip_geo.path(),
    )

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        code = main()
    except Exception:
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    # hython 이 남은 백그라운드 프로세스나 UI 정리로 늦게 끝나지 않게 바로 나간다.
    os._exit(code)
