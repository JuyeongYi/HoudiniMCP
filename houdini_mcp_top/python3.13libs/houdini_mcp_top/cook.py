"""TOP 네트워크를 쿡하고 상태를 센다.

    cook_top    generate / cook / dirty / cancel. 앞창(블로킹), 세션 비동기, 백그라운드 hython
    top_status  상태별 워크아이템 수, 진행률, 스케줄러, 노드 에러. job 을 주면 백그라운드 요약

쿡을 거는 방법이 셋인 이유:

- 앞창 블로킹(기본) - 끝나면 결과를 바로 돌려준다. 툴은 메인 스레드에서 돌고 120초를
  넘기면 `MainThreadTimeout` 이 나므로 작은 네트워크·시험 쿡에만 쓴다.
- `wait=False` - 이 세션에서 비동기로 걸고 바로 돌아온다. 사용자는 TOP 네트워크 뷰에서
  진행을 보고, 모델은 top_status 로 폴링한다. 결과가 이 세션의 그래프에 남으므로
  failed_work_items / work_item_info 로 바로 파고들 수 있다.
- `background=True` - 저장된 씬을 별도 hython 이 쿡한다. Houdini 를 닫아도 계속된다.
  결과는 잡 요약 파일로만 돌아온다(top_status(job=...)).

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
            f"실패 {snap['failed']}개, 에러 난 노드 {len(snap['node_errors'])}개. "
            f"failed_work_items(path='{node.path()}') 로 원인을 보세요."
        )
    return result


@tool()
def cook_top(
    path: str | None = None,
    mode: CookMode = "cook",
    background: bool = False,
    wait: bool = True,
    remove_outputs: bool = False,
    job: str | None = None,
) -> dict[str, Any]:
    """TOP 노드나 TOP 네트워크를 쿡한다 - generate / cook / dirty / cancel.

    네트워크(topnet) 경로를 주면 디스플레이 노드(주황 플래그)까지 쿡한다. 특정 노드
    경로를 주면 그 노드와 그 위쪽만 쿡한다. TOP 네트워크를 짓는 것은 base 의
    create_node / connect_nodes / set_parms 로 한다. 노드 이름은 역할이 드러나게 짓는다
    (`render_frames`, `wedge_seeds` 처럼. `genericgenerator1` 은 쓰지 않는다).

    앞창 쿡(기본)은 메인 스레드를 잡는다. 120초를 넘길 쿡은 `wait=False`(이 세션 비동기)나
    `background=True`(별도 hython) 로 걸고 top_status 로 폴링한다. 무엇이든 처음에는
    워크아이템 몇 개로 시험 쿡부터 한다.

    실패한 항목이 있으면 결과의 `next` 가 failed_work_items 를 가리킨다.

    Args:
        path: TOP 노드 또는 TOP 네트워크 경로. 예: /obj/topnet1, /tasks/topnet1/render_frames.
            mode=cancel 에 job 을 줄 때만 생략한다.
        mode: generate=워크아이템만 만들고 쿡하지 않는다(개수·어트리뷰트 확인용),
            cook=생성하고 쿡한다, dirty=워크아이템을 지운다(네트워크면 전체, 노드면 그 노드),
            cancel=도는 쿡을 멈춘다(job 을 주면 그 백그라운드 프로세스를 끝낸다).
        background: True 면 지금 세션의 사본(saveAsBackup)을 잡 디렉토리에 떠 별도 hython
            프로세스에서 쿡한다. 사용자 .hip 은 저장하지도 덮어쓰지도 않고 $HIP 은 원래 씬
            디렉토리를 가리킨다. 완료를 기다리지 않고 job 을 돌려준다. mode 가 generate / cook 일 때만 쓴다. 한 번도 저장하지 않은
            씬은 거절한다(save_scene 먼저).
        wait: False 면 이 세션에서 비동기로 쿡을 걸고 바로 돌아온다. top_status 로 폴링한다.
            background=False 인 cook / generate 에만 해당한다.
        remove_outputs: mode=dirty 일 때 워크아이템이 디스크에 쓴 출력 파일도 지운다.
        job: mode=cancel 에서 끝낼 백그라운드 잡 id(cook_top(background=True) 가 준 것).
    """
    if mode not in MODES:
        raise ValueError(f"mode 는 {', '.join(MODES)} 중 하나입니다: {mode!r}")

    if mode == "cancel" and job:
        record = _jobs.read_job(job)
        return {"mode": mode, "how": "background", **_jobs.cancel(record)}
    if not path:
        raise ValueError(
            "path(TOP 노드나 네트워크 경로)를 주세요. 예: cook_top(path='/obj/topnet1'). "
            "백그라운드 잡을 멈출 때만 path 없이 cook_top(mode='cancel', job=...) 로 부릅니다."
        )

    node = _pdg.top_node(path)
    if node.isScheduler():
        raise ValueError(
            f"{path} 는 스케줄러 노드입니다. 쿡할 TOP 노드나 TOP 네트워크 경로를 주세요. "
            f"스케줄러 설정은 list_schedulers 로 봅니다."
        )

    if mode == "dirty":
        if background:
            raise ValueError("dirty 는 이 세션의 그래프를 지우는 것이라 background 로 할 수 없습니다.")
        if _pdg.is_network(node):
            node.dirtyAllWorkItems(remove_outputs)
        else:
            node.dirtyWorkItems(remove_outputs)
        return _result(node, mode, "session")

    if mode == "cancel":
        if background:
            raise ValueError("백그라운드 쿡을 멈추려면 background 대신 job 을 주세요: cook_top(mode='cancel', job=...)")
        was_cooking = _pdg.is_cooking(node)
        node.cancelCook()
        result = _result(node, mode, "session")
        result["was_cooking"] = was_cooking
        if not was_cooking:
            result["note"] = "이 세션에서 도는 쿡이 없었습니다. 백그라운드 쿡이면 job 을 주세요."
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
                "별도 hython 이 저장된 씬을 쿡합니다. 이 세션의 TOP 그래프에는 결과가 생기지 "
                "않습니다. top_status(job=...) 로 진행을, 끝나면 failed_work_items(job=...) 로 "
                "실패를 보세요."
            ),
        }

    if _pdg.is_cooking(node):
        raise ValueError(
            f"{node.path()} 의 네트워크가 이미 쿡 중입니다. top_status 로 진행을 보거나 "
            f"cook_top(mode='cancel') 로 멈춘 뒤 다시 거세요."
        )
    generate_only = mode == "generate"
    if not wait:
        node.cookWorkItems(block=False, generate_only=generate_only)
        result = _result(node, mode, "session_async")
        result["note"] = "이 세션에서 비동기로 쿡을 걸었습니다. top_status 로 cooking 이 False 가 될 때까지 폴링하세요."
        return result
    node.cookWorkItems(block=True, generate_only=generate_only)
    return _result(node, mode, "session_blocking")


@tool()
def top_status(path: str | None = None, job: str | None = None) -> dict[str, Any]:
    """TOP 노드·네트워크의 워크아이템 상태 개수, 진행률, 스케줄러, 노드 에러를 준다.

    네트워크 경로를 주면 안의 TOP 노드마다 상태별 개수와 합계를 준다. 개수만으로는
    왜 실패했는지 모른다 - `failed` 가 0 이 아니면 failed_work_items 로 넘어간다.
    in-process 스크립트가 예외를 내면 워크아이템이 남지 않고 노드 에러로만 남으므로
    `node_errors` 도 본다.

    백그라운드 쿡은 다른 프로세스에서 돌아 이 세션 그래프에 결과가 없다. 그때는 job 을
    준다 - 진행률과 로그 꼬리, 끝났으면 그 프로세스가 남긴 상태 요약을 준다.

    Args:
        path: TOP 노드 또는 TOP 네트워크 경로. job 을 주면 생략한다.
        job: cook_top(background=True) 가 돌려준 잡 id.
    """
    if job:
        return _jobs.job_state(_jobs.read_job(job))
    if not path:
        raise ValueError("path(TOP 노드나 네트워크) 나 job(백그라운드 잡 id) 중 하나를 주세요.")
    return _pdg.status(_pdg.top_node(path))
