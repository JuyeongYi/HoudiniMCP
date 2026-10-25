"""houdini_mcp_top regression scenario. Runs inside hython.

`hou` is not available to a plain system python import, so the test launches this file as a
hython subprocess and reads and checks the single JSON line printed at the end.
Same approach as tests/chop.

Builds networks with known answers:

  - run_jobs      5 genericgenerator items. Each item runs a hython script out-of-process,
                  and indexes 1 and 3 print the same error to stderr and die with exit code 3
                  -> does failed_work_items group the 2 under **one cause** and read exit code 3
  - summarize     3 pythonscript (in-process) items. Attach attributes and output files
                  -> does work_item_info give the attribute values and output paths as they are
  - broken_script a pythonscript raises an exception. The work item is deleted and only a node error remains
                  -> is it caught in node_errors of failed_work_items
  - Does a background cook write files per the job file convention, and give a failure summary of the same shape when finished

**Every registered tool is called, none left out.** Tools that were not called are reported
as `uncalled` and the test fails.
"""

from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
import tempfile
import time
import traceback
from datetime import datetime, timezone
from pathlib import Path

MARKER = "TOPTEST_JSON:"
"""Only the single line with this prefix is read by the test, because it is mixed with Houdini's own output."""

JOB_COUNT = 5
FAILING = (1, 3)
EXIT_CODE = 3
ERROR_TEXT = "ERROR: output directory missing for item"

ITEM_SCRIPT = f"""import sys
index = int(sys.argv[1])
print("processing item", index)
if index in {FAILING!r}:
    sys.stderr.write("{ERROR_TEXT} %d\\n" % index)
    sys.exit({EXIT_CODE})
print("ok", index)
"""
"""The script one work item runs. Failing items print the same error that differs only in index."""


def _hip_state() -> dict:
    """The state printed to check that the user's .hip was not overwritten by the background run."""
    import hashlib

    import hou

    path = Path(hou.hipFile.path())
    return {
        "path": hou.hipFile.path(),
        "digest": hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None,
        "mtime_ns": path.stat().st_mtime_ns if path.is_file() else None,
        "unsaved": hou.hipFile.hasUnsavedChanges(),
        "backup_dir": (path.parent / "backup").exists(),
    }


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_top", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # The test needs to know which tool broke and why.
            errors[f"{tool_name}:{len(errors)}"] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def message(tool_name: str, **kwargs) -> str:
        try:
            call[tool_name](**kwargs)
        except Exception as exc:
            return str(exc)
        return ""

    tmp = Path(tempfile.mkdtemp(prefix="hmcp_toptest_"))
    hou.hipFile.save((tmp / "top_regression.hip").as_posix())
    script = tmp / "item.py"
    script.write_text(ITEM_SCRIPT, encoding="utf-8")

    out: dict[str, object] = {"registered": sorted(registered)}

    topnet = hou.node("/obj").createNode("topnet", "pdg_regression")
    run_jobs = topnet.createNode("genericgenerator", "run_jobs")
    run_jobs.parm("itemcount").set(JOB_COUNT)
    run_jobs.parm("pdg_command").set(f'"$HFS/bin/hython" "{script.as_posix()}" `@pdg_index`')

    seeds = topnet.createNode("genericgenerator", "seed_items")
    seeds.parm("itemcount").set(3)
    summarize = topnet.createNode("pythonscript", "summarize")
    summarize.setInput(0, seeds)
    summarize.parm("script").set(
        "work_item.setIntAttrib('square', work_item.index * work_item.index)\n"
        "work_item.setStringAttrib('label_text', 'item%d' % work_item.index)\n"
        f"work_item.addOutputFile('{(tmp / 'summary').as_posix()}_%d.json' % work_item.index, 'file/json')\n"
    )
    broken = topnet.createNode("pythonscript", "broken_script")
    broken.setInput(0, seeds)
    broken.parm("script").set("raise RuntimeError('broken on purpose')\n")
    summarize.setDisplayFlag(True)
    hou.hipFile.save()

    # --- Scheduler (before the cook) ----------------------------------------
    before = run("list_schedulers", topnet=topnet.path())
    out["schedulers_before"] = {
        "count": len(before["schedulers"]),
        "default": before["default_scheduler"],
        "types": [row["type"] for row in before["schedulers"]],
    }

    # --- generate -> cook ----------------------------------------------------
    generated = run("cook_top", path=summarize.path(), mode="generate")
    out["generate"] = generated["status"]["totals"]

    cooked = run("cook_top", path=summarize.path(), mode="cook")
    out["cook_summarize"] = {
        "totals": cooked["status"]["totals"],
        "progress": cooked["status"]["progress"],
        "has_next": "next" in cooked,
    }

    info = run("work_item_info", path=summarize.path(), index=2)
    out["work_item_info"] = {
        "index": info["index"],
        "state": info["state"],
        "square": info["attributes"].get("square"),
        "label_text": info["attributes"].get("label_text"),
        "outputs": [entry["path"] for entry in info["output_files"]],
        "dependencies": info["dependencies"],
        "in_process": info["in_process"],
    }

    # --- Failing out-of-process items -----------------------------------------
    failed_cook = run("cook_top", path=run_jobs.path(), mode="cook")
    out["cook_run_jobs"] = {
        "totals": failed_cook["status"]["totals"],
        "next": failed_cook.get("next", ""),
    }

    status = run("top_status", path=topnet.path())
    out["top_status"] = {
        "is_network": status["is_network"],
        "total": status["total"],
        "failed": status["failed"],
        "nodes": sorted(row["path"].rsplit("/", 1)[-1] for row in status["nodes"]),
        "comment_key": all("comment" in row for row in status["nodes"]),
    }

    failures = run("failed_work_items", path=topnet.path())
    group = failures["groups"][0] if failures["groups"] else {}
    example = group.get("example", {})
    out["failed_work_items"] = {
        "failed_count": failures["failed_count"],
        "group_count": failures["group_count"],
        "cause": group.get("cause", ""),
        "count": group.get("count"),
        "indexes": sorted(entry["index"] for entry in group.get("items", [])),
        "exit_code": example.get("exit_code"),
        "log_tail": example.get("log_tail", ""),
        "log_exists": bool(example.get("log_path")) and Path(example["log_path"]).is_file(),
        "command_has_script": script.name in example.get("command", ""),
        "common_cause": failures["common_cause"],
    }

    by_id = run("work_item_info", path=topnet.path(), id=example.get("id", -1))
    out["work_item_by_id"] = {
        "index": by_id["index"] if by_id else None,
        "exit_code": by_id["exit_code"] if by_id else None,
        "state": by_id["state"] if by_id else None,
    }

    # --- An in-process exception remains as a node error ----------------------
    run("cook_top", path=broken.path(), mode="cook")
    broken_report = run("failed_work_items", path=broken.path())
    out["broken"] = {
        "failed_count": broken_report["failed_count"],
        "node_errors": [entry["node"] for entry in broken_report["node_errors"]],
        "mentions": any("broken on purpose" in text for entry in broken_report["node_errors"] for text in entry["errors"]),
    }

    after = run("list_schedulers", topnet=topnet.path())
    local = after["schedulers"][0] if after["schedulers"] else {}
    out["schedulers_after"] = {
        "default": local.get("default"),
        "slots": local.get("slots"),
        "slot_mode": local.get("slot_mode"),
        "has_parms": "maxprocsmenu" in local.get("parms", {}),
    }

    # --- dirty / cancel ------------------------------------------------------
    dirty = run("cook_top", path=topnet.path(), mode="dirty")
    out["dirty_total"] = dirty["status"]["total"]
    cancel = run("cook_top", path=topnet.path(), mode="cancel")
    out["cancel_idle"] = {"was_cooking": cancel["was_cooking"], "note": bool(cancel.get("note"))}

    # --- Do not count a locked ROP TOP HDA twice -------------------------------
    # ropgeometry contains ropfetch1. If the network is flattened with allSubChildren, the same
    # work item is counted on two lines and the network total becomes twice the node total.
    geo = hou.node("/obj").createNode("geo", "rop_source")
    box = geo.createNode("box", "source_box")
    rop_net = hou.node("/obj").createNode("topnet", "rop_regression")
    write_box = rop_net.createNode("ropgeometry", "write_box")
    write_box.parm("soppath").set(box.path())
    write_box.parm("sopoutput").set((tmp / "box.$F4.bgeo.sc").as_posix())
    write_box.setDisplayFlag(True)
    run("cook_top", path=write_box.path(), mode="cook")
    rop_node = run("top_status", path=write_box.path())
    rop_network = run("top_status", path=rop_net.path())
    out["rop_hda"] = {
        "node_total": rop_node["total"] if rop_node else None,
        "network_total": rop_network["total"] if rop_network else None,
        "network_rows": sorted(row["path"].rsplit("/", 1)[-1] for row in rop_network["nodes"]) if rop_network else None,
    }

    # --- Do not count schedulers inside a locked TOP HDA -----------------------
    # labs::archive_project contains localscheduler1 and inprocessscheduler1 inside.
    # If flattened with allSubChildren, internal schedulers the user cannot edit end up as lines.
    out["hda_schedulers"] = None
    if hou.nodeType(hou.topNodeTypeCategory(), "labs::archive_project::1.0") is not None:
        hda_net = hou.node("/obj").createNode("topnet", "sched_regression")
        hda_net.createNode("labs::archive_project::1.0", "archive_scene")
        listed = run("list_schedulers", topnet=hda_net.path()) or {}
        out["hda_schedulers"] = sorted(row["path"] for row in listed.get("schedulers", []))

    # --- Session async ---------------------------------------------------------
    started = run("cook_top", path=summarize.path(), mode="cook", wait=False)
    out["async_how"] = started["how"]
    deadline = time.time() + 60
    polled = None
    while time.time() < deadline:
        time.sleep(0.5)
        polled = call["top_status"](path=summarize.path())
        if not polled["cooking"] and polled["total"]:
            break
    out["async_totals"] = polled["totals"] if polled else None

    # --- Background hython -----------------------------------------------------
    # Launch with the session dirtied. The user's .hip must stay as it is and "unsaved" must remain too.
    hou.node("/obj").createNode("null", "unsaved_marker")
    hip_before = _hip_state()
    launched = run("cook_top", path=run_jobs.path(), mode="cook", background=True)
    out["hip_untouched"] = {"before": hip_before, "after": _hip_state()}
    job = launched["job"]
    job_file = Path(tempfile.gettempdir()) / "houdini_mcp_jobs" / f"{job}.json"
    record = json.loads(job_file.read_text(encoding="utf-8")) if job_file.is_file() else {}
    out["job_file"] = {
        "exists": job_file.is_file(),
        "keys": sorted(record),
        "kind": record.get("kind"),
        "pack": record.get("pack"),
        "prefix": job.startswith("houdini_mcp_top-"),
    }
    # The tool entry point for background state is base's job_status. This pack does not call base, so
    # what base does with the record (reading progress and summary) is done with the pack-internal `_jobs.job_state`.
    from houdini_mcp_top import _jobs

    deadline = time.time() + 300
    state = None
    while time.time() < deadline:
        time.sleep(2.0)
        state = _jobs.job_state(_jobs.read_job(job))
        if state["finished"]:
            break
    out["summary_path_field"] = {
        "present": "summary" in record,
        "readable": bool(record.get("summary")) and Path(record["summary"]).is_file(),
    }
    summary = (state or {}).get("summary") or {}
    out["background"] = {
        "finished": bool(state and state["finished"]),
        "progress": state["progress"] if state else None,
        "error": summary.get("error"),
        "failed": (summary.get("status") or {}).get("failed"),
        "log_tail": (state or {}).get("log_tail", "")[-1500:],
    }
    bg_failures = run("failed_work_items", job=job)
    out["background_failures"] = {
        "failed_count": bg_failures.get("failed_count") if bg_failures else None,
        "group_count": bg_failures.get("group_count") if bg_failures else None,
    }

    trimmed = run("failed_work_items", job=job, limit=0, tail_lines=2)
    out["background_trimmed"] = {
        "groups": len(trimmed.get("groups", [])) if trimmed else None,
        "groups_omitted": trimmed.get("groups_omitted") if trimmed else None,
    }
    trimmed = run("failed_work_items", job=job, limit=5, tail_lines=2)
    out["background_tail_lines"] = (
        max(len(group["example"]["log_tail"].splitlines()) for group in trimmed["groups"])
        if trimmed and trimmed.get("groups") else None
    )

    # Cancelling a background job is base's cancel_job. cook_top has no job argument.
    out["cook_top_has_job_arg"] = "job" in inspect.signature(call["cook_top"]).parameters
    out["top_status_has_job_arg"] = "job" in inspect.signature(call["top_status"]).parameters
    out["background_cancel_message"] = message(
        "cook_top", path=run_jobs.path(), mode="cancel", background=True
    )

    # --- A job that died without a summary: seen as finished, and the dead pid is not killed ---
    dead = subprocess.Popen([sys.executable, "-c", "pass"])
    dead.wait()
    ghost_id = "houdini_mcp_top-deadbeef"
    ghost_dir = Path(tempfile.mkdtemp(prefix="hmcp_toptest_ghost_"))
    ghost_log = ghost_dir / "cook.log"
    ghost_log.write_text("License not available\n", encoding="utf-8")
    ghost = {
        **record,
        "job": ghost_id,
        "pid": dead.pid,
        "log": ghost_log.as_posix(),
        "summary": (ghost_dir / "summary.json").as_posix(),
        "started": datetime.now(timezone.utc).isoformat(),
    }
    ghost_file = job_file.parent / f"{ghost_id}.json"
    ghost_file.write_text(json.dumps(ghost), encoding="utf-8")
    ghost_state = _jobs.job_state(_jobs.read_job(ghost_id))
    ghost_failures = run("failed_work_items", job=ghost_id) or {}
    out["dead_job"] = {
        "finished": ghost_state.get("finished"),
        "error": ghost_state.get("error"),
        "log_tail": ghost_state.get("log_tail"),
        "failures_error": ghost_failures.get("error"),
        "failures_finished": ghost_failures.get("finished"),
    }
    # If a process that appeared well after the job start time (this hython) holds that pid, it is a reuse.
    # The creation time comparison exists only on the Windows path (POSIX has only os.kill(pid, 0)).
    out["reused_pid_finished"] = None
    if sys.platform == "win32":
        reused = {**ghost, "pid": os.getpid(), "started": "2000-01-01T00:00:00+00:00"}
        ghost_file.write_text(json.dumps(reused), encoding="utf-8")
        out["reused_pid_finished"] = (run("failed_work_items", job=ghost_id) or {}).get("finished")
    ghost_file.unlink()

    # --- Do failure messages say what to do next --------------------------------
    out["messages"] = {
        "not_top": message("cook_top", path="/obj"),
        "scheduler": message("cook_top", path=topnet.node("localscheduler").path()),
        "bad_index": message("work_item_info", path=summarize.path(), index=99),
        "both_missing": message("work_item_info", path=summarize.path()),
        "no_target": message("failed_work_items"),
        "bad_job": message("failed_work_items", job="houdini_mcp_top-nope"),
    }

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
