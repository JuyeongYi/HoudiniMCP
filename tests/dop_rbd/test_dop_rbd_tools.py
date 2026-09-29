"""houdini_mcp_dop_rbd 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 쿡한 결과가 기대한 값인지
검사한다. tests/sop 과 같은 방식이다 — 시스템 python 으로도 돌아간다.

houdini_mcp_dop_rbd 는 다른 팩(houdini_mcp_base 포함)을 import 하지 않는
완전 독립 팩이라(확정 결정, 2026-09-28) PYTHONPATH 에 houdini_mcp 코어만
올리면 된다.

실행:
    python -m pytest tests/dop_rbd -q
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
    먼저 읽힌 쪽이 sys.modules["scenario"] 를 차지하고, 나중에 읽는 쪽이 남의
    MARKER 를 쓰게 된다(sop/rig 테스트에서 실제로 밟은 문제).
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_dop_rbd_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_dop_rbd")
"""PYTHONPATH 에 올릴 패키지들. dop_rbd 는 완전 독립이라 base 가 필요 없다."""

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


class DopRbdToolsTest(unittest.TestCase):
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
        """등록만 되고 한 번도 불리지 않은 툴이 없어야 한다.

        툴을 추가하고 시나리오에 넣는 것을 잊으면 그 툴은 미검증인 채로
        배포된다.
        """
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. "
            "tests/dop_rbd/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    def test_registered_tools_are_exactly_expected(self) -> None:
        self.assertEqual(
            set(self.result["registered"]),
            {"rbd_piece_stats", "rbd_sim_report", "rbd_constraint_stats"},
        )

    def test_piece_stats_does_not_hardcode_glue_when_type_is_unknown(self) -> None:
        """RBD-01: connectadjacentpieces 단계엔 constraint_name 이 없다 - 있는 척
        'glue' 라고 단정하면 안 되고, 종류를 모른다고 정직하게 None 을 줘야 한다."""
        piece_stats = self.result["piece_stats"]
        self.assertGreater(piece_stats["pieces"], 0)
        self.assertIsNone(piece_stats["constraints_types"])
        self.assertGreaterEqual(piece_stats["unconstrained_count"], 0)

    def test_constraint_stats_breaks_down_by_type(self) -> None:
        """RBD-01: constraint_name 을 실제로 읽어야 한다 - 'glue' 로 뭉개면 안 된다.

        실제 RBD Constraint Properties 출력 1(Constraint Geometry)을 읽는다 -
        조각은 입력 0, connectadjacentpieces 출력은 입력 1. 기본 파라미터만으로
        constraint_name='Glue' 와 strength 프림 어트리뷰트가 실제로 실린다
        (리뷰로 정정된 실측, 2026-09-29 - 이전 버전은 이 노드를 입력 1 없이
        테스트해서 "파라미터만으로는 안 채워진다"고 잘못 결론지었다).
        """
        constraint_stats = self.result["constraint_stats"]
        self.assertGreater(constraint_stats["constraints"], 0)
        self.assertEqual(constraint_stats["type_attribute"], "constraint_name")
        self.assertEqual(constraint_stats["by_type"], {"Glue": constraint_stats["constraints"]})
        self.assertEqual(constraint_stats["strength_attribute"], "strength")
        self.assertIn("strength", constraint_stats["params_by_type"]["Glue"])
        # point name 이 살아 있으므로(출력 1 은 지우지 않는다) 조각별 연결 수도
        # 나와야 한다.
        self.assertIsNotNone(constraint_stats["per_piece_distribution"])
        self.assertFalse(constraint_stats["per_piece_is_none"])

    def test_constraint_stats_degrades_gracefully_without_piece_names(self) -> None:
        """point name 이 없는 제약 지오메트리에서도 죽지 않고 종류는 돌려줘야 한다."""
        no_names = self.result["constraint_stats_no_names"]
        self.assertIsNone(no_names["per_piece"])
        self.assertIn("Glue", no_names["by_type"])
        self.assertTrue(any("per-piece connection counts" in hint for hint in no_names["hints"]))

    def test_sim_report_detects_falling_pieces(self) -> None:
        sim_report = self.result["sim_report"]
        self.assertEqual(sim_report["frame_count"], 6)
        # 마지막 프레임(6)은 기준 프레임(1) 대비 0.25m 떨어져 있어야 한다.
        self.assertAlmostEqual(sim_report["last_max_disp"], 0.25, places=2)

    def test_sim_report_counts_broken_constraints(self) -> None:
        sim_break = self.result["sim_report_break"]
        counts = sim_break["constraints_by_frame"]
        # 프레임이 갈수록 제약이 줄어들어야(끊겨야) 한다.
        self.assertEqual(counts, sorted(counts, reverse=True))
        self.assertGreater(sim_break["broken_last"], 0)
        # 제약은 path 가 아니라 따로 준 constraints 노드에서 읽었어야 한다.
        self.assertEqual(sim_break["constraints_path"], sim_break["expected_constraints_path"])

    def test_constraint_stats_infers_renamed_types_and_scopes_strength(self) -> None:
        """이름을 바꾼 hard 제약도 cfm/erp 로 hard 로 추정하고, 최상위 strength 는
        glue 프림만으로 잰다 - 합친 hard 프림의 기본값 0 이 섞이면 안 된다."""
        merged = self.result["constraint_stats_merged"]
        self.assertEqual(set(merged["by_type"]), {"Glue", "wall_hard"})
        self.assertEqual(merged["inferred"], {"Glue": "glue", "wall_hard": "hard"})
        self.assertEqual(merged["hard_params"], ["cfm", "erp", "inferred_type"])
        self.assertEqual(merged["strength_scope"], "glue")
        self.assertEqual(merged["strength"], merged["glue_strength"])
        self.assertGreater(merged["strength"]["p1"], 0)

    def test_sop_level_rbd_bullet_solver_is_rejected(self) -> None:
        """확정 결정: SOP 레벨 RBD Bullet Solver 는 지원하지 않는다."""
        message = self.result["sop_solver_rejected_message"]
        self.assertIn("dopnet", message)
        self.assertNotEqual(message, "")


if __name__ == "__main__":
    unittest.main()
