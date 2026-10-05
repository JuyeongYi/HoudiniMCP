"""Cook TOP networks (cook_top) and count work items by state (top_status).

    cook_top    generate / cook / dirty / cancel. 앞창(블로킹), 세션 비동기, 백그라운드 hython
    top_status  이 세션 그래프의 상태별 워크아이템 수, 진행률, 스케줄러, 노드 에러

쿡을 거는 방법이 셋인 이유:

- 앞창 블로킹(기본) - 끝나면 결과를 바로 돌려준다. 툴은 메인 스레드에서 돌고 120초를
  넘기면 `MainThreadTimeout` 이 나므로 작은 네트워크·시험 쿡에만 쓴다.
- `wait=False` - 이 세션에서 비동기로 걸고 바로 돌아온다. 사용자는 TOP 네트워크 뷰에서
  진행을 보고, 모델은 top_status 로 폴링한다. 결과가 이 세션의 그래프에 남으므로
  failed_work_items / work_item_info 로 바로 파고들 수 있다.
- `background=True` - 지금 세션의 사본(saveAsBackup)을 잡 디렉토리에 떠 별도 hython 이
  쿡한다. 사용자 .hip 은 저장하지도 덮어쓰지도 않는다. Houdini 를 닫아도 계속된다.
  결과는 잡 요약 파일로만 돌아온다. 진행·요약은 base 의 job_status(job=...), 실패
  원인은 failed_work_items(job=...), 취소는 base 의 cancel_job(job=...) 로 한다.
  잡 파일 규약을 따르므로 상태·취소 진입점은 base 하나뿐이다(팩마다 따로 두지 않는다).

실측 (Houdini 22.0.368, hython): `cookWorkItems(block=False)` 뒤 메인 스레드가 쉬는
동안에도 in-process pythonscript 와 out-of-process genericgenerator 항목이 끝까지
쿡됐다. GUI 세션의 비동기 쿡은 hython 으로 확인할 수 없어 GUI 확인이 남아 있다.

씬 파라미터를 바꾸지 않으므로 `@undoable` 로 감싸지 않는다. 워크아이템 생성·dirty 는
Houdini Undo 에 들어가지 않는 PDG 그래프 상태다.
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
