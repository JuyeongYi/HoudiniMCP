"""Read-only tools for scene and node-graph information.

읽기 전용이다. 씬을 바꾸는 것은 edit 모듈이 담당한다. 노드 하나를 종합해서 볼
때는 explain_node, 네트워크 전체를 한눈에 볼 때는 network_overview 를 쓴다.

network_graph 는 직접 연결(wire)과, 원하면 간접 참조(Object Merge·파라미터 식)까지
한 스키마(edges)로 낸다. 간접 참조를 찾는 규칙은 context 모듈의 `_references` 다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import fnmatch
import os
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool

from . import _ports
from ._common import network_annotations, node_flags, require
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
        return {"available": False, "reason": "FFMPEG_BIN_PATH is not set (point it at the bin directory containing ffmpeg and ffprobe)."}
    directory = Path(raw)
    found = [p.name for p in directory.glob("ffmpeg*")] if directory.is_dir() else []
    if not found:
        return {"available": False, "reason": f"No ffmpeg in FFMPEG_BIN_PATH={raw}."}
    return {"available": True, "bin": directory.as_posix()}


@tool()
def scene_info() -> dict[str, Any]:
    """Current scene file, save state, FPS, frame range, Houdini version and license. Call at the start of a task.

    Also reports what a save would overwrite (path, exists), the only extension the license
    can save (required_extension), and whether the video tools are usable (video).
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
    """List the child nodes of a network with their comments.

    Args:
        path: Parent node path. Default /obj.
    """
    return [_brief(child) for child in require(path).children()]


@tool()
def node_info(path: str, include_parameters: bool = False) -> dict[str, Any]:
    """One node's type, parent, child count, flags, connections and input/output ports.

    `ports` gives index, name and label per input/output port, plus `data_type` for nodes
    with typed ports (VOP shaders, Copernicus COP), and for each input what feeds it
    (`connected_from`, and the source output name `from_output`). Port names can be passed
    as-is to `connect_nodes` / `disconnect_input`.

    Flags (display/render/bypass/template/lock) list only those the node has.
    For parameter values use list_parms; for a full overview use explain_node.

    Args:
        path: Node path, e.g. /obj/geo1, /mat/wall_stone/mtlxstandard_surface.
        include_parameters: If True, also return the parameter name list. Default False
            because some nodes have hundreds.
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
def find_nodes(pattern: str, root: str = "/obj", node_type: str | None = None) -> list[dict[str, str]]:
    """Find nodes by name pattern and/or node type, with their comments.

    Uses Houdini node-pattern syntax for names: `*` matches one level, `**` recurses.
    `node_type` filters by type name with wildcards, e.g. every wrangle in the scene:
    find_nodes("**", node_type="*wrangle*").

    Args:
        pattern: Name pattern, e.g. "*geo*", "**/*box*", "**" for everything below root.
        root: Network path to start from. Networks outside /obj (/out, /stage, /mat) work too.
        node_type: Type name pattern (case-sensitive wildcards), e.g. "attribwrangle",
            "*wrangle*", "copytopoints*". Namespaced/versioned names such as
            "copytopoints::2.0" are matched as written.
    """
    nodes = require(root).glob(pattern)
    if node_type:
        nodes = [node for node in nodes if fnmatch.fnmatchcase(node.type().name(), node_type)]
    return [_brief(node) for node in nodes]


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
    """Nodes and connections of a network in one call, optionally with indirect references.

    Returns the node list and the edges between them, so it beats repeated list_children
    calls for understanding graph structure. Works on any network type, including shader
    graphs inside a material (VOP); edges carry port names (`from_output_name`,
    `to_input_name`).

    All edges share one shape: `kind` is input (direct wire) with from_output/to_input
    indices and names, or parm (node-path parameter such as Object Merge) / expression
    (parameter expression) with `parm` and the raw text (`raw`/`expression`). `from` is the
    referenced side, `to` the referencing side.

    Network boxes (title and the nodes they hold) and sticky notes (text and the nearest
    node) of every network listed come in `network_boxes` and `sticky_notes`: they are what
    people wrote about the graph, so read them before changing that part. Change them with
    set_network_box / set_sticky_note.

    For just a summary (type counts, orphans, problem nodes) network_overview is lighter.
    For one node's dependencies in both directions use node_references.

    Args:
        path: Network path, e.g. /obj/geo1, /mat/wall_stone.
        depth: How many sub-network levels to descend. 1 = direct children only.
        include_references: If True, also put indirect references (Object Merge, parameter
            expressions) in edges. Scans every parameter, so it is slow on large networks.
    """
    root = require(path)

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    # 자식을 나열한 네트워크마다(root 와 depth 안의 서브 네트워크) 박스·노트를 모은다.
    annotated = [root]

    for child, level in _walk(root, depth, MAX_NODES):
        if level < depth and child.isNetwork():
            annotated.append(child)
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
    for network in annotated:
        for key, entries in network_annotations(network).items():
            result.setdefault(key, []).extend(entries)
    if len(nodes) >= MAX_NODES:
        result["truncated"] = (
            f"Truncated: more than {MAX_NODES} nodes. Lower depth or pass a sub-network "
            f"path and call again."
        )
    return result
