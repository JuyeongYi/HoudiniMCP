"""Core tool: let the model report a problem with the MCP tools themselves.

When a tool ends with an exception, the adapter logs it (event=failed). But problems that pass without an exception - the result
looked odd, the tool description was wrong and caused confusion, the tool did not exist so run_python or another tool was
used instead - are recorded nowhere (tool log audit, 2026-10-06: from the logs alone it was impossible to tell whether
11 add_spare_parm calls + 5 press_button calls were workarounds). The model is made to report these itself.

They are logged in the same log file (houdini_mcp.jsonl) with category "feedback", event "feedback", and scripts/tool_stats.py
collects and shows them. They do not touch the scene, so they do not wait for the main thread (AFFINITY_ANY). The reason for putting
them in the core is the same as entries - they concern the MCP itself, not a Houdini feature, and must be callable
even when no pack is loaded.

Tool descriptions and messages go to the model, so they are written in English.
"""

from __future__ import annotations

import threading
from typing import Any, Literal

from . import logs
from .registry import AFFINITY_ANY, get_registry, pack_status, tool

IssueKind = Literal["bug", "wrong_result", "unclear_doc", "missing_tool", "workaround"]

MAX_SUMMARY = 300
MAX_DETAILS = 2000
MAX_REPORTS = 100
"""Upper limit on reports accepted per session. So the log does not overflow even if the model runs away on the same issue."""

_lock = threading.Lock()
_seen: set[tuple[str, str, str]] = set()
_count = 0


def _known_tool(name: str) -> bool:
    """Whether it is a registered tool, or a tool in the entry of a pack that is not loaded."""
    if get_registry().get(name) is not None:
        return True
    return any(name in entry.get("tools", ()) for entry in pack_status())


def _clip(text: str, limit: int) -> tuple[str, bool]:
    text = text.strip()
    if len(text) <= limit:
        return text, False
    return text[:limit], True


@tool(affinity=AFFINITY_ANY)
def report_issue(
    kind: IssueKind,
    summary: str,
    tool: str | None = None,
    details: str | None = None,
) -> dict[str, Any]:
    """Report a problem with the Houdini MCP tools themselves, so the developers can fix it.

    Call it once per distinct problem, then carry on with the task:

    - bug: a tool failed in a way its error message does not explain, or behaves inconsistently.
    - wrong_result: a tool succeeded, but what it returned or did to the scene was wrong.
    - unclear_doc: a tool's or an argument's description misled you.
    - missing_tool: no tool covers something you needed; say what you used instead.
    - workaround: you got around a tool's limitation another way (run_python, manual steps).

    Not for problems in the user's scene (find_error_nodes covers those), and not for your own
    mistakes that the error message already explained. Nothing in the scene changes; the report
    goes to the server log. A repeated report of the same problem is not stored again.

    Args:
        kind: bug, wrong_result, unclear_doc, missing_tool or workaround, as described above.
        summary: One sentence: what happened and what you expected, e.g. "set_view fails on an
            orthographic viewport instead of switching it to perspective".
        tool: The tool concerned, e.g. "set_view". Omit for a missing tool or a general issue.
        details: Optional specifics: the arguments you sent, the error text, what you did instead.
    """
    global _count
    summary_text, summary_cut = _clip(summary or "", MAX_SUMMARY)
    if not summary_text:
        raise ValueError(
            'summary is empty. Say in one sentence what happened and what you expected, e.g. '
            '"parm_info does not list menu tokens for dynamic menus".'
        )
    about = (tool or "").strip() or None
    details_text, details_cut = _clip(details or "", MAX_DETAILS)

    if not logs.ENABLED:
        return {
            "recorded": False,
            "reason": (
                "Server logging is off (ENABLE_HOUDINI_MCP_LOG), so the report was not stored. "
                "Tell the user about the problem instead."
            ),
        }
    key = (kind, about or "", summary_text.lower())
    with _lock:
        if key in _seen:
            return {"recorded": False, "duplicate": True, "note": "Already reported in this session."}
        if _count >= MAX_REPORTS:
            return {
                "recorded": False,
                "reason": f"This session already stored {MAX_REPORTS} reports; no more are taken.",
            }
        _seen.add(key)
        _count += 1

    known = _known_tool(about) if about else None
    entry: dict[str, Any] = {
        "event": "feedback",
        "kind": kind,
        "about": about,
        "summary": summary_text,
    }
    if known is not None:
        entry["about_known"] = known
    if details_text:
        entry["details"] = details_text
    logs.get_logger("feedback").warning("feedback %s %s", kind, about or "-", extra=logs.fields(**entry))

    result: dict[str, Any] = {"recorded": True, "kind": kind, "tool": about}
    if known is False and kind != "missing_tool":
        result["note"] = f"No tool named {about!r} is registered; the report was stored as given."
    if summary_cut or details_cut:
        result["truncated"] = [name for name, cut in (("summary", summary_cut), ("details", details_cut)) if cut]
    return result
