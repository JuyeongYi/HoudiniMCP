"""Core tool: let the model report a problem with the MCP tools themselves.

툴이 예외로 끝나면 어댑터가 로그에 남긴다(event=failed). 그러나 예외 없이 지나가는 문제 - 결과가
이상했다, 툴 설명이 틀려서 헤맸다, 툴이 없어 run_python 이나 다른 툴로 돌아갔다 - 는 아무 데도
남지 않는다(툴 로그 점검, 2026-10-06: add_spare_parm 11회 + press_button 5회가 우회였는지 로그만으로는
알 수 없었다). 모델이 그것을 스스로 알리게 한다.

같은 로그 파일(houdini_mcp.jsonl)에 category "feedback", event "feedback" 로 남고 scripts/tool_stats.py
가 모아 보여 준다. 씬을 건드리지 않으므로 메인 스레드를 기다리지 않는다(AFFINITY_ANY). 코어에 두는
까닭은 entries 와 같다 - Houdini 기능이 아니라 MCP 자체에 대한 것이고, 팩이 하나도 안 올라가 있어도
부를 수 있어야 한다.

툴 설명과 메시지는 모델에게 가므로 영어로 쓴다.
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
"""세션 하나에서 받는 보고 상한. 모델이 같은 일로 폭주해도 로그가 넘치지 않게."""

_lock = threading.Lock()
_seen: set[tuple[str, str, str]] = set()
_count = 0


def _known_tool(name: str) -> bool:
    """등록된 툴이거나, 올라가지 않은 팩의 엔트리에 있는 툴인지."""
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
