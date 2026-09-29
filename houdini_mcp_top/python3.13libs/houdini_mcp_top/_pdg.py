"""PDG reading helpers (no tools); their error and summary texts reach the model.

houdini_mcp 를 import 하지 않는다. 백그라운드 hython 프로세스(`_jobs.SPAWN_SCRIPT`)가
이 모듈만 읽어 같은 모양의 요약을 만든다 - 앞창 쿡과 백그라운드 쿡의 결과가 같은
형태여야 모델이 한 가지 방식으로 읽는다.

실측 메모 (Houdini 22.0.368, hython)
- 상태 개수는 `hou.TopNode.workItemStates()` 가 아니라 `pdg.Node.workItems` 를 세서
  얻는다. hou 쪽 개수는 메인 스레드 이벤트가 돌아야 갱신된다 - `dirtyWorkItems`
  직후에도, 비동기 쿡 중에도 옛 값을 줬다.
- `getCookState()` 도 블로킹 쿡이 끝난 뒤 `Cooking` 으로 남아 있는 경우가 있었다.
  참고용으로만 싣는다.
- 워크아이템 로그는 `logURI` (`file:C:/.../pdgtemp/<pid>/logs/<name>.log`) 에 있다.
  out-of-process 항목은 stdout/stderr 가 섞여 한 파일에 쌓이고, 실패하면 마지막 줄에
  `*** Failed with Exit Code = N` 이 붙는다. in-process 항목은 로그 파일이 없을 수 있다.
- in-process pythonscript 가 예외를 내면 워크아이템이 `CookedFail` 로 남지 않고
  **지워진다**. 에러는 노드 에러(`hou.Node.errors()`)로만 남는다. 그래서 실패를
  볼 때 노드 에러도 함께 본다.
- 토폴로지(`topnet`)의 `getPDGNode()` 는 None 이다. 컨테이너가 아니라 안의 노드를
  센다. `topnet.cookWorkItems()` 는 디스플레이 노드를 쿡한다.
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
"""pdg.workItemState 를 모델이 읽을 이름으로. 툴 결과의 키가 된다."""

DONE_STATES = ("cooked_success", "cooked_cache", "cooked_fail", "cooked_cancel")
"""진행률 계산에서 끝난 것으로 치는 상태."""

EXIT_CODE = re.compile(r"Failed with Exit Code\s*=\s*(-?\d+)")
"""로컬 스케줄러가 실패 로그 끝에 붙이는 줄."""

ERROR_WORDS = re.compile(r"error|exception|failed|fatal|traceback|cannot|could not|not found|denied", re.I)

MAX_ATTRIB_VALUES = 16
MAX_STRING = 400


def state_name(state: Any) -> str:
    return STATE_NAMES.get(state, str(state).rsplit(".", 1)[-1].lower())


# --------------------------------------------------------------------------
# 노드 찾기
# --------------------------------------------------------------------------


def top_node(path: str) -> hou.TopNode:
    """TOP 노드(또는 TOP 네트워크)를 찾는다. 아니면 다음에 무엇을 할지 알려 준다."""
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
    """안에 TOP 노드를 담는 컨테이너(topnet, TOP subnet)인가."""
    try:
        return node.childTypeCategory() == hou.topNodeTypeCategory() and node.getPDGNode() is None
    except hou.OperationFailed:
        return False


def work_nodes(node: hou.TopNode) -> list[hou.TopNode]:
    """상태를 셀 노드들. 네트워크면 안의 TOP 노드 전부(스케줄러 제외), 아니면 자신.

    `allSubChildren()` 으로 펼치지 않는다. ROP Geometry Output(ropgeometry) 같은 잠긴
    TOP HDA 는 네트워크가 아니지만(`getPDGNode()` 가 안의 ropfetch1 의 pdg 노드를
    준다) 안에 `ropfetch1` 을 품고 있어, 펼치면 같은 워크아이템을 두 줄로 센다
    (실측 22.0.368: 1프레임 ropgeometry 하나에 네트워크 total=2). 그래서 네트워크
    (topnet, TOP subnet)일 때만 내려가고, 같은 pdg 노드는 한 번만 센다.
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
    """노드의 pdg 워크아이템. 한 번도 쿡하지 않았으면 pdg 노드가 없어 빈 목록이다."""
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
# 상태 요약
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
    """노드(또는 네트워크 전체)의 상태를 센다. top_status 와 백그라운드 요약이 같이 쓴다."""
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
# 워크아이템 하나
# --------------------------------------------------------------------------


def log_path(item: Any) -> str | None:
    """`logURI` 를 로컬 경로로. file: 이 아니면(팜 스케줄러의 http 등) URI 그대로."""
    uri = getattr(item, "logURI", "") or ""
    if not uri:
        return None
    parsed = urlparse(uri)
    if parsed.scheme != "file":
        return uri
    # "file:C:/a/b.log" 는 path 가 "C:/a/b.log", "file:///C:/a" 는 "/C:/a" 로 온다.
    # url2pathname 이 플랫폼에 맞게 둘 다 로컬 경로로 바꾼다.
    return str(Path(url2pathname(parsed.path)))


def log_text(item: Any) -> str:
    """로그 전문. 파일이 없으면 워크아이템에 쌓인 메시지(in-process)."""
    path = log_path(item)
    if path and Path(path).is_file():
        try:
            return Path(path).read_text(encoding="utf-8", errors="replace")
        except OSError:
            pass
    try:
        return item.logMessages or ""
    except Exception:  # noqa: BLE001 - 로그를 못 읽어도 나머지 정보는 돌려준다
        return ""


def tail(text: str, lines: int) -> str:
    kept = [line for line in text.splitlines() if line.strip()]
    return "\n".join(kept[-lines:]) if lines > 0 else ""


def exit_code(text: str) -> int | None:
    found = EXIT_CODE.findall(text)
    return int(found[-1]) if found else None


def cause_line(text: str) -> str:
    """로그에서 원인으로 보이는 줄 하나. 같은 원인끼리 묶는 열쇠가 된다.

    스케줄러가 붙이는 `*** Failed with Exit Code` 줄은 원인이 아니므로 건너뛰고,
    에러처럼 보이는 마지막 줄을 고른다. 없으면 마지막 비지 않은 줄.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    lines = [line for line in lines if not EXIT_CODE.search(line)]
    for line in reversed(lines):
        if ERROR_WORDS.search(line):
            return line[:MAX_STRING]
    return lines[-1][:MAX_STRING] if lines else ""


def _signature(line: str) -> str:
    """숫자를 지운 원인 문구. 프레임 번호·인덱스만 다른 같은 에러를 하나로 묶는다."""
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
    """사용자 어트리뷰트. `__pdg_` 로 시작하는 내부 것은 뺀다. 길이 1 이면 스칼라로."""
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
        except Exception as exc:  # noqa: BLE001 - 어트리뷰트 하나 때문에 전체를 잃지 않는다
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
# 실패
# --------------------------------------------------------------------------


def failures(node: hou.TopNode, limit: int = 10, tail_lines: int = 20) -> dict[str, Any]:
    """실패한 워크아이템을 원인별로 묶는다. failed_work_items 와 백그라운드 요약이 같이 쓴다.

    같은 원인(숫자를 지운 원인 줄)으로 죽은 항목은 한 그룹이 되고, 그룹마다 대표
    항목 하나만 커맨드·로그 꼬리까지 싣는다. 나머지는 이름·인덱스만.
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
