"""houdini_mcp_lop 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 스테이지 결과가 기대한 값인지
검사한다. tests/package_order 와 같은 방식이다 — 시스템 python 으로도 돌아간다.

여기서 못 박는 것:

  - 팩 독립: PYTHONPATH 에 base 없이 코어와 lop 만 올려도 전부 등록·동작한다
  - 모든 등록 툴이 한 번 이상 불린다
  - `_control` 이 none 인 속성(섀도)을 걸면 set 으로 올라가 실제로 쓰인다
  - create_light 가 스테이지에 안 쓰인 속성(Spotlight 꺼진 셰이핑)을 경고로 알린다
  - set_usd_attribute(values=...) 가 여러 속성을 노드 하나(Undo 하나)로 걸고, 속성을
    정의한 API 스키마(ShapingAPI)를 찾아 적용한다. 프림이 갖지 않고 API 도 정의하지
    않는 이름(다른 타입의 속성 포함)이 하나라도 있으면 노드 없이 실패한다
  - prim_info 의 light 섹션 키(USD 이름)가 그대로 set_usd_attribute 로 돌아간다
  - 카메라 프레이밍·라이트 리그 배치가 대상·카메라 기준으로 맞는다
  - 레이아웃 쓰기(절대 변환, 활성/비활성, SOP 들여오기)가 스테이지에 반영된다
  - 실패 메시지가 다음에 무엇을 할지 알려 준다

실행:
    python -m pytest tests/lop -q
"""

from __future__ import annotations

import importlib.util
import json
import math
import os
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "package_order"))

from harness import HoudiniNotFound, find_hfs, hython_path, python_tag  # noqa: E402


def _load_scenario():
    """scenario.py 를 이 테스트 전용 이름으로 읽는다(팩마다 같은 파일명이라서)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_lop_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_lop")
"""PYTHONPATH 에 올릴 패키지들. base 를 넣지 않는다 - 팩 독립을 여기서 확인한다."""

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


class LopToolsTest(unittest.TestCase):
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
            "tests/lop/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(sorted(self.result["called"]), sorted(self.result["registered"]))

    def test_registers_without_base(self) -> None:
        names = set(self.result["registered"])
        for expected in ("stage_info", "usd_schema_info", "set_prim_transform",
                         "create_camera", "set_light_link", "create_light_rig",
                         "validate_stage"):
            self.assertIn(expected, names)
        self.assertNotIn("list_variants", names)
        # 라이트 값 읽기·쓰기는 prim_info / set_usd_attribute 하나씩이다(한 개념에 툴 하나).
        self.assertNotIn("set_light", names)
        self.assertNotIn("light_info", names)

    # --- 레이아웃 -----------------------------------------------------------

    def test_import_sop_into_empty_stage(self) -> None:
        imported = self.result["import_sop"]
        self.assertTrue(imported["resolved"])
        self.assertEqual(imported["children"], ["mesh_0"])
        self.assertEqual(imported["rewired"], [])
        self.assertEqual(imported["source"]["prims"], 6)

    def test_set_prim_transform_is_absolute(self) -> None:
        local = self.result["transform_local"]
        self.assertAlmostEqual(local["before"]["translate"][0], 1.0, places=5)
        for got, want in zip(local["world"], (0.0, 3.0, 0.0)):
            self.assertAlmostEqual(got, want, places=5)

    def test_set_prim_transform_world_space(self) -> None:
        placed = self.result["transform_world"]
        for got, want in zip(placed["world"], (4.0, 0.0, 0.0)):
            self.assertAlmostEqual(got, want, places=4)
        self.assertAlmostEqual(placed["after"]["rotate"][1], 45.0, places=3)

    def test_prim_active_round_trip(self) -> None:
        self.assertEqual(self.result["deactivate"], [{"path": "/world/crate", "active": False}])
        self.assertEqual(self.result["reactivate"], [{"path": "/world/crate", "active": True}])

    # --- 조회·스키마 ---------------------------------------------------------

    def test_schema_info_gives_types_and_parm_names(self) -> None:
        light = self.result["schema_sphere_light"]
        self.assertEqual(light["name"], "SphereLight")
        self.assertEqual(light["pattern"], "%type:UsdLuxSphereLight")
        intensity = {p["name"]: p for p in light["properties"]}["inputs:intensity"]
        self.assertEqual(intensity["type"], "float")
        self.assertEqual(intensity["lop_parm"], "xn__inputsintensity_i0a")
        self.assertIn("inputs:shaping:cone:angle", self.result["schema_shaping"])
        self.assertIn("Mesh", self.result["schema_abstract"])
        self.assertIn("SphereLight", self.result["schema_list"])
        self.assertIn("SphereLight", self.result["messages"]["schema_unknown"])

    def test_attribute_round_trip_and_hints(self) -> None:
        radius = self.result["radius_after"]
        self.assertEqual(radius["set"], {"radius": 2.0})
        self.assertEqual(radius["types"], {"radius": "double"})
        self.assertEqual(radius["applied"], [])
        self.assertTrue(radius["node"].endswith("/set_radius"))
        self.assertIn("radius", self.result["messages"]["attr_missing"])
        self.assertIn("usd_schema_info", self.result["messages"]["attr_missing"])
        self.assertIn("type_name", self.result["messages"]["attr_missing"])
        self.assertIn("float3", self.result["messages"]["attr_bad_type"])

    def test_schema_typed_attribute_applies_its_api(self) -> None:
        typed = self.result["schema_typed_attr"]
        self.assertEqual(typed["types"], {"inputs:shaping:focus": "float"})
        self.assertEqual(typed["applied"], ["ShapingAPI"])
        self.assertAlmostEqual(typed["set"]["inputs:shaping:focus"], 0.5, places=5)

    def test_variant_switch_changes_value(self) -> None:
        self.assertTrue(self.result["reference"]["resolved"])
        self.assertEqual(self.result["variant"], "big")
        self.assertEqual(self.result["variant_radius"], 10.0)
        self.assertIn("reference", self.result["arcs"])

    # --- 카메라 -------------------------------------------------------------

    def test_camera_frames_target(self) -> None:
        cam = self.result["camera"]
        framing = cam["framing"]
        center = framing["center"]
        # direction [0,0,1] - 카메라가 대상 정면(+Z)에 선다.
        self.assertAlmostEqual(cam["world"][0], center[0], places=4)
        self.assertAlmostEqual(cam["world"][1], center[1], places=4)
        self.assertGreater(cam["world"][2], center[2] + framing["radius"])
        self.assertAlmostEqual(cam["focal"], 35.0, places=4)
        self.assertAlmostEqual(cam["v_ap"] / cam["h_ap"], 1080 / 1920, places=3)
        # 바운드 구가 세로 화각 안에 든다.
        half = math.radians(cam["vfov"]) / 2.0
        self.assertLessEqual(framing["radius"] / math.sin(half), framing["distance"] + 1e-6)
        self.assertLess(cam["clip"][0], framing["distance"] - framing["radius"])
        self.assertIn("frame_prims", self.result["messages"]["camera_direction_alone"])

    # --- 라이트 -------------------------------------------------------------

    def test_create_light_raises_none_controls(self) -> None:
        parms = {p["usd"]: p for p in self.result["create_light"]["parms"]}
        shadow = parms["inputs:shadow:color"]
        self.assertEqual(shadow["control"]["was"], "none")
        self.assertEqual(shadow["control"]["now"], "set")
        self.assertIn("inputs:radius", parms)

    def test_create_light_reports_attributes_missing_from_stage(self) -> None:
        # Spotlight 토글이 꺼진 light LOP 은 셰이핑을 쓰지 않는다. 그 이름만 경고에 실린다.
        warnings = self.result["create_light"]["warnings"]
        missed = [w for w in warnings if "not written to the stage" in w]
        self.assertEqual(len(missed), 1, warnings)
        self.assertIn("inputs:shaping:cone:angle", missed[0])
        self.assertIn("set_usd_attribute", missed[0])
        self.assertNotIn("inputs:radius", missed[0])
        self.assertNotIn("inputs:shadow:color", missed[0])

    def test_light_rig_follows_camera(self) -> None:
        rig = self.result["rig"]
        self.assertEqual(rig["count"], 4)
        center = rig["reference"]["center"]
        placements = {p["name"]: p for p in rig["placements"]}
        # 카메라가 +Z 에 있으므로 key 는 +X(오른쪽)·+Z(앞), rim 은 -Z(뒤)다.
        self.assertGreater(placements["key_light"]["translate"][0], center[0])
        self.assertGreater(placements["key_light"]["translate"][2], center[2])
        self.assertLess(placements["fill_light"]["translate"][0], center[0])
        self.assertLess(placements["rim_light"]["translate"][2], center[2])

    def test_values_set_several_attributes_in_one_node(self) -> None:
        tuned = self.result["values_set"]
        self.assertEqual(tuned["new_nodes"], 1)
        self.assertEqual(tuned["set"]["inputs:intensity"], 8.0)
        self.assertAlmostEqual(tuned["set"]["inputs:diffuse"], 0.8, places=5)
        self.assertEqual(tuned["set"]["inputs:shaping:cone:angle"], 40.0)
        self.assertIs(tuned["set"]["inputs:shadow:enable"], False)
        self.assertEqual(tuned["types"]["inputs:shaping:cone:angle"], "float")
        # 섀도 API 는 light LOP 이 이미 적용했으므로 셰이핑만 새로 적용된다.
        self.assertEqual(tuned["applied"], ["ShapingAPI"])
        self.assertEqual(tuned["warnings"], [])

    def test_values_call_is_one_undo_step(self) -> None:
        tuned = self.result["values_set"]
        self.assertEqual(tuned["undo_top"], "MCP: Set USD attributes")
        self.assertEqual(tuned["undo_second"], tuned["undo_top_before"])
        undone = self.result["values_undo"]
        self.assertTrue(undone["node_gone"])
        self.assertEqual(undone["intensity"], 5.0)
        self.assertFalse(undone["shaping_applied"])
        self.assertTrue(self.result["values_redo"])

    def test_prim_info_light_section(self) -> None:
        self.assertFalse(self.result["prim_info"]["has_light"])
        section = self.result["light_section"]
        self.assertEqual(section["light_type"], "sphere")
        attrs = section["attributes"]
        for name in ("inputs:intensity", "inputs:exposure", "inputs:color",
                     "inputs:enableColorTemperature", "inputs:colorTemperature",
                     "inputs:normalize", "inputs:diffuse", "inputs:specular", "inputs:radius"):
            self.assertIn(name, attrs)
        self.assertEqual(attrs["inputs:intensity"], 8.0)
        self.assertAlmostEqual(attrs["inputs:radius"], 0.2, places=5)
        # 모양 속성은 그 라이트 타입의 것만, 셰이핑·섀도는 따로 묶인다.
        self.assertNotIn("inputs:width", attrs)
        self.assertFalse(any(n.startswith(("inputs:shaping:", "inputs:shadow:")) for n in attrs))
        shaping, shadow = section["shaping"], section["shadow"]
        self.assertTrue(shaping["applied"])
        self.assertEqual(shaping["attributes"]["inputs:shaping:cone:angle"], 40.0)
        self.assertEqual(shaping["attributes"]["inputs:shaping:ies:file"], "")
        self.assertTrue(shadow["applied"])
        self.assertIs(shadow["attributes"]["inputs:shadow:enable"], False)
        for link in ("light_link", "shadow_link"):
            self.assertEqual(set(section[link]), {"include_root", "includes", "excludes"})
        self.assertEqual(len(section["world_position"]), 3)
        self.assertAlmostEqual(math.hypot(*section["world_direction"]), 1.0, places=5)

    def test_light_section_round_trips_into_set_usd_attribute(self) -> None:
        trip = self.result["round_trip"]
        self.assertEqual(trip["set"], trip["sent"])
        self.assertIn("inputs:shaping:cone:angle", trip["sent"])
        self.assertEqual(trip["intensity"], 6.0)
        self.assertEqual(trip["applied"], [])
        self.assertEqual(trip["warnings"], [])

    def test_attribute_of_other_light_type_fails_with_owners(self) -> None:
        message = self.result["messages"]["attr_other_light_type"]
        self.assertIn("Nothing was authored: 1 of 2", message)
        self.assertIn("'inputs:radius'", message)
        self.assertIn("DistantLight", message)
        self.assertIn("SphereLight", message)
        self.assertIn("type_name", message)
        self.assertNotIn("'inputs:angle'", message)

    def test_set_usd_attribute_form_errors(self) -> None:
        messages = self.result["messages"]
        both = messages["attr_both_forms"]
        self.assertIn("not both", both)
        self.assertIn("values", both)
        self.assertIn("values", messages["attr_no_form"])
        self.assertIn("name + value", messages["attr_no_form"])
        self.assertIn("type_name only works with name + value", messages["attr_values_type_name"])
        # inputs:brightness 는 라이트 필터(KarmaGelLightFilter)의 것이라 라이트에는 쓰지 않는다.
        unknown = messages["attr_values_unknown"]
        self.assertIn("Nothing was authored: 1 of 2", unknown)
        self.assertIn("'inputs:brightness'", unknown)
        self.assertIn("type_name", unknown)
        self.assertNotIn("'inputs:intensity'", unknown)
        ambiguous = messages["attr_ambiguous_api"]
        self.assertIn("several API schemas", ambiguous)
        self.assertIn("MeshLightAPI", ambiguous)
        self.assertIn("type_name", ambiguous)
        self.assertIn("relationship", messages["attr_relationship"])
        self.assertIn("set_light_link", messages["attr_relationship"])
        self.assertEqual(self.result["rejected_new_nodes"], 0)

    def test_light_link_excludes_geometry(self) -> None:
        link = self.result["light_link"]
        self.assertEqual(link["collection"]["excludes"], ["/world/crate"])
        self.assertTrue(link["collection"]["include_root"])
        self.assertTrue(any(p.startswith("/world/crate") for p in link["unlinked"]))
        self.assertIn("/world/ball", link["linked"])

    def test_validate_sees_camera_and_lights(self) -> None:
        check = self.result["validate"]
        self.assertGreaterEqual(check["camera_count"], 1)
        self.assertGreaterEqual(check["light_count"], 5)
        self.assertNotIn("no_camera", check["kinds"])
        self.assertNotIn("no_lights", check["kinds"])


if __name__ == "__main__":
    unittest.main()
