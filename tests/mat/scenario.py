"""houdini_mcp_mat 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/package_order 가 쓰는 방식과 같다.

**PYTHONPATH 에 houdini_mcp_base 를 올리지 않는다.** 팩이 base 없이 도는지(팩
독립)를 이 시나리오가 함께 확인한다.

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "MATTEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""


def _write_textures(folder: Path) -> dict[str, str]:
    """테스트용 텍스처를 OIIO 로 만든다. 색(8비트 3채널), 노멀(float 3채널), 높이(1채널)."""
    import OpenImageIO as oiio

    files = {}
    specs = {
        "color": ("wall_basecolor.png", 3, oiio.UINT8, (0.5, 0.4, 0.3)),
        "normal": ("wall_normal.exr", 3, oiio.HALF, (0.5, 0.5, 1.0)),
        "height": ("wall_height.exr", 1, oiio.HALF, (0.5,)),
    }
    for key, (name, channels, fmt, value) in specs.items():
        buf = oiio.ImageBuf(oiio.ImageSpec(16, 16, channels, fmt))
        oiio.ImageBufAlgo.fill(buf, value)
        target = folder / name
        buf.write(str(target))
        files[key] = target.as_posix()
    return files


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_mat"))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        """툴 하나를 부르고 호출 여부를 기록한다."""
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def fails(tool_name: str, **kwargs) -> str:
        """실패해야 하는 호출. 메시지를 돌려준다."""
        try:
            call[tool_name](**kwargs)
        except Exception as exc:
            return str(exc)
        return ""

    out: dict[str, object] = {"registered": sorted(registered)}
    tmp = Path(tempfile.mkdtemp(prefix="houdini_mcp_mat_test_"))
    textures = _write_textures(tmp)

    # --- 만들기 -------------------------------------------------------------
    wall = run("create_material", parent="/mat", name="wall_stone",
               comment="Stone material for regression", kind="materialx")
    karma = run("create_material", parent="/mat", name="karma_metal",
                comment="Karma-only material for regression", kind="karma")
    out["create"] = {"surface_shader": wall["surface_shader"], "kind": wall["kind"],
                     "karma_exportable": karma["materialx_exportable"]}
    surface = wall["surface_shader"]

    inputs = run("shader_inputs", path=surface)
    out["shader_inputs_has_base_color"] = any(
        entry["name"] == "base_color" for entry in inputs["inputs"])

    constant = hou.node(wall["path"]).createNode("mtlxconstant", node_name="tint")
    constant.parm("signature").set("color3")
    connected = run("connect_shader", source=constant.path(), target=surface,
                    to_input="base_color")
    out["connect"] = {"type_match": connected["type_match"],
                      "from_type": connected["from_type"]}
    disconnected = run("disconnect_shader", target=surface, to_input="base_color")
    out["disconnect_from"] = disconnected["disconnected_from"]
    constant.destroy()

    # --- 텍스처 ------------------------------------------------------------
    color = run("assign_texture", material=wall["path"], to_input="base_color",
                file=textures["color"], comment="Sandstone base color", usage="color",
                name="base_color_tex")
    normal = run("assign_texture", material=wall["path"], to_input="normal",
                 file=textures["normal"], comment="Sandstone normal map",
                 usage="normal", name="normal_tex")
    height = run("assign_texture", material=wall["path"], to_input="displacement",
                 file=textures["height"], comment="Sandstone height map",
                 usage="scalar", output="displacement", name="height_tex")
    surface_node = hou.node(surface)
    shader_sources = {
        c.outputName(): c.inputNode().type().name() for c in surface_node.inputConnections()
    }
    displacement_node = hou.node(height["shader"])
    out["texture"] = {
        "color_mode": color["mode"],
        "color_signature": color["signature"],
        "normal_inserted": normal["inserted"],
        "normal_source_type": shader_sources.get("normal"),
        "normal_texture_signature": hou.node(normal["texture_node"]).parm("signature").eval(),
        "height_shader_type": displacement_node.type().name(),
        "height_source": [
            c.inputNode().path() for c in displacement_node.inputConnections()
            if c.outputName() == "displacement"
        ],
        "height_texture": height["texture_node"],
    }
    out["normal_on_displacement_message"] = fails(
        "assign_texture", material=wall["path"], to_input="displacement",
        file=textures["normal"], comment="bad", usage="normal", output="displacement")

    # displacement 셰이더를 지우면 assign_texture 가 새로 세워 잇는다.
    bare = run("create_material", parent="/mat", name="bare_disp",
               comment="Material whose displacement shader was removed")
    for child in hou.node(bare["path"]).children():
        if child.type().name() == "mtlxdisplacement":
            child.destroy()
    rebuilt = run("assign_texture", material=bare["path"], to_input="displacement",
                  file=textures["height"], comment="Height on rebuilt displacement",
                  usage="scalar", output="displacement")
    out["rebuilt_displacement_type"] = hou.node(rebuilt["shader"]).type().name()

    # --- 컬러스페이스 -------------------------------------------------------
    mat_children_before = len(hou.node("/mat").children())
    spaces = run("list_color_spaces")
    out["colorspace_default_menu"] = {
        "values": len(spaces["parm_menu"]["values"]),
        "created_nodes": len(hou.node("/mat").children()) - mat_children_before,
    }
    node_menu = run("list_color_spaces", path=color["texture_node"])
    raw_like = [v for v in node_menu["parm_menu"]["values"] if "raw" in v.lower()]
    target_space = raw_like[0] if raw_like else node_menu["parm_menu"]["values"][-1]
    applied = run("set_color_space", path=height["texture_node"], colorspace=target_space)
    out["colorspace_set"] = applied["colorspace"] == target_space
    out["bad_colorspace_message"] = fails(
        "set_color_space", path=height["texture_node"], colorspace="not_a_space")

    # --- 조회·검증 -----------------------------------------------------------
    listed = run("list_materials", root="/mat")
    out["listed"] = sorted(entry["name"] for entry in listed["materials"])
    info = run("material_info", path=wall["path"])
    out["info_texture_count"] = len(info["textures"])
    graph = run("shader_graph", path=wall["path"])
    out["graph_nodes"] = len(graph["nodes"])
    validated = run("validate_material", path=wall["path"])
    out["validate"] = {"valid": validated["valid"], "problems": validated["problems"],
                       "exportable": validated["materialx"].get("exportable")}
    run("reload_textures")

    # --- 프리셋 --------------------------------------------------------------
    preset_dir = tmp / "presets"
    saved = run("save_material", material=wall["path"], file=(preset_dir / "wall_stone").as_posix())
    out["saved"] = {"valid": saved["materialx_valid"], "suffix": Path(saved["file"]).suffix}
    presets = run("list_presets", directory=preset_dir.as_posix())
    out["preset_count"] = presets["count"]
    loaded = run("load_material", file=saved["file"], parent="/mat", name="wall_stone_loaded",
                 comment="Wall stone reloaded from MaterialX")
    out["loaded_nodes"] = loaded["nodes_created"]

    # --- 할당: SOP (splice) --------------------------------------------------
    geo = hou.node("/obj").createNode("geo", node_name="castle")
    box = geo.createNode("box", node_name="wall_body")
    output = geo.createNode("null", node_name="OUT")
    output.setInput(0, box)
    output.setDisplayFlag(True)
    output.setRenderFlag(True)
    sop = run("assign_material", target=box.path(), material=wall["path"],
              comment="Stone on the wall body")
    out["assign_sop"] = {
        "rewired": sop["rewired"],
        "verified_at": sop["verified_at"],
        "verified": sop["verified"],
        "out_input": output.input(0).path(),
        "assign_node": sop["node"],
    }
    listed_sop = run("list_assignments", path=output.path())
    out["list_sop"] = listed_sop["by_material"]

    # 하류가 어트리뷰트를 지우면 verified=false 이고 hint 가 이유를 말한다.
    eraser = geo.createNode("attribdelete", node_name="drop_material")
    eraser.parm("primdel").set("shop_materialpath")
    eraser.setInput(0, hou.node(sop["node"]))
    output.setInput(0, eraser)
    dropped = call["assign_material"](target=box.path(), material=wall["path"],
                                      comment="Second assignment for override check")
    out["assign_sop_dropped"] = {"verified": dropped["verified"],
                                 "hint": dropped.get("hint", "")}

    obj = call["assign_material"](target=geo.path(), material=wall["path"],
                                  comment="Object-level assignment")
    out["assign_obj"] = obj["verified"]

    # --- 할당: LOP (splice + 스테이지 바인딩) -------------------------------
    stage = hou.node("/stage")
    cube = stage.createNode("cube", node_name="wall_cube")
    library = stage.createNode("materiallibrary", node_name="wall_materials")
    library.setInput(0, cube)
    lop_mat = run("create_material", parent=library.path(), name="lop_stone",
                  comment="Stone material inside the material library")
    lop_out = stage.createNode("null", node_name="OUT")
    lop_out.setInput(0, library)
    lop_out.setDisplayFlag(True)
    lop = call["assign_material"](target=library.path(), material=lop_mat["path"],
                                  comment="Bind stone to the cube", prim_pattern="/wall_cube")
    out["assign_lop"] = {
        "rewired": lop["rewired"],
        "verified_at": lop["verified_at"],
        "verified": lop["verified"],
        "bound": lop["bound_prims"],
        "material": lop["material"],
        "out_input": lop_out.input(0).path(),
        "assign_node": lop["node"],
    }
    listed_lop = run("list_assignments", path=lop_out.path())
    out["list_lop"] = listed_lop["by_material"]
    usd_materials = call["list_materials"](lop=lop_out.path())
    out["usd_material_count"] = usd_materials["count"]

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
