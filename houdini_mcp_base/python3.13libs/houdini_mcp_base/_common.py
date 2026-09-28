"""base 모듈들이 함께 쓰는 헬퍼. 툴이 없으므로 TOOL_MODULES 에 넣지 않는다.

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


def require(path: str, hint: str = "list_children 이나 find_nodes 로 경로를 먼저 확인하세요.") -> hou.Node:
    """경로로 노드를 찾는다. 없으면 무엇을 하면 되는지까지 알려 주고 실패한다."""
    node = hou.node(path) if path else None
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}. {hint}")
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


def require_comment(comment: str | None, what: str = "이 노드") -> str:
    if not comment or not comment.strip():
        raise ValueError(
            f"comment 가 비어 있습니다. {what}가 무엇을 위한 것인지 영어로 적어 주세요."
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
                " DOP 오브젝트는 houdini_mcp_dop 의 조회 툴이나 DOP Import SOP 으로 보세요."
                if category == "Dop"
                else ""
            )
            raise ValueError(
                f"{path} 에는 지오메트리가 없습니다(이 노드는 {category} 입니다). "
                f"SOP 노드나 표시 SOP 이 있는 OBJ 노드 경로를 주세요.{where}"
            )
        source = shown

    if output:
        labels = list(source.outputLabels()) if hasattr(source, "outputLabels") else []
        if output < 0 or (labels and output >= len(labels)):
            listed = ", ".join(f"{i}={name}" for i, name in enumerate(labels)) or "없음"
            raise ValueError(f"{source.path()} 에는 {output}번 출력이 없습니다. 출력 포트: {listed}")

    try:
        if frame is not None:
            geo = source.geometryAtFrame(float(frame), output)
        else:
            geo = source.geometry(output) if output else source.geometry()
    except hou.OperationFailed as exc:
        raise ValueError(
            f"{source.path()} 의 지오메트리를 읽지 못했습니다({exc}). node_errors 로 쿡 에러를 "
            f"확인하세요."
        ) from exc
    if geo is None:
        raise ValueError(
            f"{source.path()} 의 지오메트리를 읽지 못했습니다. 노드가 쿡되지 않았을 수 있습니다. "
            f"cook_node 로 먼저 쿡해 보세요."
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
