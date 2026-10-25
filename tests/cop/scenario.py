"""houdini_mcp_cop regression scenario. Runs inside hython.

`hou` is not available to a plain system python import, so the test launches this file as a
hython subprocess and reads and checks the single JSON line printed at the end.
Same approach as tests/chop.

This pack does not import `houdini_mcp_base` (pack independence rule) - so `houdini_mcp_base`
is not put on PYTHONPATH either (see test_cop_tools.py).
The port name / data type lookup (`cop_node_ports`) was absorbed into base `node_type_info`
by audit D3 (2026-09-29) and removed from this pack - the base pack tests cover the COP
category path (this pack does not import base, so it is not verified directly here).
What is checked here:

  - Does `validate_cop_network` catch a connection whose types really do not match
    (Geometry -> Mono) and let a matching one (Mono -> Mono) pass. Does it also report unconnected inputs
  - Does `export_cop_layers` really write files with the `image` ROP, and do the resolution,
    channels and statistics read back match. If two outputs are requested, are there two files
    (are channels not mixed into one file). If the same output is exported again, is the ROP
    reused rather than piled up. Are the color/resolution options actually reflected in the parameters

**Every registered tool is called, none left out.** Tools that were not called are reported
as `uncalled` and the test fails.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "COPTEST_JSON:"
"""Only the single line with this prefix is read by the test, because it is mixed with Houdini's own output."""


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_cop", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # The test needs to know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    hou.hipFile.clear(suppress_save_prompt=True)
    hou.playbar.setFrameRange(1, 24)

    out: dict[str, object] = {"registered": sorted(registered)}
    tmp = Path(tempfile.mkdtemp(prefix="hmcp_cop_test_")).as_posix()

    # --- Network ----------------------------------------------------------
    img = hou.node("/img")
    net = img.createNode("copnet", "regression_cop")

    noise = net.createNode("worleynoise", "cell_noise")
    noise.setDisplayFlag(True)

    blur = net.createNode("blur", "smooth_noise")
    blur.setInput(0, noise, 0)  # Mono -> Mono, a matching connection

    sopimport = net.createNode("sopimport", "bad_geo_source")
    mismatched = net.createNode("blur", "mismatched_input")
    mismatched.setInput(0, sopimport, 0)  # Geometry -> Mono, a mismatching connection

    # A mismatching connection nested inside a subnet - if validate_cop_network looked only at direct
    # children it would skip this node (audit finding).
    nested_subnet = net.createNode("subnet", "nested_group")
    nested_sopimport = nested_subnet.createNode("sopimport", "nested_bad_geo_source")
    nested_mismatched = nested_subnet.createNode("blur", "nested_mismatched_input")
    nested_mismatched.setInput(0, nested_sopimport, 0)  # Geometry -> Mono, nested

    # A ROP COP (`rop_image`, hou.RopNode) inside a copnet - it has no inputDataTypes(), so
    # validate_cop_network died with AttributeError (re-audit finding).
    in_net_rop = net.createNode("rop_image", "in_net_image_rop")
    in_net_rop.setInput(0, blur, 0)
    # A top-level Cop/output that the user places - it was dropped entirely because its type name is "output".
    top_output = net.createNode("output", "final_output")
    top_output.setInput(0, blur, 0)

    # --- preview (existing implementation) ------------------------------------
    preview = run("cop_preview", nodes=[noise.path() + ":dist1", noise.path() + ":id"])
    out["preview"] = {"has_data": preview is not None}

    layer_info = run("cop_layer_info", path=noise.path())
    out["layer_info"] = {
        "outputs": len(layer_info["outputs"]),
        "first_output_name": layer_info["outputs"][0]["name"],
        "first_output_image": layer_info["outputs"][0]["image"],
    }

    # --- validate_cop_network ----------------------------------------------
    validation = run("validate_cop_network", path=net.path(), cook=True)
    out["validate"] = {
        "ok": validation["ok"],
        "node_count": validation["node_count"],
        "issue_kinds": sorted({issue["kind"] for issue in validation["issues"]}),
        "mismatch_nodes": sorted(
            issue["node"] for issue in validation["issues"] if issue["kind"] == "type_mismatch"
        ),
        "disconnected_count": len(validation["disconnected_inputs"]),
        "nodes": validation["nodes"],
    }

    try:
        call["validate_cop_network"](path="/obj")
        out["not_a_network_message"] = ""
    except Exception as exc:
        out["not_a_network_message"] = str(exc)

    # --- export_cop_layers ---------------------------------------------------
    # Single output, one frame at the current frame.
    single = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1"],
        file_pattern=f"{tmp}/single.exr",
        frame_range=None,
        comment="Regression: single output export",
    )
    single_file = single["outputs"][0]["files"][0]
    out["export_single"] = {
        "rop": single["outputs"][0]["rop"],
        "type_info": single["outputs"][0]["type_info"],
        "raw": single["outputs"][0]["raw"],
        "exists": single_file["exists"],
        "resolution": single_file.get("resolution"),
        "channels": single_file.get("channels"),
    }

    # Export the same output again - the ROP must be reused, not piled up.
    single_again = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1"],
        file_pattern=f"{tmp}/single_v2.exr",
        frame_range=None,
        comment="Regression: single output export v2",
    )
    out["export_reused_rop"] = single_again["outputs"][0]["rop"] == single["outputs"][0]["rop"]

    # Two outputs, three frames - the files must come out separately per output (channels are not mixed).
    multi = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1", "id"],
        file_pattern=f"{tmp}/{{output}}.$F4.exr",
        frame_range=[1, 3],
        comment="Regression: multi output multi frame export",
    )
    out["export_multi"] = {
        "output_count": len(multi["outputs"]),
        "output_names": [entry["output"] for entry in multi["outputs"]],
        "file_counts": [len(entry["files"]) for entry in multi["outputs"]],
        "all_exist": all(f["exists"] for entry in multi["outputs"] for f in entry["files"]),
        "dist1_channels": multi["outputs"][0]["files"][0]["channels"],
        "id_channels": multi["outputs"][1]["files"][0]["channels"],
        "dist1_channel_names": multi["outputs"][0]["files"][0]["channel_names"],
        "id_channel_names": multi["outputs"][1]["files"][0]["channel_names"],
        "distinct_files": len({f["path"] for entry in multi["outputs"] for f in entry["files"]}) == 6,
    }

    # color override.
    raw_forced = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1"],
        file_pattern=f"{tmp}/raw_forced.exr",
        frame_range=None,
        comment="Regression: color=raw override",
        color="raw",
    )
    converted_forced = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1"],
        file_pattern=f"{tmp}/converted_forced.exr",
        frame_range=None,
        comment="Regression: color=converted override",
        color="converted",
    )
    out["export_color_override"] = {
        "raw_forced": raw_forced["outputs"][0]["raw"],
        "converted_forced": converted_forced["outputs"][0]["raw"],
    }

    # resolution override.
    resized = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1"],
        file_pattern=f"{tmp}/resized.exr",
        frame_range=None,
        comment="Regression: resolution override",
        resolution=[256, 128],
    )
    out["export_resolution"] = resized["outputs"][0]["files"][0].get("resolution")

    # After a resolution override, export the same (node, output) again without resolution -
    # the ROP is reused, so setres/res1/res2 from the previous call must not remain.
    override_then_default_1 = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1"],
        file_pattern=f"{tmp}/override_then_default_1.exr",
        frame_range=None,
        comment="Regression: resolution override then default",
        resolution=[64, 32],
    )
    override_then_default_2 = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1"],
        file_pattern=f"{tmp}/override_then_default_2.exr",
        frame_range=None,
        comment="Regression: resolution override then default",
    )
    out["export_override_then_default"] = {
        "first_resolution": override_then_default_1["outputs"][0]["files"][0].get("resolution"),
        "second_resolution": override_then_default_2["outputs"][0]["files"][0].get("resolution"),
    }

    # A frame token with braces (${F4}) + several outputs - with str.format, filling in
    # "{output}" would also mistake "${F4}" for a field and raise a KeyError.
    brace_frame = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1", "id"],
        file_pattern=f"{tmp}/{{output}}_brace.${{F4}}.exr",
        frame_range=[1, 2],
        comment="Regression: brace frame token with multiple outputs",
    )
    out["export_brace_frame_token"] = {
        "output_count": len(brace_frame["outputs"]),
        "all_exist": all(f["exists"] for entry in brace_frame["outputs"] for f in entry["files"]),
    }

    # An RGB color layer (typeInfo=Raw) to PNG - if auto writes it as raw it comes out dark
    # (re-audit finding: 0.5 becomes 0.503 in the PNG, 0.737 if converted).
    rgb_const = net.createNode("constant", "albedo_constant")
    rgb_const.parm("signature").set("f3")
    rgb_const.parmTuple("f3").set((0.5, 0.5, 0.5))
    rgb_png = run(
        "export_cop_layers",
        cop_path=rgb_const.path(),
        outputs=["0"],
        file_pattern=f"{tmp}/albedo_auto.png",
        comment="Regression: RGB constant to PNG with auto color",
    )
    rgb_exr = run(
        "export_cop_layers",
        cop_path=rgb_const.path(),
        outputs=["0"],
        file_pattern=f"{tmp}/albedo_auto.exr",
        comment="Regression: RGB constant to EXR with auto color",
    )
    png_entry = rgb_png["outputs"][0]
    exr_entry = rgb_exr["outputs"][0]
    out["export_rgb_auto"] = {
        "png_raw": png_entry["raw"],
        "png_avg": png_entry["files"][0].get("stats", {}).get("avg"),
        "png_warning": png_entry["color_warning"],
        "exr_raw": exr_entry["raw"],
        "exr_warning": exr_entry["color_warning"] or "",
    }

    # file COP: setting only filename gives no outputs; they appear only after pressing addaovs.
    file_cop = net.createNode("file", "reload_albedo")
    file_cop.parm("filename").set(f"{tmp}/albedo_auto.png")
    try:
        call["cop_layer_info"](path=file_cop.path())
        out["file_cop_no_outputs_message"] = ""
    except Exception as exc:
        out["file_cop_no_outputs_message"] = str(exc)
    file_cop.parm("addaovs").pressButton()
    file_info = run("cop_layer_info", path=file_cop.path())
    out["file_cop_after_addaovs"] = [o["name"] for o in file_info["outputs"]] if file_info else []

    # --- Do failure messages say what to do next -----------------------------
    try:
        call["export_cop_layers"](
            cop_path=noise.path(), outputs=["dist1"],
            file_pattern=f"{tmp}/zero_res.exr", comment="bad", resolution=[0, 0],
        )
        out["bad_resolution_message"] = ""
    except Exception as exc:
        out["bad_resolution_message"] = str(exc)

    try:
        call["export_cop_layers"](
            cop_path=noise.path(), outputs=["dist1", "id"],
            file_pattern=f"{tmp}/no_placeholder.exr", frame_range=None,
            comment="bad",
        )
        out["missing_placeholder_message"] = ""
    except Exception as exc:
        out["missing_placeholder_message"] = str(exc)

    try:
        call["export_cop_layers"](
            cop_path=noise.path(), outputs=["dist1"],
            file_pattern=f"{tmp}/no_frame_token.exr", frame_range=[1, 3],
            comment="bad",
        )
        out["missing_frame_token_message"] = ""
    except Exception as exc:
        out["missing_frame_token_message"] = str(exc)

    try:
        call["export_cop_layers"](
            cop_path=noise.path(), outputs=["not_a_real_output"],
            file_pattern=f"{tmp}/x.exr", frame_range=None,
            comment="bad",
        )
        out["bad_output_message"] = ""
    except Exception as exc:
        out["bad_output_message"] = str(exc)

    try:
        call["export_cop_layers"](
            cop_path="/obj", outputs=["dist1"],
            file_pattern=f"{tmp}/x.exr", frame_range=None,
            comment="bad",
        )
        out["not_a_cop_message"] = ""
    except Exception as exc:
        out["not_a_cop_message"] = str(exc)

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
