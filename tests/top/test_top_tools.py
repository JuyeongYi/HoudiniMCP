"""houdini_mcp_top regression test.

Launches hython as a subprocess to run scenario.py and checks **whether the results match
the correct answers**. Same approach as tests/chop - it also runs from the system python.

What is pinned here:

  - failed_work_items groups work items that died from the same error under one cause, and
    gives the exit code and the log tail (the actual stderr)
  - An in-process script exception is caught as a node error without a work item
  - work_item_info gives attribute values and output files as they are
  - generate / dirty / cancel / session async cooks are reflected correctly in the state counts
  - A background cook writes files per the job file convention and leaves a summary of the same shape
  - Failure messages say what to do next

Run:
    python -m pytest tests/top -q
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
    """Load the scenario under a unique module name (see the comment in tests/chop - avoids name collisions)."""
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_top_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_scenario = _load_scenario()
MARKER = _scenario.MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_top")
"""Packages to put on PYTHONPATH. The TOP pack runs without other tool packs (pack independence)."""

TIMEOUT = 900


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
        # The scenario may print non-ASCII text. Reading with the locale default codec would garble it.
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


class TopToolsTest(unittest.TestCase):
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
        for expected in ("cook_top", "failed_work_items", "list_schedulers"):
            self.assertIn(expected, names)

    def test_every_tool_called(self) -> None:
        self.assertEqual(self.result["uncalled"], [])

    def test_generate_then_cook(self) -> None:
        self.assertEqual(self.result["generate"], {"uncooked": 3})
        cooked = self.result["cook_summarize"]
        self.assertEqual(cooked["totals"], {"cooked_success": 3})
        self.assertEqual(cooked["progress"], 100.0)
        self.assertFalse(cooked["has_next"])

    def test_work_item_info_reads_attributes_and_outputs(self) -> None:
        info = self.result["work_item_info"]
        self.assertEqual(info["state"], "cooked_success")
        self.assertEqual(info["square"], 4)
        self.assertEqual(info["label_text"], "item2")
        self.assertEqual(len(info["outputs"]), 1)
        self.assertTrue(info["outputs"][0].endswith("summary_2.json"))
        self.assertEqual(info["dependencies"], ["seed_items_3"])

    def test_failed_items_grouped_with_real_stderr(self) -> None:
        report = self.result["failed_work_items"]
        self.assertEqual(report["failed_count"], len(_scenario.FAILING))
        self.assertEqual(report["group_count"], 1)
        self.assertEqual(report["count"], len(_scenario.FAILING))
        self.assertEqual(report["indexes"], list(_scenario.FAILING))
        self.assertEqual(report["exit_code"], _scenario.EXIT_CODE)
        self.assertIn(_scenario.ERROR_TEXT, report["cause"])
        self.assertIn(_scenario.ERROR_TEXT, report["log_tail"])
        self.assertTrue(report["log_exists"])
        self.assertTrue(report["command_has_script"])
        self.assertIn("share one cause", report["common_cause"])
        self.assertIn("failed_work_items", self.result["cook_run_jobs"]["next"])

    def test_lookup_by_id(self) -> None:
        by_id = self.result["work_item_by_id"]
        self.assertEqual(by_id["state"], "cooked_fail")
        self.assertEqual(by_id["exit_code"], _scenario.EXIT_CODE)
        self.assertIn(by_id["index"], _scenario.FAILING)

    def test_status_counts_whole_network(self) -> None:
        status = self.result["top_status"]
        self.assertTrue(status["is_network"])
        # seed 3 + summarize 3 + run_jobs 5 (broken_script's item is deleted by the exception)
        self.assertEqual(status["total"], 11)
        self.assertEqual(status["failed"], 2)
        self.assertEqual(status["nodes"], ["broken_script", "run_jobs", "seed_items", "summarize"])
        self.assertTrue(status["comment_key"])

    def test_locked_rop_hda_counted_once(self) -> None:
        # ropgeometry contains ropfetch1 - if the network counted that too, it would double.
        rop = self.result["rop_hda"]
        self.assertEqual(rop["node_total"], 1)
        self.assertEqual(rop["network_total"], rop["node_total"])
        self.assertEqual(rop["network_rows"], ["write_box"])

    def test_in_process_exception_is_node_error(self) -> None:
        broken = self.result["broken"]
        self.assertEqual(broken["failed_count"], 0)
        self.assertEqual(broken["node_errors"], ["/obj/pdg_regression/broken_script"])
        self.assertTrue(broken["mentions"])

    def test_scheduler_slots(self) -> None:
        before = self.result["schedulers_before"]
        self.assertEqual(before["types"], ["localscheduler"])
        self.assertEqual(before["default"], "/obj/pdg_regression/localscheduler")
        after = self.result["schedulers_after"]
        self.assertTrue(after["default"])
        self.assertTrue(after["has_parms"])
        self.assertGreaterEqual(after["slots"], 1)

    def test_dirty_cancel_async(self) -> None:
        self.assertEqual(self.result["dirty_total"], 0)
        self.assertFalse(self.result["cancel_idle"]["was_cooking"])
        self.assertTrue(self.result["cancel_idle"]["note"])
        self.assertEqual(self.result["async_how"], "session_async")
        self.assertEqual(self.result["async_totals"], {"cooked_success": 3})

    def test_background_leaves_user_hip_alone(self) -> None:
        """A background run reads a copy. It does not save the user's .hip."""
        state = self.result["hip_untouched"]
        before, after = state["before"], state["after"]
        self.assertTrue(before["unsaved"], "The scenario failed to dirty the session")
        self.assertEqual(after["path"], before["path"])
        self.assertEqual(after["digest"], before["digest"])
        self.assertEqual(after["mtime_ns"], before["mtime_ns"])
        self.assertTrue(after["unsaved"], "The \"unsaved\" state is gone - the scene was saved")
        self.assertFalse(after["backup_dir"], "A $HIP/backup copy was left in the user's folder")

    def test_background_job_contract(self) -> None:
        job_file = self.result["job_file"]
        self.assertTrue(job_file["exists"])
        self.assertTrue(job_file["prefix"])
        self.assertEqual(job_file["kind"], "top")
        self.assertEqual(job_file["pack"], "houdini_mcp_top")
        for key in ("job", "pack", "kind", "node", "pid", "log", "expected_outputs",
                    "frame_range", "started", "progress_regex"):
            self.assertIn(key, job_file["keys"])
        background = self.result["background"]
        self.assertTrue(background["finished"], background["log_tail"])
        self.assertIsNone(background["error"], background["log_tail"])
        self.assertEqual(background["failed"], 2)
        self.assertEqual(background["progress"], 100.0)
        self.assertEqual(self.result["background_failures"], {"failed_count": 2, "group_count": 1})
        # A summary path is in the record so that base's job_status can attach the summary.
        self.assertEqual(self.result["summary_path_field"], {"present": True, "readable": True})

    def test_schedulers_skip_locked_hda_internals(self) -> None:
        listed = self.result["hda_schedulers"]
        if listed is None:
            self.skipTest("an installation without labs::archive_project")
        self.assertEqual(listed, ["/obj/sched_regression/localscheduler"])

    def test_background_status_and_cancel_live_in_base(self) -> None:
        """D5/D6: background status and cancel are handled by base's job_status / cancel_job."""
        self.assertFalse(self.result["cook_top_has_job_arg"])
        self.assertFalse(self.result["top_status_has_job_arg"])
        self.assertIn("cancel_job", self.result["background_cancel_message"])

    def test_background_failures_honour_limit_and_tail(self) -> None:
        self.assertEqual(self.result["background_trimmed"], {"groups": 0, "groups_omitted": 1})
        self.assertLessEqual(self.result["background_tail_lines"], 2)

    def test_dead_job_without_summary_is_finished(self) -> None:
        dead = self.result["dead_job"]
        self.assertTrue(dead["finished"])
        self.assertIn("process exited without summary", dead["error"])
        self.assertIn("License not available", dead["log_tail"])
        self.assertIn("process exited without summary", dead["failures_error"])
        self.assertTrue(dead["failures_finished"])
        if sys.platform == "win32":
            self.assertTrue(self.result["reused_pid_finished"])

    def test_error_messages_say_what_to_do(self) -> None:
        messages = self.result["messages"]
        self.assertIn("pdg_regression", messages["not_top"])
        self.assertIn("list_schedulers", messages["scheduler"])
        self.assertIn("[0, 1, 2]", messages["bad_index"])
        self.assertIn("index=3", messages["both_missing"])
        self.assertIn("job", messages["no_target"])
        self.assertIn("cook_top(background=True)", messages["bad_job"])


if __name__ == "__main__":
    unittest.main()
