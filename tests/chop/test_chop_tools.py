"""houdini_mcp_chop regression test.

Launches hython as a subprocess to run scenario.py and checks **whether the analysis results
match the correct answers**. Same approach as tests/sop - it also runs from the system python.

What is pinned here:

  - find_spikes picks the deliberately inserted spike at that frame (without false detections)
  - A one-period sine wave is judged a loop and random noise is not
  - The still range of a still channel is the whole range
  - The lag filter really reduces the standard deviation (second principle)
  - Values baked to keys and round-tripped through files equal the original
  - Failure messages say what to do next

Run:
    python -m pytest tests/chop -q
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
    `from scenario import ...`, the first one loaded would occupy sys.modules["scenario"] and
    packs loaded later would pick up someone else's constants. It actually breaks when pytest
    collects all of tests in one process - loading by path avoids the name collision.
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_chop_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_scenario = _load_scenario()
MARKER = _scenario.MARKER
SPIKE_FRAME = _scenario.SPIKE_FRAME

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_chop")
"""Packages to put on PYTHONPATH. The CHOP pack needs the server registry to run.

`houdini_mcp_base` is deliberately left out - this pack does not import base
(decision 1). That the import works even when base is not on PYTHONPATH is itself a
regression test of pack independence.
"""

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
        # The scenario may print non-ASCII text. Reading with the locale default codec
        # (cp949 on Korean Windows) would break decoding.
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


class ChopToolsTest(unittest.TestCase):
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
        # If one module breaks, register_pack skips only that module, so check that each
        # module has one representative tool.
        for expected in (
            "apply_chop_filter",     # build
            "channel_stats",         # data (absorbs check_loop/find_spikes)
            "export_to_keyframes",   # transfer
            "export_channels",       # files (import_channels also absorbs the audio analysis)
            "bake_channels",         # bake
        ):
            self.assertIn(expected, names)

    def test_every_registered_tool_was_called(self) -> None:
        """No tool may be registered without ever being called.

        If a tool is added and forgotten in the scenario, it ships unverified. This is a kind of
        hole that static analysis cannot catch, so it is blocked here.
        """
        self.assertEqual(
            self.result["uncalled"], [],
            "Some tools were never called by the scenario. "
            "Add calls to tests/chop/scenario.py.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    # ---- Is the analysis right --------------------------------------------

    def test_find_spikes_catches_the_injected_spike(self) -> None:
        """Picks the spike planted at frame 60 and leaves the smooth channel alone."""
        channels = {entry["name"]: entry["frames"] for entry in self.result["spikes"]["channels"]}
        ramp = next(frames for name, frames in channels.items() if name.endswith("tx"))
        smooth = next(frames for name, frames in channels.items() if name.endswith("ty"))
        # Both the frame where the value jumped and the frame where it came back are caught.
        self.assertEqual(ramp, [float(SPIKE_FRAME), float(SPIKE_FRAME + 1)])
        # Flagging the floating-point error of a linear ramp as a spike would be wrong.
        self.assertEqual(smooth, [])
        self.assertEqual(self.result["spikes"]["total"], 2)

    def test_loop_verdict_separates_cycle_from_noise(self) -> None:
        """A one-period sine wave is a loop, random noise is not."""
        sine = self.result["sine_loop"]
        self.assertTrue(sine["loops"])
        self.assertTrue(sine["channel"]["value_continuous"])
        self.assertTrue(sine["channel"]["slope_continuous"])
        self.assertAlmostEqual(sine["channel"]["value_gap"], 0.0, places=9)
        self.assertAlmostEqual(sine["channel"]["slope_gap"], 0.0, places=9)
        self.assertFalse(self.result["noise_loop"])
        self.assertFalse(self.result["noise_stats"]["loops"])

    def test_loop_verdict_catches_a_slope_only_seam(self) -> None:
        """In the sawtooth, the first and last values are both 0, so by value alone it looks like a loop.

        But it falls from 1 -> 0 at the end, so joining it jumps at that spot.
        A judgment that only compares the first and last values would let it pass -
        pinned here is that the slope term really works.
        """
        saw = self.result["saw_loop"]
        self.assertTrue(saw["value_continuous"])
        self.assertFalse(saw["slope_continuous"])
        self.assertFalse(saw["loops"])
        # It rises slowly then falls at once - the signs must be opposite.
        self.assertGreater(saw["slope_in"], 0.0)
        self.assertLess(saw["slope_out"], 0.0)
        self.assertIn("slope", saw["reason"])

    def test_sine_is_not_a_constant(self) -> None:
        """If the loop verdict could pass on a constant channel, it would not be a test."""
        self.assertGreater(self.result["sine"]["std"], 0.5)
        self.assertEqual(self.result["sine"]["samples"], 121)

    def test_still_ranges_cover_a_constant_channel(self) -> None:
        still = self.result["still"]
        self.assertEqual(still["std"], 0.0)
        self.assertEqual(still["fraction"], 1.0)
        self.assertEqual(len(still["ranges"]), 1)
        self.assertEqual(still["ranges"][0], [1.0, float(still["samples"])])

    def test_lag_filter_reduces_deviation(self) -> None:
        """Second principle - the tool tells what the filter actually did."""
        comparison = self.result["lag"]["comparison"][0]
        self.assertEqual(self.result["lag"]["type"], "lag")
        self.assertLess(comparison["std_after"], comparison["std_before"])
        self.assertLess(comparison["std_delta"], 0.0)

    def test_limit_filter_clamps_the_range(self) -> None:
        before = self.result["limit"]["range_before"]
        after = self.result["limit"]["range_after"]
        self.assertLess(before[0], -0.1)
        self.assertGreaterEqual(after[0], -0.1 - 1e-6)
        self.assertLessEqual(after[1], 0.1 + 1e-6)

    def test_merge_chop_wires_multiple_inputs(self) -> None:
        merge = self.result["merge"]
        self.assertEqual(merge["channel_count"], 2)
        self.assertEqual(sorted(merge["channels"]), ["cycle", "shake"])

    def test_stats_report_sparkline_and_clean_data(self) -> None:
        stats = self.result["noise_stats"]
        self.assertEqual(stats["sparkline_points"], 48)
        self.assertEqual(stats["non_finite"], 0)
        self.assertGreater(stats["std"], 0.0)

    # ---- Bulk path and limits -------------------------------------------------

    def test_channel_samples_windows_and_caps(self) -> None:
        window = self.result["channel_samples"]
        self.assertFalse(window["downsampled"])
        self.assertEqual(window["returned"], 11)
        self.assertEqual(window["frame_range"], [10.0, 20.0])

        capped = self.result["channel_samples_capped"]
        self.assertTrue(capped["downsampled"])
        self.assertEqual(capped["returned"], 10)
        self.assertEqual(capped["total"], 121)

    def test_network_reports_the_sampling_grid(self) -> None:
        network = self.result["network"]
        self.assertEqual(network["fps"], 24.0)
        self.assertEqual(network["frame_range"], [1.0, 121.0])
        self.assertEqual(network["expected_samples"], 121)
        self.assertEqual(self.result["list_channels"]["frame_step"], 1.0)
        self.assertEqual(self.result["noise"]["samples"], 121)

    # ---- Are values preserved -----------------------------------------------

    def test_export_to_keyframes_matches_the_source(self) -> None:
        baked = self.result["export_to_keyframes"]
        self.assertTrue(baked["all_match"])
        self.assertEqual(baked["keyframes"], 121)
        self.assertLess(baked["max_error"], 1e-6)

    def test_bake_channels_preserves_expression_values(self) -> None:
        oven = self.result["bake_channels"]
        self.assertTrue(oven["all_match"])
        self.assertEqual(oven["keyframes"], [121, 121])
        self.assertEqual(oven["expressions"], ["$F*0.25", "sin($F*0.2)*30"])
        for error in oven["max_error"]:
            self.assertLess(error, 1e-6)

    def test_import_from_parms_pulls_real_animation(self) -> None:
        """If it is not the appendClip path, the values all come out as 0 (measured)."""
        grabbed = self.result["import_from_parms"]
        self.assertEqual(grabbed["samples"], 121)
        self.assertEqual(len(grabbed["channels"]), 2)
        self.assertEqual(grabbed["static"], [])

    def test_export_flag_resolves_channel_names_to_parms(self) -> None:
        exported = self.result["set_chop_export"]
        self.assertTrue(exported["export"])
        self.assertEqual(exported["unresolved"], [])
        self.assertIn("/obj/spike_rig/tx", exported["targets"])

    # ---- File formats -----------------------------------------------------

    def test_clip_roundtrip_preserves_names_and_values(self) -> None:
        written = self.result["export_channels"]
        reread = self.result["import_channels"]
        self.assertEqual(written["format"], ".bclip")
        self.assertGreater(written["bytes"], 0)
        self.assertEqual(written["channels"], ["cycle"])
        # Unlike .chan, .clip preserves channel names.
        self.assertEqual(reread["channels"], ["cycle"])
        self.assertEqual(reread["samples"], 121)
        self.assertAlmostEqual(reread["first"], 0.0, places=6)

    def test_export_channels_writes_through_a_rop(self) -> None:
        """A6 - bakes through a channel ROP, not a direct saveClip call.

        Exporting the same CHOP twice reuses the same ROP (ensure_rop) - nodes do not pile
        up with every new export.
        """
        written = self.result["export_channels"]
        self.assertTrue(written["rop"].startswith("/out/"))
        self.assertEqual(written["frames"]["mode"], "range")
        self.assertEqual(written["frames"]["start"], 1.0)
        self.assertEqual(written["frames"]["end"], 121.0)
        self.assertTrue(written["rop_reused"])

    def test_chan_roundtrip_returns_the_same_values(self) -> None:
        written = self.result["export_parm_channels"]
        read = self.result["import_parm_channels"]
        self.assertEqual(written["format"], ".chan")
        self.assertGreater(written["bytes"], 0)
        self.assertEqual(read["keyframes"], [121, 121])
        self.assertEqual(read["empty"], [])
        self.assertAlmostEqual(read["tx_at_60"], read["source_tx_at_60"], places=6)

    def test_aiff_is_analysed_as_audio(self) -> None:
        aiff = self.result["aiff"]
        self.assertEqual(aiff["format"], ".aiff")
        self.assertEqual(aiff["sample_rate"], 22050.0)
        self.assertAlmostEqual(aiff["duration"], 0.25, places=4)
        self.assertGreater(aiff["peak"], 0.5)

    def test_audio_reports_rate_duration_and_envelope(self) -> None:
        audio = self.result["audio"]
        self.assertEqual(audio["sample_rate"], 22050.0)
        self.assertAlmostEqual(audio["duration"], 0.5, places=4)
        self.assertEqual(audio["channel_count"], 1)
        self.assertEqual(audio["envelope_points"], 64)
        self.assertGreater(audio["peak"], 0.5)
        # The first half is silent, the second half is tone. The envelope must show that.
        self.assertEqual(audio["envelope_head"], [0.0, 0.0, 0.0, 0.0])
        for value in audio["envelope_tail"]:
            self.assertGreater(value, 0.5)
        # The audio sample rate differs from the scene FPS, so a resample hint must be attached.
        self.assertTrue(audio["has_hint"])

    # ---- Do failures say what to do next ----------------------------------

    def test_not_a_chop_message_says_what_to_do(self) -> None:
        message = self.result["not_a_chop_message"]
        self.assertIn("not a CHOP", message)
        self.assertIn('create_node(node_type="chopnet")', message)

    def test_wrong_format_message_points_at_the_other_tool(self) -> None:
        message = self.result["wrong_format_message"]
        self.assertIn(".bclip", message)
        self.assertIn("export_parm_channels", message)

    def test_filter_messages_list_what_is_usable(self) -> None:
        """Giving an unusable value must list the usable values."""
        self.assertIn("parms", self.result["no_strength_message"])
        bad = self.result["bad_filter_message"]
        self.assertIn("lag", bad)
        self.assertIn("smooth", bad)


if __name__ == "__main__":
    unittest.main()
