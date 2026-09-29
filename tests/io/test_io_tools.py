"""houdini_mcp_io 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고 결과를 검사한다(tests/sop 와
같은 방식). 시스템 python 으로도 돌아간다.

여기서 못 박는 것:

  - 팩 독립: PYTHONPATH 에 코어와 io 만 올려도 모든 툴이 등록된다(base 를 import
    하지 않는다)
  - 디스크 출력은 ROP: write_geometry 가 /out Geometry ROP 을 남기고, 같은 대상은
    ROP 을 다시 쓴다
  - frame_range 가 ROP 의 $FSTART/$FEND 식에 지지 않는다(3~5 를 주면 파일이 셋)
  - 백그라운드 실행이 공통 잡 파일 규약대로 잡 파일을 쓴다
  - USD ROP 이 파일을 쓴다(Apprentice 는 .usdnc) — 예전 "안 쓴다" 실측의 정정
  - glTF 내보내기·재독, FBX 는 File SOP 이 아니라 import_fbx 로 간다

실행:
    python -m pytest tests/io -q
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
    """scenario.py 를 이 테스트 전용 이름으로 읽는다(팩마다 scenario.py 가 있어 이름이 겹친다)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_io_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_io")
"""PYTHONPATH 에 올릴 패키지들. base 를 일부러 빼서 팩 독립을 검사한다."""

TIMEOUT = 900


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
    env.pop("HOME", None)  # Git Bash 의 HOME 이 남으면 pref 디렉토리가 빗나간다.
    lib_dirs = [str(REPO / name / f"python{tag}libs") for name in PACKAGES]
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


class IoToolsTest(unittest.TestCase):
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

    def test_pack_does_not_import_base(self) -> None:
        self.assertFalse(self.result["base_imported"])
        self.assertFalse(self.result["base_imported_end"])

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. tests/io/scenario.py 에 호출을 추가하세요.",
        )
        for expected in ("write_geometry", "export_usd", "export_alembic", "export_fbx",
                         "export_gltf", "export_formats", "probe_file", "import_geometry",
                         "import_fbx", "import_scene"):
            self.assertIn(expected, self.result["registered"])

    def test_write_geometry_uses_named_rop(self) -> None:
        single = self.result["write_single"]
        self.assertTrue(single["all_verified"])
        self.assertEqual(single["points"], 8)
        self.assertEqual(single["rop_type"], "geometry")
        self.assertEqual(single["rop_comment"], "Regression single frame write")

    def test_write_geometry_guards(self) -> None:
        self.assertIn("error", self.result["write_again"])
        self.assertIn("export_usd", self.result["write_usd_reject"]["error"])
        self.assertFalse(self.result["write_empty"]["all_verified"])

    def test_frame_range_beats_rop_expressions(self) -> None:
        seq = self.result["write_seq"]
        self.assertEqual(seq["files"], ["wall.0003.bgeo.sc", "wall.0004.bgeo.sc", "wall.0005.bgeo.sc"])
        self.assertTrue(seq["all_verified"])
        self.assertTrue(seq["rop_reused"])

    def test_background_leaves_user_hip_alone(self) -> None:
        """백그라운드 실행은 사본을 읽힌다. 사용자 .hip 을 저장하지 않는다."""
        state = self.result["hip_untouched"]
        before, after = state["before"], state["after"]
        self.assertTrue(before["unsaved"], "시나리오가 세션을 더럽히지 못했습니다")
        self.assertEqual(after["path"], before["path"])
        self.assertEqual(after["digest"], before["digest"])
        self.assertEqual(after["mtime_ns"], before["mtime_ns"])
        self.assertTrue(after["unsaved"], "\"저장 안 됨\" 상태가 사라졌습니다 - 씬이 저장됐습니다")
        self.assertFalse(after["backup_dir"], "$HIP/backup 사본이 사용자 폴더에 남았습니다")

    def test_background_writes_job_file(self) -> None:
        bg = self.result["background"]
        for key in ("job", "pack", "kind", "node", "pid", "log", "expected_outputs",
                    "frame_range", "started", "progress_regex"):
            self.assertIn(key, bg["job_keys"])
        self.assertEqual(bg["pack"], "houdini_mcp_io")
        self.assertEqual(bg["kind"], "rop")
        self.assertEqual(bg["frame_range"], [1.0, 2.0, 1.0])
        if bg.get("finished") and bg.get("returncode") == 0:
            # 출력은 $HIP/bg 로 걸었다. 사본을 읽은 백그라운드가 $HIP 을 원래 씬
            # 디렉토리로 되돌렸어야 여기에 쓴다.
            self.assertEqual(bg["files"], ["wall.0001.bgeo.sc", "wall.0002.bgeo.sc"])

    def test_usd_rop_writes_and_verifies(self) -> None:
        usd = self.result["usd"]
        self.assertTrue(usd["verified"])
        self.assertEqual(usd["rop_type"], "usd_rop")
        self.assertEqual(usd["up_axis"], "Y")
        self.assertEqual(usd["default_prim"], "/wall_body")
        if self.result["license"].startswith("Apprentice"):
            self.assertEqual(usd["file"], "wall.usdnc")
        self.assertFalse(self.result["usd_sidecar"])
        self.assertEqual(self.result["usd_anim"]["start"], 1.0)
        self.assertEqual(self.result["usd_anim"]["end"], 3.0)
        self.assertTrue(self.result["usd_lop"]["verified"])
        self.assertFalse(self.result["usd_empty"]["verified"])

    def test_gltf_export(self) -> None:
        gltf = self.result["gltf"]
        self.assertTrue(gltf["verified"])
        self.assertEqual(gltf["triangles"], 12)
        self.assertEqual(gltf["container"], "glb")
        self.assertTrue(self.result["gltf_obj"]["verified"])

    def test_gltf_object_export_ignores_sibling_null(self) -> None:
        # 회귀: /obj 에 null 이 있으면 OBJ 내보내기가 메시 0 개였다(ROP 이 마지막 뿌리만 쓴다).
        obj = self.result["gltf_obj"]
        self.assertEqual(obj["meshes"], 1)
        self.assertEqual(obj["node_names"], ["castle"])
        self.assertEqual(obj["objpath"], "/obj/castle")
        self.assertIn("has 2 root objects", self.result["gltf_multi_root"]["error"])
        self.assertEqual(self.result["gltf_single_root"], {"verified": True, "meshes": 1})

    def test_alembic_fbx_license(self) -> None:
        if self.result["license"].startswith("Apprentice"):
            self.assertTrue(self.result["abc"]["refused"])
            self.assertTrue(self.result["fbx"]["refused"])
        else:
            self.assertTrue(self.result["abc"]["verified"])
            self.assertTrue(self.result["fbx"]["verified"])
            self.assertEqual(self.result["fbx"]["scope"], "sop")
            self.assertTrue(self.result["fbx"]["binary"])

    def test_probe_file_kinds(self) -> None:
        probe = self.result["probe"]
        self.assertEqual(probe["bgeo"]["kind"], "geometry")
        self.assertEqual(probe["glb"]["kind"], "gltf")
        self.assertEqual(probe["glb"]["content"]["triangles"], 12)
        self.assertEqual(probe["fbx"]["kind"], "fbx")
        self.assertTrue(probe["fbx"]["content"]["signature_ok"])
        self.assertFalse(probe["fbx"]["content"]["binary"])
        self.assertIn("import_fbx", probe["fbx"]["note"])
        self.assertEqual(probe["abc"]["kind"], "alembic")
        self.assertGreater(probe["abc"]["content"]["points"], 0)
        self.assertEqual(probe["seq"]["file_count"], 3)

    def test_import_paths(self) -> None:
        self.assertTrue(self.result["import_glb"]["type"].startswith("gltf"))
        self.assertGreater(self.result["import_glb"]["points"], 0)
        self.assertIn("import_character", self.result["import_fbx_reject"]["error"])
        fbx = self.result["import_fbx"]
        self.assertEqual(fbx["subnet_name"], "tri_fbx")
        self.assertEqual(fbx["comment"], "Regression FBX scene import")
        self.assertEqual(fbx["counts"].get("geometry"), 1)
        # 손으로 만든 최소 FBX 는 geo 오브젝트만 들이고 SOP 을 만들지 않는다(실측).
        # 점 수는 실제 FBX 로 GUI 에서 확인한다.
        self.assertGreaterEqual(self.result["import_scene"]["total_added"], 1)


if __name__ == "__main__":
    unittest.main()
