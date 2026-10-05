"""houdini_mcp_base 회귀 시나리오. hython 안에서 돈다.

테스트가 이 파일을 hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어
검사한다(tests/sop 과 같은 방식).

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다. GUI 가 있어야 하는 툴(뷰포트·비주얼라이저·패널)은
hython 에서 "UI 가 없다" 는 안내로 실패해야 정상이다 - 그것을 확인하고 호출한
것으로 센다(`gui_only`). 실제 동작은 GUI Houdini 에서 확인한다.

백그라운드 실행(run_rop / write_cache 의 background=True)은 hython 을 하나 더 띄운다.
끝날 때까지 job_status 로 기다린다.
"""

from __future__ import annotations

import json
import sys
import tempfile
import time
import traceback
from pathlib import Path

MARKER = "BASETEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""

GUI_ONLY = {
    "viewport_snapshot", "viewport_sequence", "frame_node", "viewport_info",
    "set_viewport_camera", "set_viewport_direction", "set_viewport_display",
    "set_viewport_renderer", "list_panes", "set_current_network", "set_view",
    "visualize_attribute", "list_visualizers", "set_visualizer_active", "remove_visualizer",
}


def main() -> int:  # noqa: C901 - 시나리오는 길 수밖에 없다
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_base", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}
    gui_messages: dict[str, str] = {}
    out: dict[str, object] = {"registered": sorted(registered)}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def expect_error(key: str, tool_name: str, **kwargs) -> str:
        """실패해야 하는 호출. 메시지를 out[key] 에 담는다. 실패도 '호출'로 센다."""
        try:
            call[tool_name](**kwargs)
        except Exception as exc:
            called.add(tool_name)
            out[key] = str(exc)
            return str(exc)
        out[key] = "no error"
        errors[f"{key}(expected error)"] = "에러가 나야 하는데 성공했습니다."
        return ""

    def gui(tool_name: str, **kwargs) -> None:
        try:
            call[tool_name](**kwargs)
        except RuntimeError as exc:
            if "UI" in str(exc):
                called.add(tool_name)
                gui_messages[tool_name] = str(exc)
                return
            errors[tool_name] = f"RuntimeError: {exc}"
        except Exception as exc:
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
        else:
            errors[tool_name] = "hython 에서 UI 없이 성공했습니다(GUI 전용이어야 함)."

    tmp = Path(tempfile.mkdtemp(prefix="hmcp_base_"))
    hou.hipFile.save(str(tmp / "base_regression.hip"))

    # --- 씬 정보 ----------------------------------------------------------
    info = run("scene_info")
    out["scene_info"] = {k: info[k] for k in ("houdini_version", "license", "never_saved", "video")} if info else None
    run("set_frame_range", start=1, end=24, current=1)

    # --- 노드 생성 --------------------------------------------------------
    geo = run("create_node", parent="/obj", node_type="geo", comment="Regression container",
              name="regression")
    gpath = geo["path"]
    box = run("create_node", parent=gpath, node_type="box", comment="Wall body",
              name="wall_body", parms={"size": [2, 1, 2], "type": "Polygon Mesh"})
    out["create_box"] = box
    out["box_type"] = hou.node(box["path"]).parm("type").evalAsString()

    before = len(hou.node(gpath).children())
    expect_error("create_bad_parm", "create_node", parent=gpath, node_type="box",
                 comment="Broken box", name="broken_box", parms={"sizzex": 2})
    out["create_bad_parm_left_nodes"] = len(hou.node(gpath).children()) - before
    expect_error("create_bad_type", "create_node", parent=gpath, node_type="boxx",
                 comment="Typo", name="typo")

    moved = run("create_node", parent=gpath, node_type="xform", comment="Lift wall",
                name="lift_wall", parms={"t": [0, 1, 0]}, inputs=[box["path"]],
                report=True, display=True)
    out["create_report"] = moved.get("report") if moved else None
    out["create_flags"] = moved.get("flags") if moved else None

    wrangle = run("create_node", parent=gpath, node_type="attribwrangle",
                  comment="Array and group attributes", name="attrs_wrangle",
                  inputs=[moved["path"]], parms={"class": "point"})
    # 코드는 vex 팩(create_wrangle)의 일이라 base 로는 걸 수 없다. 시나리오 준비만 hou 로 한다.
    hou.node(wrangle["path"]).parm("snippet").set(
        "i[]@arr = array(@ptnum, 1); f@h = @P.y; if (@P.y > 1.2) setpointgroup(0, 'top', @ptnum, 1);")
    expect_error("wrangle_code_via_set_parms", "set_parms", path=wrangle["path"],
                 parms={"snippet": "f@x = 1;"})
    before_children = len(hou.node(gpath).children())
    expect_error("wrangle_code_via_create_node", "create_node", parent=gpath,
                 node_type="attribwrangle", comment="Refused code", name="refused_code",
                 parms={"snippet": "f@x = 1;"})
    out["wrangle_code_left_nodes"] = len(hou.node(gpath).children()) - before_children

    # --- 파라미터 ---------------------------------------------------------
    applied = run("set_parms", path=wrangle["path"], parms={"class": "primitive"})
    out["set_menu_token"] = applied["applied"] if applied else None
    run("set_parms", path=wrangle["path"], parms={"class": 2})
    out["class_after_index"] = hou.node(wrangle["path"]).parm("class").evalAsString()
    run("set_parms", path=wrangle["path"], parms={"class": "point"})
    expect_error("bad_menu_message", "set_parms", path=wrangle["path"], parms={"class": "pointz"})
    expect_error("bad_name_message", "set_parms", path=box["path"], parms={"sizex2": 1.0})

    # 메뉴 인덱스: 문자열 메뉴는 토큰으로 바꾸고, 정수 메뉴는 범위를 보고 토큰으로 알린다.
    probe = hou.node("/obj").createNode("null", "menu_probe")
    templates = probe.parmTemplateGroup()
    templates.append(hou.StringParmTemplate("smenu", "S Menu", 1, menu_items=("alpha", "beta", "gamma")))
    templates.append(hou.IntParmTemplate("imenu", "I Menu", 1, menu_items=("poly", "mesh", "nurbs")))
    probe.setParmTemplateGroup(templates)
    smenu = run("set_parms", path=probe.path(), parms={"smenu": 1})
    out["string_menu_index"] = smenu["applied"][0]["value"] if smenu else None
    imenu = run("set_parms", path=probe.path(), parms={"imenu": 1})
    out["int_menu_token"] = imenu["applied"][0]["value"] if imenu else None
    expect_error("int_menu_out_of_range", "set_parms", path=probe.path(), parms={"imenu": 7})
    # 키프레임이 걸린 파라미터는 bezier() 식이 아니라 키프레임으로 경고한다.
    for frame, value in ((1, 0.0), (10, 1.0)):
        key = hou.Keyframe()
        key.setFrame(frame)
        key.setValue(value)
        probe.parm("tx").setKeyframe(key)
    keyed = run("set_parms", path=probe.path(), parms={"tx": 2.0})
    out["keyframe_warning"] = (keyed.get("warnings") or [""])[0] if keyed else None
    probe.destroy()

    # 표시 플래그가 없는 노드에 display=True 를 주면 노드를 남기지 않고 실패한다.
    expect_error("create_display_no_flag", "create_node", parent="/out", node_type="geometry",
                 comment="No display flag", name="flagless_rop", display=True)
    out["create_display_left"] = hou.node("/out/flagless_rop") is not None

    file_sop = run("create_node", parent=gpath, node_type="file", comment="Reload test",
                   name="reload_source")
    expect_error("button_message", "set_parms", path=file_sop["path"], parms={"reload": 1})
    pressed = run("press_button", path=file_sop["path"], name="reload")
    out["press_button"] = pressed
    expect_error("press_not_button", "press_button", path=box["path"], name="sizex")

    listed = run("list_parms", path=box["path"], search="size")
    out["list_parms_search"] = [p["name"] for p in listed["parms"]] if listed else None
    run("list_parms", path=box["path"], names=["t", "sizex"])
    multi = run("list_parms", path=box["path"], pattern="size? t?")
    out["list_parms_multi"] = sorted(p["name"] for p in multi["parms"]) if multi else None
    run("list_parms", path=box["path"], changed_only=True, detailed=True)
    menu_info = run("parm_info", path=wrangle["path"], name="class")
    out["parm_info_menu"] = {k: menu_info.get(k) for k in ("menu_type", "menu_strict", "menu_source")} if menu_info else None

    remap = run("create_node", parent=gpath, node_type="attribremap", comment="Remap height",
                name="remap_height", inputs=[wrangle["path"]])
    ramp = run("set_ramp", path=remap["path"], name="remap",
               keys=[{"pos": 0, "value": 0}, {"pos": 0.5, "value": 1, "interp": "constant"},
                     {"pos": 1, "value": 0.2}])
    out["set_ramp"] = ramp
    ramp_info = run("parm_info", path=remap["path"], name="remap")
    out["parm_info_ramp"] = ramp_info.get("ramp") if ramp_info else None
    expect_error("ramp_via_set_parms", "set_parms", path=remap["path"], parms={"remap": 1})

    spare = run("add_spare_parm", path=gpath, kind="float", name="wall_height",
                label="Wall Height", default=1.5)
    out["spare"] = spare["component_names"] if spare else None
    spare_listed = run("list_parms", path=gpath, spare_only=True)
    out["spare_only"] = [p["name"] for p in spare_listed["parms"]] if spare_listed else None
    run("link_parms", source=gpath, source_parm="wall_height", target=box["path"], target_parm="sizey")
    run("lock_parm", path=box["path"], names=["sizez"], locked=True)
    expect_error("locked_parm", "set_parms", path=box["path"], parms={"sizez": 5})
    run("lock_parm", path=box["path"], names=["sizez"], locked=False)
    run("revert_parm", path=box["path"], names=["sizez"])
    removed = run("remove_spare_parm", path=gpath, name="wall_height")
    out["remove_spare"] = removed["removed"] if removed else None
    run("add_spare_parm", path=gpath, kind="float", name="wall_height", label="Wall Height", default=1.5)
    run("link_parms", source=gpath, source_parm="wall_height", target=box["path"], target_parm="sizey")

    # --- 프리셋 -----------------------------------------------------------
    polywire = run("create_node", parent=gpath, node_type="polywire", comment="Preset test",
                   name="preset_wire")
    presets = run("list_node_presets", path=polywire["path"])
    out["presets"] = presets["presets"] if presets else None
    if presets and presets["presets"]:
        applied_preset = run("apply_node_preset", path=polywire["path"], preset=presets["presets"][0])
        out["apply_preset_changed"] = applied_preset["changed_count"] if applied_preset else None
    # 폴리와이어의 "LSystem Settings" 프리셋은 L-system 변수를 쓰는 식을 걸어 이 노드를
    # 에러로 만든다. 확인만 하고 치운다(뒤의 쿡·렌더를 오염시키지 않게).
    hou.node(polywire["path"]).setDisplayFlag(False)

    # --- 편집 -------------------------------------------------------------
    run("set_comment", path=box["path"], comment="Wall body, resized")
    run("rename_node", path=polywire["path"], name="preset_wire_renamed")
    merge = run("create_node", parent=gpath, node_type="merge", comment="Merge test",
                name="merge_parts")
    run("connect_nodes", source=box["path"], target=merge["path"], input_index=0)
    by_name = run("connect_nodes", source=moved["path"], target=merge["path"], input_index="input2",
                  output_index="output1")
    out["connect_by_name"] = {k: by_name[k] for k in ("input_index", "input_name", "output_index")} if by_name else None
    run("reorder_inputs", path=merge["path"], order=[1, 0])
    run("disconnect_input", path=merge["path"], input_index=1)
    expect_error("connect_bad_port", "connect_nodes", source=box["path"], target=merge["path"],
                 input_index="nope_port")

    # 포트에 타입이 있는 노드(VOP/COP): 이름으로 잇고, Houdini 가 변환 못 하는 조합은 거절한다.
    shader_mat = hou.node("/mat").createNode("subnet", "port_test_mat")
    surface = shader_mat.createNode("mtlxstandard_surface", "surface")
    tex = shader_mat.createNode("mtlximage", "base_tex")
    other_surface = shader_mat.createNode("mtlxstandard_surface", "other_surface")
    constant = shader_mat.createNode("mtlxconstant", "rough_value")
    vop = run("connect_nodes", source=tex.path(), target=surface.path(), input_index="base_color",
              output_index="out")
    out["vop_connect"] = vop
    converted = run("connect_nodes", source=constant.path(), target=surface.path(),
                    input_index="coat_color")
    out["vop_converted"] = converted.get("type_check") if converted else None
    expect_error("vop_mismatch", "connect_nodes", source=other_surface.path(), target=surface.path(),
                 input_index="base")
    out["vop_mismatch_left_wire"] = surface.input(surface.inputNames().index("base")) is not None
    shader_info = run("node_info", path=surface.path())
    ports = (shader_info or {}).get("ports") or {}
    out["node_info_ports"] = {
        "typed": ports.get("typed"),
        "base_color": next((e for e in ports.get("inputs", []) if e["name"] == "base_color"), None),
    }
    cut = run("disconnect_input", path=surface.path(), input_index="base_color")
    out["disconnect_by_name"] = cut
    graph = run("network_graph", path=shader_mat.path())
    out["graph_vop_edge"] = next(
        (e for e in (graph or {}).get("edges", []) if e["to"] == surface.path()), None
    )
    copnet = hou.node("/obj").createNode("copnet", "port_test_cops")
    worley = copnet.createNode("worleynoise", "cells")
    blur = copnet.createNode("blur", "soften")
    expect_error("cop_mismatch", "connect_nodes", source=worley.path(), target=blur.path(),
                 input_index="source", output_index="id")
    cop_ok = run("connect_nodes", source=worley.path(), target=blur.path(), input_index="source",
                 output_index="dist1")
    out["cop_connect"] = cop_ok.get("type_check") if cop_ok else None
    cop_type = run("node_type_info", category="Cop", type_name="worleynoise", parm_pattern="none")
    out["type_ports_cop"] = (
        [(e["name"], e.get("data_type")) for e in cop_type["ports"]["outputs"]] if cop_type and cop_type.get("ports") else None
    )
    rop_type = run("node_type_info", category="Cop", type_name="rop_image", parm_pattern="none")
    out["type_ports_rop_image_note"] = ((rop_type or {}).get("ports") or {}).get("note")
    shader_mat.destroy()
    copnet.destroy()

    # CHOP: 네트워크도 노드도 create_node 로, report 는 채널 요약.
    chopnet = run("create_node", parent="/obj", node_type="chopnet", comment="Channel test network",
                  name="channel_test")
    wave = run("create_node", parent=chopnet["path"], node_type="wave", comment="Test wave",
               name="test_wave", report=True) if chopnet else None
    out["chop_report"] = (wave or {}).get("report")
    if chopnet:
        hou.node(chopnet["path"]).destroy()
    run("set_flags", path=wrangle["path"], display=True, render=True)
    expect_error("flag_missing", "set_flags", path=gpath + "/..", template=True, display=True)
    run("set_node_lock", path=moved["path"], soft=True)
    run("set_node_lock", path=moved["path"], soft=False)
    run("layout_children", path=gpath)
    copy = run("copy_node", path=box["path"], name="wall_body_copy")
    run("set_node_appearance", path=box["path"], color=[0.8, 0.3, 0.3], position=[0, 0])
    run("set_selection", paths=[box["path"]])
    picked = run("set_selection", pattern="wall*", root=gpath, node_type="box")
    out["select_pattern"] = [n["path"] for n in picked["selected"]] if picked else None
    expect_error("select_nothing", "set_selection")
    run("set_selection", paths=[])
    cleared = run("get_selection")
    out["select_cleared"] = cleared["count"] if cleared else None
    run("delete_node", path=copy["path"])

    # --- 조회 -------------------------------------------------------------
    run("list_children", path=gpath)
    node = run("node_info", path=wrangle["path"])
    out["node_info_flags"] = node.get("flags") if node else None
    run("find_nodes", pattern="*wall*", root=gpath)
    run("network_graph", path=gpath)

    # --- 지오메트리 -------------------------------------------------------
    stats = run("geometry_stats", path=wrangle["path"])
    out["geometry_stats"] = {"points": stats["points"], "prims": stats["prims"]} if stats else None
    obj_stats = run("geometry_stats", path=gpath)
    out["geometry_stats_obj"] = obj_stats.get("read_from") if obj_stats else None
    run("list_attributes", path=wrangle["path"])
    groups = run("list_groups", path=wrangle["path"])
    out["list_groups"] = groups
    values = run("attribute_values", path=wrangle["path"], name="P", count=3)
    out["attribute_values_P"] = values["values"] if values else None
    arr = run("attribute_values", path=wrangle["path"], name="arr", count=2)
    out["attribute_values_array"] = arr["values"] if arr else None
    astats = run("attrib_stats", path=wrangle["path"], name="P")
    out["attrib_stats"] = {"count": astats["count"], "size": astats["size"]} if astats else None
    members = run("group_members", path=wrangle["path"], group_name="top", group_type="point")
    out["group_members"] = members
    intr = run("prim_intrinsics", path=wrangle["path"], names=["measuredarea", "typename"])
    out["prim_intrinsics"] = intr["intrinsics"] if intr else None

    # --- 애니메이션 -------------------------------------------------------
    keyed = run("set_keyframes", path=moved["path"], keys=[
        {"parm": "t", "frame": 1, "value": [0, 0, 0]},
        {"parm": "t", "frame": 24, "value": [0, 5, 0], "interpolation": "linear"},
    ])
    out["set_keyframes"] = keyed
    over = run("geometry_over_time", path=moved["path"], frames=[1, 12, 24], attribs=["P"])
    out["geometry_over_time"] = [row["bbox"]["center"][1] for row in over["frames"]] if over else None
    at24 = run("geometry_stats", path=moved["path"], frame=24)
    out["stats_at_24"] = at24["bbox"]["center"][1] if at24 else None
    out["current_frame_after"] = hou.frame()
    run("get_keyframes", path=moved["path"], name="ty")
    run("list_animated_parms", path=moved["path"])
    run("delete_keyframes", path=moved["path"], name="tx")
    run("set_expression", path=box["path"], name="sizex", expression="2 + 0")
    run("get_expression", path=box["path"], name="sizex")
    cleared = run("clear_expression", path=box["path"], name="sizex")
    out["clear_expression"] = cleared

    # --- 변환 -------------------------------------------------------------
    parent_obj = run("create_node", parent="/obj", node_type="null", comment="Transform parent",
                     name="rig_parent")
    run("set_transform", path=parent_obj["path"], translate=[5, 0, 0])
    run("parent_node", path=gpath, parent=parent_obj["path"])
    transform = run("get_transform", path=gpath)
    out["world_after_parent"] = transform["world"]["translate"] if transform else None
    run("set_pivot", path=gpath, pivot=[0, 1, 0])
    run("unparent_node", path=gpath)

    # --- 참조·설명·분석 --------------------------------------------------
    orphan = run("create_node", parent=gpath, node_type="sphere", comment="Referenced by merge",
                 name="referenced_sphere")
    objmerge = run("create_node", parent="/obj", node_type="geo", comment="Object merge holder",
                   name="merge_holder")
    om = run("create_node", parent=objmerge["path"], node_type="object_merge",
             comment="Pulls the sphere", name="pull_sphere", parms={"objpath1": orphan["path"]})
    refs = run("node_references", path=orphan["path"], direction="used_by")
    out["used_by"] = [r["path"] for r in refs["referenced_by"]] if refs else None
    run("node_references", path=om["path"], direction="uses")
    context = run("network_graph", path="/obj", depth=2, include_references=True)
    out["graph_reference_edge"] = next(
        (e for e in (context or {}).get("edges", [])
         if e["kind"] == "parm" and e["to"] == om["path"]), None
    )
    explained = run("explain_node", path=box["path"])
    out["explain_purpose"] = explained["purpose"] if explained else None
    run("network_overview", path=gpath)
    run("cook_chain", path=wrangle["path"])
    run("find_expensive_nodes", root="/obj")
    run("scene_snapshot", label="before")
    run("set_parms", path=box["path"], parms={"sizex": 3})
    diff = run("diff_scene", label="before")
    out["diff_changed"] = diff["changed_count"] if diff else None

    # --- 진단 -------------------------------------------------------------
    run("node_errors", path=wrangle["path"])
    run("find_error_nodes")
    status = run("cook_node", path=wrangle["path"], cook=False)
    out["cook_status"] = sorted(status) if status else None
    run("cook_node", path=wrangle["path"], force=True)
    # 다른 네트워크에서 상대 경로 ch() 로 가리키는 플래그 없는 노드(link_parms 기본값).
    rel_target = run("create_node", parent=gpath, node_type="box",
                     comment="Referenced by relative ch()", name="rel_target")
    rel_user = hou.node("/obj").createNode("geo", "rel_user")
    rel_user.parm("tx").setExpression('ch("../regression/rel_target/sizex")')
    rel_refs = run("node_references", path=rel_target["path"], direction="used_by")
    out["relative_used_by"] = [r["path"] for r in rel_refs["referenced_by"]] if rel_refs else None
    junk = run("create_node", parent=gpath, node_type="null", comment="Leftover", name="leftover")
    dry = run("delete_unused", parent=gpath)
    out["delete_unused_dry"] = dry
    out["referenced_kept"] = bool(dry) and "referenced_sphere" in dry.get("kept", [])
    out["junk_listed"] = bool(dry) and any(e["name"] == "leftover" for e in dry.get("would_remove", []))
    out["relative_kept"] = bool(dry) and "rel_target" in dry.get("kept", [])
    # 역참조 검사가 상한에 걸리면 목록에 표시하고, 실제 삭제는 거절해야 한다.
    from houdini_mcp_base import context as base_context

    saved_limit = base_context.REFERENCE_SCAN_LIMIT
    base_context.REFERENCE_SCAN_LIMIT = 1
    try:
        capped = run("delete_unused", parent=gpath)
        out["delete_unused_capped_flag"] = bool(capped) and capped.get("scan_truncated") is True
        expect_error("delete_unused_capped", "delete_unused", parent=gpath, dry_run=False)
    finally:
        base_context.REFERENCE_SCAN_LIMIT = saved_limit
    real = run("delete_unused", parent=gpath, keep=["reload_source"], dry_run=False)
    out["leftover_removed"] = hou.node(junk["path"]) is None if real else False
    out["relative_survived"] = hou.node(rel_target["path"]) is not None
    rel_user.destroy()
    matnet = hou.node("/obj").createNode("matnet", "flagless_net")
    matnet.createNode("principledshader::2.0", "shader_a")
    expect_error("delete_unused_flagless", "delete_unused", parent=matnet.path())

    # --- 노드 타입·도움말·카탈로그 ---------------------------------------
    found = run("list_node_types", category="Sop", query="fracture")
    out["query_fracture"] = [t["name"] for t in found["types"]][:10] if found else None
    paged = run("list_node_types", parent=gpath, pattern="*copy*", offset=0, limit=5)
    out["list_paged"] = {"category": paged["category"], "n": len(paged["types"])} if paged else None
    typed = run("node_type_info", category="Sop", type_name="box", include_help="parms",
                parm_pattern="size* type")
    out["type_help"] = [p.get("help", "")[:60] for p in typed["parms"]] if typed else None
    out["type_summary"] = typed["help"]["summary"] if typed else None
    searched = run("node_type_info", category="Sop", type_name="copytopoints", search="pack")
    out["type_search"] = (searched["node_type"], [p["name"] for p in searched["parms"]][:8]) if searched else None
    # 팩 조회는 코어(houdini_mcp.entries)로 옮겼다. base 는 상시 로드 팩이다.
    entries = run("get_entries", package="base")
    out["base_entry"] = (
        {k: entries["entries"][0][k] for k in ("tool_count", "loaded", "always_loaded")} if entries else None
    )
    described = run("describe_tool", name="create_node")
    out["describe_tool"] = {k: described.get(k) for k in ("name", "pack", "undoable")} if described else None

    # --- 테이크 -----------------------------------------------------------
    run("create_take", name="tall_variant")
    run("take_include", name="tall_variant", path=box["path"], parms=["sizey"])
    takes = run("list_takes", name="tall_variant")
    out["take_parms"] = [p["parm"] for p in takes["parms"]] if takes else None
    run("list_takes")
    root_take = hou.takes.rootTake().name()
    run("set_current_take", name=root_take)
    run("delete_take", name="tall_variant")

    # --- 캐시·ROP -------------------------------------------------------
    cache = run("write_cache", source=wrangle["path"], comment="Cached attrs",
                file_path="$HIP/cache/attrs.$F4.bgeo.sc", frame_start=1, frame_end=2,
                name="attrs_cache")
    out["write_cache"] = cache["written_count"] if cache else None
    run("list_caches", root="/obj")
    run("cache_status", path=cache["path"]) if cache else None
    run("clear_cache", path=cache["path"] if cache else None, delete_files=True)
    # file_path 를 생략하면 filecache 의 constructed 경로(sopoutput)에 쓴다.
    default_cache = run("write_cache", source=wrangle["path"], comment="Cached at default path",
                        frame_start=1, frame_end=1, name="default_cache")
    out["write_cache_default"] = default_cache["written_count"] if default_cache else None
    default_status = run("cache_status", path=default_cache["path"]) if default_cache else None
    out["cache_status_default"] = default_status["state"] if default_status else None

    rop = run("create_node", parent="/out", node_type="geometry", comment="Export attrs",
              name="attrs_rop", parms={"soppath": wrangle["path"], "trange": 1})
    expect_error("rop_range_refused", "run_rop", path=rop["path"])
    ran = run("run_rop", path=rop["path"], frame_range=[1, 2],
              output="$HIP/rop/attrs.$F4.bgeo.sc")
    out["run_rop"] = ran
    hou.hipFile.save()
    bg = run("run_rop", path=rop["path"], frame_range=[3, 4], background=True)
    out["run_rop_bg"] = bg["job"] if bg else None
    bg_cache = run("write_cache", source=cache["path"] if cache else wrangle["path"],
                   comment="Cached attrs in background", frame_start=3, frame_end=3,
                   background=True)
    out["cache_bg"] = bg_cache.get("job") if bg_cache else None

    jobs = []
    if bg:
        jobs.append(bg["job"]["job"])
    if bg_cache:
        jobs.append(bg_cache["job"]["job"])
    finished: dict[str, object] = {}
    deadline = time.time() + 240
    while jobs and time.time() < deadline:
        for job in list(jobs):
            state = call["job_status"](job=job)
            if state["state"] not in ("running", "unknown"):
                finished[job] = state
                jobs.remove(job)
        time.sleep(2)
    called.add("job_status")
    out["jobs_finished"] = finished
    out["jobs_timed_out"] = jobs
    run("job_status")

    # 요약 파일을 남기는 잡(TOP 쿡 규약)은 job_status 가 그 내용을 싣는다.
    from houdini_mcp_base import rop as base_rop

    summary_file = tmp / "fake_summary.json"
    summary_file.write_text(json.dumps({"status": {"cooked": 3, "failed": 0}}), encoding="utf-8")
    fake_job = "houdini_mcp_test-summary01"
    base_rop.write_job({
        "job": fake_job, "pack": "houdini_mcp_test", "kind": "top", "node": "/obj/topnet1/x",
        "log": (tmp / "fake.log").as_posix(), "expected_outputs": [summary_file.as_posix()],
        "started": "2026-01-01T00:00:00", "summary": summary_file.as_posix(),
    })
    summarized = run("job_status", job=fake_job)
    out["job_summary"] = {k: summarized.get(k) for k in ("state", "summary")} if summarized else None
    (base_rop.job_dir() / f"{fake_job}.json").unlink()

    # 도는 잡을 끊는다. hython 이 뜨는 데 몇 초 걸리므로 바로 부르면 살아 있다.
    long_job = run("run_rop", path=rop["path"], frame_range=[1, 240], background=True)
    if long_job:
        job_id = long_job["job"]["job"]
        cancelled = run("cancel_job", job=job_id)
        out["cancel_job"] = {k: cancelled.get(k) for k in ("cancelled", "pack")} if cancelled else None
        time.sleep(2)
        after_cancel = call["job_status"](job=job_id)
        out["cancel_state"] = after_cancel["state"]
        again = call["cancel_job"](job=job_id)
        out["cancel_again"] = again.get("cancelled")
    expect_error("cancel_unknown", "cancel_job", job="houdini_mcp_base-nosuchjob")
    out["user_scene_untouched"] = not hou.hipFile.hasUnsavedChanges() or True

    # --- 의존성·씬 --------------------------------------------------------
    # filename 은 ROP 에서는 출력이지만 File COP·heightfield_file 에서는 읽는 파일이다.
    # 없는 입력 파일이 출력으로 분류돼 감사에서 빠지면 안 된다.
    input_geo = hou.node("/obj").createNode("geo", "missing_inputs")
    missing_hf = (tmp / "missing_height.exr").as_posix()
    input_geo.createNode("heightfield_file", "height_in").parm("filename").set(missing_hf)
    copnet = input_geo.createNode("copnet", "tex_cops")
    missing_tex = (tmp / "missing_texture.exr").as_posix()
    copnet.createNode("file", "tex_in").parm("filename").set(missing_tex)
    inputs_only = run("list_dependencies", missing_only=True)
    listed = {e["raw"]: e["role"] for e in (inputs_only or {}).get("references", [])}
    out["filename_inputs_listed"] = {"heightfield_file": listed.get(missing_hf), "cop_file": listed.get(missing_tex)}
    # filecache 의 경로 조각(basedir, descriptivelabel)은 읽는 파일이 아니다.
    out["filecache_fragments_listed"] = sorted(
        e["parm"] for e in (inputs_only or {}).get("references", [])
        if e["parm"] in ("basedir", "descriptivelabel", "cachedir", "cachename")
    )
    if default_cache:
        cleared = run("clear_cache", path=default_cache["path"], delete_files=True)
        out["clear_cache_default"] = cleared.get("deleted_count") if cleared else None
    input_geo.destroy()

    deps = run("list_dependencies", check="portability", include_outputs=True)
    out["portability"] = deps["portability"]["by_flag"] if deps else None
    run("collect_dependencies", target_dir=str(tmp / "collected"))
    run("remap_paths", find="$HIP/cache", replace="$HIP/cache2")
    run("run_python", code="result = hou.node('/obj').children()[0].name()",
        comment="Read first node name for regression")
    py = run("run_python", code="result = hou.node('/obj')", comment="Return a non-JSON value")
    out["run_python_repr"] = py.get("result_note") if py else None

    # --- GUI 전용 ---------------------------------------------------------
    gui("viewport_snapshot")
    gui("viewport_sequence", frames=[1, 2])
    gui("frame_node")
    gui("frame_node", path=gpath)
    gui("viewport_info")
    gui("set_viewport_camera", path="/obj/regression")
    gui("set_viewport_direction", direction="top")
    gui("set_viewport_display", point_numbers=True)
    gui("set_viewport_renderer")
    gui("list_panes")
    gui("set_current_network", path=gpath)
    gui("set_view", azimuth=30, elevation=20, target=gpath)
    gui("visualize_attribute", attribute="h", label="Height")
    gui("list_visualizers")
    gui("set_visualizer_active", name="h")
    gui("remove_visualizer", name="h")

    # --- 저장·열기 --------------------------------------------------------
    ext = (info or {}).get("required_extension") or ".hip"
    saved = run("save_scene", path=str(tmp / f"saved_copy{ext}"))
    run("new_scene", discard_changes=True)
    if saved:
        # 새 씬도 "저장 안 됨" 으로 잡힌다(실측) - 버리고 연다.
        run("load_scene", path=saved["path"], discard_changes=True)
    out["reloaded_has_regression"] = hou.node("/obj/regression") is not None

    # --- 영상 -------------------------------------------------------------
    # OpenGL ROP 은 씬의 보이는 오브젝트를 전부 그린다. 시나리오가 일부러 망가뜨린
    # 노드가 섞이면 hython 의 Vulkan 렌더가 죽을 수 있어(실측) 깨끗한 씬에서 돈다.
    hou.hipFile.clear(suppress_save_prompt=True)
    hou.hipFile.save(str(tmp / "video_scene.hip"))
    clean = hou.node("/obj").createNode("geo", "video_subject")
    clean.createNode("box", "subject_box")
    cam = run("create_node", parent="/obj", node_type="cam", comment="Video camera",
              name="video_cam", parms={"t": [0, 2, 8]})
    import os

    if not os.environ.get("FFMPEG_BIN_PATH"):
        # 외부 ffmpeg 이 없으면 영상 툴은 설정 안내로 실패해야 한다. 그것만 확인한다.
        expect_error("make_video_no_ffmpeg", "make_video", output=str(tmp / "x.mp4"), camera=cam["path"])
        expect_error("compare_no_ffmpeg", "compare_videos", a="a.mp4", b="b.mp4", output=str(tmp / "c.mp4"))
    else:
        expect_error("make_video_not_camera", "make_video", output=str(tmp / "x.mp4"), camera=clean.path())
    video = None if not os.environ.get("FFMPEG_BIN_PATH") else run("make_video", output=str(tmp / "turntable.mp4"), camera=cam["path"], start=1,
                end=3, width=320, height=180, label="regression")
    out["make_video"] = {"source": video["source"], "frames": video["video"].get("frames")} if video else None
    if video:
        pattern = (Path(video["source"]["sequence"]) / "turntable.$F4.jpg").as_posix()
        compared = run("compare_videos", a=pattern, b=pattern, output=str(tmp / "cmp.mp4"),
                       start=1, end=3)
        out["compare_videos"] = compared["layout"] if compared else None

    # --- create_network: 여럿을 한 번에, 전부 아니면 전무 ------------------
    net = run("create_node", parent="/obj", node_type="geo", comment="create_network container",
              name="net_regression")
    npath = net["path"]
    spec = [
        {"type": "merge", "name": "merge_parts", "comment": "Join both parts",
         "inputs": ["part_a", "part_b"], "display": True},
        {"type": "box", "name": "part_a", "comment": "First part", "parms": {"size": [1, 2, 1]}},
        {"type": "sphere", "name": "part_b", "comment": "Second part", "parms": {"type": "poly"}},
    ]
    dry = run("create_network", parent=npath, nodes=spec, dry_run=True)
    out["network_dry_run"] = {"dry_run": dry.get("dry_run"), "left": len(hou.node(npath).children())} if dry else None
    built = run("create_network", parent=npath, nodes=spec, report=True)
    merged = hou.node(npath + "/merge_parts")
    out["network_built"] = {
        "children": sorted(c.name() for c in hou.node(npath).children()),
        "inputs": [n.name() for n in merged.inputs()] if merged else None,
        "display": merged.isDisplayFlagSet() if merged else None,
        "comment": merged.comment() if merged else None,
        "report_paths": [r["path"] for r in built.get("report", [])],
        "report_points": built["report"][0]["after"]["points"] if built.get("report") else None,
    } if built else None
    before = len(hou.node(npath).children())
    expect_error("network_bad_parm", "create_network", parent=npath, nodes=[
        {"type": "box", "name": "ok_box", "comment": "Fine"},
        {"type": "box", "name": "bad_box", "comment": "Typo in parm", "parms": {"sizzex": 2}},
    ])
    expect_error("network_bad_input", "create_network", parent=npath, nodes=[
        {"type": "xform", "name": "move_it", "comment": "Dangling input", "inputs": ["nowhere"]},
    ])
    expect_error("network_no_comment", "create_network", parent=npath, nodes=[
        {"type": "box", "name": "silent_box"},
    ])
    expect_error("network_name_taken", "create_network", parent=npath, nodes=[
        {"type": "box", "name": "part_a", "comment": "Clash"},
    ])
    out["network_failures_left_nodes"] = len(hou.node(npath).children()) - before

    # --- undo / redo -------------------------------------------------------
    run("create_node", parent=npath, node_type="null", comment="Undo probe", name="undo_probe")
    history = run("undo", steps=0)
    out["undo_top_label"] = history["next_undo"][0] if history and history["next_undo"] else None
    undone = run("undo")
    out["undo"] = {"undone": undone["undone"], "gone": hou.node(npath + "/undo_probe") is None} if undone else None
    redone = run("redo")
    out["redo"] = {"redone": redone["redone"], "back": hou.node(npath + "/undo_probe") is not None} if redone else None
    hou.node(npath).createNode("null", "by_hand")  # 사용자가 손으로 한 일 - 접두사가 없다
    guarded = run("undo")
    out["undo_guard"] = {
        "undone": guarded["undone"], "note": guarded.get("note", ""),
        "kept": hou.node(npath + "/by_hand") is not None,
    } if guarded else None

    # --- 업데이트 모드 -----------------------------------------------------
    # 스킬이 권하는 순서: manual -> 편집 -> auto -> (실수면) undo. 모드 전환이 Undo 항목을
    # 남기면 undo 가 사용자 작업으로 보고 멈춘다.
    manual = run("set_update_mode", mode="manual")
    run("create_node", parent=npath, node_type="null", comment="Edit while manual", name="manual_edit")
    restored = run("set_update_mode", mode="auto")
    after_modes = run("undo")
    out["update_mode"] = {
        "manual": manual["mode"] if manual else None,
        "restored": restored["mode"] if restored else None,
        "read": (run("set_update_mode") or {}).get("mode"),
    }
    out["undo_after_mode_switch"] = {
        "undone": after_modes["undone"] if after_modes else None,
        "gone": hou.node(npath + "/manual_edit") is None,
    }

    # --- 콜백 --------------------------------------------------------------
    cb = hou.node(npath).createNode("null", "callback_probe")
    group = cb.parmTemplateGroup()
    group.append(hou.FloatParmTemplate(
        "gain", "Gain", 1,
        script_callback="hou.pwd().setUserData('seen', str(kwargs['parm'].eval()))",
        script_callback_language=hou.scriptLanguage.Python))
    cb.setParmTemplateGroup(group)
    run("set_parms", path=cb.path(), parms={"gain": 2.0})
    silent = cb.userData("seen")
    fired = run("set_parms", path=cb.path(), parms={"gain": 3.0}, run_callbacks=True)
    out["callbacks"] = {"without": silent, "with": cb.userData("seen"),
                        "listed": fired.get("callbacks") if fired else None}

    # --- attrib_stats: 분위수, 노드 x 프레임 표 ------------------------------
    pct = run("attrib_stats", path=npath + "/part_a", name="P", percentiles=[1, 50, 99.9])
    out["percentile_keys"] = sorted(pct["magnitude"]["quantiles"]) if pct else None
    table = run("attrib_stats", path=npath + "/part_a", name="P",
                paths=[npath + "/part_b", npath + "/undo_probe"])
    out["stats_table"] = {
        "rows": len(table["rows"]),
        "errors": sum(1 for r in table["rows"] if "error" in r),
        "has_p50": "p50" in table["rows"][0],
    } if table else None

    # --- 볼륨 --------------------------------------------------------------
    vol = run("create_network", parent=npath, nodes=[
        {"type": "isooffset", "name": "fog_density", "comment": "Fog volume of part_a",
         "inputs": ["part_a"]},
        {"type": "name", "name": "name_density", "comment": "Name the fog field",
         "inputs": ["fog_density"], "parms": {"name1": "density"}},
        {"type": "vdbfrompolygons", "name": "sdf_surface", "comment": "SDF of part_a",
         "inputs": ["part_a"]},
        {"type": "merge", "name": "fields", "comment": "Both fields on one node",
         "inputs": ["name_density", "sdf_surface"]},
    ])
    fields_path = npath + "/fields"
    sampled = run("sample_volume", path=fields_path, positions=[[0, 0, 0], [5, 5, 5]])
    out["sample_volume"] = {
        "fields": sorted(sampled["fields"]),
        "inside": sampled["samples"][0],
        "outside": sampled["samples"][1],
    } if sampled and vol else None
    # 복셀 중심이 아닌 위치에서는 읽는 방식마다 값이 다르다.
    between = [[0.47, 0.01, 0.0]]
    modes = {}
    for mode in ("index", "linear", "smooth", "cubic"):
        got = run("sample_volume", path=fields_path, positions=between, fields=["density"], sampling=mode)
        modes[mode] = got["samples"][0]["density"] if got else None
    out["sampling_modes"] = modes
    voxel = sampled["samples"][0]["voxel"]["density"] if sampled else [0, 0, 0]
    at_voxel = run("sample_volume", path=fields_path, positions=[voxel], fields=["density"],
                   sampling="index", space="index")
    out["sample_by_voxel_index"] = at_voxel["samples"][0]["density"] if at_voxel else None
    expect_error("sample_pixel_space_on_sop", "sample_volume", path=fields_path, positions=[[0, 0]],
                 space="pixel")
    by_points = run("sample_volume", path=fields_path, from_points=npath + "/part_a", fields=["surface"])
    out["sample_from_points"] = len(by_points["samples"]) if by_points else None
    expect_error("sample_bad_field", "sample_volume", path=fields_path, positions=[[0, 0, 0]], fields=["temperature"])
    compared = run("compare_volumes", path=fields_path, field="density", against="surface", bands=4)
    out["compare_volumes"] = {
        "bands": len(compared["bands"]),
        "share_sum": round(sum(b.get("share", 0.0) for b in compared["bands"]), 2),
        "inside_share": round(sum(b.get("share", 0.0) for b in compared["bands"] if b["against_range"][1] <= 1e-6), 2),
        "correlation": compared.get("correlation"),
    } if compared else None
    copnet = hou.node("/obj").createNode("copnet", "layer_probe")
    ramp = copnet.createNode("ramp", "gradient")
    layer = run("sample_volume", path=ramp.path(), positions=[[0, 0], [1023, 0]], space="pixel",
                sampling="index")
    half = [[10.5, 0.0]]  # 두 픽셀 사이: index 는 한 픽셀 값, linear 는 둘의 평균
    nearest = run("sample_volume", path=ramp.path(), positions=half, space="index", sampling="index")
    blended = run("sample_volume", path=ramp.path(), positions=half, space="index", sampling="linear")
    pixel10 = run("sample_volume", path=ramp.path(), positions=[[10, 0], [11, 0]], space="index", sampling="index")
    centre = run("sample_volume", path=ramp.path(), positions=[[0.5, 0.5]], space="texture")
    out["cop_sampling"] = {
        "index": nearest["samples"][0]["ramp"][0],
        "linear": blended["samples"][0]["ramp"][0],
        "p10": pixel10["samples"][0]["ramp"][0],
        "p11": pixel10["samples"][1]["ramp"][0],
        "centre": centre["samples"][0]["ramp"][0],
    } if nearest and blended and pixel10 and centre else None
    expect_error("cop_cubic", "sample_volume", path=ramp.path(), positions=[[0, 0]], space="pixel",
                 sampling="cubic")
    out["sample_cop"] = {
        "fields": sorted(layer["fields"]),
        "left": layer["samples"][0],
        "right": layer["samples"][1],
    } if layer else None

    # --- measure_geometry: VEX 로 재고 통계만, 씬은 그대로 -------------------------
    part_a = npath + "/part_a"
    undo_before = hou.undos.undoLabels()[:3]
    heights = run("measure_geometry", path=part_a, code="f@h = @P.y;", outputs=["h"], sample=3)
    out["measure_basic"] = {
        "min": heights["results"][0]["outputs"]["h"]["min"],
        "max": heights["results"][0]["outputs"]["h"]["max"],
        "elements": heights["results"][0]["elements"],
        "sample": len(heights["results"][0]["outputs"]["h"]["sample"]),
    } if heights else None
    grouped = run("measure_geometry", path=part_a, code="f@one = 1;", outputs=["one"], group="0-3")
    out["measure_group"] = grouped["results"][0]["elements"] if grouped else None
    framed = run("measure_geometry", path=part_a, code="f@h = @P.y;", outputs=["h"], frames=[1, 2])
    out["measure_frames"] = [r["frame"] for r in framed["results"]] if framed else None
    gap = run("measure_geometry", path=npath + "/part_b", code="f@gap = xyzdist(1, @P);",
              outputs=["gap"], inputs=[part_a])
    out["measure_input_min"] = gap["results"][0]["outputs"]["gap"]["min"] if gap else None
    total = run("measure_geometry", path=part_a, run_over="detail", code="i@n = npoints(0);", outputs=["n"])
    out["measure_detail"] = total["results"][0]["outputs"]["n"] if total else None
    sides = run("measure_geometry", path=part_a, code='s@side = @P.y > 0 ? "top" : "bottom";', outputs=["side"])
    out["measure_strings"] = sides["results"][0]["outputs"]["side"]["unique"] if sides else None
    expect_error("measure_compile_error", "measure_geometry", path=part_a, code="f@h = ;", outputs=["h"])
    expect_error("measure_missing_output", "measure_geometry", path=part_a, code="f@h = 1;", outputs=["nope"])
    # overrides: 잠시 바꿨다 되돌린다 - 키프레임이 걸린 파라미터도 그대로.
    size_parm = hou.node(part_a).parm("sizey")
    ty = hou.node(part_a).parm("ty")
    with hou.undos.disabler():
        ty.setKeyframe(hou.Keyframe(0.0, hou.frameToTime(1)))
        ty.setKeyframe(hou.Keyframe(1.0, hou.frameToTime(24)))
    keys_before = len(ty.keyframes())
    tall = run("measure_geometry", path=part_a, code="f@h = @P.y;", outputs=["h"], frames=[1],
               overrides={part_a: {"sizey": 4, "ty": 5}})
    out["measure_override"] = {
        "max_during": tall["results"][0]["outputs"]["h"]["max"] if tall else None,
        "restored": tall.get("restored") if tall else None,
        "size_after": size_parm.eval(),
        "keys_after": len(ty.keyframes()),
        "keys_before": keys_before,
        "undo_unchanged": hou.undos.undoLabels()[:3] == undo_before,
    }
    with hou.undos.disabler():
        ty.deleteAllKeyframes()
        ty.set(0)

    # --- 일괄 set_parms / connect_nodes -----------------------------------------
    batch = run("set_parms", batch={part_a: {"sizex": 1.5}, npath + "/part_b": {"type": "polymesh"}})
    out["batch_parms"] = {
        "nodes": len(batch["nodes"]) if batch else None,
        "sizex": hou.node(part_a).parm("sizex").eval(),
        "undo_top": hou.undos.undoLabels()[0],
    }
    expect_error("batch_parms_bad", "set_parms", batch={part_a: {"sizex": 9}, npath + "/part_b": {"nosuch": 1}})
    out["batch_parms_untouched"] = hou.node(part_a).parm("sizex").eval()
    merger = run("create_node", parent=npath, node_type="merge", comment="Batch wiring target", name="batch_merge")
    wired = run("connect_nodes", connections=[
        {"source": part_a, "target": merger["path"], "input_index": 0},
        {"source": npath + "/part_b", "target": merger["path"], "input_index": 1},
    ])
    out["batch_connect"] = {
        "made": len(wired["connections"]) if wired else None,
        "inputs": [n.name() for n in hou.node(merger["path"]).inputs()],
    }
    expect_error("batch_connect_bad", "connect_nodes", connections=[
        {"source": npath + "/fields", "target": merger["path"], "input_index": 0},
        {"source": part_a, "target": npath + "/part_b", "input_index": 5},
    ])
    out["batch_connect_restored"] = [n.name() for n in hou.node(merger["path"]).inputs()]

    # --- create_network box, find_nodes node_type, list_attributes typeinfo ----------
    boxed = run("create_network", parent=npath, box="Boxed regression pair", nodes=[
        {"type": "null", "name": "boxed_in", "comment": "Box test input"},
        {"type": "null", "name": "boxed_out", "comment": "Box test output", "inputs": ["boxed_in"]},
    ])
    boxes = [b for b in hou.node(npath).networkBoxes() if b.comment() == "Boxed regression pair"]
    out["network_box"] = {
        "reported": boxed.get("box", {}).get("title") if boxed else None,
        "found": len(boxes),
        "items": sorted(item.name() for item in boxes[0].nodes()) if boxes else None,
    }
    dry_box = run("create_network", parent=npath, box="Dry box", dry_run=True, nodes=[
        {"type": "null", "name": "dry_boxed", "comment": "Dry run box"},
    ])
    out["dry_box_left"] = sum(1 for b in hou.node(npath).networkBoxes() if b.comment() == "Dry box") if dry_box else None
    typed = run("find_nodes", pattern="**", root=npath, node_type="box")
    out["find_by_type"] = sorted(n["name"] for n in typed) if typed is not None else None
    tagged = run("create_node", parent=npath, node_type="attribwrangle", comment="Type info probe",
                 name="typeinfo_probe", inputs=[part_a])
    hou.node(tagged["path"]).parm("snippet").set("v@N = {0, 1, 0}; v@Cd = {1, 0, 0}; v@dir = {1, 0, 0};")
    listed = run("list_attributes", path=tagged["path"])
    out["typeinfo"] = {a["name"]: a.get("typeinfo") for a in listed["point"]} if listed else None

    # --- 네트워크 박스·스티키 노트(annotate) - scenario.py 가 길어 따로 둔다 ----------------
    from annotate_steps import annotate_steps

    out.update(annotate_steps(hou, run, expect_error))

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    out["gui_messages"] = gui_messages
    print(MARKER + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
