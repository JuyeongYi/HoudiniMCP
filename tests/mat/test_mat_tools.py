"""houdini_mcp_mat 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 결과가 기대한 값인지
검사한다. tests/package_order 와 같은 방식이다 — 시스템 python 으로도 돌아간다.

여기서 못 박는 것:

  - 팩이 houdini_mcp_base 없이 등록·동작한다 (팩 독립)
  - assign_material 이 분기가 아니라 끼워 넣기(splice)를 하고, 디스플레이
    노드에서 확인한다. 하류가 할당을 지우면 verified=false
  - assign_texture 가 노멀맵에 mtlxnormalmap 을 끼우고, 높이맵을
    mtlxdisplacement 에 잇는다
  - list_color_spaces 가 기본 메뉴를 읽으려고 씬에 노드를 만들지 않는다
  - MaterialX 저장·재독·복원 왕복

실행:
    python -m pytest tests/mat -q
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
    """scenario.py 를 이 테스트 전용 이름으로 읽는다(다른 팩의 scenario 와 충돌 방지)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_mat_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_mat")
"""PYTHONPATH 에 올릴 패키지들. base 를 일부러 빼 팩 독립을 함께 확인한다."""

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
        # 시나리오가 한국어 에러 메시지를 찍는다. 로케일 기본 코덱으로 읽으면 깨진다.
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


class MatToolsTest(unittest.TestCase):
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

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. "
            "tests/mat/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(sorted(self.result["called"]), sorted(self.result["registered"]))

    def test_removed_tools_stay_removed(self) -> None:
        """다른 팩으로 흡수된 툴이 다시 생기지 않는다(툴 중복 불허)."""
        names = set(self.result["registered"])
        # 셰이더 잇기·포트·그래프는 base 의 connect_nodes / disconnect_input /
        # node_info(ports) / network_graph 가 맡는다. list_presets 는
        # list_material_presets 로 개명됐다(base list_node_presets 와 혼동).
        for gone in ("texture_info", "set_material_parms", "texture_parm_colorspaces",
                     "shader_graph", "connect_shader", "disconnect_shader",
                     "shader_inputs", "list_presets"):
            self.assertNotIn(gone, names)

    def test_create_material_wires_surface(self) -> None:
        self.assertTrue(self.result["create"]["surface_shader"].endswith("mtlxstandard_surface"))
        self.assertFalse(self.result["create"]["karma_exportable"])

    def test_normal_map_goes_through_normalmap(self) -> None:
        texture = self.result["texture"]
        self.assertEqual(len(texture["normal_inserted"]), 1)
        self.assertTrue(texture["normal_source_type"].startswith("mtlxnormalmap"))
        self.assertEqual(texture["normal_texture_signature"], "vector3")

    def test_height_map_goes_to_displacement(self) -> None:
        texture = self.result["texture"]
        self.assertEqual(texture["height_shader_type"], "mtlxdisplacement")
        self.assertEqual(texture["height_source"], [texture["height_texture"]])
        self.assertEqual(self.result["rebuilt_displacement_type"], "mtlxdisplacement")

    def test_normal_on_displacement_says_what_to_do(self) -> None:
        message = self.result["normal_on_displacement_message"]
        self.assertIn("output='surface'", message)

    def test_default_colorspace_menu_without_scene_change(self) -> None:
        menu = self.result["colorspace_default_menu"]
        self.assertGreater(menu["values"], 0)
        self.assertEqual(menu["created_nodes"], 0)
        self.assertTrue(self.result["colorspace_set"])
        self.assertIn("list_color_spaces", self.result["bad_colorspace_message"])

    def test_validate_and_preset_round_trip(self) -> None:
        self.assertTrue(self.result["validate"]["valid"], self.result["validate"]["problems"])
        self.assertTrue(self.result["saved"]["valid"])
        self.assertEqual(self.result["saved"]["suffix"], ".mtlx")
        self.assertEqual(self.result["preset_count"], 1)
        self.assertGreater(self.result["loaded_nodes"], 0)

    def test_sop_assignment_is_spliced_and_verified_downstream(self) -> None:
        sop = self.result["assign_sop"]
        self.assertEqual(sop["rewired"], ["/obj/castle/OUT"])
        self.assertEqual(sop["out_input"], sop["assign_node"])
        self.assertEqual(sop["verified_at"], "/obj/castle/OUT")
        self.assertTrue(sop["verified"])
        self.assertEqual(self.result["list_sop"], {"/mat/wall_stone": 6})

    def test_sop_assignment_dropped_downstream_is_not_verified(self) -> None:
        dropped = self.result["assign_sop_dropped"]
        self.assertFalse(dropped["verified"])
        self.assertIn("downstream", dropped["hint"])

    def test_lop_assignment_is_spliced_and_bound_on_stage(self) -> None:
        lop = self.result["assign_lop"]
        self.assertEqual(lop["rewired"], ["/stage/OUT"])
        self.assertEqual(lop["out_input"], lop["assign_node"])
        self.assertEqual(lop["verified_at"], "/stage/OUT")
        self.assertTrue(lop["verified"])
        self.assertEqual(lop["bound"], ["/wall_cube"])
        self.assertEqual(self.result["list_lop"], {lop["material"]: 1})

    def test_obj_assignment(self) -> None:
        self.assertTrue(self.result["assign_obj"])


if __name__ == "__main__":
    unittest.main()
