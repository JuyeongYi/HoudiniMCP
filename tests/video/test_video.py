"""houdini_mcp_base.video regression test.

Starts hython as a subprocess to run scenario.py and checks the results.
Skipped if the external ffmpeg (FFMPEG_BIN_PATH) is missing.

Run:
    python -m pytest tests/video -q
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
    """Load scenario.py under a name dedicated to this test (see the comment in tests/paths)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_video_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_base")

TIMEOUT = 600


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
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
        f"The scenario produced no result (exit {proc.returncode}).\n"
        f"--- stdout ---\n{proc.stdout[-4000:]}\n--- stderr ---\n{proc.stderr[-4000:]}"
    )


class VideoTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        if not os.environ.get("FFMPEG_BIN_PATH"):
            raise unittest.SkipTest("FFMPEG_BIN_PATH is missing, so the video tests are skipped.")
        try:
            data = _run_scenario()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = data["results"]
        cls.errors = data["errors"]

    def test_no_check_raised(self) -> None:
        self.assertEqual(self.errors, {})

    def test_sequence_fills_missing_frame(self) -> None:
        """Missing frame 5 is filled with the previous frame, so all 12 frames come out."""
        entry = self.result["sequence_video"]
        self.assertEqual(entry["video"]["frames"], 12)
        self.assertEqual((entry["video"]["width"], entry["video"]["height"]), (320, 180))
        self.assertEqual(entry["source"]["missing_frames"], "5")
        self.assertIn("warnings", entry)

    def test_korean_label_uses_font(self) -> None:
        """Hangul labels turn into boxes when drawn without a font file, so find and use a font."""
        self.assertIn("font", self.result["sequence_video"])

    def test_video_source_relabel(self) -> None:
        """Video file source, webm encoder, a label containing colon, quotes and %."""
        entry = self.result["video_source"]
        self.assertEqual(entry["video"]["codec"], "vp9")
        self.assertEqual(entry["video"]["frames"], 12)

    def test_compare_horizontal_scales_to_smaller_height(self) -> None:
        """Heights 180 and 360 are placed side by side, fitted to the smaller 180. Warn if the lengths differ."""
        entry = self.result["compare_horizontal"]
        self.assertEqual((entry["video"]["width"], entry["video"]["height"]), (640, 180))
        # Given without start/end, only the files that exist are used. For EXR the 11 frames with 5 missing are the longer side.
        # Filling missing frames is checked by sequence_video given start/end.
        self.assertEqual(entry["video"]["frames"], 11)
        self.assertTrue(any("Lengths differ" in w for w in entry["warnings"]))

    def test_compare_vertical_size(self) -> None:
        entry = self.result["compare_vertical"]
        self.assertEqual(entry["video"]["width"], 300)
        # Fitting 320x180 and 640x360 to width 300 gives 168.75 for both -> even 168.
        self.assertEqual(entry["video"]["height"], 168 + 168)
        self.assertEqual(entry["video"]["frames"], 12)

    def test_refuses_overwrite(self) -> None:
        self.assertIn("overwrite=True", self.result["overwrite_error"])

    def test_bad_extension(self) -> None:
        self.assertIn(".mp4", self.result["extension_error"])

    def test_not_sequence(self) -> None:
        self.assertIn("frame sequence", self.result["not_sequence_error"])

    def test_missing_env_exits_early(self) -> None:
        """Without FFMPEG_BIN_PATH, tell how to set it up and write nothing."""
        self.assertIn("FFMPEG_BIN_PATH", self.result["missing_env_error"])
        self.assertFalse(self.result["missing_env_wrote"])


if __name__ == "__main__":
    unittest.main()
