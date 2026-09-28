"""houdini_mcp_cop 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, **분석이 정답과 맞는지**
검사한다. tests/chop 와 같은 방식이다 - 시스템 python 으로도 돌아간다.

PYTHONPATH 에 `houdini_mcp_base` 를 올리지 않는다 - 이 팩이 정말로 base 없이
도는지(팩 독립 규칙) 이 테스트 자체가 증명한다.

여기서 못 박는 것:

  - `cop_node_ports` 가 씬에 흔적을 남기지 않는다는 것
  - `validate_cop_network` 가 Geometry -> Mono 처럼 실제로 안 되는 연결만 잡고,
    Mono -> Mono 는 통과시킨다는 것
  - `export_cop_layers` 가 실제 파일을 쓰고, 다시 읽은 해상도·채널이 맞는다는 것
  - 출력을 여럿 요청하면 파일도 따로따로 나온다는 것(한 파일에 채널이 안 섞인다)
  - 같은 출력을 다시 내보내면 ROP 이 재사용된다는 것(안 쌓인다는 것)
  - 실패 메시지가 다음에 무엇을 할지 알려 준다는 것

실행:
    python -m pytest tests/cop -q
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
    """시나리오를 **고유한 모듈 이름**으로 읽는다.

    팩마다 tests/<팩>/scenario.py 를 두므로 `from scenario import ...` 로 읽으면
    먼저 읽힌 팩의 것이 sys.modules["scenario"] 를 차지한다(tests/chop 참고).
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_cop_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_scenario = _load_scenario()
MARKER = _scenario.MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_cop")
"""PYTHONPATH 에 올릴 패키지들. `houdini_mcp_base` 를 넣지 않는다 - 이 팩은 그것
없이 돌아야 한다(팩 독립 규칙, docs/design/handoff/_common.md)."""

TIMEOUT = 300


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
        # 한국어 에러 메시지를 찍는다. 로케일 기본 코덱(Windows 한국어는 cp949)으로
        # 읽으면 디코딩에서 깨진다.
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


class CopToolsTest(unittest.TestCase):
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
            "cop_preview",           # preview
            "cop_layer_info",        # preview
            "cop_node_ports",        # network
            "validate_cop_network",  # network
            "export_cop_layers",     # export
        ):
            self.assertIn(expected, names)

    def test_every_registered_tool_was_called(self) -> None:
        """등록만 되고 한 번도 불리지 않은 툴이 없어야 한다."""
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. "
            "tests/cop/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    # ---- preview (기존 구현이 여전히 도는가) -------------------------------

    def test_preview_and_layer_info_still_work(self) -> None:
        self.assertTrue(self.result["preview"]["has_data"])
        info = self.result["layer_info"]
        self.assertGreaterEqual(info["outputs"], 5)  # worleynoise: dist1/dist2/border/center/id
        self.assertTrue(info["first_output_image"])

    # ---- cop_node_ports -----------------------------------------------------

    def test_node_ports_reports_types_before_creation(self) -> None:
        ports = self.result["node_ports"]
        self.assertEqual(ports["label"], "Worley Noise")
        self.assertIn("dist1", ports["output_names"])
        self.assertIn("id", ports["output_names"])
        self.assertIn("pos", ports["input_names"])
        # 데이터 타입이 출력마다 다르다는 것이 이 툴의 핵심이다.
        self.assertIn("Mono", ports["output_types"])
        self.assertIn("ID", ports["output_types"])

    def test_node_ports_leaves_no_trace(self) -> None:
        self.assertTrue(self.result["node_ports"]["no_scene_trace"])

    def test_bad_node_type_message_points_at_finder(self) -> None:
        message = self.result["bad_node_type_message"]
        self.assertIn("list_node_types", message)
        self.assertIn("Cop", message)

    # ---- validate_cop_network -------------------------------------------

    def test_validate_catches_real_type_mismatch_only(self) -> None:
        validate = self.result["validate"]
        self.assertFalse(validate["ok"])
        # 4(직속) + rop_image + output + subnet 자신 + subnet 안 노드 2개 + subnet 의
        # 자동 inputs/outputs 프록시 2개 = 11. 프록시와 output 은 타입 대조만 건너뛰고
        # 에러·경고는 본다.
        self.assertEqual(validate["node_count"], 11)
        self.assertIn("/img/regression_cop/in_net_image_rop", validate["nodes"])
        self.assertIn("/img/regression_cop/final_output", validate["nodes"])
        self.assertIn("type_mismatch", validate["issue_kinds"])
        self.assertIn("error", validate["issue_kinds"])
        # Mono -> Mono 로 이은 smooth_noise 는 안 걸려야 한다(오검출 없음). subnet
        # 안에 중첩된 안 맞는 연결은 재귀적으로 잡혀야 한다(감사 지적).
        self.assertEqual(
            validate["mismatch_nodes"],
            [
                "/img/regression_cop/mismatched_input",
                "/img/regression_cop/nested_group/nested_mismatched_input",
            ],
        )
        self.assertGreater(validate["disconnected_count"], 0)

    def test_node_ports_on_rop_cop_explains_instead_of_crashing(self) -> None:
        rop = self.result["rop_ports"]
        self.assertEqual(rop["input_names"], ["input1"])
        self.assertIn("RopNode", rop["note"])

    def test_not_a_network_message_explains_scope(self) -> None:
        message = self.result["not_a_network_message"]
        self.assertIn("COP 네트워크가 아닙니다", message)

    # ---- export_cop_layers: 파일이 실제로 맞는가 ---------------------------

    def test_single_output_export_writes_a_verified_file(self) -> None:
        single = self.result["export_single"]
        self.assertTrue(single["exists"])
        self.assertEqual(single["resolution"], [1024, 1024])
        self.assertEqual(single["channels"], 1)
        # dist1 은 typeInfo=Raw 라 자동으로 raw 여야 한다.
        self.assertTrue(single["raw"])

    def test_export_reuses_the_same_rop_node(self) -> None:
        """같은 (COP 노드, 출력) 을 다시 내보내면 ROP 이 새로 쌓이지 않는다."""
        self.assertTrue(self.result["export_reused_rop"])

    def test_multi_output_export_writes_separate_files(self) -> None:
        multi = self.result["export_multi"]
        self.assertEqual(multi["output_count"], 2)
        self.assertEqual(sorted(multi["output_names"]), ["dist1", "id"])
        self.assertEqual(multi["file_counts"], [3, 3])
        self.assertTrue(multi["all_exist"])
        # 여섯 개(2 출력 x 3 프레임)가 전부 다른 경로여야 한다 - 채널이 한 파일로
        # 안 섞였다는 뜻이다.
        self.assertTrue(multi["distinct_files"])
        self.assertEqual(multi["dist1_channels"], 1)
        self.assertEqual(multi["id_channels"], 1)
        self.assertTrue(multi["dist1_channel_names"][0].startswith("dist1"))
        self.assertTrue(multi["id_channel_names"][0].startswith("id"))

    def test_color_override_sets_raw_flag_both_ways(self) -> None:
        override = self.result["export_color_override"]
        self.assertTrue(override["raw_forced"])
        self.assertFalse(override["converted_forced"])

    def test_resolution_override_changes_the_written_file(self) -> None:
        self.assertEqual(self.result["export_resolution"], [256, 128])

    def test_resolution_override_does_not_stick_after_default_call(self) -> None:
        """ROP 재사용 시 이전 호출의 resolution 오버라이드가 남지 않아야 한다."""
        data = self.result["export_override_then_default"]
        self.assertEqual(data["first_resolution"], [64, 32])
        self.assertEqual(data["second_resolution"], [1024, 1024])

    def test_brace_frame_token_with_multiple_outputs(self) -> None:
        """${F4} 처럼 중괄호가 있는 프레임 토큰은 .format 기반 치환이면 KeyError 가 났다."""
        data = self.result["export_brace_frame_token"]
        self.assertEqual(data["output_count"], 2)
        self.assertTrue(data["all_exist"])

    def test_rgb_raw_layer_to_png_is_color_converted_by_auto(self) -> None:
        """constant(RGB) 는 typeInfo=Raw 다. PNG 로는 auto 가 sRGB 로 변환해야 한다."""
        data = self.result["export_rgb_auto"]
        self.assertFalse(data["png_raw"])
        self.assertIsNone(data["png_warning"])
        self.assertGreater(data["png_avg"][0], 0.7)  # 선형 0.5 -> sRGB 약 0.735
        # EXR 은 선형 포맷이라 raw 로 두되 경고한다.
        self.assertTrue(data["exr_raw"])
        self.assertIn('color="converted"', data["exr_warning"])

    def test_file_cop_outputs_come_from_addaovs(self) -> None:
        self.assertIn("addaovs", self.result["file_cop_no_outputs_message"])
        self.assertIn("C", self.result["file_cop_after_addaovs"])

    # ---- 실패가 다음에 무엇을 할지 알려 주는가 ------------------------------

    def test_bad_resolution_message_shows_an_example(self) -> None:
        message = self.result["bad_resolution_message"]
        self.assertIn("[2048, 2048]", message)

    def test_missing_placeholder_message_shows_an_example(self) -> None:
        message = self.result["missing_placeholder_message"]
        self.assertIn("{output}", message)

    def test_missing_frame_token_message_warns_about_overwriting(self) -> None:
        message = self.result["missing_frame_token_message"]
        self.assertIn("$F4", message)

    def test_bad_output_message_lists_real_outputs(self) -> None:
        message = self.result["bad_output_message"]
        self.assertIn("dist1", message)
        self.assertIn("id", message)

    def test_not_a_cop_message_explains(self) -> None:
        message = self.result["not_a_cop_message"]
        self.assertIn("Copernicus", message)


if __name__ == "__main__":
    unittest.main()
