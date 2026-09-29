"""houdini_mcp_hda 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 결과가 기대한 값인지
검사한다. tests/sop 와 같은 방식이다 - 시스템 python 으로도 돌아간다.

hda 팩은 base 를 import 하지 않는다(팩 독립, `_common.md` 결정 1). PACKAGES 에
`houdini_mcp_base` 를 올리지 않는 것 자체가 그 회귀를 잡는다 - base 를 참조하는
코드가 남아 있으면 PYTHONPATH 에 없는 모듈을 import 하려다 scenario 가
`errors` 로 실패한다.

여기서 못 박는 것:

  - base 를 import 하지 않고도 팩이 통째로 동작한다(팩 독립)
  - 편집 루프(collapse_to_subnet -> create_hda -> set_hda_editable ->
    save_hda_contents)가 왕복한다
  - edit_hda_parm 이 promote_parm 이 건 식을 깨지 않고 라벨/기본값을 고친다
  - validate_hda 의 inputs/test_input 와이어링(object_merge 경로 포함)
  - set_hda_section 이 알려지지 않은 이벤트 섹션 이름에 경고를 붙인다
  - set_hda_options 가 min/max 입력 개수를 구운 뒤에도 바꾼다
  - 실패 메시지가 다음에 무엇을 할지 알려 준다

실행:
    python -m pytest tests/hda -q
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
    """scenario.py 를 이 테스트 전용 이름으로 읽는다.

    팩마다 tests/<팩>/scenario.py 를 두므로 `from scenario import ...` 로 읽으면
    먼저 읽힌 쪽이 sys.modules["scenario"] 를 차지한다(sop 테스트의 주석 참고).
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_hda_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_hda")
"""PYTHONPATH 에 올릴 패키지들. base 를 올리지 않는다 - 팩 독립을 이 목록 자체로 못 박는다."""

TIMEOUT = 600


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
        # 시나리오가 한국어 에러 메시지를 찍는다. 로케일 기본 코덱(Windows 한국어
        # 환경은 cp949)으로 읽으면 디코딩에서 깨진다.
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


class HdaToolsTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            find_hfs()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = _run_scenario()

    def test_no_step_failed(self) -> None:
        self.assertEqual(self.result["errors"], {})

    def test_every_module_registers(self) -> None:
        names = set(self.result["registered"])
        for expected in (
            "create_hda",           # create
            "add_hda_parm",         # interface
            "collapse_to_subnet",   # edit_loop
            "hda_sections",         # sections
            "install_hda",          # manage
            "expand_hda",           # vcs
            "validate_hda",         # check
        ):
            self.assertIn(expected, names)

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. "
            "tests/hda/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    def test_collapse_to_subnet_groups_both_nodes(self) -> None:
        children = self.result["collapsed_children"]
        self.assertIn("wall_box", children)
        self.assertIn("spare_sphere", children)

    def test_create_hda_bakes_with_requested_metadata(self) -> None:
        self.assertEqual(self.result["baked_type"], "hdatest::wall_builder::1.0")
        self.assertEqual(self.result["baked_inputs"], {"min": 0, "max": 0})

    def test_add_hda_parm_reports_component_names(self) -> None:
        self.assertEqual(self.result["added_component_names"], ["wall_height"])

    def test_edit_hda_parm_changes_label_in_place(self) -> None:
        self.assertEqual(self.result["edited_label"], "Wall Height (m)")

    def test_promote_parm_links_all_vector_components(self) -> None:
        self.assertEqual(
            sorted(self.result["promoted_component_names"]),
            ["box_sizex", "box_sizey", "box_sizez"],
        )
        self.assertEqual(self.result["promoted_links"], 3)

    def test_reorder_hda_parms_matches_requested_order(self) -> None:
        self.assertEqual(self.result["reorder_now"], ["box_size", "wall_height"])

    def test_remove_hda_parm_removes_requested_name(self) -> None:
        self.assertEqual(self.result["removed_parm"], "wall_height")
        self.assertNotIn("wall_height", self.result["top_level_after_edits"])
        self.assertIn("box_size", self.result["top_level_after_edits"])

    def test_edit_loop_saves_contents_from_unlocked_instance(self) -> None:
        self.assertTrue(self.result["editable"])
        self.assertTrue(self.result["contents_saved_to"])
        self.assertEqual(
            self.result["contents_save_note"], "Add extra detail sphere for variation"
        )

    def test_save_hda_contents_does_not_overwrite_definition_comment(self) -> None:
        # save_hda_contents 는 정의 코멘트(에셋 설명)가 아니라 note 만 결과에
        # 담아야 한다 - note 가 정의 코멘트를 덮어쓰던 회귀를 잡는다.
        self.assertEqual(
            self.result["comment_before_save"], self.result["comment_after_save"]
        )
        self.assertNotEqual(
            self.result["comment_after_save"], "Add extra detail sphere for variation"
        )

    def test_save_hda_contents_bakes_inner_node_into_definition(self) -> None:
        # 정의에 실제로 구워졌는지는 그 정의의 다른 인스턴스에도 extra_detail 이
        # 나타나는지로 확인한다.
        self.assertIn("extra_detail", self.result["new_instance_children"])

    def test_set_hda_options_changes_are_reported(self) -> None:
        self.assertEqual(
            self.result["options_hidden_changed"],
            {
                "preferred": True,
                "hidden": True,
                "tab_submenu": ["Krafton", "Regression"],
            },
        )
        # hidden=True 는 세션에도 hou.NodeType.setHidden(True) 를 걸어 바로
        # 반영해야 한다(정의의 Tools.shelf 저장과 별개).
        self.assertTrue(self.result["options_hidden_session_hidden"])
        self.assertEqual(
            self.result["options_inputs_changed"],
            {
                "hidden": False,
                "tab_submenu": ["Krafton", "Regression"],
                "min_inputs": 1,
                "max_inputs": 1,
                "label": "Wall Builder (Regression)",
                "icon": "SOP_subnet",
            },
        )

    def test_validate_hda_notes_missing_required_input(self) -> None:
        self.assertIn("input", self.result["validate_no_input_note"])

    def test_validate_hda_wires_test_input_directly(self) -> None:
        wired = self.result["validate_test_input_wired"]
        self.assertEqual(len(wired), 1)
        self.assertEqual(wired[0]["kind"], "test_input")
        self.assertTrue(self.result["validate_test_input_cooked"])

    def test_validate_hda_wires_cross_network_input_via_object_merge(self) -> None:
        wired = self.result["validate_cross_input_wired"]
        self.assertEqual(len(wired), 1)
        self.assertEqual(wired[0]["kind"], "object_merge")

    def test_hda_info_reflects_set_hda_options(self) -> None:
        self.assertEqual(self.result["hda_info_inputs"], {"min": 1, "max": 1})
        self.assertTrue(self.result["hda_info_preferred"])
        self.assertEqual(self.result["hda_info_icon"], "SOP_subnet")

    def test_set_hda_section_writes_and_reads_back(self) -> None:
        self.assertIn("greet", self.result["python_module_contents"])

    def test_set_hda_section_warns_on_unknown_event_name(self) -> None:
        self.assertIn("OnCreated", self.result["typo_section_warning"])

    def test_save_as_hda_bumps_version_in_type_name(self) -> None:
        self.assertEqual(self.result["copied_new_type"], "hdatest::wall_builder::2.0")

    def test_install_uninstall_reload_round_trip(self) -> None:
        self.assertIn("hdatest::wall_builder::2.0", self.result["uninstalled_types"])
        self.assertGreaterEqual(self.result["installed_count"], 1)
        self.assertGreaterEqual(self.result["reloaded_count"], 1)
        self.assertGreaterEqual(self.result["listed_matched_files"], 1)

    def test_expand_and_collapse_hda_round_trip(self) -> None:
        self.assertEqual(self.result["expanded_opaque"], [])
        self.assertIn(
            "hdatest::wall_builder::1.0", self.result["roundtrip_type_names"]
        )

    def test_collapse_to_subnet_rejects_taken_name(self) -> None:
        message = self.result["collapse_clash_message"]
        self.assertIn("wall_builder", message)
        self.assertIn("already", message)

    def test_promote_parm_relocks_instance(self) -> None:
        self.assertTrue(self.result["promote_relocked"])
        self.assertFalse(self.result["promote_instance_editable"])
        self.assertTrue(self.result["promote_instance_matches"])

    def test_edit_hda_parm_casts_int_range(self) -> None:
        self.assertEqual(self.result["int_range_after_edit"], [1, 20])

    def test_menu_default_accepts_token_and_index(self) -> None:
        self.assertEqual(self.result["menu_default_after_add"], 1)
        self.assertEqual(self.result["menu_default_after_edit"], 2)
        self.assertEqual(self.result["menu_default_after_index_edit"], 0)
        message = self.result["menu_bad_token_message"]
        self.assertIn("marble", message)
        self.assertIn("stone", message)

    def test_ramp_is_a_leaf_not_a_folder(self) -> None:
        self.assertEqual(self.result["ramp_kind"], "ramp")
        self.assertEqual(self.result["ramp_label"], "Wall Profile")
        self.assertIn("profile", self.result["validate_expected_parms"])
        self.assertFalse(
            [n for n in self.result["validate_expected_parms"] if "#" in n]
        )

    def test_validate_hda_ok_with_ramp_and_menu(self) -> None:
        self.assertEqual(self.result["validate_test_input_missing"], [])
        self.assertTrue(self.result["validate_test_input_ok"])

    def test_help_section_defaults_to_text(self) -> None:
        self.assertEqual(self.result["help_language"], "text")
        self.assertIsNone(self.result["help_is_python_flag"])

    def test_edit_hda_parm_failure_says_what_to_do(self) -> None:
        message = self.result["edit_missing_message"]
        self.assertIn("no_such_parm", message)
        self.assertIn("box_size", message)


if __name__ == "__main__":
    unittest.main()
