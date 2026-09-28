"""houdini_mcp_groom 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, **검사 결과가 정답과
맞는지** 본다. tests/chop 과 같은 방식이다 — 시스템 python 으로도 돌아간다.

여기서 못 박는 것:

  - strand_stats 가 길이 0 가닥과 점 하나 가닥을 번호로 집어내고, 정상 가닥의
    길이·점 수·폭을 맞게 잰다는 것
  - card_fit_report 가 카드 평면에서 띄운 가닥을 정확한 거리로 잡고, 스트랜드를
    받지 못한 카드와 뒤집힌 카드를 센다는 것
  - groom_chain_info 가 원본에서 다시 먹인 Skin 과 더 위 그룸 노드에서 받은
    Skin VDB 를 위반으로 잡고, 고치면 통과시킨다는 것
  - 팩이 houdini_mcp_base 없이 돈다는 것 (PYTHONPATH 에 올리지 않는다)

실행:
    python -m pytest tests/groom -q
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
    """시나리오를 고유한 모듈 이름으로 읽는다(tests/chop 주석 참고)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_groom_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_scenario = _load_scenario()
MARKER = _scenario.MARKER
STRANDS = _scenario.STRANDS
POINTS = _scenario.POINTS
OFFSET = _scenario.OFFSET

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_groom")
"""PYTHONPATH 에 올릴 패키지들. base 를 빼서 팩 독립을 함께 확인한다."""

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
        # 시나리오가 한국어 에러 메시지를 찍는다(cp949 로 읽으면 깨진다).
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


class GroomToolsTest(unittest.TestCase):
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
        for expected in ("strand_stats", "groom_chain_info", "card_fit_report"):
            self.assertIn(expected, names)

    def test_every_registered_tool_was_called(self) -> None:
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. "
            "tests/groom/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(sorted(self.result["called"]), sorted(self.result["registered"]))

    # ---- strand_stats ----------------------------------------------------

    def test_strand_stats_counts_and_lengths(self) -> None:
        stats = self.result["strand_stats"]
        self.assertEqual(stats["curves"], STRANDS + 2)
        self.assertEqual(stats["non_curve_prims"], 0)
        self.assertAlmostEqual(stats["length_median"], 1.0, places=5)
        self.assertEqual(stats["points_per_curve_max"], POINTS)
        self.assertFalse(stats["uniform"])
        self.assertEqual(stats["histogram_total"], STRANDS + 2)

    def test_strand_stats_flags_anomalies_by_prim_number(self) -> None:
        stats = self.result["strand_stats"]
        # 정상 가닥 20개(0..19) 뒤에 길이 0 가닥(20), 점 하나 가닥(21)이 붙는다.
        self.assertEqual(stats["zero_length"], {"count": 1, "samples": [STRANDS]})
        self.assertEqual(stats["single_point"], {"count": 1, "samples": [STRANDS + 1]})
        self.assertEqual(stats["non_finite"], 0)
        self.assertFalse(stats["clean"])

    def test_strand_stats_reports_width_and_roots(self) -> None:
        stats = self.result["strand_stats"]
        width = stats["width"]
        self.assertEqual(width["owner"], "point")
        # 새로 붙인 점은 width 0 — 폭이 없는 점으로 잡혀야 한다.
        self.assertEqual(width["range"]["min"], 0.0)
        self.assertAlmostEqual(width["range"]["max"], 0.01, places=6)
        self.assertEqual(width["zero_or_negative"], POINTS + 1)
        self.assertAlmostEqual(stats["root_bbox"]["max"][0], 6.0, places=5)

    def test_strand_stats_group_filters(self) -> None:
        grouped = self.result["strand_stats_group"]
        self.assertEqual(grouped["curves"], STRANDS)
        self.assertTrue(grouped["clean"])
        self.assertTrue(grouped["uniform"])
        self.assertAlmostEqual(grouped["total_length"], float(STRANDS), places=4)

    # ---- card_fit_report -------------------------------------------------

    def test_card_fit_measures_the_offset(self) -> None:
        fit = self.result["card_fit"]
        self.assertEqual(fit["cards"], 2)
        self.assertEqual(fit["strand_samples"], STRANDS * POINTS)
        self.assertAlmostEqual(fit["distance_max"], OFFSET, places=5)
        self.assertAlmostEqual(fit["distance_min"], 0.0, places=6)
        # 홀수 가닥만 띄웠으므로 딱 절반이 덮인다.
        self.assertAlmostEqual(fit["sample_coverage"], 0.5, places=6)
        self.assertAlmostEqual(fit["strand_coverage"], 0.5, places=6)

    def test_card_fit_finds_unused_and_flipped_cards(self) -> None:
        fit = self.result["card_fit"]
        self.assertEqual(fit["unused"], 1)
        self.assertEqual(fit["flipped"], 1)
        self.assertTrue(fit["has_hint"])
        self.assertEqual(len(fit["worst"]), 1)
        self.assertEqual(fit["worst"][0]["samples"], STRANDS * POINTS)

    def test_card_fit_default_tolerance(self) -> None:
        auto = self.result["card_fit_auto"]
        self.assertEqual(auto["tolerance_source"], "1% of strands bbox diagonal")
        self.assertGreater(auto["tolerance"], 0.0)
        self.assertEqual(auto["cards"], 1)
        self.assertEqual(auto["unused"], 0)
        self.assertAlmostEqual(auto["sample_coverage"], 0.5, places=6)

    # ---- groom_chain_info ------------------------------------------------

    def test_groom_chain_catches_refed_streams(self) -> None:
        chain = self.result["groom_chain"]
        self.assertEqual(chain["mode"], "upstream")
        self.assertEqual(
            chain["violations"],
            [["hair_clump", 1, "refed_from_source"], ["hair_clump", 2, "refed_from_upstream"]],
        )
        self.assertEqual(chain["errors"], 2)
        self.assertFalse(chain["ok"])
        for fix in chain["fixes"]:
            self.assertIn("guide_process", fix)
            self.assertIn("connect_nodes", fix)

    def test_groom_chain_walks_through_plain_nodes(self) -> None:
        chain = self.result["groom_chain"]
        roles = {name: (role, upstream) for name, role, upstream in chain["nodes"]}
        self.assertEqual(roles["guide_init"][0], "head")
        self.assertEqual(roles["hair_clump"][1], "/obj/groom_regression/guide_process")
        self.assertEqual(roles["hair_gen"][1], "/obj/groom_regression/hair_clump")
        self.assertEqual(chain["via"], [["/obj/groom_regression/guide_tweak"]])
        self.assertTrue(chain["has_comment"])

    def test_groom_network_mode_and_fix(self) -> None:
        network = self.result["groom_network"]
        self.assertEqual(network["mode"], "network")
        self.assertEqual(network["count"], 4)
        self.assertEqual(network["errors"], 2)
        fixed = self.result["groom_fixed"]
        self.assertTrue(fixed["ok"], fixed["violations"])

    # ---- 실패 메시지 ------------------------------------------------------

    def test_failure_messages_say_what_to_do(self) -> None:
        self.assertIn("group", self.result["bad_group_message"])
        self.assertIn("0=Guides", self.result["bad_output_message"])
        self.assertIn("card_attrib", self.result["bad_card_attrib_message"])
        self.assertIn("list_children", self.result["missing_node_message"])


if __name__ == "__main__":
    unittest.main()
