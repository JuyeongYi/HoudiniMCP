"""Tool call stats - what is used, what fails, and what is never called.

The log (`houdini_mcp.jsonl`) alone shows only the tools that were called. Here it is checked against all tools
registered in source (the AST scan of gen_pack_readmes) to also report **tools never called** and
**tools whose call was attempted but blocked by the schema and never reached the adapter** (rejected in observe.py).
The latter is the most direct evidence for fixing argument names and descriptions. Problems the model reported itself with report_issue
(event=feedback - odd results that passed without an exception, confusing descriptions, missing tools, workarounds) are collected too.

Runs without Houdini. The meaning of the log fields is in the module docstring of houdini_mcp/logs.py.
Old log lines without the structured field (event) are read from msg ("call X" / "failed X").

    python scripts/tool_stats.py                    # log at the default location
    python scripts/tool_stats.py --log path/to/houdini_mcp.jsonl
    python scripts/tool_stats.py --since 7 --top 30
    python scripts/tool_stats.py --json             # aggregate as JSON
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Iterable, Iterator

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from gen_pack_readmes import load_packs  # noqa: E402  # pyright: ignore[reportMissingImports]

LOG_FILENAME = "houdini_mcp.jsonl"

_LEGACY = re.compile(r"^(call|failed) (\S+)$")
"""The msg format from before structured fields existed."""

_EXC_LINE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Timeout|Interrupt|Exit))\b")
"""The exception class line in a stack trace. Old failed lines have no error field, so it is extracted here."""


@dataclass
class Event:
    event: str
    tool: str
    pack: str
    timestamp: str = ""
    elapsed_ms: int | None = None
    args: tuple[str, ...] = ()
    missing: tuple[str, ...] = ()
    reason: str = ""
    error: str = ""
    kind: str = ""
    summary: str = ""
    details: str = ""


@dataclass
class ToolStat:
    pack: str
    calls: int = 0
    failed: int = 0
    rejected: int = 0
    elapsed: list[int] = field(default_factory=list)
    errors: Counter = field(default_factory=Counter)
    sent_args: Counter = field(default_factory=Counter)
    missing: Counter = field(default_factory=Counter)

    def percentile(self, q: float) -> int | None:
        if not self.elapsed:
            return None
        ordered = sorted(self.elapsed)
        index = min(len(ordered) - 1, max(0, round(q * (len(ordered) - 1))))
        return ordered[index]


# --------------------------------------------------------------------------
# Input
# --------------------------------------------------------------------------


def inventory() -> dict[str, str]:
    """All tools registered in source: name -> pack."""
    tools: dict[str, str] = {}
    for pack in load_packs():
        for module in pack.modules:
            for tool in module.tools:
                tools[tool.name] = pack.name
    return tools


def default_log_paths() -> list[Path]:
    """Estimate, without Houdini, the default location where the server writes logs. Includes rotated files."""
    raw = os.environ.get("HOUDINI_MCP_LOG_DIR")
    if raw:
        return _rotated(Path(raw))
    pref = os.environ.get("HOUDINI_USER_PREF_DIR")
    roots: list[Path] = []
    if pref:
        roots.append(Path(pref.replace("__HVER__", "*")))
    elif sys.platform == "win32":
        roots.append(Path.home() / "Documents" / "houdini*")
    elif sys.platform == "darwin":
        roots.append(Path.home() / "Library" / "Preferences" / "houdini" / "*")
    else:
        roots.append(Path.home() / "houdini*")
    found: list[Path] = []
    for root in roots:
        # Only the last element (houdini*) is a wildcard, so globbing from the parent is enough.
        for directory in sorted(root.parent.glob(root.name)):
            found.extend(_rotated(directory / "log"))
    return found


def _rotated(directory: Path) -> list[Path]:
    """In the order `houdini_mcp.jsonl.5` ... `.1`, `houdini_mcp.jsonl` (oldest first)."""
    paths = list(directory.glob(LOG_FILENAME + "*"))

    def order(path: Path) -> tuple[int, str]:
        suffix = path.name[len(LOG_FILENAME):]
        return (-int(suffix[1:]) if suffix[1:].isdigit() else 0, path.name)

    return sorted(paths, key=order)


def read_events(paths: Iterable[Path], since: datetime | None = None) -> Iterator[Event]:
    for path in paths:
        with open(path, encoding="utf-8", errors="replace") as handle:
            for line in handle:
                try:
                    doc = json.loads(line)
                except ValueError:
                    continue
                event = parse_event(doc)
                if event is None:
                    continue
                if since is not None and event.timestamp and _parse_time(event.timestamp) < since:
                    continue
                yield event


def parse_event(doc: dict) -> Event | None:
    """One JSONL line as an Event. None for lines unrelated to tool calls."""
    category = str(doc.get("category", ""))
    pack = category[len("tools."):] if category.startswith("tools.") else ""
    kind = doc.get("event")
    if kind == "feedback":
        # report_issue (houdini_mcp/feedback.py). tool is the tool being reported (empty string if none).
        return Event(
            event="feedback",
            tool=str(doc.get("about") or ""),
            pack="",
            timestamp=str(doc.get("timestamp", "")),
            kind=str(doc.get("kind", "")),
            summary=str(doc.get("summary", "")),
            details=str(doc.get("details", "")),
        )
    if kind in ("call", "done", "failed", "rejected"):
        return Event(
            event=kind,
            tool=str(doc.get("tool", "?")),
            pack=pack,
            timestamp=str(doc.get("timestamp", "")),
            elapsed_ms=doc.get("elapsed_ms"),
            args=tuple(doc.get("args") or ()),
            missing=tuple(doc.get("missing") or ()),
            reason=str(doc.get("reason", "")),
            error=str(doc.get("error", "")),
        )
    legacy = _LEGACY.match(str(doc.get("msg", "")))
    if legacy is not None and pack:
        kind, tool = legacy.groups()
        error = _legacy_error(doc.get("exception") or "") if kind == "failed" else ""
        return Event(event=kind, tool=tool, pack=pack, timestamp=str(doc.get("timestamp", "")), error=error)
    return None


def _legacy_error(trace: str) -> str:
    """The last exception class name of the trace. If the message has several lines like a VEX error, the last line is the code."""
    for line in reversed(trace.strip().splitlines()):
        match = _EXC_LINE.match(line)
        if match:
            return match.group(1).rsplit(".", 1)[-1]
    return ""


def _parse_time(text: str) -> datetime:
    try:
        return datetime.fromisoformat(text)
    except ValueError:
        return datetime.min.replace(tzinfo=None)


# --------------------------------------------------------------------------
# Aggregation
# --------------------------------------------------------------------------


def aggregate(events: Iterable[Event], registered: dict[str, str]) -> dict:
    stats: dict[str, ToolStat] = {name: ToolStat(pack) for name, pack in registered.items()}
    days: Counter = Counter()
    reports: list[dict] = []
    for event in events:
        if event.event == "feedback":
            reports.append({
                "timestamp": event.timestamp, "kind": event.kind, "tool": event.tool or None,
                "summary": event.summary, "details": event.details,
            })
            continue
        stat = stats.get(event.tool)
        if stat is None:
            # A name in the log but not in source - a tool that was renamed or deleted.
            stat = stats[event.tool] = ToolStat(event.pack or "(not in source)")
        if event.event == "call":
            stat.calls += 1
            if event.timestamp:
                days[event.timestamp[:10]] += 1
        elif event.event == "done":
            if event.elapsed_ms is not None:
                stat.elapsed.append(int(event.elapsed_ms))
        elif event.event == "failed":
            stat.failed += 1
            if event.elapsed_ms is not None:
                stat.elapsed.append(int(event.elapsed_ms))
            if event.error:
                stat.errors[event.error] += 1
        elif event.event == "rejected":
            stat.rejected += 1
            stat.sent_args[", ".join(event.args) or "(none)"] += 1
            for name in event.missing:
                stat.missing[name] += 1

    packs: dict[str, dict] = defaultdict(lambda: {"tools": 0, "calls": 0, "failed": 0, "rejected": 0, "never": 0})
    for name, stat in stats.items():
        pack = packs[stat.pack]
        pack["tools"] += 1
        pack["calls"] += stat.calls
        pack["failed"] += stat.failed
        pack["rejected"] += stat.rejected
        if stat.calls == 0 and stat.rejected == 0 and name in registered:
            pack["never"] += 1

    return {
        "totals": {
            "registered": len(registered),
            "called": sum(1 for n, s in stats.items() if s.calls and n in registered),
            "calls": sum(s.calls for s in stats.values()),
            "failed": sum(s.failed for s in stats.values()),
            "rejected": sum(s.rejected for s in stats.values()),
        },
        "packs": dict(sorted(packs.items(), key=lambda kv: -kv[1]["calls"])),
        "tools": {
            name: {
                "pack": s.pack, "calls": s.calls, "failed": s.failed, "rejected": s.rejected,
                "p50_ms": s.percentile(0.5), "p95_ms": s.percentile(0.95), "max_ms": max(s.elapsed) if s.elapsed else None,
                "errors": dict(s.errors), "sent_args": dict(s.sent_args), "missing": dict(s.missing),
            }
            for name, s in stats.items()
        },
        "never_called": {
            pack: sorted(n for n, s in stats.items() if s.pack == pack and s.calls == 0 and s.rejected == 0 and n in registered)
            for pack in packs
        },
        "rejected_only": sorted(n for n, s in stats.items() if s.rejected and not s.calls),
        "unregistered": sorted(n for n in stats if n not in registered),
        "days": dict(sorted(days.items())),
        "feedback": {
            "count": len(reports),
            "by_kind": dict(Counter(r["kind"] for r in reports).most_common()),
            "by_tool": dict(Counter(r["tool"] or "(general)" for r in reports).most_common()),
            "reports": sorted(reports, key=lambda r: r["timestamp"], reverse=True),
        },
    }


# --------------------------------------------------------------------------
# Output
# --------------------------------------------------------------------------


def render(stats: dict, top: int) -> str:
    out: list[str] = []
    t = stats["totals"]
    out.append(
        f"Of {t['registered']} registered, {t['called']} tools called - {t['calls']} calls - "
        f"{t['failed']} failed - {t['rejected']} schema rejections"
    )
    out.append("")
    out.append("By pack                           tools  calls fail  rej  uncalled")
    for pack, p in stats["packs"].items():
        out.append(f"  {pack:32s}{p['tools']:3d} {p['calls']:6d} {p['failed']:5d} {p['rejected']:5d} {p['never']:6d}")

    ranked = sorted(stats["tools"].items(), key=lambda kv: -kv[1]["calls"])[:top]
    out.append("")
    out.append(f"Most used tools top {top}                 calls  fail  p50ms  p95ms  maxms")
    for name, s in ranked:
        if not s["calls"]:
            break
        out.append(
            f"  {name:32s}{s['calls']:5d} {s['failed']:5d} "
            f"{_ms(s['p50_ms'])} {_ms(s['p95_ms'])} {_ms(s['max_ms'])}"
        )

    slow = sorted((kv for kv in stats["tools"].items() if kv[1]["p95_ms"] is not None), key=lambda kv: -kv[1]["p95_ms"])[:10]
    if slow:
        out.append("")
        out.append("Slow tools (p95)                   calls  p50ms  p95ms  maxms")
        for name, s in slow:
            out.append(f"  {name:32s}{s['calls']:5d} {_ms(s['p50_ms'])} {_ms(s['p95_ms'])} {_ms(s['max_ms'])}")

    failing = sorted((kv for kv in stats["tools"].items() if kv[1]["failed"]), key=lambda kv: -kv[1]["failed"])[:10]
    if failing:
        out.append("")
        out.append("Frequently failing tools          fail/calls  exception")
        for name, s in failing:
            errors = ", ".join(f"{k} {v}" for k, v in sorted(s["errors"].items(), key=lambda kv: -kv[1])[:3])
            out.append(f"  {name:32s}{s['failed']:4d}/{s['calls']:<5d} {errors}")

    rejected = sorted((kv for kv in stats["tools"].items() if kv[1]["rejected"]), key=lambda kv: -kv[1]["rejected"])
    if rejected:
        out.append("")
        out.append("Schema rejections - arguments the model sent -> arguments the schema required")
        for name, s in rejected:
            sent = "; ".join(f"[{k}]×{v}" for k, v in sorted(s["sent_args"].items(), key=lambda kv: -kv[1])[:3])
            missing = ", ".join(f"{k}×{v}" for k, v in sorted(s["missing"].items(), key=lambda kv: -kv[1])[:4])
            out.append(f"  {name:32s}{s['rejected']:3d}x  sent {sent}  ->  required {missing}")
        if stats["rejected_only"]:
            out.append("  (tools that never reached the adapter even once: " + ", ".join(stats["rejected_only"]) + ")")

    out.append("")
    out.append("Tools never called")
    for pack, names in sorted(stats["never_called"].items(), key=lambda kv: -len(kv[1])):
        if not names:
            continue
        total = stats["packs"][pack]["tools"]
        out.append(f"  {pack}  {len(names)}/{total}")
        out.append("    " + ", ".join(names))

    feedback = stats["feedback"]
    if feedback["count"]:
        out.append("")
        kinds = ", ".join(f"{k} {v}" for k, v in feedback["by_kind"].items())
        out.append(f"Problems reported by the model (report_issue) {feedback['count']} - {kinds}")
        for report in feedback["reports"][:top]:
            out.append(f"  {report['timestamp'][:16]}  {report['kind']:13s} {report['tool'] or '-':24s} {report['summary']}")

    if stats["unregistered"]:
        out.append("")
        out.append("Names in the log but not in source (renamed/deleted): " + ", ".join(stats["unregistered"]))

    if stats["days"]:
        out.append("")
        out.append("Calls by date: " + ", ".join(f"{d} {n}" for d, n in stats["days"].items()))
    return "\n".join(out)


def _ms(value: int | None) -> str:
    return f"{value:6d}" if value is not None else "     -"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--log", type=Path, action="append", help="JSONL log file. Can be given several times. Default is the server's default location")
    parser.add_argument("--since", type=int, metavar="DAYS", help="only the last N days")
    parser.add_argument("--top", type=int, default=20)
    parser.add_argument("--json", action="store_true", help="output the aggregate as JSON")
    args = parser.parse_args()

    paths = args.log or default_log_paths()
    if not paths:
        print("Could not find a log file. Specify one with --log.", file=sys.stderr)
        return 1
    since = datetime.now().astimezone() - timedelta(days=args.since) if args.since else None
    stats = aggregate(read_events(paths, since), inventory())
    stats["log_files"] = [str(p) for p in paths]
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    else:
        print("Log: " + ", ".join(str(p) for p in paths))
        print(render(stats, args.top))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
