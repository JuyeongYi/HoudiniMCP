"""Helpers shared by the base modules. Has no tools, so it is not listed in TOOL_MODULES.

모듈마다 `_require` / `_walk` / `_messages` 를 따로 두던 것을 여기로 모았다
(같은 로직이 세 곳 이상에 있던 스멜). 다른 팩은 이 모듈을 import 하지 않는다 -
팩은 서로 독립이고, 필요하면 자기 팩으로 복사한다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import difflib
from typing import Any, Iterable, Iterator

import hou

MAX_TEXT = 1200
"""에러·경고 한 줄을 몇 자까지 실을지."""


# --------------------------------------------------------------------------
# 노드 찾기
# --------------------------------------------------------------------------


def require(path: str, hint: str = "Check the path with list_children or find_nodes first.") -> hou.Node:
    """경로로 노드를 찾는다. 없으면 무엇을 하면 되는지까지 알려 주고 실패한다."""
    node = hou.node(path) if path else None
    if node is None:
        raise ValueError(f"No such node: {path}. {hint}")
    return node


def walk(root: hou.Node, depth: int, limit: int) -> Iterator[tuple[hou.Node, int]]:
    """root 아래 노드를 너비 우선으로, 깊이와 개수 제한을 두고 훑는다."""
    stack: list[tuple[hou.Node, int]] = [(child, 1) for child in root.children()]
    seen = 0
    while stack:
        node, level = stack.pop(0)
        yield node, level
        seen += 1
        if seen >= limit:
            return
        if level < depth:
            stack.extend((child, level + 1) for child in node.children())


def suggest(word: str, candidates: Iterable[str], count: int = 5) -> list[str]:
    """비슷한 이름 후보. 철자가 가까운 것과 부분 일치를 함께 본다."""
    pool = sorted(set(candidates))
    lowered = word.lower()
    close = difflib.get_close_matches(word, pool, n=count, cutoff=0.6)
    for name in pool:
        if len(close) >= count:
            break
        if lowered and lowered in name.lower() and name not in close:
            close.append(name)
    return close[:count]


# --------------------------------------------------------------------------
# 코멘트
# --------------------------------------------------------------------------


def require_comment(comment: str | None, what: str = "this node") -> str:
    if not comment or not comment.strip():
        raise ValueError(
            f"comment is empty. Write in English why {what} exists."
        )
    return comment.strip()


def set_comment(node: hou.Node, comment: str) -> None:
    """코멘트를 달고 네트워크 뷰에 보이게 한다."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


# --------------------------------------------------------------------------
# 플래그·메시지
# --------------------------------------------------------------------------

FLAG_GETTERS = (
    ("display", "isDisplayFlagSet"),
    ("render", "isRenderFlagSet"),
    ("bypass", "isBypassed"),
    ("template", "isTemplateFlagSet"),
    ("hard_locked", "isHardLocked"),
    ("soft_locked", "isSoftLocked"),
)


def node_flags(node: hou.Node) -> dict[str, bool]:
    """노드에 있는 플래그와 그 값. 컨텍스트마다 있는 것이 달라 없는 것은 뺀다."""
    flags: dict[str, bool] = {}
    for name, getter in FLAG_GETTERS:
        method = getattr(node, getter, None)
        if method is None:
            continue
        try:
            flags[name] = bool(method())
        except hou.OperationFailed:
            continue
    return flags


def messages(node: hou.Node) -> dict[str, Any]:
    """노드에 붙은 에러·경고. 쿡하지 않은 노드는 비어 있을 수 있다."""
    out: dict[str, Any] = {}
    for kind in ("errors", "warnings"):
        method = getattr(node, kind, None)
        if method is None:
            continue
        try:
            items = [t.strip() for t in method() if t and t.strip()]
        except hou.OperationFailed:
            items = []
        if items:
            out[kind] = [t[:MAX_TEXT] for t in items[:5]]
    return out


# --------------------------------------------------------------------------
# 지오메트리
# --------------------------------------------------------------------------


def resolve_geometry(
    path: str, output: int = 0, frame: float | None = None
) -> tuple[hou.Node, hou.Geometry]:
    """경로에서 읽을 지오메트리를 얻는다. (지오메트리를 준 노드, 지오메트리).

    SOP 노드(SOP 레벨 솔버·DOP Import 포함)를 받는다. OBJ 노드를 주면 그 안의
    표시(display) SOP 을 읽는다 - `/obj/geo1` 을 주는 일이 가장 흔하다.
    DOP 오브젝트의 지오메트리는 여기서 읽지 않는다(houdini_mcp_dop 의 조회 툴).

    frame 을 주면 `geometryAtFrame` 으로 그 프레임을 쿡해서 읽는다. 사용자의 현재
    프레임은 바꾸지 않는다.

    출력이 여럿인 노드가 있다 - RBD Bullet Solver 는 1번이 제약, Voronoi
    Fracture 는 1번이 제약 지오메트리다. output 으로 고른다.
    """
    node = require(path)
    source = node
    if getattr(node, "geometry", None) is None:
        display = getattr(node, "displayNode", None)
        shown = display() if display is not None else None
        if shown is None or getattr(shown, "geometry", None) is None:
            category = node.type().category().name()
            where = (
                " For DOP objects use the dop package inspection tools or a DOP Import SOP."
                if category == "Dop"
                else ""
            )
            raise ValueError(
                f"{path} has no geometry (it is a {category} node). "
                f"Pass a SOP node or an OBJ node that has a display SOP.{where}"
            )
        source = shown

    if output:
        labels = list(source.outputLabels()) if hasattr(source, "outputLabels") else []
        if output < 0 or (labels and output >= len(labels)):
            listed = ", ".join(f"{i}={name}" for i, name in enumerate(labels)) or "none"
            raise ValueError(f"{source.path()} has no output {output}. Output ports: {listed}")

    try:
        if frame is not None:
            geo = source.geometryAtFrame(float(frame), output)
        else:
            geo = source.geometry(output) if output else source.geometry()
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not read geometry of {source.path()} ({exc}). Check the cook errors "
            f"with node_errors."
        ) from exc
    if geo is None:
        raise ValueError(
            f"Could not read geometry of {source.path()}. The node may not be cooked. "
            f"Cook it first with cook_node."
        )
    return source, geo


def bbox_dict(bbox: hou.BoundingBox) -> dict[str, list[float]]:
    """바운딩 박스를 JSON 으로 낼 수 있는 모양으로. 빈 지오메트리면 빈 목록."""
    if not bbox.isValid():
        return {"min": [], "max": [], "size": [], "center": []}
    minvec, maxvec = bbox.minvec(), bbox.maxvec()
    size, center = bbox.sizevec(), bbox.center()
    return {
        "min": [minvec[0], minvec[1], minvec[2]],
        "max": [maxvec[0], maxvec[1], maxvec[2]],
        "size": [size[0], size[1], size[2]],
        "center": [center[0], center[1], center[2]],
    }


def geo_summary(geo: hou.Geometry) -> dict[str, Any]:
    """요소 수와 바운딩 박스. 개수는 C++ 카운터로 얻어 점 루프를 피한다."""
    return {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "vertices": geo.vertexCount(),
        "bbox": bbox_dict(geo.boundingBox()),
    }


def jsonable(value: Any) -> Any:
    """hou 값(Vector, Matrix, Ramp 등)을 JSON 으로 낼 수 있는 모양으로."""
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, hou.Ramp):
        return ramp_keys(value)
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, hou.Node):
        return value.path()
    try:
        return [jsonable(item) for item in value]
    except TypeError:
        return str(value)


def ramp_keys(ramp: hou.Ramp) -> dict[str, Any]:
    """램프 값을 키 목록으로. set_ramp 에 그대로 되돌려 줄 수 있는 모양이다."""
    bases = [str(b).rsplit(".", 1)[-1].lower() for b in ramp.basis()]
    keys = []
    for pos, value, interp in zip(ramp.keys(), ramp.values(), bases):
        keys.append({
            "pos": float(pos),
            "value": list(value) if isinstance(value, (tuple, list)) else float(value),
            "interp": interp,
        })
    return {"is_color": bool(ramp.isColor()), "keys": keys}


# --------------------------------------------------------------------------
# 네트워크 박스와 스티키 노트 - 사람이 그래프에 남긴 설명
# --------------------------------------------------------------------------

NOTE_PREVIEW = 400
"""읽기 툴이 노트 텍스트를 몇 자까지 싣는지."""


def item_rect(item: Any) -> tuple[float, float, float, float]:
    """네트워크 항목(노드·노트·박스)의 (x0, y0, x1, y1). position() 은 왼쪽 아래다(22.0 실측)."""
    position, size = item.position(), item.size()
    return position[0], position[1], position[0] + size[0], position[1] + size[1]


def _nearest_node(network: hou.Node, item: Any) -> str | None:
    """item 에 가장 가까운 노드 이름. 노트가 무엇을 두고 하는 말인지 짐작하게 한다."""
    x0, y0, x1, y1 = item_rect(item)
    cx, cy = (x0 + x1) / 2, (y0 + y1) / 2
    best: tuple[float, str] | None = None
    for child in network.children():
        a0, b0, a1, b1 = item_rect(child)
        distance = ((a0 + a1) / 2 - cx) ** 2 + ((b0 + b1) / 2 - cy) ** 2
        if best is None or distance < best[0]:
            best = (distance, child.name())
    return best[1] if best else None


def network_annotations(network: hou.Node) -> dict[str, list[dict[str, Any]]]:
    """네트워크 하나의 박스와 노트. 없으면 빈 dict - 결과에 빈 목록을 싣지 않게."""
    out: dict[str, list[dict[str, Any]]] = {}
    try:
        boxes, notes = network.networkBoxes(), network.stickyNotes()
    except (AttributeError, hou.OperationFailed):
        return out
    if boxes:
        out["network_boxes"] = []
        for box in boxes:
            entry: dict[str, Any] = {
                "network": network.path(),
                "name": box.name(),
                "title": box.comment(),
                "items": [item.name() for item in box.items()],
            }
            if box.isMinimized():
                entry["minimized"] = True
            out["network_boxes"].append(entry)
    if notes:
        out["sticky_notes"] = []
        for note in notes:
            text = note.text()
            entry = {"network": network.path(), "name": note.name(), "text": text[:NOTE_PREVIEW]}
            if len(text) > NOTE_PREVIEW:
                entry["truncated"] = True
            near = _nearest_node(network, note)
            if near:
                entry["near"] = near
            holder = note.parentNetworkBox()
            if holder is not None:
                entry["in_box"] = holder.name()
            out["sticky_notes"].append(entry)
    return out


# --------------------------------------------------------------------------
# 어트리뷰트 type info
# --------------------------------------------------------------------------

_TYPEINFO_FROM_HOM = {"nonarithmetic_integer": "integer", "arithmetic_integer": "integer-blend"}
"""HOM 이 돌려주는 토큰 중 VEX 이름과 다른 것. 나머지(point, vector, normal ...)는 같다(실측)."""


def typeinfo(attrib: hou.Attrib) -> str:
    """어트리뷰트의 type info 를 VEX 어휘(none, point, vector, normal, color ...)로 돌려준다.

    메타데이터를 읽는 것이라 HOM 으로 한다. 설정은 노드(attribcreate, wrangle 의
    setattribtypeinfo)로 한다. 비어 있으면(아무것도 정하지 않았거나 none) "none".
    """
    try:
        raw = attrib.options().get("type", "")
    except hou.Error:
        raw = ""
    return _TYPEINFO_FROM_HOM.get(raw, raw) or "none"
