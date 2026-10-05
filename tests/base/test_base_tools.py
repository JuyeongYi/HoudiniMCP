"""houdini_mcp_base 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 결과가 기대한 값인지 검사한다.
tests/sop 과 같은 방식이다 - 시스템 python 으로도 돌아간다.

여기서 못 박는 것:

  - 등록된 툴이 전부 호출된다(시나리오에서 빠뜨리면 실패)
  - set_parms / create_node 가 벡터·메뉴 토큰·라벨·인덱스를 받고, 틀리면 후보를 준다
  - create_node 가 실패하면 노드를 남기지 않는다(원자성)
  - run_rop 이 $FSTART/$FEND 식이 걸린 전체 범위를 범위 없이 돌리지 않는다
  - 백그라운드 ROP·캐시가 잡 파일을 남기고 job_status 로 끝까지 따라갈 수 있다
  - cancel_job 이 도는 잡을 끊고, job_status 가 요약 파일(TOP 규약)을 싣는다
  - connect_nodes 가 포트 이름을 받고, VOP/COP 에서 Houdini 가 변환 못 하는 타입은 거절한다
  - node_info / node_type_info 의 ports 가 포트 이름·데이터 타입·연결을 준다
  - network_graph 가 직접 연결과 간접 참조를 한 edge 스키마로 준다
  - create_node(report=True) 가 CHOP 이면 채널 요약을 준다
  - delete_unused 가 참조되는 노드를 지키고, 플래그 없는 네트워크는 거절한다
  - 설치본 도움말(nodes.zip)에서 노드 요약과 파라미터 설명을 읽는다
  - make_video 가 OpenGL ROP 으로 프레임을 굽는다

실행:
    python -m pytest tests/base -q
"""

from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "package_order"))

from harness import HoudiniNotFound, find_hfs, hython_path, python_tag  # noqa: E402


def _load_scenario():
    """시나리오 모듈을 팩 전용 이름으로 읽는다(tests/rig 의 주석 참고)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_base_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_SCENARIO = _load_scenario()
MARKER = _SCENARIO.MARKER
GUI_ONLY = _SCENARIO.GUI_ONLY

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_base")
"""PYTHONPATH 에 올릴 패키지들. 팩은 서버 레지스트리가 있어야 등록된다."""

TIMEOUT = 900


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
    # Git Bash 의 HOME 이 남아 있으면 pref 디렉토리가 빗나간다(harness 주석 참고).
    env.pop("HOME", None)
    lib_dirs = [str(REPO / name / f"python{tag}libs") for name in PACKAGES]
    existing = env.get("PYTHONPATH")
    if existing:
        lib_dirs.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(lib_dirs)

    proc = subprocess.run(
        [str(hython_path(hfs)), str(Path(__file__).with_name("scenario.py"))],
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT,
    )
    for line in proc.stdout.splitlines():
        if line.startswith(MARKER):
            return json.loads(line[len(MARKER):])
    raise AssertionError(
        f"시나리오가 결과를 내지 않았습니다 (exit {proc.returncode}).\n"
        f"--- stdout ---\n{proc.stdout[-4000:]}\n--- stderr ---\n{proc.stderr[-4000:]}"
    )


class BaseToolsTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            find_hfs()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = _run_scenario()

    # ---- 등록과 호출 -----------------------------------------------------

    def test_no_step_failed(self) -> None:
        self.assertEqual(self.result["errors"], {})

    def test_every_module_registers(self) -> None:
        names = set(self.result["registered"])
        for expected in (
            "scene_info", "create_node", "list_parms", "press_button", "list_node_presets",
            "get_transform", "node_references", "explain_node", "network_overview",
            "geometry_stats", "attrib_stats", "write_cache", "run_rop", "job_status",
            "viewport_snapshot", "make_video", "visualize_attribute", "list_node_types",
            "save_scene", "list_dependencies", "list_takes", "cook_node",
            "set_keyframes", "run_python", "cancel_job",
            "create_network", "undo", "redo", "set_update_mode", "sample_volume", "compare_volumes",
            "measure_geometry",
        ):
            self.assertIn(expected, names)

    def test_merged_tools_are_gone(self) -> None:
        """병합으로 없앤 툴이 다시 생기지 않는다(툴 중복 불허)."""
        names = set(self.result["registered"])
        for removed in (
            "sample_points", "scene_path", "houdini_version", "node_flags", "spare_parms",
            "get_parms", "find_referencing_nodes", "cook_status", "validate_scene",
            "run_hscript", "take_includes", "node_type_help", "set_keyframe",
            "scene_context", "select_by_pattern", "frame_all",
        ):
            self.assertNotIn(removed, names)

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. tests/base/scenario.py 에 추가하세요.",
        )

    def test_gui_only_tools_explain_missing_ui(self) -> None:
        self.assertEqual(sorted(self.result["gui_messages"]), sorted(GUI_ONLY))

    # ---- 생성·파라미터 ---------------------------------------------------

    def test_create_node_takes_vectors_and_menu_labels(self) -> None:
        self.assertEqual(self.result["box_type"], "polymesh")
        report = self.result["create_report"]
        self.assertEqual(report["delta"]["points"], 0)
        self.assertAlmostEqual(report["after"]["bbox"]["center"][1], 1.0, places=5)
        self.assertEqual(self.result["create_flags"], {"display": True, "render": True})

    def test_create_node_is_atomic(self) -> None:
        self.assertEqual(self.result["create_bad_parm_left_nodes"], 0)
        self.assertIn("sizex", self.result["create_bad_parm"])
        self.assertIn("node not created", self.result["create_bad_parm"])
        # 표시 플래그가 없는 ROP 에 display=True 를 줘도 노드가 남지 않는다.
        self.assertIn("has no display flag", self.result["create_display_no_flag"])
        self.assertFalse(self.result["create_display_left"])

    def test_bad_type_suggests(self) -> None:
        message = self.result["create_bad_type"]
        self.assertIn("box", message)
        self.assertIn("list_node_types", message)

    def test_menu_tokens_and_indices(self) -> None:
        self.assertEqual(self.result["set_menu_token"][0]["value"], "primitive")
        self.assertEqual(self.result["class_after_index"], "point")
        self.assertIn("primitive", self.result["bad_menu_message"])
        self.assertIn("sizex", self.result["bad_name_message"])
        self.assertIn("list_parms", self.result["bad_name_message"])
        self.assertEqual(self.result["string_menu_index"], "beta")
        self.assertEqual(self.result["int_menu_token"], "mesh")
        self.assertIn("out of range", self.result["int_menu_out_of_range"])
        self.assertIn("keyframe", self.result["keyframe_warning"])
        self.assertNotIn("bezier", self.result["keyframe_warning"])

    def test_buttons_and_ramps_are_routed(self) -> None:
        self.assertIn("press_button", self.result["button_message"])
        self.assertIn("set_ramp", self.result["ramp_via_set_parms"])
        self.assertEqual(self.result["press_button"]["pressed"], "reload")
        keys = self.result["set_ramp"]["keys"]
        self.assertEqual(len(keys), 3)
        self.assertEqual(keys[1]["interp"], "constant")
        self.assertIn("not a button", self.result["press_not_button"])

    def test_parm_discovery(self) -> None:
        self.assertEqual(self.result["list_parms_search"], ["sizex", "sizey", "sizez"])
        self.assertEqual(self.result["parm_info_menu"]["menu_source"], "instance")
        self.assertTrue(self.result["parm_info_menu"]["menu_strict"])
        self.assertIn("wall_height", self.result["spare_only"])
        self.assertIn("lock_parm", self.result["locked_parm"])

    # ---- 포트·연결 -------------------------------------------------------

    def test_connect_by_port_name(self) -> None:
        self.assertEqual(self.result["connect_by_name"],
                         {"input_index": 1, "input_name": "input2", "output_index": 0})
        self.assertIn("input1", self.result["connect_bad_port"])
        vop = self.result["vop_connect"]
        self.assertEqual(vop["input_name"], "base_color")
        self.assertEqual(vop["type_check"]["to_type"], "color")
        self.assertTrue(vop["type_check"]["compatible"])
        self.assertTrue(self.result["vop_converted"]["converted"])

    def test_typed_mismatch_is_refused(self) -> None:
        self.assertIn("Not connected", self.result["vop_mismatch"])
        self.assertIn("mtlxconvert", self.result["vop_mismatch"])
        self.assertFalse(self.result["vop_mismatch_left_wire"])
        self.assertIn("ID", self.result["cop_mismatch"])
        self.assertTrue(self.result["cop_connect"]["compatible"])

    def test_ports(self) -> None:
        ports = self.result["node_info_ports"]
        self.assertTrue(ports["typed"])
        self.assertEqual(ports["base_color"]["data_type"], "color")
        self.assertTrue(ports["base_color"]["connected_from"].endswith("/base_tex"))
        self.assertEqual(ports["base_color"]["from_output"], "out")
        cut = self.result["disconnect_by_name"]
        self.assertTrue(cut["disconnected_from"].endswith("/base_tex"))
        self.assertEqual(len(cut["value_now_in_effect"]), 3)
        self.assertIn(("id", "ID"), [tuple(p) for p in self.result["type_ports_cop"]])
        self.assertIn("RopNode", self.result["type_ports_rop_image_note"])

    def test_network_graph_one_edge_schema(self) -> None:
        wire = self.result["graph_vop_edge"]
        self.assertEqual(wire["kind"], "input")
        self.assertEqual(wire["to_input_name"], "coat_color")
        self.assertEqual(wire["from_output_name"], "out")
        ref = self.result["graph_reference_edge"]
        self.assertEqual(ref["parm"], "objpath1")
        self.assertEqual(ref["from"], "/obj/regression/referenced_sphere")

    def test_chop_report(self) -> None:
        report = self.result["chop_report"]
        self.assertEqual(report["channel_count"], 1)
        self.assertEqual(report["channels"][0]["name"], "chan1")
        self.assertIn("std", report["channels"][0])

    def test_set_selection_by_pattern(self) -> None:
        self.assertEqual(self.result["select_pattern"], ["/obj/regression/wall_body", "/obj/regression/wall_body_copy"])
        self.assertIn("pattern", self.result["select_nothing"])

    def test_set_selection_empty_paths_clears(self) -> None:
        self.assertEqual(self.result["select_cleared"], 0)

    # ---- 지오메트리 ------------------------------------------------------

    def test_geometry_reads_obj_display_sop(self) -> None:
        self.assertEqual(self.result["geometry_stats_obj"], "/obj/regression/attrs_wrangle")

    def test_groups_and_arrays(self) -> None:
        self.assertEqual(self.result["list_groups"]["point"][0]["count"], 28)
        self.assertEqual(self.result["group_members"]["count"], 28)
        self.assertEqual(self.result["attribute_values_array"], [[0, 1], [1, 1]])
        self.assertEqual(self.result["attrib_stats"]["size"], 3)
        self.assertEqual(self.result["prim_intrinsics"]["typename"], "Poly")

    def test_time_queries_do_not_move_the_playhead(self) -> None:
        heights = self.result["geometry_over_time"]
        self.assertAlmostEqual(heights[0], 0.0, places=4)
        self.assertAlmostEqual(heights[-1], 5.0, places=4)
        self.assertAlmostEqual(self.result["stats_at_24"], 5.0, places=4)
        self.assertEqual(self.result["current_frame_after"], 1.0)

    def test_vector_keyframes_expand(self) -> None:
        self.assertEqual(self.result["set_keyframes"]["keys_written"], 6)
        self.assertEqual(self.result["clear_expression"]["removed_keyframes"], 1)

    # ---- 참조·정리 -------------------------------------------------------

    def test_used_by_finds_object_merge(self) -> None:
        self.assertIn("/obj/merge_holder/pull_sphere", self.result["used_by"])
        # 식 안의 상대 경로는 식을 가진 노드 기준으로 푼다.
        self.assertEqual(self.result["relative_used_by"], ["/obj/rel_user"])

    def test_delete_unused_keeps_referenced(self) -> None:
        dry = self.result["delete_unused_dry"]
        self.assertTrue(dry["dry_run"])
        self.assertTrue(self.result["referenced_kept"])
        self.assertTrue(self.result["junk_listed"])
        self.assertTrue(self.result["leftover_removed"])
        self.assertTrue(self.result["relative_kept"])
        self.assertTrue(self.result["relative_survived"])
        self.assertIn("no display/render flags", self.result["delete_unused_flagless"])
        self.assertNotIn("scan_truncated", dry)
        self.assertTrue(self.result["delete_unused_capped_flag"])
        self.assertIn("stopped at its limit", self.result["delete_unused_capped"])

    # ---- 발견 ------------------------------------------------------------

    def test_offline_help(self) -> None:
        self.assertIn("box", self.result["type_summary"].lower())
        self.assertTrue(any("Size" in text for text in self.result["type_help"]))
        self.assertEqual(self.result["explain_purpose"]["help_source"], "nodes.zip:sop/box.txt")

    def test_intent_search_finds_fracture(self) -> None:
        self.assertTrue(any("fracture" in name for name in self.result["query_fracture"]))
        self.assertTrue(all("/" not in name for name in self.result["query_fracture"]))

    def test_catalog(self) -> None:
        entry = self.result["base_entry"]
        self.assertGreater(entry["tool_count"], 50)
        self.assertTrue(entry["loaded"])
        self.assertTrue(entry["always_loaded"])
        self.assertEqual(self.result["describe_tool"]["pack"], "houdini_mcp_base")
        self.assertTrue(self.result["describe_tool"]["undoable"])

    # ---- 출력 ------------------------------------------------------------

    def test_run_rop_refuses_expression_range(self) -> None:
        self.assertIn("frame_range", self.result["rop_range_refused"])
        self.assertIn("1-2", self.result["rop_range_refused"])

    def test_run_rop_inspects_outputs(self) -> None:
        outputs = self.result["run_rop"]["outputs"]
        self.assertEqual(len(outputs), 2)
        self.assertTrue(all(o["exists"] for o in outputs))
        self.assertEqual(outputs[0]["geometry"]["points"], 56)

    def test_background_jobs_finish(self) -> None:
        self.assertEqual(self.result["jobs_timed_out"], [])
        states = {job: data["state"] for job, data in self.result["jobs_finished"].items()}
        self.assertEqual(len(states), 2)
        self.assertTrue(all(state == "finished" for state in states.values()), states)

    def test_cancel_and_summary(self) -> None:
        self.assertEqual(self.result["job_summary"]["state"], "finished")
        self.assertEqual(self.result["job_summary"]["summary"]["status"]["cooked"], 3)
        self.assertEqual(self.result["cancel_job"], {"cancelled": True, "pack": "houdini_mcp_base"})
        self.assertEqual(self.result["cancel_state"], "cancelled")
        self.assertFalse(self.result["cancel_again"])
        self.assertIn("job_status", self.result["cancel_unknown"])

    def test_write_cache(self) -> None:
        self.assertEqual(self.result["write_cache"], 2)
        # file_path 를 생략하면 실제로 쓰는 sopoutput 경로를 본다.
        self.assertEqual(self.result["write_cache_default"], 1)
        self.assertIn(self.result["cache_status_default"], ("up_to_date", "present"))
        self.assertEqual(self.result["clear_cache_default"], 1)
        self.assertEqual(self.result["filecache_fragments_listed"], [])

    def test_filename_input_parms_are_not_outputs(self) -> None:
        # filename 은 ROP 이 아닌 노드(File COP, heightfield_file)에서는 입력이다.
        self.assertEqual(
            self.result["filename_inputs_listed"], {"heightfield_file": "input", "cop_file": "input"}
        )

    def test_make_video_rejects_non_camera(self) -> None:
        message = self.result.get("make_video_not_camera")
        if message is None:
            self.skipTest("ffmpeg 이 없어 make_video 를 돌리지 않았습니다.")
        self.assertIn("not a camera", message)
        self.assertIn("video_cam", message)

    def test_make_video_uses_opengl_rop(self) -> None:
        video = self.result["make_video"]
        if video is None:
            self.skipTest("FFMPEG_BIN_PATH 가 없어 영상은 건너뛰었습니다.")
        self.assertEqual(video["source"]["kind"], "opengl_rop")
        self.assertEqual(video["frames"], 3)

    def test_scene_round_trip(self) -> None:
        self.assertTrue(self.result["reloaded_has_regression"])
        self.assertIn("video", self.result["scene_info"])


    def test_create_network_builds_and_wires(self) -> None:
        built = self.result["network_built"]
        self.assertEqual(built["children"], ["merge_parts", "part_a", "part_b"])
        self.assertEqual(built["inputs"], ["part_a", "part_b"])  # 뒤에 나오는 노드를 앞에서 참조
        self.assertTrue(built["display"])
        self.assertEqual(built["comment"], "Join both parts")
        self.assertEqual(len(built["report_paths"]), 1)  # 끝 노드만 쿡해서 보고한다
        self.assertGreater(built["report_points"], 8)

    def test_create_network_dry_run_leaves_nothing(self) -> None:
        self.assertEqual(self.result["network_dry_run"], {"dry_run": True, "left": 0})

    def test_create_network_is_atomic(self) -> None:
        self.assertEqual(self.result["network_failures_left_nodes"], 0)
        self.assertIn("bad_box", self.result["network_bad_parm"])
        self.assertIn("nothing was created", self.result["network_bad_parm"])
        self.assertIn("nowhere", self.result["network_bad_input"])
        self.assertIn("comment", self.result["network_no_comment"])
        self.assertIn("already exists", self.result["network_name_taken"])

    def test_undo_and_redo_one_tool_call(self) -> None:
        self.assertEqual(self.result["undo_top_label"], "MCP: Create node")
        self.assertEqual(self.result["undo"], {"undone": ["MCP: Create node"], "gone": True})
        self.assertEqual(self.result["redo"], {"redone": ["MCP: Create node"], "back": True})

    def test_undo_stops_at_user_changes(self) -> None:
        guard = self.result["undo_guard"]
        self.assertEqual(guard["undone"], [])
        self.assertTrue(guard["kept"])
        self.assertIn("allow_user_changes", guard["note"])

    def test_update_mode_round_trip(self) -> None:
        self.assertEqual(self.result["update_mode"], {"manual": "manual", "restored": "auto", "read": "auto"})

    def test_update_mode_leaves_no_undo_step(self) -> None:
        """모드 전환 뒤의 undo 가 모드 전환이 아니라 그 앞의 툴 호출을 되돌린다."""
        self.assertEqual(
            self.result["undo_after_mode_switch"], {"undone": ["MCP: Create node"], "gone": True}
        )

    def test_set_parms_runs_callbacks_only_when_asked(self) -> None:
        callbacks = self.result["callbacks"]
        self.assertIsNone(callbacks["without"])  # parm.set() 은 콜백을 부르지 않는다
        self.assertEqual(callbacks["with"], "3.0")
        self.assertEqual(callbacks["listed"], ["gain"])

    def test_attrib_stats_percentiles_and_table(self) -> None:
        self.assertEqual(self.result["percentile_keys"], ["p01", "p50", "p99.9"])
        # 노드 3개. 지오메트리가 비어 P 가 없는 null 은 실패가 아니라 error 줄이다.
        self.assertEqual(self.result["stats_table"]["rows"], 3)
        self.assertTrue(self.result["stats_table"]["has_p50"])

    def test_sample_volume_reads_named_fields(self) -> None:
        sampled = self.result["sample_volume"]
        self.assertEqual(sampled["fields"], ["density", "surface"])
        self.assertGreater(sampled["inside"]["density"], 0.5)
        self.assertLess(sampled["inside"]["surface"], 0.0)  # SDF 안쪽은 음수
        self.assertEqual(sampled["outside"]["density"], 0.0)
        self.assertGreater(sampled["outside"]["surface"], 0.0)
        self.assertEqual(self.result["sample_from_points"], 8)
        self.assertIn("density", self.result["sample_bad_field"])  # 있는 필드를 알려 준다

    def test_sampling_method_changes_the_value(self) -> None:
        """index 는 복셀 값 그대로, linear/smooth/cubic 은 각자 다르게 섞는다(VEX)."""
        modes = self.result["sampling_modes"]
        self.assertEqual(len({round(v, 4) for v in modes.values()}), 4)
        self.assertTrue(all(0.0 < v < 1.1 for v in modes.values()), modes)
        self.assertEqual(self.result["sample_by_voxel_index"], 1.0)
        self.assertIn("world or index", self.result["sample_pixel_space_on_sop"])

    def test_cop_sampling_index_and_linear(self) -> None:
        cop = self.result["cop_sampling"]
        self.assertIn(cop["index"], (cop["p10"], cop["p11"]))  # 섞지 않는다
        self.assertAlmostEqual(cop["linear"], (cop["p10"] + cop["p11"]) / 2, places=5)
        self.assertAlmostEqual(cop["centre"], 0.5, places=2)
        self.assertIn("index", self.result["cop_cubic"])

    def test_sample_volume_reads_cop_layers(self) -> None:
        layer = self.result["sample_cop"]
        self.assertEqual(layer["fields"], ["ramp"])
        self.assertLess(layer["left"]["ramp"][0], 0.01)
        self.assertGreater(layer["right"]["ramp"][0], 0.99)

    def test_compare_volumes_bands(self) -> None:
        compared = self.result["compare_volumes"]
        self.assertEqual(compared["bands"], 4)
        self.assertAlmostEqual(compared["share_sum"], 1.0, places=1)
        # 밀도는 SDF 가 음수(안쪽)인 띠에 몰려 있다.
        self.assertGreater(compared["inside_share"], 0.9)
        self.assertLess(compared["correlation"], 0.0)

    def test_wrangle_code_goes_through_the_vex_package(self) -> None:
        for key in ("wrangle_code_via_set_parms", "wrangle_code_via_create_node"):
            self.assertIn("create_wrangle", self.result[key])
            self.assertIn("load_package", self.result[key])
        self.assertEqual(self.result["wrangle_code_left_nodes"], 0)

    def test_measure_geometry_reports_statistics(self) -> None:
        basic = self.result["measure_basic"]
        self.assertAlmostEqual(basic["min"], -1.0, places=5)
        self.assertAlmostEqual(basic["max"], 1.0, places=5)
        self.assertEqual(basic["elements"], 8)
        self.assertEqual(basic["sample"], 3)
        self.assertEqual(self.result["measure_group"], 4)  # 그룹 밖 요소는 집계에서 빠진다
        self.assertEqual(self.result["measure_frames"], [1.0, 2.0])
        self.assertGreaterEqual(self.result["measure_input_min"], 0.0)
        self.assertEqual(self.result["measure_detail"], {"class": "detail", "value": 8})
        self.assertEqual(self.result["measure_strings"], 2)
        self.assertIn("(1,", self.result["measure_compile_error"])  # 줄,열 위치
        self.assertIn("f@nope", self.result["measure_missing_output"])

    def test_measure_overrides_are_restored(self) -> None:
        override = self.result["measure_override"]
        self.assertAlmostEqual(override["max_during"], 7.0, places=4)  # sizey 4 -> +2, ty 5
        self.assertTrue(override["restored"])
        self.assertEqual(override["size_after"], 2.0)
        self.assertEqual(override["keys_after"], override["keys_before"])
        self.assertTrue(override["undo_unchanged"])

    def test_batch_set_parms_is_atomic(self) -> None:
        batch = self.result["batch_parms"]
        self.assertEqual(batch["nodes"], 2)
        self.assertEqual(batch["sizex"], 1.5)
        self.assertEqual(batch["undo_top"], "MCP: Set parameters")
        self.assertIn("nosuch", self.result["batch_parms_bad"])
        self.assertEqual(self.result["batch_parms_untouched"], 1.5)  # 검증에서 막혀 아무것도 안 걸렸다

    def test_batch_connect_restores_on_failure(self) -> None:
        self.assertEqual(self.result["batch_connect"]["made"], 2)
        self.assertEqual(self.result["batch_connect"]["inputs"], ["part_a", "part_b"])
        self.assertIn("connections[1]", self.result["batch_connect_bad"])
        self.assertEqual(self.result["batch_connect_restored"], ["part_a", "part_b"])

    # ---- annotate: 네트워크 박스, 스티키 노트 --------------------------------------

    def test_network_box_and_sticky_note_are_created(self) -> None:
        created = self.result["annotate_created"]
        self.assertEqual(created["box"]["created"], True)
        self.assertEqual(created["box"]["title"], "Wall body")
        self.assertEqual(sorted(created["box"]["items"]), ["wall_bevel", "wall_body"])
        self.assertEqual(created["box"]["color"], [0.3, 0.4, 0.6])
        self.assertTrue(created["note_text"].startswith("WIP: windows"))
        width, height = created["note_size"]
        self.assertGreater(width, 2.5)  # 가장 긴 줄에 맞춰 기본 폭보다 넓다
        self.assertGreaterEqual(height, 1.0)

    def test_sticky_note_is_placed_beside_anchor_without_overlap(self) -> None:
        self.assertTrue(self.result["annotate_note_right_of_anchor"])
        self.assertEqual(self.result["annotate_note_overlaps"], [])

    def test_reading_tools_list_boxes_and_notes(self) -> None:
        """사람이 그래프에 남긴 설명을 읽기 툴이 보여 준다(노트는 가장 가까운 노드와 함께)."""
        graph = self.result["annotate_graph"]
        self.assertEqual(graph["boxes"], [["Wall body", ["wall_bevel", "wall_body"]]])
        self.assertEqual(graph["notes"], [["WIP: windows are not cut yet.", "OUT_wall"]])
        self.assertEqual(self.result["annotate_overview"], {"boxes": ["Wall body"], "notes": 1})

    def test_network_box_and_note_are_changed(self) -> None:
        changed = self.result["annotate_box_changed"]
        self.assertEqual(changed["created"], False)
        self.assertEqual(changed["title"], "Wall body, beveled")
        self.assertIn("__stickynote1", changed["items"])
        self.assertTrue(changed["minimized"])
        self.assertEqual(self.result["annotate_note_changed"], "Windows are cut now.")
        self.assertEqual(self.result["annotate_layout_refit"], 1)  # 배치 뒤 박스를 다시 맞춘다

    def test_annotate_failures_say_what_to_do(self) -> None:
        self.assertIn("title is empty", self.result["annotate_box_no_title"])
        self.assertIn("No node, sticky note or network box 'nope'", self.result["annotate_box_bad_item"])
        self.assertIn("network_graph", self.result["annotate_box_bad_item"])
        self.assertIn("Boxes there:", self.result["annotate_box_bad_name"])
        self.assertIn("is not a network", self.result["annotate_note_not_network"])
        self.assertIn("Use its parent", self.result["annotate_note_not_network"])
        self.assertIn("not in /obj/annotate_regression", self.result["annotate_box_other_network"])

    def test_removing_a_box_keeps_its_nodes(self) -> None:
        self.assertEqual(
            self.result["annotate_removed"],
            {"boxes_left": 0, "notes_left": 0, "nodes_kept": ["OUT_wall", "wall_bevel", "wall_body"]},
        )

    def test_create_network_box_and_find_by_type(self) -> None:
        box = self.result["network_box"]
        self.assertEqual(box["reported"], "Boxed regression pair")
        self.assertEqual(box["found"], 1)
        self.assertEqual(box["items"], ["boxed_in", "boxed_out"])
        self.assertEqual(self.result["dry_box_left"], 0)
        self.assertIn("part_a", self.result["find_by_type"])
        self.assertNotIn("part_b", self.result["find_by_type"])

    def test_list_attributes_reports_type_info(self) -> None:
        info = self.result["typeinfo"]
        self.assertEqual(info["N"], "normal")
        self.assertEqual(info["Cd"], "color")
        self.assertIsNone(info["dir"])  # 사용자 이름은 선언하지 않으면 type info 가 없다
        self.assertEqual(info["P"], "point")

    def test_list_parms_pattern_takes_several_patterns(self) -> None:
        names = self.result["list_parms_multi"]
        # "size? t?" 는 OR - 크기 성분과 이동 성분이 함께 나와야 한다.
        for expected in ("sizex", "sizey", "sizez", "tx", "ty", "tz"):
            self.assertIn(expected, names)
        self.assertNotIn("rx", names)

if __name__ == "__main__":
    unittest.main()
