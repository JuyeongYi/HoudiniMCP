"""houdini_mcp_vex regression test.

Launches hython as a subprocess to run scenario.py and checks that the cooked results are the
expected values. Same approach as tests/sop and tests/package_order - it also
runs under the system python.

Run:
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
    """Load scenario.py under a name reserved for this test.

    Each pack has its own tests/<pack>/scenario.py, so if it were loaded with `from scenario import ...`,
    whichever was loaded first would take over sys.modules["scenario"] (see the same comment in
    tests/sop - a problem actually hit when the rig/paths tests were collected first).
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_vex_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_vex")
"""Packages to put on PYTHONPATH. The vex pack is fully independent, so it does not need base."""

TIMEOUT = 600



def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
    # If Git Bash's HOME is left over, the pref directory goes astray (see the harness comment).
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
        # The scenario prints error messages. Reading them with the locale default codec (cp949 on a
        # Korean Windows environment) breaks decoding.
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT,
    )
    for line in proc.stdout.splitlines():
        if line.startswith(MARKER):
            return json.loads(line[len(MARKER):])
    raise AssertionError(
        f"The scenario produced no result (exit {proc.returncode}).\n"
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
        """There must be no tool that was only registered and never called."""
        self.assertEqual(
            self.result["uncalled"], [],
            "There are tools the scenario never called. "
            "Add a call to tests/vex/scenario.py.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    def test_pack_no_longer_requires_base(self) -> None:
        """decisions 1: vex is registered even without base (base is not in PACKAGES)."""
        self.assertNotIn("houdini_mcp_base", PACKAGES)

    # ---- reference ------------------------------------------------------

    def test_vex_function_info_exact_match_has_help_summary(self) -> None:
        """vcc signature + help summary and argument names from the installation (SV-09)."""
        noise = self.result["noise_info"]
        self.assertEqual(noise["signature_count"], 8)
        self.assertIn("noise", noise["summary"].lower())
        self.assertIn("float noise(float pos)", noise["named_usages"])

    def test_vex_function_info_fuzzy_matches_carry_summary(self) -> None:
        matches = self.result["noise_fuzzy"]["matches"]
        self.assertGreater(len(matches), 5)
        self.assertTrue(any("summary" in m for m in matches))

    def test_vex_function_info_query_finds_by_purpose(self) -> None:
        """The former search_vex_functions absorbed by vex_function_info(query=...)."""
        names = [r["name"] for r in self.result["search_noise"]["results"]]
        self.assertIn("curlnoise", names)

    def test_expression_function_info_exact_and_search(self) -> None:
        ch = self.result["expr_ch"]
        self.assertEqual(ch["name"], "ch")
        self.assertIn('ch("path")', ch["usages"])
        search = self.result["expr_search"]
        self.assertIn("clamp", [r["name"] for r in search["results"]])

    # ---- validate_vex (absorbed wrangle_attribs, X13) ------------------

    def test_validate_vex_cross_checks_with_input_path(self) -> None:
        checked = self.result["validate_cross_check"]["cross_check"]
        self.assertEqual(checked["missing"][0]["name"], "nosuch")

    def test_validate_vex_compiles_what_the_wrangle_compiles(self) -> None:
        """A wrangle compiles after Houdini expands $PI first - the pre-check is the same (H4)."""
        self.assertTrue(self.result["validate_dollar_pi"])

    def test_validate_vex_does_not_run_backticks(self) -> None:
        """HScript inside backticks reaches the shell via system() - only $VAR is expanded and backticks are left as they are."""
        self.assertEqual(self.result["validate_backtick_ran"], "")

    def test_compile_errors_carry_hints(self) -> None:
        hints = " ".join(self.result["validate_hints"])
        self.assertIn("typed variable", hints)
        self.assertIn("smooth(min, max, value)", hints)

    def test_validate_vex_static_analysis_survives_broken_code(self) -> None:
        """Even if the compile fails, bindings still come out of static analysis (a requirement adjacent to SV-17 opinput)."""
        self.assertFalse(self.result["validate_broken_ok"])
        self.assertEqual(self.result["validate_broken_error_line"], 1)

    # ---- create_wrangle / update_wrangle ---------------------------------

    def test_create_wrangle_creates_channel_parm(self) -> None:
        """SV-10: a spare parameter is auto-created for each ch() call."""
        created = self.result["wrangle_created"]["channel_parms"]["created"]
        self.assertEqual(created, ["height"])

    def test_create_wrangle_cross_checks_opinput_binding(self) -> None:
        """The opinput1_P of the second input is cross-checked against that input's attributes."""
        matched_names = [
            (m.get("binding"), m["found_in"])
            for m in self.result["wrangle_created"]["cross_check"]["matched"]
        ]
        self.assertIn(("opinput1_P", "point"), matched_names)

    def test_create_wrangle_reports_attrib_summary(self) -> None:
        """SV-12: a min/max/mean summary is attached for each attribute written."""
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
        """Re-review major: if it fails after creating the node, no half-made node remains in the scene."""
        self.assertIn("nope_not_here", self.result["bad_input_message"])
        self.assertTrue(self.result["bad_input_absent"])
        self.assertTrue(self.result["bad_input_index_absent_or_ok"])

    def test_update_wrangle_empty_comment_keeps_code(self) -> None:
        """Re-review minor: an empty comment is rejected before the code is changed."""
        self.assertIn("comment", self.result["update_empty_comment_message"])
        self.assertEqual(self.result["update_empty_comment_code"], "@P.y += 1;")

    def test_mixed_ch_functions_on_same_name_are_conflicts(self) -> None:
        """Re-review minor: using chf("k") and chv("k") together is not created and is reported."""
        parms = self.result["mixed_ch_parms"]
        self.assertEqual(parms["created"], [])
        conflict = {c["name"]: c for c in parms["conflicts"]}
        self.assertEqual(set(conflict["k"]["functions"]), {"chf", "chv"})

    def test_created_channel_parms_take_effect(self) -> None:
        """A parameter made after the code was entered is bound only when the snippet is re-entered (measured) - the tool does that step.
        Adding lift 2 to the top of the box 0.5 gives 2.5, and adding extra 1 via update gives 3.5."""
        rebind = self.result["channel_rebind"]
        self.assertEqual(rebind["top_after_create"], 2.5)
        self.assertEqual(rebind["top_after_update"], 3.5)

    def test_channel_parms_go_where_the_houdini_button_puts_them(self) -> None:
        """Same folder as the "Create spare parameters" button: name, label, right before the snippet. A
        chramp taken as a vector is a color ramp."""
        rebind = self.result["channel_rebind"]
        self.assertEqual(rebind["folder_parms"], ["lift", "palette"])
        self.assertEqual(rebind["folder_label"], "Generated Channel Parameters")
        self.assertEqual(rebind["folder_index"][:-1], rebind["snippet_index"][:-1])
        self.assertEqual(rebind["folder_index"][-1] + 1, rebind["snippet_index"][-1])
        self.assertEqual(rebind["palette_ramp"], "Color")

    def test_update_wrangle_does_not_recreate_existing_channel_parm(self) -> None:
        """If a channel parameter of the same type already exists, it is not created again."""
        self.assertEqual(self.result["wrangle_updated"]["channel_parms"]["created"], [])

    def test_create_wrangle_does_not_spare_parm_external_ch_refs(self) -> None:
        """major #1: another node's path / an invalid name is not made into a spare parameter."""
        channel_parms = self.result["wrangle_external_refs"]["channel_parms"]
        self.assertEqual(channel_parms["created"], [])
        external = {e["name"]: e for e in channel_parms["external_refs"]}
        self.assertEqual(
            set(external), {"../ctrl_amp/amp", "/obj/nothere/amp", "my amp", "../ctrl_amp/offset"}
        )
        self.assertTrue(external["../ctrl_amp/amp"]["resolved"])
        # Even pointing at a vector parameter (ParmTuple) does not break the tool (AttributeError in the tool log, 2026-10-06).
        self.assertTrue(external["../ctrl_amp/offset"]["resolved"])
        self.assertTrue(external["../ctrl_amp/offset"]["target"].endswith("/ctrl_amp/offset"))
        self.assertFalse(external["/obj/nothere/amp"]["resolved"])
        self.assertFalse(external["my amp"]["resolved"])

    def test_create_wrangle_reports_only_truly_unresolved_channel_refs(self) -> None:
        """major #6: missing_channel_parms/hints do not wrongly flag even paths that resolve."""
        unresolved = self.result["wrangle_external_refs"]["unresolved_channel_refs"]
        names = {e["name"] for e in unresolved}
        self.assertEqual(names, {"/obj/nothere/amp", "my amp"})

    def test_create_wrangle_channel_value_type_mismatch_does_not_break_node(self) -> None:
        """major #2: even if the channel_values type does not match, it is reported via invalid_values without an exception
        and the node stays in the scene."""
        report = self.result["wrangle_bad_channel_values"]
        self.assertTrue(report["node_present"])
        invalid = report["channel_parms"]["invalid_values"]
        self.assertEqual(len(invalid), 1)
        self.assertEqual(invalid[0]["name"], "tint")
        self.assertEqual(invalid[0]["expected_size"], 3)

    def test_diagnose_wrangle_reports_clean_summary(self) -> None:
        self.assertIn("No problems", self.result["diagnose_summary"])

    # ---- type info of new attributes ----------------------------------------

    def test_undeclared_direction_and_position_are_rejected_without_node(self) -> None:
        """Made-up dir and rest have empty type info (measured), so they are rejected and no node is left.
        Whoever creates it decides - the message gives the lines to put in the code as is."""
        message = self.result["typeinfo_rejected_message"]
        self.assertIn("so no node was created", message)
        self.assertIn("point 'dir' (vector): looks like a direction", message)
        self.assertIn("point 'rest' (vector): looks like a position", message)
        self.assertIn("Add these lines to the code and call create_wrangle again:", message)
        self.assertIn('\nsetattribtypeinfo(0, "point", "dir", "vector");\n', message)
        self.assertIn('\nsetattribtypeinfo(0, "point", "rest", "point");\n', message)
        self.assertIn('Use "none" for plain data', message)
        # Alternative: create it in front and use that node as the input (other branches of the input node are not touched).
        self.assertIn("create_attributes (sop package)", message)
        self.assertIn("input_paths[0]", message)
        self.assertNotIn("insert=True", message)
        self.assertTrue(self.result["typeinfo_rejected_absent"])

    def test_declared_attributes_keep_their_type_info(self) -> None:
        """Writing to something declared earlier creates nothing new and the type info stays as is (the code is not touched either)."""
        declared = self.result["typeinfo_declared"]
        self.assertEqual(declared["dir"], "vector")
        self.assertEqual(declared["rest"], "point")
        self.assertEqual(declared["attributes_created"], [])
        self.assertEqual(declared["code"], "v@dir = {0, 1, 0};\nv@rest = @P;")

    def test_other_new_attributes_are_free(self) -> None:
        """Scalars, ints, strings, arrays, vectors of unknown meaning, colors and UVs are not blocked. Standard names are automatic."""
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
        """It passes if the type info is set via setattribtypeinfo in the creating code."""
        self.assertEqual(self.result["typeinfo_in_code"], {"point:aim": "vector"})

    def test_none_declared_in_code_passes(self) -> None:
        """"none" looks the same in HOM as not set, so calls in the code are read and counted as declarations."""
        self.assertEqual(self.result["typeinfo_none_in_code"], {"point:dir": "none"})

    def test_declaration_in_code_counts_without_points(self) -> None:
        """With no points the call does not run and does not show in the result, but if it is in the code it is a declaration."""
        self.assertEqual(self.result["typeinfo_no_points"], {"point:rest": "none"})

    def test_update_creating_a_direction_keeps_previous_code(self) -> None:
        rejected = self.result["typeinfo_update_reject"]
        message = rejected["message"]
        self.assertIn("so the code was not changed", message)
        self.assertIn("point 'offset' (vector)", message)
        self.assertIn("Add these lines to the code and call update_wrangle again:", message)
        self.assertIn('setattribtypeinfo(0, "point", "offset", "vector");', message)
        # The alternative reconnects only this one wrangle - the connections of the input node are not moved wholesale.
        self.assertIn(f"create_attributes (sop package) on {rejected['box']}", message)
        self.assertIn("(connect_nodes)", message)
        self.assertNotIn("insert=True", message)
        self.assertTrue(rejected["code_kept"])
        self.assertTrue(rejected["offset_absent"])

    def test_generator_without_input(self) -> None:
        """The P of a generator with no input is not counted as new. If a position is created, the lines to put in the same code are given
        (there is no input, so there is no alternative of creating it in front)."""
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
        """Accurately points out the OpenCL SOP's default empty Bindings entry (matches the groom.md measurement)."""
        report = self.result["opencl_empty_bindings"]
        self.assertIn("Binding named ''", report["errors"][0])
        self.assertIn("Bindings", report["summary"])
        self.assertTrue(report["bindings_multiparm"][0]["empty_name"])

    def test_diagnose_opencl_working_kernel_has_no_errors(self) -> None:
        report = self.result["opencl_working"]
        self.assertEqual(report["errors"], [])
        self.assertEqual(report["binds"][0]["name"], "P")

    def test_diagnose_opencl_maps_real_syntax_error_to_source_line(self) -> None:
        """minor #3: a `<kernel>:line:col:` diagnostic is caught, and it is traced back to the
        line of the user's kernelcode rather than the generated program line."""
        report = self.result["opencl_syntax_error"]
        diagnostics = report.get("kernel_diagnostics")
        self.assertTrue(diagnostics, "The OpenCL compiler diagnostics were not parsed")
        first = diagnostics[0]
        self.assertEqual(first["severity"], "error")
        self.assertGreater(first["generated_line"], 100)  # a generated program line with the header attached
        self.assertEqual(first.get("line"), 7)
        self.assertEqual(first.get("source"), "}")

    def test_diagnose_opencl_maps_at_binding_and_duplicate_lines(self) -> None:
        """GUI check (C.3): the @-binding line (echoed as `AT_P_set`) and a line whose same text appears twice
        are also traced back to kernelcode line numbers, and summary counts the diagnostics."""
        report = self.result["opencl_at_error"]
        lines = [d.get("line") for d in report["kernel_diagnostics"]]
        self.assertEqual(lines, [5, 6, 7, 8])
        self.assertEqual(report["kernel_diagnostics"][3]["source"].strip(), "@P.set(qq);")
        self.assertIn("4 compile error(s)", report["summary"])
        self.assertIn("line 5", report["summary"])

    def test_diagnose_opencl_prioritizes_unresolved_bind_hint(self) -> None:
        """minor #4: when an 'Invalid attribute' error occurs, summary gives the unresolved_binds
        explanation before the generic error fallback."""
        report = self.result["opencl_invalid_attribute"]
        self.assertIn("Invalid attribute", report["errors"][0])
        unresolved = report.get("unresolved_binds")
        self.assertTrue(unresolved)
        self.assertEqual(unresolved[0]["attribute"], "missing")
        self.assertIn("Bound attributes missing from the input", report["summary"])

    def test_diagnose_opencl_unresolved_binds_respects_class(self) -> None:
        """minor #4: it does not ignore the class and look anywhere - P is a point
        attribute, so it must not be found in a prim binding."""
        report = self.result["opencl_class_mismatch"]
        unresolved_attrs = [b["attribute"] for b in report.get("unresolved_binds", [])]
        self.assertIn("P", unresolved_attrs)

    # ---- helpdocs search recall (minor #5) ---------------------------------

    def test_vex_function_info_query_partial_match_recall(self) -> None:
        """minor #5: related functions that AND alone did not catch are included in the results if
        only partially matched - "random point" returns several, including the random family whose argument
        is named "position" (previously it was only random_fhash)."""
        result = self.result["search_random_point"]
        self.assertGreater(result["total"], 1)


def _literal_values(path: Path, name: str) -> tuple[str, ...]:
    """Read the value of `name = Literal[...]` from the module source without importing (works even without hou)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in tree.body:
        if isinstance(node, ast.Assign) and any(
            isinstance(target, ast.Name) and target.id == name for target in node.targets
        ):
            elements = node.value.slice.elts  # type: ignore[attr-defined]
            return tuple(element.value for element in elements)
    raise AssertionError(f"{path} has no {name}")


class TypeInfoVocabularyContractTest(unittest.TestCase):
    """Whether the sop create_attributes also accepts the type info values vex guesses into the rejection message.

    Both use the vocabulary of VEX setattribtypeinfo. Packs do not know each other's code (they do not import
    each other), so the sources are read and compared.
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
