"""지오메트리를 들여다보는 툴들 - 개수, 바운딩 박스, 어트리뷰트, 그룹.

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

from ._common import bbox_dict, jsonable, resolve_geometry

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
            f"{owner} 어트리뷰트 {attrib.name()!r} 는 {str(attrib.dataType()).rsplit('.', 1)[-1]} "
            f"타입이라 값으로 읽을 수 없습니다(dict 등). 개수·타입은 list_attributes 로 보세요."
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
    """포인트·프리미티브·버텍스 수, 프림 종류별 개수, 바운딩 박스.

    만든 것이 의도한 크기·개수인지 확인할 때 쓴다.

    Args:
        path: SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드. 예: /obj/castle/castle_wall
        output: 읽을 출력 포트 번호. 기본 0. 출력이 여럿인 노드(RBD 솔버의 제약은 1)에서 쓴다.
        frame: 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임. 사용자의 프레임은 바꾸지 않는다.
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
    """지오메트리의 어트리뷰트를 종류(point/prim/vertex/detail)별로 나열한다.

    Args:
        path: SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드.
        output: 읽을 출력 포트 번호. 기본 0. 출력이 여럿인 노드(RBD 솔버의 제약은 1)에서 쓴다.
        frame: 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임.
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
            qualifier = attrib.qualifier()
            if qualifier:
                entry["qualifier"] = qualifier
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
    """지오메트리의 그룹을 종류(point/prim/vertex/edge)별로, 멤버 수와 함께 나열한다.

    멤버 번호는 geostats 의 group_members 로 본다.

    Args:
        path: SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드.
        output: 읽을 출력 포트 번호. 기본 0.
        frame: 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임.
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
    """어트리뷰트 값을 몇 개 읽어 본다. 포인트 위치는 name="P".

    통계만으로는 알 수 없는 배치를 확인할 때 쓴다. 전체 분포는 attrib_stats 로 본다.
    배열 어트리뷰트(float[] 등)도 요소별 리스트로 읽는다.

    Args:
        path: SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드.
        name: 어트리뷰트 이름. 예: P, Cd, name
        owner: point / prim / vertex / detail. UV 는 보통 vertex 다.
        count: 읽을 개수. 최대 200. detail 은 하나뿐이라 무시된다.
        start: 몇 번째 요소부터 읽을지.
        output: 읽을 출력 포트 번호. 기본 0. 출력이 여럿인 노드(RBD 솔버의 제약은 1)에서 쓴다.
        frame: 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임.
    """
    if count < 1 or count > MAX_SAMPLE:
        raise ValueError(f"count 는 1 이상 {MAX_SAMPLE} 이하여야 합니다: {count}")

    node, geo = resolve_geometry(path, output, frame)
    finders = {
        "point": geo.findPointAttrib,
        "prim": geo.findPrimAttrib,
        "vertex": geo.findVertexAttrib,
        "detail": geo.findGlobalAttrib,
    }
    if owner not in finders:
        raise ValueError(f"owner 는 {', '.join(finders)} 중 하나여야 합니다: {owner!r}")

    attrib = finders[owner](name)
    if attrib is None:
        have = [a.name() for a in _attribs_of(geo, owner)]
        elsewhere = [o for o, f in finders.items() if o != owner and f(name) is not None]
        hint = f" {', '.join(elsewhere)} 에는 있습니다 - owner 를 바꾸세요." if elsewhere else ""
        raise ValueError(
            f"{path} 에 {owner} 어트리뷰트 {name!r} 가 없습니다.{hint} "
            f"{owner} 에 있는 것: {', '.join(have) if have else '없음'}"
        )

    base = {**_source(path, node, frame), "name": name, "owner": owner}
    if owner == "detail":
        return {**base, "value": jsonable(geo.attribValue(name))}

    total = _element_count(geo, owner)
    if start < 0 or (total and start >= total):
        raise ValueError(f"start 가 범위를 벗어났습니다: {start} ({owner} {total}개, 0 ~ {total - 1})")

    total, values = _bulk_values(geo, owner, attrib, start, count)
    return {
        **base,
        "size": attrib.size(),
        "total": total,
        "start": start,
        "values": values,
    }
