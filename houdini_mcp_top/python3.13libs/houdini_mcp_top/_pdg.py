"""PDG reading helpers (no tools); their error and summary texts reach the model.

Does not import houdini_mcp. The background hython process (`_jobs.SPAWN_SCRIPT`) reads only
this module and builds a summary of the same shape - the results of the foreground cook and
the background cook must have the same form so the model reads them one way.

Measurement notes (Houdini 22.0.368, hython)
- State counts are obtained by counting `pdg.Node.workItems`, not `hou.TopNode.workItemStates()`.
  The hou-side counts are only updated when main-thread events run - they gave old values
  even right after `dirtyWorkItems` and during an async cook.
- `getCookState()` also sometimes stayed as `Cooking` after a blocking cook finished.
  It is included for reference only.
- A work item's log is at `logURI` (`file:C:/.../pdgtemp/<pid>/logs/<name>.log`).
  For out-of-process items stdout/stderr are mixed and accumulate in one file, and on failure
  `*** Failed with Exit Code = N` is appended to the last line. In-process items may have no log file.
- If an in-process pythonscript raises an exception, the work item does not remain as
  `CookedFail` but is **deleted**. The error remains only as a node error (`hou.Node.errors()`).
  So when looking at failures, also look at the node errors.
- A topology (`topnet`)'s `getPDGNode()` is None. Count the nodes inside, not the container.
  `topnet.cookWorkItems()` cooks the display node.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse
from urllib.request import url2pathname

import hou
import pdg

STATE_NAMES: dict[Any, str] = {
    pdg.workItemState.Undefined: "undefined",
    pdg.workItemState.Uncooked: "uncooked",
    pdg.workItemState.Waiting: "waiting",
    pdg.workItemState.Scheduled: "scheduled",
    pdg.workItemState.Cooking: "cooking",
    pdg.workItemState.CookedSuccess: "cooked_success",
    pdg.workItemState.CookedCache: "cooked_cache",
    pdg.workItemState.CookedFail: "cooked_fail",
    pdg.workItemState.CookedCancel: "cooked_cancel",
    pdg.workItemState.Dirty: "dirty",
}
"""pdg.workItemState as names the model reads. They become the keys of tool results."""

DONE_STATES = ("cooked_success", "cooked_cache", "cooked_fail", "cooked_cancel")
"""States counted as finished in the progress calculation."""

EXIT_CODE = re.compile(r"Failed with Exit Code\s*=\s*(-?\d+)")
"""The line the local scheduler appends at the end of a failure log."""

ERROR_WORDS = re.compile(r"error|exception|failed|fatal|traceback|cannot|could not|not found|denied", re.I)

MAX_ATTRIB_VALUES = 16
MAX_STRING = 400


def state_name(state: Any) -> str:
    return STATE_NAMES.get(state, str(state).rsplit(".", 1)[-1].lower())


# --------------------------------------------------------------------------
# Finding nodes
# --------------------------------------------------------------------------


def top_node(path: str) -> hou.TopNode:
    """Find a TOP node (or TOP network). Otherwise say what to do next."""
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}. Find the TOP network path with find_nodes.")
    if not isinstance(node, hou.TopNode):
        inside = [child.path() for child in node.children() if isinstance(child, hou.TopNode)]
        hint = f" TOP nodes inside it: {inside[:5]}." if inside else ""
        raise ValueError(
            f"{path} is a {node.type().name()}, not a TOP node.{hint} "
            f"Pass a topnet or a TOP node inside it."
        )
    return node


def is_network(node: hou.TopNode) -> bool:
    """Is it a container that holds TOP nodes inside (topnet, TOP subnet)."""
    try:
        return node.childTypeCategory() == hou.topNodeTypeCategory() and node.getPDGNode() is None
    except hou.OperationFailed:
        return False


def work_nodes(node: hou.TopNode) -> list[hou.TopNode]:
    """The nodes whose states to count. For a network, all TOP nodes inside (excluding schedulers); otherwise itself.

    Does not flatten with `allSubChildren()`. A locked TOP HDA such as ROP Geometry Output
    (ropgeometry) is not a network (`getPDGNode()` gives the pdg node of the ropfetch1 inside)
    but contains `ropfetch1`, so flattening counts the same work item on two lines
    (measured 22.0.368: network total=2 for one 1-frame ropgeometry). So descend only for a
    network (topnet, TOP subnet), and count the same pdg node only once.
    """
    if not is_network(node):
        return [node]
    found: list[hou.TopNode] = []
    seen: set[str] = set()

    def walk(network: hou.TopNode) -> None:
        for child in network.children():
            if not isinstance(child, hou.TopNode) or child.isScheduler():
                continue
            if is_network(child):
                walk(child)
                continue
            try:
                pdg_node = child.getPDGNode()
            except hou.OperationFailed:
                pdg_node = None
            key = pdg_node.name if pdg_node is not None else child.path()
            if key in seen:
                continue
            seen.add(key)
            found.append(child)

    walk(node)
    return found


def pdg_items(node: hou.TopNode) -> list[Any]:
    """The pdg work items of a node. If it was never cooked there is no pdg node, so an empty list."""
    try:
        pdg_node = node.getPDGNode()
    except hou.OperationFailed:
        return []
    if pdg_node is None:
        return []
    return list(pdg_node.workItems)


def graph_context(node: hou.TopNode) -> Any:
    try:
        return node.getPDGGraphContext()
    except hou.OperationFailed:
        return None


def is_cooking(node: hou.TopNode) -> bool:
    context = graph_context(node)
    return bool(context is not None and context.cooking)


# --------------------------------------------------------------------------
# State summary
# --------------------------------------------------------------------------


def counts(items: list[Any]) -> dict[str, int]:
    result: dict[str, int] = {}
    for item in items:
        name = state_name(item.state)
        result[name] = result.get(name, 0) + 1
    return result


def node_scheduler(node: hou.TopNode) -> str | None:
    try:
        pdg_node = node.getPDGNode()
    except hou.OperationFailed:
        pdg_node = None
    if pdg_node is not None and pdg_node.scheduler is not None:
        return pdg_node.scheduler.name
    parm = node.parm("topscheduler")
    if parm is not None and parm.eval():
        return parm.eval()
    return None


def status(node: hou.TopNode) -> dict[str, Any]:
    """Count the state of a node (or a whole network). Shared by top_status and the background summary."""
    totals: dict[str, int] = {}
    rows = []
    errors = []
    for child in work_nodes(node):
        items = pdg_items(child)
        per = counts(items)
        for key, value in per.items():
            totals[key] = totals.get(key, 0) + value
        node_errors = [text.strip()[:MAX_STRING] for text in child.errors()]
        node_warnings = [text.strip()[:MAX_STRING] for text in child.warnings()]
        if node_errors:
            errors.append({"node": child.path(), "errors": node_errors})
        rows.append(
            {
                "path": child.path(),
                "type": child.type().name(),
                "comment": child.comment(),
                "total": len(items),
                "counts": per,
                "scheduler": node_scheduler(child),
                "cook_state": str(child.getCookState(False)).rsplit(".", 1)[-1],
                "errors": node_errors,
                "warnings": node_warnings,
            }
        )
    total = sum(totals.values())
    done = sum(totals.get(key, 0) for key in DONE_STATES)
    return {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "is_network": is_network(node),
        "cooking": is_cooking(node),
        "total": total,
        "totals": totals,
        "progress": round(100.0 * done / total, 1) if total else None,
        "failed": totals.get("cooked_fail", 0),
        "nodes": rows,
        "node_errors": errors,
    }


# --------------------------------------------------------------------------
# One work item
# --------------------------------------------------------------------------


def log_path(item: Any) -> str | None:
    """`logURI` as a local path. If it is not file: (http etc. from a farm scheduler), the URI as is."""
    uri = getattr(item, "logURI", "") or ""
    if not uri:
        return None
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return uri
    # "file:C:/a/b.log" comes with path "C:/a/b.log", "file:///C:/a" comes as "/C:/a".
    # url2pathname converts both to a local path suited to the platform.
    return str(Path(url2pathname(parsed.path)))


def log_text(item: Any) -> str:
    """The full log. If there is no file, the messages accumulated on the work item (in-process)."""
    path = log_path(item)
    if path and Path(path).is_file():
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    try:
        return item.logMessages or ""
    except Exception:  # noqa: BLE001 - even if the log cannot be read, return the rest of the information
        return ""


def tail(text: str, lines: int) -> str:
    kept = [line for line in text.splitlines() if line.strip()]
    return "\n".join(kept[-lines:]) if lines > 0 else ""


def exit_code(text: str) -> int | None:
    found = EXIT_CODE.findall(text)
    return int(found[-1]) if found else None


def cause_line(text: str) -> str:
    """One line from the log that looks like the cause. It becomes the key for grouping the same cause.

    The `*** Failed with Exit Code` line the scheduler appends is not a cause, so skip it and
    pick the last line that looks like an error. If none, the last non-empty line.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    lines = [line for line in lines if not EXIT_CODE.search(line)]
    for line in reversed(lines):
        if ERROR_WORDS.search(line):
            return line[:MAX_STRING]
    return lines[-1][:MAX_STRING] if lines else ""


def _signature(line: str) -> str:
    """The cause text with digits erased. Groups the same error that differs only in frame number or index into one."""
    return re.sub(r"\d+", "#", line)


def _plain(value: Any) -> Any:
    if isinstance(value, (int, float, bool)) or value is None:
        return value
    if isinstance(value, str):
        return value[:MAX_STRING]
    path = getattr(value, "path", None)
    if isinstance(path, str):
        return path
    return str(value)[:MAX_STRING]


def attributes(item: Any, limit: int | None = None) -> dict[str, Any]:
    """User attributes. Internal ones starting with `__pdg_` are excluded. A length of 1 becomes a scalar."""
    result: dict[str, Any] = {}
    for name in item.attribNames():
        if name.startswith("__pdg"):
            continue
        if limit is not None and len(result) >= limit:
            result["..."] = "more attributes exist - see them all with work_item_info."
            break
        kind = item.attribType(name)
        try:
            if kind == pdg.attribType.File:
                values = [_plain(entry) for entry in item.fileAttribArray(name)]
            elif kind in (pdg.attribType.Int, pdg.attribType.Float, pdg.attribType.String):
                values = [_plain(entry) for entry in item.attribArray(name)]
            else:
                values = [_plain(item.attribValue(name))]
        except Exception as exc:  # noqa: BLE001 - do not lose everything because of one attribute
            values = [f"<could not read: {exc}>"]
        if len(values) > MAX_ATTRIB_VALUES:
            values = values[:MAX_ATTRIB_VALUES] + [f"... ({MAX_ATTRIB_VALUES} of {len(values)})"]
        result[name] = values[0] if len(values) == 1 else values
    return result


def files(entries: Any) -> list[dict[str, Any]]:
    return [{"path": entry.path, "tag": entry.tag} for entry in entries]


def item_brief(item: Any, node_path: str) -> dict[str, Any]:
    return {
        "node": node_path,
        "name": item.name,
        "id": item.id,
        "index": item.index,
        "state": state_name(item.state),
        "frame": item.frame if item.hasFrame else None,
    }


# --------------------------------------------------------------------------
# Failures
# --------------------------------------------------------------------------


def failures(node: hou.TopNode, limit: int = 10, tail_lines: int = 20) -> dict[str, Any]:
    """Group the failed work items by cause. Shared by failed_work_items and the background summary.

    Items that died from the same cause (the cause line with digits erased) form one group, and
    for each group only one representative item carries the command and log tail. The rest only name and index.
    """
    groups: dict[str, dict[str, Any]] = {}
    failed_count = 0
    node_errors = []
    for child in work_nodes(node):
        errors = [text.strip()[:MAX_STRING * 4] for text in child.errors()]
        if errors:
            node_errors.append({"node": child.path(), "type": child.type().name(), "errors": errors})
        for item in pdg_items(child):
            if item.state != pdg.workItemState.CookedFail:
                continue
            failed_count += 1
            text = log_text(item)
            cause = cause_line(text) or "(no cause line in the log)"
            key = _signature(cause)
            group = groups.get(key)
            if group is None:
                group = groups[key] = {
                    "cause": cause,
                    "count": 0,
                    "nodes": [],
                    "items": [],
                    "example": {
                        **item_brief(item, child.path()),
                        "command": item.command,
                        "exit_code": exit_code(text),
                        "log_path": log_path(item),
                        "log_tail": tail(text, tail_lines),
                        "attributes": attributes(item, limit=12),
                    },
                }
            group["count"] += 1
            if child.path() not in group["nodes"]:
                group["nodes"].append(child.path())
            if len(group["items"]) < 50:
                group["items"].append({"node": child.path(), "index": item.index, "id": item.id})
    ordered = sorted(groups.values(), key=lambda entry: -entry["count"])
    common = None
    if failed_count and len(groups) == 1:
        common = f"All {failed_count} failures share one cause: {ordered[0]['cause']}"
    elif failed_count:
        common = f"{failed_count} failures, {len(groups)} causes. Most common ({ordered[0]['count']}): {ordered[0]['cause']}"
    return {
        "path": node.path(),
        "failed_count": failed_count,
        "group_count": len(groups),
        "groups": ordered[: max(limit, 0)],
        "groups_omitted": max(len(ordered) - max(limit, 0), 0),
        "common_cause": common,
        "node_errors": node_errors,
    }
