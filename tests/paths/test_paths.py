"""houdini_mcp_base.paths regression test.

Starts hython as a subprocess to run scenario.py and checks the results.
Same approach as tests/sop, so it also runs with the system python.

Every assertion here prevents a silent failure found by measurement. The reasons are in each test's
docstring and the module docstring of houdini_mcp_base/paths.py.

Run:
    python -m pytest tests/paths -q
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
    """Load scenario.py under a name dedicated to this test.

    Each pack has its own tests/<pack>/scenario.py, so loading with `from scenario import ...`
    makes whichever is loaded first take sys.modules["scenario"], and the one loaded later ends up
    using someone else's MARKER. This was actually stepped on when this file was added -
    paths was collected before sop in alphabetical order and 17 sop tests broke.
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_paths_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_base")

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


class PathsTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            cls.result = _run_scenario()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc

    def test_no_check_raised(self) -> None:
        self.assertEqual(self.result["errors"], {})

    # --- expansion ----------------------------------------------------------

    def test_native_separator_does_not_eat_variables(self) -> None:
        """If `\\$` in `C:\\tmp\\$F4.exr` is eaten as an escape, the variable is not resolved."""
        entry = self.result["backslash_frame"]
        self.assertEqual(entry["expanded"], entry["expected"])

    def test_expand_at_frame(self) -> None:
        self.assertTrue(self.result["at_frame"].endswith("/r.0007.exr"))

    def test_backticks_are_not_run(self) -> None:
        """Expand only variables and leave a backtick expression as literal text (it is not executed)."""
        entry = self.result["backtick"]
        self.assertEqual(entry["ran"], "")
        self.assertIn('`run("set -g HMCP_PATH_BACKTICK = ran")`', entry["expanded"])
        self.assertFalse(entry["expanded"].startswith("$HIP"))

    def test_tilde_is_houdini_home(self) -> None:
        """`~` is Houdini's `$HOME`. It may differ from Python's Path.home().

        Without HOME on Windows, Houdini falls back to Documents (measured). This
        test harness also launches with HOME removed, so it runs under the condition that actually diverges.
        """
        entry = self.result["tilde"]
        self.assertEqual(entry["expanded"], entry["houdini_home"] + "/x.exr")

    def test_unc_keeps_both_leading_slashes(self) -> None:
        if not self.result["windows"]:
            self.skipTest("UNC exists only on Windows")
        self.assertTrue(self.result["unc"].startswith("//server/share"))

    def test_to_parm_uses_forward_slashes(self) -> None:
        """Putting a path with backslashes into a ROP parameter makes the write fail."""
        self.assertNotIn("\\", self.result["to_parm"])

    def test_collapse_accepts_native_separator(self) -> None:
        self.assertEqual(self.result["collapse_backslash"], "$HIP/geo/a.bgeo.sc")

    def test_portable_folds_absolute_but_keeps_user_variables(self) -> None:
        """Expanding and then folding back loses user variables other than `$HIP`/`$JOB`."""
        self.assertEqual(self.result["portable"], {
            "absolute_inside_hip": "$HIP/geo/a.bgeo.sc",
            "keeps_user_variable": "$HMCP_USER_ROOT/tex/a.exr",
            "keeps_hip": "$HIP/geo/a.bgeo.sc",
            "outside": "D:/elsewhere/x.exr",
        })

    # --- variables ----------------------------------------------------------

    def test_unknown_variable_is_reported(self) -> None:
        self.assertEqual(self.result["unresolved_unknown"], ["HMCP_NO_SUCH_VAR"])

    def test_known_and_context_variables_are_not_reported(self) -> None:
        """`$SF` is empty outside DOP but is not an unknown variable. `$FPS` really exists."""
        self.assertEqual(self.result["unresolved_known"], [])

    def test_glued_variable_name_is_reported(self) -> None:
        """Houdini reads `$F_b` as one variable and removes it."""
        self.assertEqual(self.result["unresolved_glued"], ["F_b"])

    # --- sequence -----------------------------------------------------------

    def test_sequence_tokens(self) -> None:
        tokens = self.result["tokens"]
        for text in ("$HIP/x.$F4.exr", "$HIP/x.$F.exr", "$HIP/x.${F4}.exr",
                     "$HIP/x.$SF.sim", "$HIP/t.<UDIM>.exr", "$HIP/t.%(UDIM)d.exr",
                     "$HIP/t.<UVTILE>.exr", "$HIP/x.%04d.exr"):
            self.assertTrue(tokens[text], text)

    def test_frame_like_variables_are_not_sequences(self) -> None:
        """`$FPS` and `$FSTART` do not change per frame."""
        tokens = self.result["tokens"]
        for text in ("$HIP/x.$FPS.txt", "$HIP/$FSTART.txt", "$HIP/x.exr"):
            self.assertFalse(tokens[text], text)

    def test_frame_sequence_counts_real_files(self) -> None:
        entry = self.result["frame_sequence"]
        self.assertTrue(entry["sequence"])
        self.assertEqual(entry["names"], ["wall.0001.exr", "wall.0002.exr", "wall.0003.exr"])

    def test_udim_matches_four_digits_only(self) -> None:
        self.assertEqual(self.result["udim_sequence"]["names"], ["tex.1001.exr", "tex.1002.exr"])

    def test_bracket_in_directory_is_not_a_glob(self) -> None:
        self.assertEqual(self.result["bracket_dir"]["names"], ["f.0001.exr"])

    def test_single_file(self) -> None:
        self.assertEqual(self.result["single_file"], {"names": ["wall.0002.exr"], "sequence": False})
        self.assertEqual(self.result["single_missing"], {"names": [], "sequence": False})

    # --- response -----------------------------------------------------------

    def test_describe_keeps_variable_form(self) -> None:
        entry = self.result["describe_file"]
        self.assertEqual(entry["path"], "$HIP/seq/wall.0001.exr")
        self.assertEqual(entry["resolved"], f"{self.result['hip']}/seq/wall.0001.exr")
        self.assertTrue(entry["exists"])
        self.assertNotIn("unresolved", entry)

    def test_describe_sequence(self) -> None:
        entry = self.result["describe_sequence"]
        self.assertEqual(entry["path"], "$HIP/seq/wall.$F4.exr")
        self.assertEqual(entry["file_count"], 3)
        self.assertTrue(entry["exists"])

    def test_describe_reports_unresolved(self) -> None:
        self.assertEqual(self.result["describe_unresolved"]["unresolved"], ["HMCP_NO_SUCH_VAR"])

    # --- write preparation -----------------------------------------------------

    def test_prepare_output_creates_real_directory_not_literal_variable(self) -> None:
        """Doing mkdir on the raw text as a Path created a `$HIP` folder in the current directory."""
        entry = self.result["prepare_output"]
        self.assertEqual(entry["target"], f"{self.result['hip']}/out/deep/a.bgeo.sc")
        self.assertTrue(entry["parent_exists"])
        self.assertEqual(entry["cwd_entries"], [])

    def test_prepare_output_refuses_unresolved_before_creating_anything(self) -> None:
        entry = self.result["prepare_unresolved"]
        self.assertIn("$HMCP_NO_SUCH_VAR", entry["message"])
        self.assertEqual(entry["cwd_entries"], [])

    def test_prepare_output_guards_overwrite(self) -> None:
        self.assertIn("overwrite=True", self.result["prepare_overwrite"])
        self.assertEqual(self.result["prepare_overwrite_ok"], "exists.bgeo.sc")

    def test_missing_file_lists_siblings(self) -> None:
        message = self.result["require_file_missing"]
        self.assertIn("wall.0001.exr", message)

    def test_require_file(self) -> None:
        self.assertEqual(self.result["require_file_ok"], "wall.0002.exr")
        self.assertIn("is a directory", self.result["require_file_dir"])
        self.assertEqual(self.result["require_dir_ok"], "seq")

    def test_missing_messages_read_naturally(self) -> None:
        """The message sent to the model comes out matching the file/directory name."""
        self.assertTrue(self.result["require_file_missing"].startswith("No such file"))
        self.assertTrue(self.result["require_dir_missing"].startswith("No such directory"))

    def test_file_stat(self) -> None:
        self.assertEqual(self.result["file_stat"]["present"], 1)
        self.assertEqual(self.result["file_stat"]["absent"], {"exists": False})

    def test_is_inside_handles_short_names(self) -> None:
        """$HFS resolves to a short name like PROGRA~1."""
        entry = self.result["is_inside"]
        self.assertEqual(entry, {"inside": True, "outside": False, "hfs_short_name": True})

    # --- $HFS ---------------------------------------------------------------

    def test_hfs_bin(self) -> None:
        self.assertEqual(self.result["hfs_bin"], {"vcc": True, "absent": None})
        self.assertIn("$HFS/bin", self.result["require_hfs_bin_missing"])

    def test_run_hfs_tool(self) -> None:
        self.assertEqual(self.result["run_hfs_tool"], {"ok": True, "has_cvex": True})
        self.assertFalse(self.result["run_hfs_tool_absent"]["available"])

    def test_env_paths(self) -> None:
        self.assertTrue(self.result["env_paths"])

    def test_nothing_leaked_into_working_directory(self) -> None:
        self.assertEqual(self.result["cwd_after"], [])


if __name__ == "__main__":
    unittest.main()
