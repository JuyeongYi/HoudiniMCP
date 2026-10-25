"""houdini_mcp_mat regression scenario. Runs inside hython.

It cannot be imported directly from the system python (there is no `hou`), so the test launches this file as
a hython subprocess and reads and checks the single JSON line printed at the end.
Same approach as tests/package_order.

**houdini_mcp_base is not put on PYTHONPATH.** This scenario also checks that the pack runs without base
(pack independence).

**Every registered tool is called, without exception.** Tools that were not called are reported as
`uncalled` and the test fails.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "MATTEST_JSON:"
"""Only the one line with this prefix is read by the test. Because it is mixed with Houdini's own output."""


def _write_textures(folder: Path) -> dict[str, str]:
    """Make test textures with OIIO. Color (8-bit 3-channel), normal (float 3-channel), height (1-channel)."""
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

    registered = set(register_pack("houdini_mcp_mat", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        """Call one tool and record that it was called."""
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # the test must know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def fails(tool_name: str, **kwargs) -> str:
        """A call that must fail. Returns the message."""
        try:
            call[tool_name](**kwargs)
        except Exception as exc:
            return str(exc)
        return ""

    out: dict[str, object] = {"registered": sorted(registered)}
    tmp = Path(tempfile.mkdtemp(prefix="houdini_mcp_mat_test_"))
    textures = _write_textures(tmp)

    # --- creating -------------------------------------------------------------
    wall = run("create_material", parent="/mat", name="wall_stone",
               comment="Stone material for regression", kind="materialx")
    karma = run("create_material", parent="/mat", name="karma_metal",
                comment="Karma-only material for regression", kind="karma")
    out["create"] = {"surface_shader": wall["surface_shader"], "kind": wall["kind"],
                     "karma_exportable": karma["materialx_exportable"]}
    surface = wall["surface_shader"]

    # --- textures ------------------------------------------------------------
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

    # If the displacement shader is deleted, assign_texture stands up a new one and connects it.
    bare = run("create_material", parent="/mat", name="bare_disp",
               comment="Material whose displacement shader was removed")
    for child in hou.node(bare["path"]).children():
        if child.type().name() == "mtlxdisplacement":
            child.destroy()
    rebuilt = run("assign_texture", material=bare["path"], to_input="displacement",
                  file=textures["height"], comment="Height on rebuilt displacement",
                  usage="scalar", output="displacement")
    out["rebuilt_displacement_type"] = hou.node(rebuilt["shader"]).type().name()

    # --- colorspaces -------------------------------------------------------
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

    # --- lookup and validation -----------------------------------------------------------
    listed = run("list_materials", root="/mat")
    out["listed"] = sorted(entry["name"] for entry in listed["materials"])
    info = run("material_info", path=wall["path"])
    out["info_texture_count"] = len(info["textures"])
    validated = run("validate_material", path=wall["path"])
    out["validate"] = {"valid": validated["valid"], "problems": validated["problems"],
                       "exportable": validated["materialx"].get("exportable")}
    run("reload_textures")

    # --- presets --------------------------------------------------------------
    preset_dir = tmp / "presets"
    saved = run("save_material", material=wall["path"], file=(preset_dir / "wall_stone").as_posix())
    out["saved"] = {"valid": saved["materialx_valid"], "suffix": Path(saved["file"]).suffix}
    presets = run("list_material_presets", directory=preset_dir.as_posix())
    out["preset_count"] = presets["count"]
    loaded = run("load_material", file=saved["file"], parent="/mat", name="wall_stone_loaded",
                 comment="Wall stone reloaded from MaterialX")
    out["loaded_nodes"] = loaded["nodes_created"]

    # --- assignment: SOP (splice) --------------------------------------------------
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

    # If downstream deletes the attribute, verified=false and hint says why.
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

    # --- assignment: LOP (splice + stage binding) -------------------------------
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
