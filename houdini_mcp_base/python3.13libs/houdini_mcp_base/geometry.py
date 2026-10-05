"""Inspect geometry: counts, bounding box, attributes, groups.

만든 결과가 수치로 맞는지 확인할 때 쓴다. 눈으로 보는 것은 viewport 모듈의
viewport_snapshot 이 맡는다. 분포 통계·그룹 멤버·인트린식·시간 추이는 geostats 모듈.

받는 것: SOP 노드(SOP 레벨 솔버·DOP Import 포함). OBJ 노드를 주면 그 안의 표시
SOP 을 읽는다. DOP 오브젝트는 houdini_mcp_dop 의 조회 툴로 본다.

모든 툴이 `frame` 을 받는다. 주면 그 프레임을 쿡해서 읽고(`geometryAtFrame`),
사용자의 현재 프레임은 바꾸지 않는다 - 애니메이션·시뮬 결과를 프레임 N 에서 수치로
확인할 수 있다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool

from ._common import bbox_dict, jsonable, resolve_geometry, typeinfo

MAX_SAMPLE = 200
"""한 번에 돌려줄 요소 수 상한. 더 많으면 응답만 무거워지고 읽히지 않는다."""

Owner = Literal["point", "prim", "vertex", "detail"]

PRIM_TYPES = tuple(
    (name, getattr(hou.primType, name))
    for name in dir(hou.primType)
    if not name.startswith("_") and name != "thisown"
)
"""hou.primType 의 멤버 전부. countPrimType 이 받지 않는 것은 호출 때 걸러진다."""

_COUNTS = {
    "point": "pointCount",
    "prim": "primCount",
    "vertex": "vertexCount",
}

_BULK = {
    (hou.attribData.Float, "point"): "pointFloatAttribValues",
    (hou.attribData.Int, "point"): "pointIntAttribValues",
    (hou.attribData.String, "point"): "pointStringAttribValues",
    (hou.attribData.Float, "prim"): "primFloatAttribValues",
    (hou.attribData.Int, "prim"): "primIntAttribValues",
    (hou.attribData.String, "prim"): "primStringAttribValues",
    (hou.attribData.Float, "vertex"): "vertexFloatAttribValues",
    (hou.attribData.Int, "vertex"): "vertexIntAttribValues",
    (hou.attribData.String, "vertex"): "vertexStringAttribValues",
}

def _attribs_of(geo: hou.Geometry, owner: str):
    """에러 메시지에서 "있는 것" 을 보여 주려고 쓴다."""
    return {
        "point": geo.pointAttribs,
        "prim": geo.primAttribs,
        "vertex": geo.vertexAttribs,
        "detail": geo.globalAttribs,
    }[owner]()


def _element_count(geo: hou.Geometry, owner: str) -> int:
    """요소 수. points() 를 만들지 않고 센다 - 점 10만 개에서 차이가 크다."""
    return getattr(geo, _COUNTS[owner])()


def _prim_type_counts(geo: hou.Geometry) -> dict[str, int]:
    """프리미티브 종류별 개수.

    countPrimType 은 C++ 에서 세므로 프리미티브 수와 무관하게 일정하다.
    파이썬으로 prims() 를 돌면 프림 수에 비례한다(실측: 6,144 프림에서
    11.7ms 대 0.3ms).
    """
    counts: dict[str, int] = {}
    for name, value in PRIM_TYPES:
        try:
            total = geo.countPrimType(value)
        except TypeError:
            # Unknown 처럼 셀 수 없는 멤버가 섞여 있다.
            continue
        if total:
            counts[name] = total
    return counts


def _array_values(
    geo: hou.Geometry, owner: str, attrib: hou.Attrib, start: int, count: int
) -> tuple[int, list[Any]]:
    """배열 어트리뷰트(float[], int[], string[])는 벌크 읽기가 없어 요소별로 읽는다.

    count 는 최대 200 이라 요소별 호출도 감당할 만하다. vertex 는 프림을 돌며 센다.
    """
    total = _element_count(geo, owner)
    values: list[Any] = []
    name = attrib.name()
    if owner == "vertex":
        index = 0
        for prim in geo.iterPrims():
            for vertex in prim.vertices():
                if index >= start + count:
                    return total, values
                if index >= start:
                    values.append(list(vertex.attribValue(name)))
                index += 1
        return total, values
    getter = geo.point if owner == "point" else geo.prim
    for number in range(start, min(start + count, total)):
        values.append(list(getter(number).attribValue(name)))
    return total, values


def _bulk_values(
    geo: hou.Geometry, owner: str, attrib: hou.Attrib, start: int, count: int
) -> tuple[int, list[Any]]:
    """어트리뷰트 값을 벌크로 읽어 (전체 개수, 잘라낸 값들) 을 돌려준다.

    요소 하나씩 attribValue 를 부르지 않는다. 평평한 배열을 한 번에 받아
    성분 수(size)로 묶는다.
    """
    if attrib.isArrayType():
        return _array_values(geo, owner, attrib, start, count)
    getter = _BULK.get((attrib.dataType(), owner))
    if getter is None:
        raise ValueError(
            f"{owner} attribute {attrib.name()!r} has type {str(attrib.dataType()).rsplit('.', 1)[-1]} "
            f"and cannot be read as values (e.g. dict). Use list_attributes for its type."
        )

    flat = getattr(geo, getter)(attrib.name())
    size = attrib.size()
    total = _element_count(geo, owner)
    chunk = flat[start * size : (start + count) * size]
    if size == 1:
        return total, list(chunk)
    return total, [list(chunk[i : i + size]) for i in range(0, len(chunk), size)]


def _source(path: str, node: hou.Node, frame: float | None) -> dict[str, Any]:
    out: dict[str, Any] = {"path": path}
    if node.path() != path:
        out["read_from"] = node.path()
    if frame is not None:
        out["frame"] = frame
    return out


@tool()
def geometry_stats(path: str, output: int = 0, frame: float | None = None) -> dict[str, Any]:
    """Point, primitive and vertex counts, per-primitive-type counts, and bounding box.

    Use it to check that what you built has the intended size and count.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read. E.g. /obj/castle/castle_wall
        output: Output port to read. Default 0. Use it for multi-output nodes (e.g. 1 for an RBD solver's constraints).
        frame: Cook and read this frame. Default: current frame. The user's current frame is not changed.
    """
    node, geo = resolve_geometry(path, output, frame)
    return {
        **_source(path, node, frame),
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "vertices": geo.vertexCount(),
        "prim_types": _prim_type_counts(geo),
        "bbox": bbox_dict(geo.boundingBox()),
    }


@tool()
def list_attributes(path: str, output: int = 0, frame: float | None = None) -> dict[str, Any]:
    """List the geometry's attributes by class (point/prim/vertex/detail) with type, size and type info.

    `typeinfo` is the attribute's semantic meaning, in VEX vocabulary (point, vector, normal,
    color, quaternion, matrix, texturecoord, hpoint, integer, integer-blend, indexpair); it is
    omitted when none. It decides how transforms treat the attribute and which USD role it
    exports with. Attributes with custom names made in VEX (e.g. `rest`, `dir`) have none
    unless it was declared.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        output: Output port to read. Default 0. Use it for multi-output nodes (e.g. 1 for an RBD solver's constraints).
        frame: Cook and read this frame. Default: current frame.
    """
    node, geo = resolve_geometry(path, output, frame)

    def describe(attribs) -> list[dict[str, Any]]:
        out = []
        for attrib in attribs:
            entry: dict[str, Any] = {
                "name": attrib.name(),
                "type": str(attrib.dataType()).rsplit(".", 1)[-1],
                "size": attrib.size(),
            }
            if attrib.isArrayType():
                entry["array"] = True
            kind = typeinfo(attrib)
            if kind != "none":
                entry["typeinfo"] = kind
            out.append(entry)
        return out

    return {
        **_source(path, node, frame),
        "point": describe(geo.pointAttribs()),
        "prim": describe(geo.primAttribs()),
        "vertex": describe(geo.vertexAttribs()),
        "detail": describe(geo.globalAttribs()),
    }


@tool()
def list_groups(path: str, output: int = 0, frame: float | None = None) -> dict[str, Any]:
    """List the geometry's groups by class (point/prim/vertex/edge) with member counts.

    For the member indices use group_members.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        output: Output port to read. Default 0.
        frame: Cook and read this frame. Default: current frame.
    """
    node, geo = resolve_geometry(path, output, frame)
    return {
        **_source(path, node, frame),
        "point": [{"name": g.name(), "count": g.pointCount()} for g in geo.pointGroups()],
        "prim": [{"name": g.name(), "count": len(g.prims())} for g in geo.primGroups()],
        "vertex": [{"name": g.name(), "count": len(g.vertices())} for g in geo.vertexGroups()],
        "edge": [{"name": g.name(), "count": g.edgeCount()} for g in geo.edgeGroups()],
    }


@tool()
def attribute_values(
    path: str,
    name: str,
    owner: Owner = "point",
    count: int = 10,
    start: int = 0,
    output: int = 0,
    frame: float | None = None,
) -> dict[str, Any]:
    """Read a few attribute values. Point positions: name="P".

    Use it to check placement that statistics cannot show. For the overall distribution use attrib_stats.
    Array attributes (float[] etc.) are read as per-element lists.

    Args:
        path: SOP node path, or an OBJ node whose display SOP is read.
        name: Attribute name. E.g. P, Cd, name
        owner: point / prim / vertex / detail. UVs are usually vertex.
        count: Number of values to read. Max 200. Ignored for detail (a single value).
        start: Index of the first element to read.
        output: Output port to read. Default 0. Use it for multi-output nodes (e.g. 1 for an RBD solver's constraints).
        frame: Cook and read this frame. Default: current frame.
    """
    if count < 1 or count > MAX_SAMPLE:
        raise ValueError(f"count must be between 1 and {MAX_SAMPLE}: {count}")

    node, geo = resolve_geometry(path, output, frame)
    finders = {
        "point": geo.findPointAttrib,
        "prim": geo.findPrimAttrib,
        "vertex": geo.findVertexAttrib,
        "detail": geo.findGlobalAttrib,
    }
    if owner not in finders:
        raise ValueError(f"owner must be one of {', '.join(finders)}: {owner!r}")

    attrib = finders[owner](name)
    if attrib is None:
        have = [a.name() for a in _attribs_of(geo, owner)]
        elsewhere = [o for o, f in finders.items() if o != owner and f(name) is not None]
        hint = f" It exists on {', '.join(elsewhere)} - change owner." if elsewhere else ""
        raise ValueError(
            f"{path} has no {owner} attribute {name!r}.{hint} "
            f"Available {owner} attributes: {', '.join(have) if have else 'none'}"
        )

    base = {**_source(path, node, frame), "name": name, "owner": owner}
    if owner == "detail":
        return {**base, "value": jsonable(geo.attribValue(name))}

    total = _element_count(geo, owner)
    if start < 0 or (total and start >= total):
        raise ValueError(f"start is out of range: {start} ({total} {owner} elements, valid 0 to {total - 1})")

    total, values = _bulk_values(geo, owner, attrib, start, count)
    return {
        **base,
        "size": attrib.size(),
        "total": total,
        "start": start,
        "values": values,
    }
