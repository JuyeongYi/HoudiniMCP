"""Dig into work items: why they failed, what they received and produced.

    failed_work_items  Failed items grouped by the same cause, with command, exit code and log tail
    work_item_info     Attributes, output files, command and log of one work item

Half the reason to use PDG is debugging batch jobs. It does not stop at state counts
("3 failed") but goes on to what each command printed before dying. If several died from the
same error, it is shown only once to save model context.
"""

from __future__ import annotations

from typing import Any

from houdini_mcp import tool

from . import _jobs, _pdg


@tool()
def failed_work_items(
    path: str | None = None,
    limit: int = 10,
    tail_lines: int = 20,
    job: str | None = None,
) -> dict[str, Any]:
    """Group failed work items by cause, with command, exit code and log tail.

    The last error-looking log line is taken as the cause; causes that differ only
    in numbers form one group. Only one representative item per group carries the
    command, log path, log tail and attributes; the rest give just node and
    index. To look at another item use work_item_info.

    When an in-process script (pythonscript etc.) raises, the work item is removed
    and only a node error remains, so `node_errors` is returned too; check it when
    failed_count is 0 but the cook did not succeed.

    Args:
        path: TOP node or TOP network path. For a network, all nodes inside are inspected.
            Omit it when job is given.
        limit: Maximum number of cause groups returned, most frequent first. For a
            job it can only trim within the 20 stored in the summary.
        tail_lines: Log lines per representative item (blank lines excluded). For a
            job it can only shorten within the 20 stored lines.
        job: Background job id. If given, reads the summary the process wrote when it finished.
    """
    if job:
        state = _jobs.job_state(_jobs.read_job(job))
        summary = state.get("summary")
        if not summary and "error" in state:
            return {"job": job, "finished": True, "error": state["error"], "log_tail": state["log_tail"]}
        if not summary:
            return {
                "job": job,
                "finished": False,
                "progress": state["progress"],
                "log_tail": state["log_tail"],
                "note": "The job has not finished. Follow progress with job_status(job=...) and call again when it is done.",
            }
        if "error" in summary:
            return {"job": job, "finished": True, "error": summary["error"], "log_tail": state["log_tail"]}
        return {"job": job, "finished": True, **_trim(summary["failures"], limit, tail_lines)}
    if not path:
        raise ValueError("Pass either path (a TOP node or network) or job (a background job id).")
    return _pdg.failures(_pdg.top_node(path), limit=limit, tail_lines=tail_lines)


def _trim(failures: dict[str, Any], limit: int, tail_lines: int) -> dict[str, Any]:
    """Trim the background summary (stored with 20 groups and 20 tail lines) to the requested limit / tail_lines."""
    groups = failures.get("groups") or []
    kept = groups[: max(limit, 0)]
    trimmed = []
    for group in kept:
        example = dict(group.get("example") or {})
        example["log_tail"] = _pdg.tail(example.get("log_tail") or "", tail_lines)
        trimmed.append({**group, "example": example})
    return {
        **failures,
        "groups": trimmed,
        "groups_omitted": failures.get("groups_omitted", 0) + len(groups) - len(kept),
    }


def _find_item(path: str, index: int | None, item_id: int | None) -> tuple[Any, str]:
    node = _pdg.top_node(path)
    candidates = []
    for child in _pdg.work_nodes(node):
        for item in _pdg.pdg_items(child):
            if item_id is not None and item.id == item_id:
                return item, child.path()
            candidates.append((item, child.path()))
    if item_id is not None:
        raise ValueError(
            f"No work item with id {item_id} under {path}. Ids change on every recook. "
            f"Check the current items with failed_work_items or top_status."
        )
    if _pdg.is_network(node):
        raise ValueError(
            f"{path} is a network, so index cannot select an item (each node counts from 0). "
            f"Pass a node path with index, or pass id."
        )
    for item, node_path in candidates:
        if item.index == index:
            return item, node_path
    indexes = sorted({item.index for item, _ in candidates})
    if not indexes:
        raise ValueError(f"{path} has no work items. Create them first with cook_top(mode='generate').")
    raise ValueError(
        f"{path} has no work item with index {index}. Available indexes: {indexes[:30]}"
        f"{' ...' if len(indexes) > 30 else ''}"
    )


@tool()
def work_item_info(
    path: str,
    index: int | None = None,
    id: int | None = None,  # noqa: A002 - keep the name as PDG uses it
    tail_lines: int = 30,
) -> dict[str, Any]:
    """Return one work item's attributes, output files, command, dependencies and log.

    index is the position within a node (from 0); id is unique across the whole
    graph. Pass the node/index/id given by failed_work_items as they are. Ids
    change on recook, so prefer index over an old id.

    Args:
        path: TOP node path (when selecting by index). A network path is also fine when selecting by id.
        index: Work item position within the node. Give this or id.
        id: Work item id (unique across the graph).
        tail_lines: Number of log tail lines (blank lines excluded). 0 omits the log.
    """
    if (index is None) == (id is None):
        raise ValueError("Pass exactly one of index and id, e.g. work_item_info(path, index=3).")
    item, node_path = _find_item(path, index, id)
    text = _pdg.log_text(item) if tail_lines > 0 else ""
    info = _pdg.item_brief(item, node_path)
    info.update(
        {
            "label": item.label,
            "priority": item.priority,
            "in_process": bool(item.isInProcess),
            "cook_duration": round(item.cookDuration, 3),
            "command": item.command,
            "attributes": _pdg.attributes(item),
            "output_files": _pdg.files(item.outputFiles),
            "expected_outputs": _pdg.files(item.expectedOutputFiles),
            "input_files": _pdg.files(item.inputFiles),
            "dependencies": [dep.name for dep in item.dependencies],
            "log_path": _pdg.log_path(item),
            "exit_code": _pdg.exit_code(text),
            "log_tail": _pdg.tail(text, tail_lines),
        }
    )
    return info
