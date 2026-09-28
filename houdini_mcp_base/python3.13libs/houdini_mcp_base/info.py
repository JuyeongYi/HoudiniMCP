"""씬과 노드 그래프의 정보를 읽는 툴들.

읽기 전용이다. 씬을 바꾸는 것은 edit 모듈이 담당한다. 노드 하나를 종합해서 볼
때는 explain_node, 네트워크 전체를 한눈에 볼 때는 network_overview 를 쓴다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool

from ._common import node_flags, require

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
    """노드 하나의 타입, 부모, 자식 수, 플래그, 연결 상태, 입출력 라벨.

    플래그(display/render/bypass/template/lock)는 그 노드에 있는 것만 담는다.
    파라미터 값은 list_parms, 종합 설명은 explain_node 로 본다.

    Args:
        path: 노드 경로. 예: /obj/geo1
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
        "input_labels": list(node.inputLabels())[:16] if hasattr(node, "inputLabels") else None,
        "output_labels": list(node.outputLabels())[:16] if hasattr(node, "outputLabels") else None,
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


@tool()
def network_graph(path: str = "/obj", depth: int = 1) -> dict[str, Any]:
    """네트워크의 노드와 직접 연결(wire)을 한 번에 훑는다.

    노드 목록과 그 사이의 연결을 함께 주므로, 그래프 구조를 파악할 때
    list_children 을 여러 번 부르는 것보다 낫다. Object Merge·파라미터 식 같은 간접
    참조까지 보려면 scene_context 를 쓴다.

    Args:
        path: 네트워크 경로.
        depth: 하위 네트워크를 몇 단계까지 따라 들어갈지. 1 이면 바로 아래만.
    """
    root = require(path)

    nodes: list[dict[str, Any]] = []
    wires: list[dict[str, Any]] = []

    def walk(parent: hou.Node, level: int) -> None:
        for child in parent.children():
            entry = _brief(child)
            entry["parent"] = parent.path()
            nodes.append(entry)

            for connection in child.inputConnections():
                source = connection.inputNode()
                wires.append(
                    {
                        # 서브넷의 간접 입력에 이어진 연결은 노드가 아니다.
                        "from": source.path() if source is not None else "(subnet input)",
                        "from_output": connection.outputIndex(),
                        "to": child.path(),
                        "to_input": connection.inputIndex(),
                    }
                )

            if level < depth and child.children():
                walk(child, level + 1)

    walk(root, 1)
    return {"root": root.path(), "nodes": nodes, "wires": wires}
