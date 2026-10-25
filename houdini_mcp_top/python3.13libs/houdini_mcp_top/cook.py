"""Cook TOP networks (cook_top) and count work items by state (top_status).

    cook_top    generate / cook / dirty / cancel. Foreground (blocking), session async, background hython
    top_status  Work item counts per state in this session's graph, progress, scheduler, node errors

Why there are three ways to start a cook:

- Foreground blocking (default) - returns the result right away when finished. Tools run on
  the main thread and `MainThreadTimeout` is raised past 120 seconds, so use it only for small
  networks and test cooks.
- `wait=False` - starts asynchronously in this session and returns immediately. The user
  watches progress in the TOP network view and the model polls with top_status. The results
  remain in this session's graph, so failed_work_items / work_item_info can dig in right away.
- `background=True` - take a copy of the current session (saveAsBackup) into the job
  directory and a separate hython cooks it. The user's .hip is neither saved nor overwritten.
  It continues even if Houdini is closed. Results come back only as a job summary file.
  Progress and summary go through base's job_status(job=...), failure causes through
  failed_work_items(job=...), and cancel through base's cancel_job(job=...).
  Since it follows the job file convention, there is only one entry point for status and
  cancel, in base (not duplicated per pack).

Measured (Houdini 22.0.368, hython): after `cookWorkItems(block=False)`, even while the main
thread was idle, in-process pythonscript and out-of-process genericgenerator items cooked to
the end. An async cook in a GUI session cannot be checked with hython, so GUI verification remains.

Scene parameters are not changed, so it is not wrapped in `@undoable`. Work item generation
and dirty are PDG graph state that does not go into Houdini Undo.
"""

from __future__ import annotations

from typing import Any, Literal

from houdini_mcp import tool

from . import _jobs, _pdg

CookMode = Literal["generate", "cook", "dirty", "cancel"]
MODES = ("generate", "cook", "dirty", "cancel")


def _result(node, mode: str, how: str) -> dict[str, Any]:
    snap = _pdg.status(node)
    result: dict[str, Any] = {"mode": mode, "how": how, "status": snap}
    if snap["failed"] or snap["node_errors"]:
        result["next"] = (
            f"{snap['failed']} failed work items, {len(snap['node_errors'])} nodes with errors. "
            f"See the cause with failed_work_items(path='{node.path()}')."
        )
    return result


@tool(writes=True)
def cook_top(
    path: str,
    mode: CookMode = "cook",
    background: bool = False,
    wait: bool = True,
    remove_outputs: bool = False,
) -> dict[str, Any]:
    """Cook a TOP node or TOP network: generate / cook / dirty / cancel.

    A network (topnet) path cooks up to the display node (orange flag); a node
    path cooks that node and everything upstream of it. Build TOP networks with
    the base create_node / connect_nodes / set_parms, and give nodes role names
    (`render_frames`, `wedge_seeds`; not `genericgenerator1`).

    A foreground cook (default) blocks the main thread. For cooks longer than the main-thread time limit (120 s by default) use
    `wait=False` (async in this session, poll with top_status) or
    `background=True` (separate hython, poll with the base job_status). Always
    test with a few work items first.

    If items failed, the result's `next` points to failed_work_items.

    Args:
        path: TOP node or TOP network path, e.g. /obj/topnet1, /tasks/topnet1/render_frames.
        mode: generate = create work items without cooking (to check counts and
            attributes); cook = generate and cook; dirty = clear work items (all
            for a network, that node for a node); cancel = stop the cook running
            in this session (cancelCook). Jobs started with background=True are
            not stopped here; use the base cancel_job(job=...).
        background: If True, snapshot the current session (saveAsBackup) into a
            job directory and cook it in a separate hython process. The user's
            .hip is neither saved nor overwritten and $HIP still points at the
            original scene directory. Unsaved changes are included in the
            snapshot. Returns a job without waiting for completion. Only for mode
            generate / cook. A scene that was never saved (no $HIP) is refused;
            run save_scene first.
        wait: If False, start the cook asynchronously in this session and return
            immediately; poll with top_status. Applies only to cook / generate
            with background=False.
        remove_outputs: With mode=dirty, also delete the output files the work items wrote to disk.
    """
    if mode not in MODES:
        raise ValueError(f"mode must be one of {', '.join(MODES)}: {mode!r}")

    if not path:
        raise ValueError(
            "Pass path (a TOP node or network path), e.g. cook_top(path='/obj/topnet1'). "
            "To stop a job started with background=True, use cancel_job(job=...)."
        )

    node = _pdg.top_node(path)
    if node.isScheduler():
        raise ValueError(
            f"{path} is a scheduler node. Pass the TOP node or TOP network to cook. "
            f"Scheduler settings are shown by list_schedulers."
        )

    if mode == "dirty":
        if background:
            raise ValueError("dirty clears this session's graph, so it cannot run with background=True.")
        if _pdg.is_network(node):
            node.dirtyAllWorkItems(remove_outputs)
        else:
            node.dirtyWorkItems(remove_outputs)
        return _result(node, mode, "session")

    if mode == "cancel":
        if background:
            raise ValueError("cook_top cannot stop background jobs. Use cancel_job(job=...).")
        was_cooking = _pdg.is_cooking(node)
        node.cancelCook()
        result = _result(node, mode, "session")
        result["was_cooking"] = was_cooking
        if not was_cooking:
            result["note"] = "No cook was running in this session. For a job started with background=True use cancel_job(job=...)."
        return result

    if background:
        record = _jobs.launch(node, mode)
        return {
            "mode": mode,
            "how": "background",
            "job": record["job"],
            "pid": record["pid"],
            "log": record["log"],
            "scene": record["scene"],
            "note": (
                "A separate hython is cooking a snapshot of this session; results will not "
                "appear in this session's TOP graph. Follow progress and the summary with "
                "job_status(job=...), then inspect failures with failed_work_items(job=...). "
                "Stop it with cancel_job(job=...)."
            ),
        }

    if _pdg.is_cooking(node):
        raise ValueError(
            f"The network of {node.path()} is already cooking. Check progress with top_status, "
            f"or stop it with cook_top(mode='cancel') and cook again."
        )
    generate_only = mode == "generate"
    if not wait:
        node.cookWorkItems(block=False, generate_only=generate_only)
        result = _result(node, mode, "session_async")
        result["note"] = "Cook started asynchronously in this session. Poll top_status until cooking is False."
        return result
    node.cookWorkItems(block=True, generate_only=generate_only)
    return _result(node, mode, "session_blocking")


@tool()
def top_status(path: str) -> dict[str, Any]:
    """Report work-item counts per state, progress, scheduler and node errors for a TOP node or network in this session.

    For a network path it returns per-state counts and totals for each TOP node
    inside. Counts do not say why something failed: if `failed` is not 0, move on
    to failed_work_items. An in-process script that raises leaves no work item and
    only a node error, so also check `node_errors`.

    Jobs started with cook_top(background=True) run in another process and have no
    results in this session's graph; follow their progress, log tail and final
    summary with job_status(job=...).

    Args:
        path: TOP node or TOP network path, e.g. /obj/topnet1.
    """
    return _pdg.status(_pdg.top_node(path))
