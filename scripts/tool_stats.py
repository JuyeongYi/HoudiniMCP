"""툴 호출 통계 - 무엇이 쓰이고, 무엇이 실패하고, 무엇이 한 번도 안 불렸는지.

로그(`houdini_mcp.jsonl`)만 보면 호출된 툴만 보인다. 여기서는 소스에 등록된 툴
전체(gen_pack_readmes 의 AST 스캔)와 대조해 **한 번도 호출되지 않은 툴**과,
**호출을 시도했지만 스키마에 막혀 어댑터에 닿지 못한 툴**(observe.py 의 rejected)
까지 낸다. 후자는 인자 이름·설명을 고칠 가장 직접적인 근거다. 모델이 report_issue 로 직접
알린 문제(event=feedback - 예외 없이 지나간 이상한 결과, 헷갈린 설명, 없는 툴, 우회)도 모은다.

Houdini 없이 돈다. 로그 필드의 뜻은 houdini_mcp/logs.py 의 모듈 docstring 에 있다.
구조화 필드(event) 가 없는 옛 로그 줄은 msg("call X" / "failed X") 로 읽는다.

    python scripts/tool_stats.py                    # 기본 위치의 로그
    python scripts/tool_stats.py --log path/to/houdini_mcp.jsonl
    python scripts/tool_stats.py --since 7 --top 30
    python scripts/tool_stats.py --json             # 집계를 JSON 으로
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
"""구조화 필드가 생기기 전의 msg 형식."""

_EXC_LINE = re.compile(r"^([A-Za-z_][\w.]*(?:Error|Exception|Timeout|Interrupt|Exit))\b")
"""스택 트레이스에서 예외 클래스 줄. 옛 failed 줄에는 error 필드가 없어 여기서 뽑는다."""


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
# 입력
# --------------------------------------------------------------------------


def inventory() -> dict[str, str]:
    """소스에 등록된 툴 전체: 이름 -> 팩."""
    tools: dict[str, str] = {}
    for pack in load_packs():
        for module in pack.modules:
            for tool in module.tools:
                tools[tool.name] = pack.name
    return tools


def default_log_paths() -> list[Path]:
    """서버가 로그를 쓰는 기본 위치를 Houdini 없이 추정한다. 회전된 파일도 포함."""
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
        # 마지막 요소(houdini*)만 와일드카드라 부모에서 glob 하면 된다.
        for directory in sorted(root.parent.glob(root.name)):
            found.extend(_rotated(directory / "log"))
    return found


def _rotated(directory: Path) -> list[Path]:
    """`houdini_mcp.jsonl.5` … `.1`, `houdini_mcp.jsonl` 순(오래된 것부터)."""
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
    """JSONL 한 줄을 Event 로. 툴 호출과 무관한 줄은 None."""
    category = str(doc.get("category", ""))
    pack = category[len("tools."):] if category.startswith("tools.") else ""
    kind = doc.get("event")
    if kind == "feedback":
        # report_issue(houdini_mcp/feedback.py). tool 은 보고 대상 툴이다(없으면 빈 문자열).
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
    """트레이스의 마지막 예외 클래스 이름. VEX 오류처럼 메시지가 여러 줄이면 끝 줄이 코드다."""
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
# 집계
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
            # 로그에는 있는데 소스에는 없는 이름 - 개명됐거나 지워진 툴이다.
            stat = stats[event.tool] = ToolStat(event.pack or "(소스에 없음)")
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
            stat.sent_args[", ".join(event.args) or "(없음)"] += 1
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
# 출력
# --------------------------------------------------------------------------


def render(stats: dict, top: int) -> str:
    out: list[str] = []
    t = stats["totals"]
    out.append(
        f"등록 {t['registered']}개 중 호출된 툴 {t['called']}개 · 호출 {t['calls']}회 · "
        f"실패 {t['failed']}회 · 스키마 거부 {t['rejected']}회"
    )
    out.append("")
    out.append("팩별                              툴   호출  실패  거부  미호출")
    for pack, p in stats["packs"].items():
        out.append(f"  {pack:32s}{p['tools']:3d} {p['calls']:6d} {p['failed']:5d} {p['rejected']:5d} {p['never']:6d}")

    ranked = sorted(stats["tools"].items(), key=lambda kv: -kv[1]["calls"])[:top]
    out.append("")
    out.append(f"많이 쓴 툴 {top}개                  호출  실패  p50ms  p95ms  maxms")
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
        out.append("느린 툴 (p95)                      호출  p50ms  p95ms  maxms")
        for name, s in slow:
            out.append(f"  {name:32s}{s['calls']:5d} {_ms(s['p50_ms'])} {_ms(s['p95_ms'])} {_ms(s['max_ms'])}")

    failing = sorted((kv for kv in stats["tools"].items() if kv[1]["failed"]), key=lambda kv: -kv[1]["failed"])[:10]
    if failing:
        out.append("")
        out.append("실패가 잦은 툴                    실패/호출  예외")
        for name, s in failing:
            errors = ", ".join(f"{k} {v}" for k, v in sorted(s["errors"].items(), key=lambda kv: -kv[1])[:3])
            out.append(f"  {name:32s}{s['failed']:4d}/{s['calls']:<5d} {errors}")

    rejected = sorted((kv for kv in stats["tools"].items() if kv[1]["rejected"]), key=lambda kv: -kv[1]["rejected"])
    if rejected:
        out.append("")
        out.append("스키마 거부 - 모델이 보낸 인자 → 스키마가 요구한 인자")
        for name, s in rejected:
            sent = "; ".join(f"[{k}]×{v}" for k, v in sorted(s["sent_args"].items(), key=lambda kv: -kv[1])[:3])
            missing = ", ".join(f"{k}×{v}" for k, v in sorted(s["missing"].items(), key=lambda kv: -kv[1])[:4])
            out.append(f"  {name:32s}{s['rejected']:3d}회  보냄 {sent}  →  요구 {missing}")
        if stats["rejected_only"]:
            out.append("  (한 번도 어댑터에 닿지 못한 툴: " + ", ".join(stats["rejected_only"]) + ")")

    out.append("")
    out.append("한 번도 호출되지 않은 툴")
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
        out.append(f"모델이 보고한 문제 (report_issue) {feedback['count']}건 - {kinds}")
        for report in feedback["reports"][:top]:
            out.append(f"  {report['timestamp'][:16]}  {report['kind']:13s} {report['tool'] or '-':24s} {report['summary']}")

    if stats["unregistered"]:
        out.append("")
        out.append("로그에는 있지만 소스에 없는 이름(개명·삭제): " + ", ".join(stats["unregistered"]))

    if stats["days"]:
        out.append("")
        out.append("날짜별 호출: " + ", ".join(f"{d} {n}" for d, n in stats["days"].items()))
    return "\n".join(out)


def _ms(value: int | None) -> str:
    return f"{value:6d}" if value is not None else "     -"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n", 1)[0])
    parser.add_argument("--log", type=Path, action="append", help="JSONL 로그 파일. 여러 번 줄 수 있다. 기본은 서버 기본 위치")
    parser.add_argument("--since", type=int, metavar="DAYS", help="최근 N일만")
    parser.add_argument("--top", type=int, default=20)
    parser.add_argument("--json", action="store_true", help="집계를 JSON 으로 낸다")
    args = parser.parse_args()

    paths = args.log or default_log_paths()
    if not paths:
        print("로그 파일을 찾지 못했습니다. --log 로 지정하세요.", file=sys.stderr)
        return 1
    since = datetime.now().astimezone() - timedelta(days=args.since) if args.since else None
    stats = aggregate(read_events(paths, since), inventory())
    stats["log_files"] = [str(p) for p in paths]
    if args.json:
        print(json.dumps(stats, ensure_ascii=False, indent=2))
    else:
        print("로그: " + ", ".join(str(p) for p in paths))
        print(render(stats, args.top))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
