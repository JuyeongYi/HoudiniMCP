"""houdini_mcp_cop regression test.

Launches hython as a subprocess to run scenario.py and checks **whether the analysis matches
the correct answers**. Same approach as tests/chop - it also runs from the system python.

`houdini_mcp_base` is not put on PYTHONPATH - this test itself proves that this pack really
runs without base (pack independence rule).

The port name / data type lookup (the former `cop_node_ports`) was absorbed into base
`node_type_info` by audit D3 (2026-09-29) - this pack does not import base, so it is not
verified here.

What is pinned here:

  - `validate_cop_network` catches only connections that really do not work, like Geometry -> Mono,
    and lets Mono -> Mono pass
  - `export_cop_layers` writes real files, and the resolution and channels read back match
  - If several outputs are requested, files also come out separately (channels are not mixed into one file)
  - If the same output is exported again, the ROP is reused (it does not pile up)
  - Failure messages say what to do next

Run:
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
    """Load the scenario under a **unique module name**.

    Each pack has its own tests/<pack>/scenario.py, so if it were loaded with
    `from scenario import ...`, the first one loaded would occupy sys.modules["scenario"] (see tests/chop).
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
"""Packages to put on PYTHONPATH. `houdini_mcp_base` is not included - this pack must run
without it (pack independence rule, CLAUDE.md)."""

TIMEOUT = 300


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
        # The scenario may print non-ASCII text. Reading with the locale default codec (cp949 on
        # Korean Windows) would break decoding.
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
            "validate_cop_network",  # network
            "export_cop_layers",     # export
        ):
            self.assertIn(expected, names)

    def test_every_registered_tool_was_called(self) -> None:
        """No tool may be registered without ever being called."""
        self.assertEqual(
            self.result["uncalled"], [],
            "Some tools were never called by the scenario. "
            "Add calls to tests/cop/scenario.py.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    # ---- preview (does the existing implementation still run) -----------------

    def test_preview_and_layer_info_still_work(self) -> None:
        self.assertTrue(self.result["preview"]["has_data"])
        info = self.result["layer_info"]
        self.assertGreaterEqual(info["outputs"], 5)  # worleynoise: dist1/dist2/border/center/id
        self.assertTrue(info["first_output_image"])

    # ---- validate_cop_network -------------------------------------------

    def test_validate_catches_real_type_mismatch_only(self) -> None:
        validate = self.result["validate"]
        self.assertFalse(validate["ok"])
        # 4 (direct) + rop_image + output + the subnet itself + 2 nodes inside the subnet + the
        # subnet's automatic inputs/outputs proxies 2 = 11. Proxies and output skip only the type
        # comparison; errors and warnings are still looked at.
        self.assertEqual(validate["node_count"], 11)
        self.assertIn("/img/regression_cop/in_net_image_rop", validate["nodes"])
        self.assertIn("/img/regression_cop/final_output", validate["nodes"])
        self.assertIn("type_mismatch", validate["issue_kinds"])
        self.assertIn("error", validate["issue_kinds"])
        # smooth_noise connected as Mono -> Mono must not be caught (no false detection). A mismatching
        # connection nested inside a subnet must be caught recursively (audit finding).
        self.assertEqual(
            validate["mismatch_nodes"],
            [
                "/img/regression_cop/mismatched_input",
                "/img/regression_cop/nested_group/nested_mismatched_input",
            ],
        )
        self.assertGreater(validate["disconnected_count"], 0)

    def test_not_a_network_message_explains_scope(self) -> None:
        message = self.result["not_a_network_message"]
        self.assertIn("is not a COP network", message)

    # ---- export_cop_layers: are the files really right ---------------------------

    def test_single_output_export_writes_a_verified_file(self) -> None:
        single = self.result["export_single"]
        self.assertTrue(single["exists"])
        self.assertEqual(single["resolution"], [1024, 1024])
        self.assertEqual(single["channels"], 1)
        # dist1 is typeInfo=Raw, so it must automatically be raw.
        self.assertTrue(single["raw"])

    def test_export_reuses_the_same_rop_node(self) -> None:
        """Exporting the same (COP node, output) again does not pile up new ROPs."""
        self.assertTrue(self.result["export_reused_rop"])

    def test_multi_output_export_writes_separate_files(self) -> None:
        multi = self.result["export_multi"]
        self.assertEqual(multi["output_count"], 2)
        self.assertEqual(sorted(multi["output_names"]), ["dist1", "id"])
        self.assertEqual(multi["file_counts"], [3, 3])
        self.assertTrue(multi["all_exist"])
        # All six (2 outputs x 3 frames) must be different paths - which means channels were
        # not mixed into one file.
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
        """When a ROP is reused, a resolution override from a previous call must not remain."""
        data = self.result["export_override_then_default"]
        self.assertEqual(data["first_resolution"], [64, 32])
        self.assertEqual(data["second_resolution"], [1024, 1024])

    def test_brace_frame_token_with_multiple_outputs(self) -> None:
        """A frame token with braces like ${F4} raised a KeyError with .format-based substitution."""
        data = self.result["export_brace_frame_token"]
        self.assertEqual(data["output_count"], 2)
        self.assertTrue(data["all_exist"])

    def test_rgb_raw_layer_to_png_is_color_converted_by_auto(self) -> None:
        """constant (RGB) is typeInfo=Raw. For PNG, auto must convert to sRGB."""
        data = self.result["export_rgb_auto"]
        self.assertFalse(data["png_raw"])
        self.assertIsNone(data["png_warning"])
        self.assertGreater(data["png_avg"][0], 0.7)  # linear 0.5 -> sRGB about 0.735
        # EXR is a linear format, so leave it raw but warn.
        self.assertTrue(data["exr_raw"])
        self.assertIn('color="converted"', data["exr_warning"])

    def test_file_cop_outputs_come_from_addaovs(self) -> None:
        self.assertIn("addaovs", self.result["file_cop_no_outputs_message"])
        self.assertIn("C", self.result["file_cop_after_addaovs"])

    # ---- Do failures say what to do next -----------------------------------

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
