"""씬과 노드 그래프의 정보를 읽는 툴들.

읽기 전용이다. 씬을 바꾸는 것은 edit 모듈이 담당한다. 노드 하나를 종합해서 볼
때는 explain_node, 네트워크 전체를 한눈에 볼 때는 network_overview 를 쓴다.

network_graph 는 직접 연결(wire)과, 원하면 간접 참조(Object Merge·파라미터 식)까지
한 스키마(edges)로 낸다. 간접 참조를 찾는 규칙은 context 모듈의 `_references` 다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool

from . import _ports
from ._common import node_flags, require
from ._common import walk as _walk
from .context import MAX_NODES, _references

# Apprentice 는 .hipnc, Indie 는 .hiplc 만 저장할 수 있다. 확장자를 강제하지 않고 안내만 한다.
LICENSE_EXT = {
    "Apprentice": ".hipnc",
    "ApprenticeHD": ".hipnc",
    "Indie": ".hiplc",
}


def license_hint() -> tuple[str, str | None]:
    """(라이선스 이름, 강제되는 확장자 또는 None)."""
    name = str(hou.licenseCategory()).rsplit(".", 1)[-1]
    return name, LICENSE_EXT.get(name)


def _brief(node: hou.Node) -> dict[str, Any]:
    """노드 하나를 짧게 요약한다. 목록에 쓴다.

    코멘트는 항상 함께 준다. 노드가 왜 있는지가 이름과 타입만으로는 드러나지
    않기 때문이다.
    """
    return {
        "name": node.name(),
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
    }


def _video_capability() -> dict[str, Any]:
    """make_video/compare_videos 를 쓸 수 있는지. 호출해 보기 전에 알 수 있게 한다."""
    raw = os.environ.get("FFMPEG_BIN_PATH")
    if not raw:
        return {"available": False, "reason": "FFMPEG_BIN_PATH 환경변수가 없습니다(ffmpeg·ffprobe 가 든 bin 디렉토리)."}
    directory = Path(raw)
    found = [p.name for p in directory.glob("ffmpeg*")] if directory.is_dir() else []
    if not found:
        return {"available": False, "reason": f"FFMPEG_BIN_PATH={raw} 에 ffmpeg 가 없습니다."}
    return {"available": True, "bin": directory.as_posix()}


@tool()
def scene_info() -> dict[str, Any]:
    """현재 씬 파일·저장 상태·FPS·프레임 범위와 Houdini 버전·라이선스. 작업을 시작할 때 부른다.

    저장 전에 무엇을 덮어쓰게 되는지(path, exists), 어떤 확장자로만 저장할 수 있는지
    (required_extension), 영상 툴을 쓸 수 있는지(video)도 함께 준다.
    """
    frame_range = hou.playbar.frameRange()
    license_name, required = license_hint()
    path = hou.hipFile.path()
    return {
        "path": path,
        "name": hou.hipFile.basename(),
        "exists": Path(path).exists(),
        "never_saved": hou.hipFile.isNewFile(),
        "has_unsaved_changes": hou.hipFile.hasUnsavedChanges(),
        "fps": hou.fps(),
        "frame_start": frame_range[0],
        "frame_end": frame_range[1],
        "current_frame": hou.frame(),
        "houdini_version": hou.applicationVersionString(),
        "license": license_name,
        "required_extension": required,
        "ui": hou.isUIAvailable(),
        "video": _video_capability(),
    }


@tool()
def list_children(path: str = "/obj") -> list[dict[str, str]]:
    """주어진 네트워크 아래 자식 노드들을 코멘트와 함께 나열한다.

    Args:
        path: 부모 노드 경로. 기본값은 /obj.
    """
    return [_brief(child) for child in require(path).children()]


@tool()
def node_info(path: str, include_parameters: bool = False) -> dict[str, Any]:
    """노드 하나의 타입, 부모, 자식 수, 플래그, 연결 상태, 입출력 포트.

    `ports` 는 입력·출력 포트마다 번호·이름·라벨을, 셰이더(VOP)·Copernicus COP 처럼
    포트에 타입이 있는 노드는 데이터 타입(`data_type`)까지 주고, 입력마다 무엇이
    이어져 있는지(`connected_from`, 그 쪽 출력 이름 `from_output`)를 붙인다.
    `connect_nodes` / `disconnect_input` 에 포트 이름을 그대로 쓸 수 있다.

    플래그(display/render/bypass/template/lock)는 그 노드에 있는 것만 담는다.
    파라미터 값은 list_parms, 종합 설명은 explain_node 로 본다.

    Args:
        path: 노드 경로. 예: /obj/geo1, /mat/wall_stone/mtlxstandard_surface
        include_parameters: True 면 파라미터 이름 목록도 함께 준다.
            노드에 따라 수백 개가 되므로 기본값은 False 다.
    """
    node = require(path)
    parent = node.parent()

    info: dict[str, Any] = {
        "name": node.name(),
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "category": node.type().category().name(),
        "parent": parent.path() if parent is not None else None,
        "child_count": len(node.children()),
        "inputs": [n.path() if n else None for n in node.inputs()],
        "outputs": [n.path() for n in node.outputs()],
        # 포트가 여럿인 노드는 번호만으로는 어디에 무엇을 이어야 할지 모른다.
        "ports": _ports.ports(node),
    }

    flags = node_flags(node)
    if flags:
        info["flags"] = flags
    if include_parameters:
        info["parameters"] = [parm.name() for parm in node.parms()]
    return info


@tool()
def find_nodes(pattern: str, root: str = "/obj") -> list[dict[str, str]]:
    """패턴으로 노드를 찾는다. 코멘트도 함께 준다.

    Houdini 의 노드 패턴 문법을 그대로 쓴다. `*` 는 한 단계, `**` 는 재귀다.

    Args:
        pattern: 예) "*geo*", "**/*box*"
        root: 검색을 시작할 네트워크 경로. /obj 밖(/out, /stage, /mat)도 준다.
    """
    return [_brief(node) for node in require(root).glob(pattern)]


def _wire(connection: hou.NodeConnection, child: hou.Node) -> dict[str, Any]:
    """직접 연결 하나. 번호와 포트 이름을 함께 준다."""
    source = connection.inputNode()
    from_name = None
    if source is not None:
        try:
            # 이름이 헷갈린다: inputName() 이 source 쪽 출력, outputName() 이 이 노드의 입력이다.
            from_name = connection.inputName()
        except hou.Error:
            from_name = None
    try:
        to_name = connection.outputName()
    except hou.Error:
        to_name = None
    return {
        "kind": "input",
        # 서브넷의 간접 입력에 이어진 연결은 노드가 아니다.
        "from": source.path() if source is not None else "(subnet input)",
        "from_output": connection.outputIndex(),
        "from_output_name": from_name,
        "to": child.path(),
        "to_input": connection.inputIndex(),
        "to_input_name": to_name,
    }


@tool()
def network_graph(path: str = "/obj", depth: int = 1, include_references: bool = False) -> dict[str, Any]:
    """네트워크의 노드와 연결을 한 번에 훑는다. 원하면 간접 참조까지.

    노드 목록과 그 사이의 연결(edges)을 함께 주므로, 그래프 구조를 파악할 때
    list_children 을 여러 번 부르는 것보다 낫다. 네트워크 종류를 가리지 않는다 -
    머티리얼(VOP) 안의 셰이더 그래프도 이것으로 보고, 연결에는 포트 이름
    (`from_output_name`, `to_input_name`)이 함께 실린다.

    edge 는 모두 같은 모양이다: `kind` 가 input(직접 연결)이면 from_output/to_input 번호와
    이름, parm(Object Merge 같은 노드 경로 파라미터)·expression(파라미터 식)이면 `parm` 과
    원문(`raw`/`expression`)이 붙는다. from 이 참조되는 쪽, to 가 참조하는 쪽이다.

    요약(타입 분포, 고아, 문제 노드)만 필요하면 network_overview 가 가볍다. 노드 하나의
    의존 관계를 양방향으로 보려면 node_references.

    Args:
        path: 네트워크 경로. 예: /obj/geo1, /mat/wall_stone
        depth: 하위 네트워크를 몇 단계까지 따라 들어갈지. 1 이면 바로 아래만.
        include_references: True 면 Object Merge·파라미터 식 같은 간접 참조도 edges 에
            싣는다. 파라미터를 전부 훑으므로 큰 네트워크에서는 느려진다.
    """
    root = require(path)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []

    for child, level in _walk(root, depth, MAX_NODES):
        parent = child.parent()
        entry = _brief(child)
        entry["parent"] = parent.path() if parent is not None else None
        entry["depth"] = level
        entry["children"] = len(child.children())
        # 어느 것이 결과인지 알 수 있게 표시·렌더 플래그를 함께 준다.
        flags = node_flags(child)
        for flag in ("display", "render", "bypass"):
            if flags.get(flag):
                entry[flag] = True
        nodes.append(entry)

        for connection in child.inputConnections():
            edges.append(_wire(connection, child))
        if include_references:
            for ref in _references(child):
                if ref["kind"] == "input":
                    continue
                edge = {"kind": ref["kind"], "from": ref.get("target"), "to": child.path(), "parm": ref.get("parm")}
                for key in ("raw", "expression"):
                    if key in ref:
                        edge[key] = ref[key]
                edges.append(edge)

    result: dict[str, Any] = {
        "root": root.path(),
        "node_count": len(nodes),
        "nodes": nodes,
        "edges": edges,
    }
    if len(nodes) >= MAX_NODES:
        result["truncated"] = (
            f"노드가 {MAX_NODES}개를 넘어 잘렸습니다. depth 를 줄이거나 하위 경로를 "
            f"지정해서 다시 부르세요."
        )
    return result
