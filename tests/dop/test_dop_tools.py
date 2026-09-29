"""houdini_mcp_dop 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 시뮬을 실제로 돌린 결과가
기대한 값인지 검사한다. tests/sop 과 같은 방식이다 — 시스템 python 으로도 돌아간다.

여기서 못 박는 것:

  - base 없이 코어와 이 팩만으로 도는 것(팩 독립)
  - 레시피 표: 설치본에 없는 타입(flipfluidobject)을 표시하고, 컨테이너는 fields 로 되읽는 것
  - 다섯 가지 시뮬(RBD, 파이로, FLIP, Vellum, POP)이 조립한 대로 실제로 풀리는 것
  - 캐시가 Dynamics ROP 으로 구워지고(앞창·백그라운드), File DOP read 로 되읽히는 것
  - 솔버 짝·소스 누락·되읽기 방식 진단
  - 실패 메시지가 다음에 무엇을 할지 알려 주는 것

실행:
    python -m pytest tests/dop -q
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
    spec = importlib.util.spec_from_file_location("houdini_mcp_dop_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_dop")
"""PYTHONPATH 에 올릴 패키지들. base 를 일부러 빼서 팩 독립을 함께 확인한다."""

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


class DopToolsTest(unittest.TestCase):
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
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. tests/dop/scenario.py 에 호출을 추가하세요.",
        )

    def test_absorbed_tools_are_gone(self) -> None:
        names = set(self.result["registered"])
        for gone in ("field_data_types", "dop_node_info"):
            self.assertNotIn(gone, names)
        for new in ("dop_recipes", "add_sim_source", "load_sim_cache"):
            self.assertIn(new, names)

    # --- 레시피 ---------------------------------------------------------
    def test_recipes_mark_missing_types_and_readback(self) -> None:
        recipes = self.result["recipes"]
        self.assertFalse(recipes["flipfluidobject"]["exists"])
        self.assertTrue(recipes["flipobject"]["exists"])
        self.assertEqual(recipes["smokeobject_sparse"]["readback"], "fields")
        self.assertEqual(recipes["rbdobject"]["readback"], "fetch")
        self.assertEqual(recipes["vellumobject"]["source_parms"], ["displaysoppath"])
        self.assertEqual(recipes["popobject"]["source_parms"], [])
        self.assertEqual(
            self.result["recipes_sim_source"],
            {"smokeobject_sparse": "volumesource", "flipobject": "volumesource",
             "popobject": "popsource::2.0", "vellumobject": "vellumsource"},
        )

    # --- RBD ------------------------------------------------------------
    def test_validate_flags_missing_solver_then_ground(self) -> None:
        self.assertTrue(any("solver" in m for m in self.result["validate_empty"]))
        self.assertTrue(any("collider" in m for m in self.result["validate_no_ground"]))
        self.assertTrue(self.result["rbd_validate_ok"])

    def test_rbd_falls(self) -> None:
        rbd = self.result["rbd_test"]
        self.assertLess(rbd["travel"][1], -0.1)
        self.assertEqual(self.result["rbd_readback"], "fetch")
        self.assertEqual(self.result["rbd_objects"], ["box_rbd", "ground_static"])
        # rbdobject 의 divsize(볼륨 충돌 표현)가 낮춰진다.
        self.assertGreaterEqual(rbd["lowered"], 1)

    def test_object_info_groups_subdata_and_gives_creator_comment(self) -> None:
        info = self.result["rbd_info"]
        self.assertEqual(info["creator_comment"], "Falling box")
        self.assertEqual(info["buckets"], ["containers", "fields", "other", "temp_fields"])

    def test_simulation_info_lists_solver_input_labels(self) -> None:
        self.assertIn("Objects", self.result["rbd_solver_inputs"][0])

    def test_bad_parm_name_suggests_vector(self) -> None:
        message = self.result["bad_parm_message"]
        self.assertIn("force", message)
        self.assertIn("forcex", message)

    # --- 캐시 -------------------------------------------------------------
    def test_cache_bakes_through_dynamics_rop(self) -> None:
        bake = self.result["bake"]
        self.assertEqual(bake["rop_type"], "dop")
        self.assertTrue(bake["rop"].startswith("/out/"))
        self.assertEqual(bake["files"], 5)
        self.assertEqual(bake["frames"], 5)
        self.assertIsNone(bake["first_error"])

    def test_cache_reads_back_and_turns_off(self) -> None:
        self.assertEqual(self.result["load"], {"mode": "read", "files": 5})
        self.assertEqual(self.result["load_off"], "none")
        self.assertEqual(self.result["status_nodes"], ["dop", "file"])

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

    def test_background_bake_writes_job_file(self) -> None:
        job = self.result["job"]
        for key in ("job", "pack", "kind", "node", "pid", "log", "expected_outputs",
                    "frame_range", "started", "progress_regex"):
            self.assertIn(key, job["keys"])
        self.assertEqual(job["pack"], "houdini_mcp_dop")
        self.assertEqual(job["kind"], "sim")
        self.assertEqual(self.result["bg_files"], 3)

    # --- 파이로 -----------------------------------------------------------
    def test_pyro_container_reads_fields(self) -> None:
        self.assertEqual(self.result["pyro_add"]["readback"], "fields")
        self.assertTrue(any(t.startswith("dopimportfield") for t in self.result["pyro_add"]["import_types"]))

    def test_pyro_source_is_wired_and_feeds_density(self) -> None:
        self.assertTrue(any("has no source" in m for m in self.result["pyro_warn_before"]))
        self.assertFalse(any("has no source" in m for m in self.result["pyro_warn_after"]))
        source = self.result["pyro_source"]
        self.assertIn("Sourcing", source["label"])
        self.assertIn(["density", "density", "scalar", "add"], source["fields"])
        self.assertIn(["v", "vel", "vector", "add"], source["fields"])
        series = self.result["pyro_density"]
        self.assertTrue(series and series[-1] > 0)
        self.assertIn("density", self.result["pyro_fields"])
        self.assertTrue(self.result["pyro_density_stats"]["finite"])

    # --- FLIP -------------------------------------------------------------
    def test_flip_sources_and_grows(self) -> None:
        self.assertEqual(self.result["flip_solver"], "flipsolver::2.0")
        self.assertEqual(self.result["flip_source"], [["surface", "min"]])
        points = self.result["flip_points"]
        self.assertGreater(points["start"], 0)
        self.assertGreaterEqual(points["end"], points["start"])
        full = self.result["flip_points_full"]
        self.assertGreater(full["end"], full["start"], "FLIP 소스가 파티클을 더하지 않습니다")
        self.assertIn("/obj/no_such/particlesep", self.result["flip_missing_extra"])
        lowered = self.result["flip_lowered"]
        self.assertIn("/obj/flip_emitter/OUT_flip/particlesep", lowered)
        self.assertIn("/obj/flip_sim/flip_fluid/particlesep", lowered)
        self.assertAlmostEqual(self.result["flip_sep_restored"], 0.1, places=6)

    # --- Vellum -----------------------------------------------------------
    def test_vellum_uses_both_paths_and_moves(self) -> None:
        parms = self.result["vellum_parms"]
        self.assertTrue(parms["displaysoppath"].endswith("/TO_DOPS"))
        self.assertTrue(parms["constraintsoppath"].endswith("/OUT_constraints"))
        self.assertEqual(self.result["vellum_wind"], {"index": 1, "label": "Particle Forces"})
        self.assertTrue(all(self.result["vellum_moved"].values()))
        self.assertGreater(self.result["vellum_points"]["start"], 0)

    # --- POP --------------------------------------------------------------
    def test_pop_emits_and_force_chains_after_source(self) -> None:
        self.assertEqual(self.result["pop_readback_parent"], "/obj/sparks_result")
        self.assertIn("Sources", self.result["pop_source_label"])
        self.assertIn("chained after", self.result["pop_force_how"])
        points = self.result["pop_points"]
        self.assertGreater(points["end"], points["start"])
        # POP 에는 낮출 해상도 파라미터가 없다 - 전체 해상도로 돌았다고 알려야 한다.
        self.assertIn("No resolution parameter was found to lower", self.result["pop_verdict"])

    # --- 진단 -------------------------------------------------------------
    def test_pair_and_readback_diagnosis(self) -> None:
        self.assertTrue(any("bad_smoke" in m and "flipsolver" in m for m in self.result["diag_errors"]))
        self.assertTrue(any("DOP Import(fetch)" in m for m in self.result["diag_warnings"]))

    def test_errors_tell_what_to_do(self) -> None:
        self.assertIn("is not a DOP network", self.result["sop_solver_message"])
        self.assertIn("dopnet", self.result["sop_solver_message"])
        self.assertIn("flipobject", self.result["flipfluid_message"])


if __name__ == "__main__":
    unittest.main()
