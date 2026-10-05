"""houdini_mcp_vex 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 쿡한 결과가 기대한 값인지
검사한다. tests/sop, tests/package_order 와 같은 방식이다 - 시스템 python 으로도
돌아간다.

실행:
    python -m pytest tests/vex -q
"""

from __future__ import annotations

import ast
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
    먼저 읽힌 쪽이 sys.modules["scenario"] 를 차지한다(tests/sop 의 같은 주석
    참고 - rig/paths 테스트가 먼저 수집되며 실제로 겪은 문제다).
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_vex_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_vex")
"""PYTHONPATH 에 올릴 패키지들. vex 팩은 완전히 독립이라 base 가 필요 없다."""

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


class VexToolsTest(unittest.TestCase):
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
        """등록만 되고 한 번도 불리지 않은 툴이 없어야 한다."""
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. "
            "tests/vex/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    def test_pack_no_longer_requires_base(self) -> None:
        """decisions 1: vex 는 base 없이도 등록된다(PACKAGES 에 base 가 없다)."""
        self.assertNotIn("houdini_mcp_base", PACKAGES)

    # ---- reference ------------------------------------------------------

    def test_vex_function_info_exact_match_has_help_summary(self) -> None:
        """vcc 시그니처 + 설치본 도움말 요약·인자 이름(SV-09)."""
        noise = self.result["noise_info"]
        self.assertEqual(noise["signature_count"], 8)
        self.assertIn("noise", noise["summary"].lower())
        self.assertIn("float noise(float pos)", noise["named_usages"])

    def test_vex_function_info_fuzzy_matches_carry_summary(self) -> None:
        matches = self.result["noise_fuzzy"]["matches"]
        self.assertGreater(len(matches), 5)
        self.assertTrue(any("summary" in m for m in matches))

    def test_vex_function_info_query_finds_by_purpose(self) -> None:
        """vex_function_info(query=...) 가 흡수한 예전 search_vex_functions."""
        names = [r["name"] for r in self.result["search_noise"]["results"]]
        self.assertIn("curlnoise", names)

    def test_expression_function_info_exact_and_search(self) -> None:
        ch = self.result["expr_ch"]
        self.assertEqual(ch["name"], "ch")
        self.assertIn('ch("path")', ch["usages"])
        search = self.result["expr_search"]
        self.assertIn("clamp", [r["name"] for r in search["results"]])

    # ---- validate_vex (wrangle_attribs 흡수, X13) ------------------------

    def test_validate_vex_cross_checks_with_input_path(self) -> None:
        checked = self.result["validate_cross_check"]["cross_check"]
        self.assertEqual(checked["missing"][0]["name"], "nosuch")

    def test_validate_vex_static_analysis_survives_broken_code(self) -> None:
        """컴파일 실패해도 bindings 는 정적 분석으로 나온다(SV-17 opinput 인접 요구사항)."""
        self.assertFalse(self.result["validate_broken_ok"])
        self.assertEqual(self.result["validate_broken_error_line"], 1)

    # ---- create_wrangle / update_wrangle ---------------------------------

    def test_create_wrangle_creates_channel_parm(self) -> None:
        """SV-10: ch() 호출마다 스페어 파라미터가 자동 생성된다."""
        created = self.result["wrangle_created"]["channel_parms"]["created"]
        self.assertEqual(created, ["height"])

    def test_create_wrangle_cross_checks_opinput_binding(self) -> None:
        """두 번째 입력의 opinput1_P 가 그 입력의 어트리뷰트와 대조된다."""
        matched_names = [
            (m.get("binding"), m["found_in"])
            for m in self.result["wrangle_created"]["cross_check"]["matched"]
        ]
        self.assertIn(("opinput1_P", "point"), matched_names)

    def test_create_wrangle_reports_attrib_summary(self) -> None:
        """SV-12: 쓴 어트리뷰트마다 min/max/mean 요약이 붙는다."""
        self.assertEqual(
            set(self.result["wrangle_created"]["attrib_summary_keys"]), {"Cd", "P"}
        )

    def test_create_wrangle_rejects_broken_code_without_creating_node(self) -> None:
        message = self.result["reject_message"]
        self.assertIn("line 1", message)
        self.assertTrue(self.result["broken_wrangle_absent"])

    def test_create_wrangle_requires_comment(self) -> None:
        self.assertIn("comment", self.result["comment_required_message"])

    def test_create_wrangle_bad_input_path_leaves_no_node(self) -> None:
        """재리뷰 major: 노드를 만든 뒤 실패하면 반쪽 노드가 씬에 남지 않는다."""
        self.assertIn("nope_not_here", self.result["bad_input_message"])
        self.assertTrue(self.result["bad_input_absent"])
        self.assertTrue(self.result["bad_input_index_absent_or_ok"])

    def test_update_wrangle_empty_comment_keeps_code(self) -> None:
        """재리뷰 minor: 빈 comment 는 코드를 바꾸기 전에 거부한다."""
        self.assertIn("comment", self.result["update_empty_comment_message"])
        self.assertEqual(self.result["update_empty_comment_code"], "@P.y += 1;")

    def test_mixed_ch_functions_on_same_name_are_conflicts(self) -> None:
        """재리뷰 minor: chf("k") 와 chv("k") 를 함께 쓰면 만들지 않고 알린다."""
        parms = self.result["mixed_ch_parms"]
        self.assertEqual(parms["created"], [])
        conflict = {c["name"]: c for c in parms["conflicts"]}
        self.assertEqual(set(conflict["k"]["functions"]), {"chf", "chv"})

    def test_created_channel_parms_take_effect(self) -> None:
        """코드를 넣은 뒤 만든 파라미터는 스니펫을 다시 넣어야 묶인다(실측) - 툴이 그 절차를 한다.
        박스 위쪽 0.5 에 lift 2 를 더하면 2.5, update 로 extra 1 을 더하면 3.5."""
        rebind = self.result["channel_rebind"]
        self.assertEqual(rebind["top_after_create"], 2.5)
        self.assertEqual(rebind["top_after_update"], 3.5)

    def test_channel_parms_go_where_the_houdini_button_puts_them(self) -> None:
        """"Create spare parameters" 버튼과 같은 폴더: 이름, 라벨, 스니펫 바로 앞. 벡터로 받은
        chramp 는 색 램프다."""
        rebind = self.result["channel_rebind"]
        self.assertEqual(rebind["folder_parms"], ["lift", "palette"])
        self.assertEqual(rebind["folder_label"], "Generated Channel Parameters")
        self.assertEqual(rebind["folder_index"][:-1], rebind["snippet_index"][:-1])
        self.assertEqual(rebind["folder_index"][-1] + 1, rebind["snippet_index"][-1])
        self.assertEqual(rebind["palette_ramp"], "Color")

    def test_update_wrangle_does_not_recreate_existing_channel_parm(self) -> None:
        """같은 타입의 채널 파라미터가 이미 있으면 다시 만들지 않는다."""
        self.assertEqual(self.result["wrangle_updated"]["channel_parms"]["created"], [])

    def test_create_wrangle_does_not_spare_parm_external_ch_refs(self) -> None:
        """major #1: 다른 노드 경로/유효하지 않은 이름은 스페어 파라미터로 만들지 않는다."""
        channel_parms = self.result["wrangle_external_refs"]["channel_parms"]
        self.assertEqual(channel_parms["created"], [])
        external = {e["name"]: e for e in channel_parms["external_refs"]}
        self.assertEqual(
            set(external), {"../ctrl_amp/amp", "/obj/nothere/amp", "my amp", "../ctrl_amp/offset"}
        )
        self.assertTrue(external["../ctrl_amp/amp"]["resolved"])
        # 벡터 파라미터(ParmTuple)를 가리켜도 툴이 깨지지 않는다(툴 로그의 AttributeError, 2026-10-06).
        self.assertTrue(external["../ctrl_amp/offset"]["resolved"])
        self.assertTrue(external["../ctrl_amp/offset"]["target"].endswith("/ctrl_amp/offset"))
        self.assertFalse(external["/obj/nothere/amp"]["resolved"])
        self.assertFalse(external["my amp"]["resolved"])

    def test_create_wrangle_reports_only_truly_unresolved_channel_refs(self) -> None:
        """major #6: missing_channel_parms/힌트가 풀리는 경로까지 잘못 걸지 않는다."""
        unresolved = self.result["wrangle_external_refs"]["unresolved_channel_refs"]
        names = {e["name"] for e in unresolved}
        self.assertEqual(names, {"/obj/nothere/amp", "my amp"})

    def test_create_wrangle_channel_value_type_mismatch_does_not_break_node(self) -> None:
        """major #2: channel_values 타입이 안 맞아도 예외 없이 invalid_values 로 알리고
        노드는 그대로 씬에 남는다."""
        report = self.result["wrangle_bad_channel_values"]
        self.assertTrue(report["node_present"])
        invalid = report["channel_parms"]["invalid_values"]
        self.assertEqual(len(invalid), 1)
        self.assertEqual(invalid[0]["name"], "tint")
        self.assertEqual(invalid[0]["expected_size"], 3)

    def test_diagnose_wrangle_reports_clean_summary(self) -> None:
        self.assertIn("No problems", self.result["diagnose_summary"])

    # ---- 새 어트리뷰트의 type info ------------------------------------------

    def test_undeclared_direction_and_position_are_rejected_without_node(self) -> None:
        """지어 만든 dir, rest 는 type info 가 비므로(실측) 거절하고 노드를 남기지 않는다.
        만드는 쪽이 정한다 - 메시지가 코드에 넣을 줄을 그대로 준다."""
        message = self.result["typeinfo_rejected_message"]
        self.assertIn("so no node was created", message)
        self.assertIn("point 'dir' (vector): looks like a direction", message)
        self.assertIn("point 'rest' (vector): looks like a position", message)
        self.assertIn("Add these lines to the code and call create_wrangle again:", message)
        self.assertIn('\nsetattribtypeinfo(0, "point", "dir", "vector");\n', message)
        self.assertIn('\nsetattribtypeinfo(0, "point", "rest", "point");\n', message)
        self.assertIn('Use "none" for plain data', message)
        # 대안: 앞에서 만들고 그 노드를 입력으로 쓴다(입력 노드의 다른 가지는 건드리지 않는다).
        self.assertIn("create_attributes (sop package)", message)
        self.assertIn("input_paths[0]", message)
        self.assertNotIn("insert=True", message)
        self.assertTrue(self.result["typeinfo_rejected_absent"])

    def test_declared_attributes_keep_their_type_info(self) -> None:
        """앞에서 선언된 것에 쓰면 새로 만든 것이 없고 type info 가 그대로다(코드도 손대지 않는다)."""
        declared = self.result["typeinfo_declared"]
        self.assertEqual(declared["dir"], "vector")
        self.assertEqual(declared["rest"], "point")
        self.assertEqual(declared["attributes_created"], [])
        self.assertEqual(declared["code"], "v@dir = {0, 1, 0};\nv@rest = @P;")

    def test_other_new_attributes_are_free(self) -> None:
        """스칼라·int·문자열·배열·뜻을 모르는 벡터·색·UV 는 막지 않는다. 표준 이름은 자동이다."""
        free = self.result["typeinfo_free"]
        self.assertEqual(
            set(free),
            {"point:mask", "point:count", "point:label", "point:weights", "point:noise3",
             "point:tint", "point:uv2", "point:N", "point:Cd"},
        )
        self.assertEqual(free["point:count"], "integer")
        self.assertEqual(free["point:N"], "normal")
        self.assertEqual(free["point:Cd"], "color")
        self.assertEqual(free["point:noise3"], "none")
        self.assertEqual(free["point:tint"], "none")

    def test_matrices_need_type_info_unless_local(self) -> None:
        message = self.result["typeinfo_matrix_message"]
        self.assertIn("point 'xform' (matrix): looks like a transform", message)
        self.assertIn('setattribtypeinfo(0, "point", "xform", "matrix");', message)
        self.assertEqual(self.result["typeinfo_local_matrix"], {"point:localxform": "none"})

    def test_type_info_set_in_code_passes(self) -> None:
        """만드는 코드의 setattribtypeinfo 로 정하면 통과한다."""
        self.assertEqual(self.result["typeinfo_in_code"], {"point:aim": "vector"})

    def test_none_declared_in_code_passes(self) -> None:
        """"none" 은 HOM 에서 안 정한 것과 같아 보이므로 코드의 호출을 읽어 선언으로 친다."""
        self.assertEqual(self.result["typeinfo_none_in_code"], {"point:dir": "none"})

    def test_declaration_in_code_counts_without_points(self) -> None:
        """점이 없으면 호출이 돌지 않아 결과에 안 보이지만, 코드에 있으면 선언이다."""
        self.assertEqual(self.result["typeinfo_no_points"], {"point:rest": "none"})

    def test_update_creating_a_direction_keeps_previous_code(self) -> None:
        rejected = self.result["typeinfo_update_reject"]
        message = rejected["message"]
        self.assertIn("so the code was not changed", message)
        self.assertIn("point 'offset' (vector)", message)
        self.assertIn("Add these lines to the code and call update_wrangle again:", message)
        self.assertIn('setattribtypeinfo(0, "point", "offset", "vector");', message)
        # 대안은 이 wrangle 하나만 다시 잇는다 - 입력 노드의 연결을 통째로 옮기지 않는다.
        self.assertIn(f"create_attributes (sop package) on {rejected['box']}", message)
        self.assertIn("(connect_nodes)", message)
        self.assertNotIn("insert=True", message)
        self.assertTrue(rejected["code_kept"])
        self.assertTrue(rejected["offset_absent"])

    def test_generator_without_input(self) -> None:
        """입력 없는 생성기의 P 는 새 것으로 세지 않는다. 위치를 만들면 같은 코드에 넣을 줄을 준다
        (입력이 없으니 앞에서 만드는 대안은 없다)."""
        self.assertEqual(self.result["typeinfo_generator"], [])
        message = self.result["typeinfo_generator_message"]
        self.assertIn("point 'center' (vector): looks like a position", message)
        self.assertIn('setattribtypeinfo(0, "point", "center", "point");', message)
        self.assertNotIn("create_attributes", message)

    def test_volume_wrangles_are_not_checked(self) -> None:
        self.assertEqual(
            self.result["typeinfo_volume"], {"attributes_created": None, "typeinfo_check": None}
        )

    def test_cook_errors_leave_the_check_undone(self) -> None:
        unchecked = self.result["typeinfo_unchecked"]
        self.assertFalse(unchecked["checked"])
        self.assertIn("cook errors", unchecked["reason"])

    def test_diagnose_wrangle_reports_missing_typeinfo(self) -> None:
        diagnosed = self.result["typeinfo_diagnose"]
        self.assertEqual(
            [(entry["name"], entry["suggested"]) for entry in diagnosed["missing"]],
            [("dir", "vector")],
        )
        self.assertIn('setattribtypeinfo(0, "point", "dir", "vector");', diagnosed["hint"])
        self.assertIn("call update_wrangle again", diagnosed["hint"])
        self.assertIn("no type info: point:dir", diagnosed["summary"])

    def test_list_wrangles_finds_the_created_wrangle(self) -> None:
        self.assertGreaterEqual(self.result["list_wrangles_count"], 1)

    # ---- diagnose_opencl --------------------------------------------------

    def test_diagnose_opencl_catches_default_empty_binding(self) -> None:
        """OpenCL SOP 의 기본 빈 Bindings 항목을 정확히 짚는다(groom.md 실측과 일치)."""
        report = self.result["opencl_empty_bindings"]
        self.assertIn("Binding named ''", report["errors"][0])
        self.assertIn("Bindings", report["summary"])
        self.assertTrue(report["bindings_multiparm"][0]["empty_name"])

    def test_diagnose_opencl_working_kernel_has_no_errors(self) -> None:
        report = self.result["opencl_working"]
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["binds"][0]["name"], "P")

    def test_diagnose_opencl_maps_real_syntax_error_to_source_line(self) -> None:
        """minor #3: `<kernel>:line:col:` 진단이 걸리고, 생성된 프로그램 줄이 아니라
        사용자 kernelcode 의 줄로 되짚힌다."""
        report = self.result["opencl_syntax_error"]
        diagnostics = report.get("kernel_diagnostics")
        self.assertTrue(diagnostics, "OpenCL 컴파일러 진단이 파싱되지 않았습니다")
        first = diagnostics[0]
        self.assertEqual(first["severity"], "error")
        self.assertGreater(first["generated_line"], 100)  # 헤더가 붙은 생성 프로그램 줄
        self.assertEqual(first.get("line"), 7)
        self.assertEqual(first.get("source"), "}")

    def test_diagnose_opencl_maps_at_binding_and_duplicate_lines(self) -> None:
        """GUI 확인(C.3): @-바인딩 줄(`AT_P_set` 로 에코)과 같은 텍스트가 두 번
        나오는 줄도 kernelcode 줄 번호로 되짚히고, summary 가 진단 수를 센다."""
        report = self.result["opencl_at_error"]
        lines = [d.get("line") for d in report["kernel_diagnostics"]]
        self.assertEqual(lines, [5, 6, 7, 8])
        self.assertEqual(report["kernel_diagnostics"][3]["source"].strip(), "@P.set(qq);")
        self.assertIn("4 compile error(s)", report["summary"])
        self.assertIn("line 5", report["summary"])

    def test_diagnose_opencl_prioritizes_unresolved_bind_hint(self) -> None:
        """minor #4: 'Invalid attribute' 에러가 나면 summary 가 unresolved_binds
        설명을 일반 에러 폴백보다 먼저 준다."""
        report = self.result["opencl_invalid_attribute"]
        self.assertIn("Invalid attribute", report["errors"][0])
        unresolved = report.get("unresolved_binds")
        self.assertTrue(unresolved)
        self.assertEqual(unresolved[0]["attribute"], "missing")
        self.assertIn("Bound attributes missing from the input", report["summary"])

    def test_diagnose_opencl_unresolved_binds_respects_class(self) -> None:
        """minor #4: 클래스를 무시하고 아무 데서나 찾지 않는다 - P 는 점
        어트리뷰트라 prim 바인딩에서는 못 찾아야 한다."""
        report = self.result["opencl_class_mismatch"]
        unresolved_attrs = [b["attribute"] for b in report.get("unresolved_binds", [])]
        self.assertIn("P", unresolved_attrs)

    # ---- helpdocs 검색 recall (minor #5) -----------------------------------

    def test_vex_function_info_query_partial_match_recall(self) -> None:
        """minor #5: AND 만으로는 걸리지 않던 관련 함수도 일부만 걸리면 결과에
        들어온다 - "random point" 가 인자 이름이 "position" 인 random 계열을
        포함해 여러 건을 돌려준다(이전엔 random_fhash 하나뿐이었다)."""
        result = self.result["search_random_point"]
        self.assertGreater(result["total"], 1)


def _literal_values(path: Path, name: str) -> tuple[str, ...]:
    """모듈 소스에서 `name = Literal[...]` 의 값을 import 없이 읽는다(hou 가 없어도 된다)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            elements = node.value.slice.elts  # type: ignore[attr-defined]
            return tuple(element.value for element in elements)
    raise AssertionError(f"{path} 에 {name} 이 없습니다")


class TypeInfoVocabularyContractTest(unittest.TestCase):
    """vex 가 거절 메시지에 짐작해 넣는 type info 값을 sop 의 create_attributes 도 받는지.

    둘 다 VEX setattribtypeinfo 의 어휘를 쓴다. 팩끼리 코드를 모르므로(서로 import 하지 않는다)
    소스를 읽어 대조한다.
    """

    SOP = REPO / "houdini_mcp_sop" / "python3.13libs" / "houdini_mcp_sop"
    VEX = REPO / "houdini_mcp_vex" / "python3.13libs" / "houdini_mcp_vex"

    def test_suggested_type_infos_are_create_attributes_type_infos(self) -> None:
        accepted = _literal_values(self.SOP / "_attribtypes.py", "TypeInfo")
        tree = ast.parse((self.VEX / "typeinfo.py").read_text(encoding="utf-8"))
        transformed = next(
            ast.literal_eval(node.value)
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(t, ast.Name) and t.id == "TRANSFORMED" for t in node.targets)
        )
        self.assertTrue(set(transformed) <= set(accepted), transformed)


if __name__ == "__main__":
    unittest.main()
