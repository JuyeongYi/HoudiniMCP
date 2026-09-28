"""houdini_mcp_cop 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/chop 가 쓰는 방식과 같다.

이 팩은 `houdini_mcp_base` 를 import 하지 않는다(팩 독립 규칙) - 그래서
PYTHONPATH 에도 `houdini_mcp_base` 를 올리지 않는다(test_cop_tools.py 참고).
여기서 확인하는 것:

  - `cop_node_ports` 가 만들기 전에 포트 이름·데이터 타입을 주고, 씬에 흔적을
    남기지 않는가(임시 copnet 이 지워지는가)
  - `validate_cop_network` 가 실제로 타입이 안 맞는 연결(Geometry -> Mono)을
    잡고, 맞는 연결(Mono -> Mono)은 통과시키는가. 연결 안 된 입력도 보고하는가
  - `export_cop_layers` 가 `image` ROP 으로 실제 파일을 쓰고, 다시 읽은 해상도·
    채널·통계가 맞는가. 출력을 두 개 요청하면 파일도 두 개가 되는가(한 파일에
    채널이 섞이지 않는가). 같은 출력을 다시 내보내면 ROP 이 쌓이지 않고
    재사용되는가. color/resolution 옵션이 실제로 파라미터에 반영되는가

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "COPTEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_cop"))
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

    hou.hipFile.clear(suppress_save_prompt=True)
    hou.playbar.setFrameRange(1, 24)

    out: dict[str, object] = {"registered": sorted(registered)}
    tmp = Path(tempfile.mkdtemp(prefix="hmcp_cop_test_")).as_posix()

    # --- 네트워크 ---------------------------------------------------------
    img = hou.node("/img")
    net = img.createNode("copnet", "regression_cop")

    noise = net.createNode("worleynoise", "cell_noise")
    noise.setDisplayFlag(True)

    blur = net.createNode("blur", "smooth_noise")
    blur.setInput(0, noise, 0)  # Mono -> Mono, 맞는 연결

    sopimport = net.createNode("sopimport", "bad_geo_source")
    mismatched = net.createNode("blur", "mismatched_input")
    mismatched.setInput(0, sopimport, 0)  # Geometry -> Mono, 안 맞는 연결

    # subnet 안에 중첩된, 타입이 안 맞는 연결 - validate_cop_network 가 직속
    # 자식만 보면 이 노드를 건너뛴다(감사 지적).
    nested_subnet = net.createNode("subnet", "nested_group")
    nested_sopimport = nested_subnet.createNode("sopimport", "nested_bad_geo_source")
    nested_mismatched = nested_subnet.createNode("blur", "nested_mismatched_input")
    nested_mismatched.setInput(0, nested_sopimport, 0)  # Geometry -> Mono, 중첩

    # copnet 안의 ROP COP(`rop_image`, hou.RopNode) - inputDataTypes() 가 없어
    # validate_cop_network 가 AttributeError 로 죽었다(재감사 지적).
    in_net_rop = net.createNode("rop_image", "in_net_image_rop")
    in_net_rop.setInput(0, blur, 0)
    # 사용자가 놓는 최상위 Cop/output - 타입 이름 "output" 이라 통째로 빠졌었다.
    top_output = net.createNode("output", "final_output")
    top_output.setInput(0, blur, 0)

    # --- preview (기존 구현) ------------------------------------------------
    preview = run("cop_preview", nodes=[noise.path() + ":dist1", noise.path() + ":id"])
    out["preview"] = {"has_data": preview is not None}

    layer_info = run("cop_layer_info", path=noise.path())
    out["layer_info"] = {
        "outputs": len(layer_info["outputs"]),
        "first_output_name": layer_info["outputs"][0]["name"],
        "first_output_image": layer_info["outputs"][0]["image"],
    }

    # --- cop_node_ports: 만들기 전에 포트를 본다 ----------------------------
    before_children = sorted(c.name() for c in img.children())
    ports = run("cop_node_ports", node_type="worleynoise")
    after_children = sorted(c.name() for c in img.children())
    out["node_ports"] = {
        "label": ports["label"],
        "input_names": [p["name"] for p in ports["inputs"]],
        "output_names": [p["name"] for p in ports["outputs"]],
        "output_types": [p["data_type"] for p in ports["outputs"]],
        "no_scene_trace": before_children == after_children,
    }

    rop_ports = run("cop_node_ports", node_type="rop_image")
    out["rop_ports"] = {
        "input_names": [p["name"] for p in rop_ports["inputs"]],
        "note": rop_ports.get("note", ""),
    }

    try:
        call["cop_node_ports"](node_type="totally_not_a_real_cop_type")
        out["bad_node_type_message"] = ""
    except Exception as exc:
        out["bad_node_type_message"] = str(exc)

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
    # 단일 출력, 현재 프레임 한 장.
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

    # 같은 출력을 다시 내보낸다 - ROP 이 쌓이지 않고 재사용돼야 한다.
    single_again = run(
        "export_cop_layers",
        cop_path=noise.path(),
        outputs=["dist1"],
        file_pattern=f"{tmp}/single_v2.exr",
        frame_range=None,
        comment="Regression: single output export v2",
    )
    out["export_reused_rop"] = single_again["outputs"][0]["rop"] == single["outputs"][0]["rop"]

    # 출력 둘, 프레임 셋 - 파일이 출력마다 따로 나와야 한다(채널이 섞이지 않는다).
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

    # color 오버라이드.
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

    # resolution 오버라이드.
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

    # resolution 오버라이드 뒤 같은 (노드, 출력) 을 resolution 없이 다시 내보낸다 -
    # ROP 이 재사용되므로 이전 호출의 setres/res1/res2 가 남아 있으면 안 된다.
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

    # 중괄호가 있는 프레임 토큰(${F4}) + 여러 출력 - str.format 을 썼으면
    # "{output}" 을 채우다가 "${F4}" 도 필드로 오인해 KeyError 가 났다.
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

    # RGB 색 레이어(typeInfo=Raw)를 PNG 로 - auto 가 raw 로 쓰면 어둡게 나온다
    # (재감사 지적: 0.5 가 PNG 에 0.503 로, 변환하면 0.737).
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

    # file COP: filename 만 걸어서는 출력이 없고, addaovs 를 눌러야 생긴다.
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

    # --- 실패 메시지가 다음에 무엇을 할지 알려 주는가 ------------------------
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
