"""워크아이템을 파고든다 - 왜 실패했는지, 무엇을 받고 무엇을 냈는지.

    failed_work_items  실패 항목을 같은 원인끼리 묶어 커맨드·종료 코드·로그 꼬리와 함께
    work_item_info     워크아이템 하나의 어트리뷰트, 출력 파일, 커맨드, 로그

PDG 를 쓰는 이유의 절반은 배치 작업 디버깅이다. 상태 개수("실패 3개")에서 멈추지
않고 어느 커맨드가 무엇을 찍고 죽었는지까지 준다. 같은 에러로 여럿이 죽었으면 한
번만 보여 모델 컨텍스트를 아낀다.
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
    """실패한 워크아이템을 원인별로 묶어 커맨드·종료 코드·로그 꼬리와 함께 준다.

    로그에서 에러처럼 보이는 마지막 줄을 원인으로 잡고, 숫자만 다른 같은 원인은 한
    그룹으로 묶는다. 그룹마다 대표 항목 하나만 커맨드·로그 경로·로그 꼬리·어트리뷰트를
    싣고, 나머지는 노드와 인덱스만 준다. 한 항목을 더 보려면 work_item_info 를 쓴다.

    in-process 스크립트(pythonscript 등)가 예외를 내면 워크아이템이 지워지고 노드
    에러만 남는다. 그래서 `node_errors` 도 함께 준다 - failed_count 가 0 인데 쿡이
    안 됐으면 여기를 본다.

    Args:
        path: TOP 노드 또는 TOP 네트워크 경로. 네트워크면 안의 모든 노드를 본다.
            job 을 주면 생략한다.
        limit: 돌려줄 원인 그룹의 최대 수. 많은 순으로 자른다. job 이면 요약에 담긴
            20개 안에서만 자를 수 있다.
        tail_lines: 대표 항목마다 실을 로그 끝 줄 수(빈 줄 제외). job 이면 요약에 담긴
            20줄 안에서만 줄일 수 있다.
        job: 백그라운드 잡 id. 주면 그 프로세스가 끝나며 남긴 요약에서 읽는다.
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
                "note": "잡이 아직 끝나지 않았습니다. base 의 job_status(job=...) 로 진행을 보고 끝난 뒤 다시 부르세요.",
            }
        if "error" in summary:
            return {"job": job, "finished": True, "error": summary["error"], "log_tail": state["log_tail"]}
        return {"job": job, "finished": True, **_trim(summary["failures"], limit, tail_lines)}
    if not path:
        raise ValueError("path(TOP 노드나 네트워크) 나 job(백그라운드 잡 id) 중 하나를 주세요.")
    return _pdg.failures(_pdg.top_node(path), limit=limit, tail_lines=tail_lines)


def _trim(failures: dict[str, Any], limit: int, tail_lines: int) -> dict[str, Any]:
    """백그라운드 요약(그룹 20개, 꼬리 20줄로 저장됨)을 요청한 limit / tail_lines 로 줄인다."""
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
            f"{path} 아래에 id {item_id} 인 워크아이템이 없습니다. 다시 쿡하면 id 가 바뀝니다. "
            f"failed_work_items 나 top_status 로 지금의 항목을 확인하세요."
        )
    if _pdg.is_network(node):
        raise ValueError(
            f"{path} 는 네트워크라 index 로 고를 수 없습니다(노드마다 index 가 0 부터). "
            f"노드 경로와 index 를 주거나 id 를 주세요."
        )
    for item, node_path in candidates:
        if item.index == index:
            return item, node_path
    indexes = sorted({item.index for item, _ in candidates})
    if not indexes:
        raise ValueError(f"{path} 에 워크아이템이 없습니다. cook_top(mode='generate') 로 먼저 만드세요.")
    raise ValueError(
        f"{path} 에 index {index} 인 워크아이템이 없습니다. 있는 index: {indexes[:30]}"
        f"{' ...' if len(indexes) > 30 else ''}"
    )


@tool()
def work_item_info(
    path: str,
    index: int | None = None,
    id: int | None = None,  # noqa: A002 - PDG 가 쓰는 이름 그대로 둔다
    tail_lines: int = 30,
) -> dict[str, Any]:
    """워크아이템 하나의 어트리뷰트, 출력 파일, 커맨드, 의존, 로그를 준다.

    index 는 노드 안의 순번(0 부터)이고 id 는 그래프 전체에서 유일한 번호다.
    failed_work_items 가 주는 node/index/id 를 그대로 넣으면 된다. 다시 쿡하면 id 는
    바뀌므로 오래된 id 대신 index 를 쓴다.

    Args:
        path: TOP 노드 경로(index 로 고를 때). id 로 고를 때는 네트워크 경로도 된다.
        index: 노드 안의 워크아이템 순번. id 와 둘 중 하나를 준다.
        id: 워크아이템 id(그래프 전체에서 유일).
        tail_lines: 실을 로그 끝 줄 수(빈 줄 제외). 0 이면 로그를 싣지 않는다.
    """
    if (index is None) == (id is None):
        raise ValueError("index 와 id 중 정확히 하나를 주세요. 예: work_item_info(path, index=3)")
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
