"""지오메트리 분석 - 분포 통계, 그룹 멤버, 프림 인트린식, 시간에 따른 추이.

geometry 모듈이 "몇 개, 어디, 무엇이 있나" 를 본다면 여기는 "어떻게 퍼져 있나,
시간에 따라 어떻게 변하나" 를 본다. SOP 전용이 아니라 SOP 결과가 있는 모든 곳
(DOP Import, SOP 레벨 솔버, OBJ 의 표시 SOP)에서 쓴다.

`attrib_stats`·`group_members`·`prim_intrinsics` 는 houdini_mcp_sop 에서 옮겨 왔다
(툴 중복 불허 - 컨텍스트를 가리지 않으므로 base 가 맡는다). 코드는 복사다.

분포는 `*AsString` 벌크 읽기 + numpy 로 줄인다 - 점 10만 개를 파이썬 루프로
돌지 않는다. 값 자체를 보내지 않고 통계·분위수·히스토그램만 보낸다.
"""

from __future__ import annotations

import math
from typing import Any, Literal, Sequence

import hou
import numpy

from houdini_mcp import tool

from ._common import bbox_dict, jsonable, resolve_geometry

MAX_BINS = 64
"""히스토그램 구간 수 상한. 더 잘게 나눠 봐야 모델이 읽지 못한다."""

MAX_RANGES = 100
MAX_INTRINSICS = 60
MAX_FRAMES = 48
"""geometry_over_time 이 한 번에 볼 프레임 수. 프레임마다 쿡하므로 상한을 둔다."""

Owner = Literal["point", "prim", "vertex", "detail"]
GroupType = Literal["point", "prim", "edge", "vertex"]

_BULK = {
    "point": ("pointCount", "pointFloatAttribValuesAsString", "pointIntAttribValuesAsString", "findPointAttrib"),
    "prim": ("primCount", "primFloatAttribValuesAsString", "primIntAttribValuesAsString", "findPrimAttrib"),
    "vertex": ("vertexCount", "vertexFloatAttribValuesAsString", "vertexIntAttribValuesAsString", "findVertexAttrib"),
}

_GROUP_TYPES = {
    "point": ("pointGroups", "findPointGroup"),
    "prim": ("primGroups", "findPrimGroup"),
    "edge": ("edgeGroups", "findEdgeGroup"),
    "vertex": ("vertexGroups", "findVertexGroup"),
}


# --------------------------------------------------------------------------
# 벌크 읽기와 통계
# --------------------------------------------------------------------------


def _find_attrib(geo: hou.Geometry, owner: str, name: str) -> hou.Attrib:
    if owner == "detail":
        attrib = geo.findGlobalAttrib(name)
        existing = [a.name() for a in geo.globalAttribs()]
    else:
        attrib = getattr(geo, _BULK[owner][3])(name)
        existing = [a.name() for a in getattr(geo, f"{owner}Attribs")()]
    if attrib is None:
        raise ValueError(
            f"{owner} 어트리뷰트 {name!r} 가 없습니다. 이 지오메트리의 {owner} 어트리뷰트: "
            f"{', '.join(existing) or '(없음)'}. list_attributes 로 전체를 보세요."
        )
    return attrib


def _array(geo: hou.Geometry, owner: str, attrib: hou.Attrib) -> numpy.ndarray:
    """수치 어트리뷰트를 (요소 수, 성분 수) 배열로. 바이트를 통째로 받아 꽂는다."""
    data_type = attrib.dataType()
    name = attrib.name()
    if attrib.isArrayType():
        raise ValueError(f"{name!r} 는 배열 어트리뷰트라 분포를 낼 수 없습니다. attribute_values 로 보세요.")
    if data_type == hou.attribData.Float:
        raw = getattr(geo, _BULK[owner][1])(name, hou.numericData.Float32)
        array = numpy.frombuffer(raw, dtype=numpy.float32)
    elif data_type == hou.attribData.Int:
        raw = getattr(geo, _BULK[owner][2])(name, hou.numericData.Int32)
        array = numpy.frombuffer(raw, dtype=numpy.int32)
    else:
        raise ValueError(
            f"{name!r} 는 {str(data_type).rsplit('.', 1)[-1]} 어트리뷰트라 통계를 낼 수 "
            f"없습니다. 수치(Float/Int) 어트리뷰트를 주세요. 문자열 값은 attribute_values 로 봅니다."
        )
    size = attrib.size()
    return array.reshape(-1, max(size, 1))


def _component_stats(values: numpy.ndarray, index: int | None) -> dict[str, Any]:
    finite = values[numpy.isfinite(values)]
    stats: dict[str, Any] = {"nan": int(numpy.isnan(values).sum()), "inf": int(numpy.isinf(values).sum())}
    if finite.size:
        quantiles = numpy.quantile(finite, [0.05, 0.25, 0.5, 0.75, 0.95])
        stats.update({
            "min": float(finite.min()),
            "max": float(finite.max()),
            "mean": float(finite.mean()),
            "std": float(finite.std()),
            "quantiles": {key: float(q) for key, q in zip(("p05", "p25", "p50", "p75", "p95"), quantiles)},
        })
    if index is not None:
        stats["index"] = index
    return stats


def _histogram(values: numpy.ndarray, bins: int) -> dict[str, Any] | None:
    finite = values[numpy.isfinite(values)]
    if not finite.size:
        return None
    low, high = float(finite.min()), float(finite.max())
    if low == high:
        return {"edges": [low, high], "counts": [int(finite.size)], "constant": True}
    counts, edges = numpy.histogram(finite, bins=bins, range=(low, high))
    return {"edges": [float(e) for e in edges], "counts": [int(c) for c in counts], "constant": False}


def _summarize(array: numpy.ndarray, bins: int) -> dict[str, Any]:
    """성분별 통계와 히스토그램. 성분이 여럿이면 크기(L2 노름)에도 통계를 낸다."""
    count, size = array.shape
    if count == 0:
        return {"count": 0, "size": size, "components": [], "histogram": None}
    data = array.astype(numpy.float64, copy=False)
    result: dict[str, Any] = {
        "count": int(count),
        "size": int(size),
        "components": [_component_stats(data[:, i], i) for i in range(size)],
    }
    source = numpy.linalg.norm(data, axis=1) if size > 1 else data[:, 0]
    if size > 1:
        result["magnitude"] = _component_stats(source, None)
    result["histogram"] = _histogram(source, bins)
    return result


# --------------------------------------------------------------------------
# 툴
# --------------------------------------------------------------------------


@tool()
def attrib_stats(
    path: str,
    name: str,
    owner: Owner = "point",
    bins: int = 16,
    output: int = 0,
    frame: float | None = None,
) -> dict[str, Any]:
    """어트리뷰트 전체의 분포를 통계로 돌려준다. min/max/mean/std, 분위수, 히스토그램, NaN 수.

    성분이 여럿인 어트리뷰트(P, N, Cd, v)는 크기(L2 노름) 통계도 함께 낸다. 값 몇 개를
    직접 보려면 attribute_values 를 쓴다.

    Args:
        path: SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드.
        name: 어트리뷰트 이름. 예: P, N, Cd, pscale, v
        owner: point / prim / vertex / detail.
        bins: 히스토그램 구간 수. 최대 64.
        output: 읽을 출력 포트 번호. 기본 0. RBD 솔버의 제약처럼 1번 출력에 있는 것을 볼 때.
        frame: 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임.
    """
    if not 1 <= bins <= MAX_BINS:
        raise ValueError(f"bins 는 1 이상 {MAX_BINS} 이하여야 합니다: {bins}")
    node, geo = resolve_geometry(path, output, frame)
    attrib = _find_attrib(geo, owner, name)
    base = {
        "path": path,
        "read_from": node.path(),
        "name": name,
        "owner": owner,
        "type": str(attrib.dataType()).rsplit(".", 1)[-1],
        "size": attrib.size(),
    }
    if frame is not None:
        base["frame"] = frame
    if owner == "detail":
        return {**base, "value": jsonable(geo.attribValue(name))}
    stats = _summarize(_array(geo, owner, attrib), bins)
    return {
        **base,
        "qualifier": attrib.qualifier() or None,
        "elements": int(getattr(geo, _BULK[owner][0])()),
        **stats,
    }


def _fold(numbers: Sequence[int], limit: int) -> tuple[list[str], int]:
    """연속된 번호를 "a-b" 로 접는다. (접은 것, 전체 범위 수)."""
    spans: list[str] = []
    total = 0
    start = previous = None
    for number in list(numbers) + [None]:
        if start is None:
            start = previous = number
            continue
        if number is not None and number == previous + 1:
            previous = number
            continue
        total += 1
        if len(spans) < limit:
            spans.append(str(start) if start == previous else f"{start}-{previous}")
        start = previous = number
    return spans, total


@tool()
def group_members(
    path: str,
    group_name: str,
    group_type: GroupType = "point",
    max_ranges: int = 50,
    output: int = 0,
    frame: float | None = None,
) -> dict[str, Any]:
    """그룹에 무엇이 들었는지 돌려준다. 연속된 번호는 "12-340" 처럼 범위로 접는다.

    그룹 이름과 멤버 수만 보려면 list_groups 가 가볍다.

    Args:
        path: SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드.
        group_name: 그룹 이름.
        group_type: point / prim / edge / vertex.
        max_ranges: 돌려줄 범위 개수 상한. 최대 100.
        output: 읽을 출력 포트 번호. 기본 0.
        frame: 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임.
    """
    if group_type not in _GROUP_TYPES:
        raise ValueError(f"group_type 은 {', '.join(_GROUP_TYPES)} 중 하나입니다: {group_type!r}")
    if not 1 <= max_ranges <= MAX_RANGES:
        raise ValueError(f"max_ranges 는 1 이상 {MAX_RANGES} 이하여야 합니다: {max_ranges}")

    _node, geo = resolve_geometry(path, output, frame)
    list_attr, find_attr = _GROUP_TYPES[group_type]
    group = getattr(geo, find_attr)(group_name)
    if group is None:
        available = [g.name() for g in getattr(geo, list_attr)()]
        others = [
            kind for kind, (_l, finder) in _GROUP_TYPES.items()
            if kind != group_type and getattr(geo, finder)(group_name) is not None
        ]
        hint = f" {', '.join(others)} 그룹으로는 있습니다 - group_type 을 바꾸세요." if others else ""
        raise ValueError(
            f"{path} 에 {group_type} 그룹 {group_name!r} 가 없습니다.{hint} "
            f"있는 {group_type} 그룹: {', '.join(available) or '(없음)'}"
        )

    if group_type == "edge":
        edges = group.edges()
        sample = [f"p{e.points()[0].number()}-{e.points()[1].number()}" for e in edges[:max_ranges]]
        return {
            "path": path,
            "group": group_name,
            "type": group_type,
            "count": group.edgeCount(),
            "edges": sample,
            "truncated": len(edges) > len(sample),
        }

    if group_type == "point":
        numbers = [p.number() for p in group.points()]
    elif group_type == "prim":
        numbers = [p.number() for p in group.prims()]
    else:
        # 버텍스는 프림 안의 선형 번호가 아니라 (프림, 몇 번째) 로 읽힌다. 선형 번호로 센다.
        numbers = sorted(v.linearNumber() for v in group.vertices())
    spans, total = _fold(sorted(numbers), max_ranges)
    return {
        "path": path,
        "group": group_name,
        "type": group_type,
        "count": len(numbers),
        "ranges": spans,
        "truncated": total > len(spans),
    }


@tool()
def prim_intrinsics(
    path: str,
    prim_number: int = 0,
    names: list[str] | None = None,
    output: int = 0,
    frame: float | None = None,
) -> dict[str, Any]:
    """프리미티브의 인트린식을 읽는다 - 면적, 부피, 패킹된 지오메트리의 트랜스폼 같은 것.

    인트린식은 어트리뷰트가 아니라 프림 자체가 들고 있는 값이다(measuredarea,
    measuredvolume, packedfulltransform, typename ...). 어트리뷰트 목록만 봐서는 보이지 않는다.

    Args:
        path: SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드.
        prim_number: 볼 프리미티브 번호.
        names: 읽을 인트린식 이름들. 생략하면 전부(최대 60개).
        output: 읽을 출력 포트 번호. 기본 0.
        frame: 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임.
    """
    _node, geo = resolve_geometry(path, output, frame)
    count = geo.primCount()
    if not 0 <= prim_number < count:
        raise ValueError(
            f"prim_number {prim_number} 가 범위를 벗어났습니다. {path} 의 프리미티브는 {count}개입니다"
            + (f" (0 ~ {count - 1})." if count else ".")
        )
    prim = geo.prim(prim_number)
    available = list(prim.intrinsicNames())
    wanted = list(names) if names else available[:MAX_INTRINSICS]

    values: dict[str, Any] = {}
    unknown: list[str] = []
    for key in wanted:
        if key not in available:
            unknown.append(key)
            continue
        try:
            values[key] = jsonable(prim.intrinsicValue(key))
        except hou.Error as exc:
            values[key] = f"<읽지 못함: {exc}>"

    result: dict[str, Any] = {
        "path": path,
        "prim": prim_number,
        "type": prim.type().name(),
        "intrinsics": values,
        "available": available,
    }
    if unknown:
        result["unknown"] = unknown
    return result


def _frame_row(geo: hou.Geometry, attribs: Sequence[str]) -> dict[str, Any]:
    row: dict[str, Any] = {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "bbox": bbox_dict(geo.boundingBox()),
    }
    for name in attribs:
        attrib = geo.findPointAttrib(name) or geo.findPrimAttrib(name)
        if attrib is None:
            row[name] = None
            continue
        owner = "point" if geo.findPointAttrib(name) is not None else "prim"
        try:
            array = _array(geo, owner, attrib).astype(numpy.float64)
        except ValueError as exc:
            row[name] = {"unreadable": str(exc)[:200]}
            continue
        if not array.size:
            row[name] = {"count": 0}
            continue
        magnitude = numpy.linalg.norm(array, axis=1) if array.shape[1] > 1 else array[:, 0]
        finite = magnitude[numpy.isfinite(magnitude)]
        row[name] = {
            "owner": owner,
            "min": float(finite.min()) if finite.size else None,
            "max": float(finite.max()) if finite.size else None,
            "mean": float(finite.mean()) if finite.size else None,
            "nan": int(numpy.isnan(array).sum()),
        }
    volume_count = geo.countPrimType(hou.primType.Volume) + geo.countPrimType(hou.primType.VDB)
    if volume_count:
        has_name = geo.findPrimAttrib("name") is not None
        row["volumes"] = []
        for prim in geo.iterPrims():
            if prim.type() not in (hou.primType.Volume, hou.primType.VDB):
                continue
            entry: dict[str, Any] = {"name": prim.attribValue("name") if has_name else None}
            for key, method in (("min", "volumeMin"), ("max", "volumeMax"), ("mean", "volumeAverage")):
                getter = getattr(prim, method, None)
                if getter is not None:
                    try:
                        entry[key] = float(getter())
                    except hou.Error:
                        pass
            row["volumes"].append(entry)
            if len(row["volumes"]) >= 4:
                break
    return row


@tool()
def geometry_over_time(
    path: str,
    frames: list[float],
    attribs: list[str] | None = None,
    output: int = 0,
) -> dict[str, Any]:
    """여러 프레임에서 요소 수·바운딩 박스·어트리뷰트 범위·NaN 추이를 한 번에 본다.

    애니메이션이나 SOP 레벨 시뮬레이션 결과가 시간에 따라 제대로 가는지 수치로 볼 때
    쓴다 - 점 수가 갑자기 늘거나, 바운딩 박스가 폭발하거나, 속도(v)에 NaN 이 생기는
    프레임을 찾는다. 사용자의 현재 프레임은 바꾸지 않는다. 시뮬은 앞 프레임부터 계산
    되므로 처음에는 오래 걸린다. 눈으로는 viewport_sequence 로 본다.

    어트리뷰트는 포인트 먼저, 없으면 프림에서 찾는다. 벡터는 크기(L2)로 줄인다.
    볼륨 프림이 있으면 앞의 4개의 값 범위도 준다.

    Args:
        path: SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드.
        frames: 볼 프레임들. 최대 48개. 예: [1, 12, 24, 48]
        attribs: 범위를 볼 어트리뷰트. 기본 ["v"](있으면). 예: ["v", "pscale", "density"]
        output: 읽을 출력 포트 번호. 기본 0.
    """
    if not frames:
        raise ValueError("frames 가 비어 있습니다. 예: [1, 12, 24]")
    if len(frames) > MAX_FRAMES:
        raise ValueError(f"프레임이 {len(frames)}개입니다. 최대 {MAX_FRAMES}개로 간격을 넓혀 고르세요.")
    wanted = list(attribs) if attribs is not None else ["v"]
    rows = []
    for frame in frames:
        node, geo = resolve_geometry(path, output, float(frame))
        rows.append({"frame": float(frame), **_frame_row(geo, wanted)})

    flags: list[str] = []
    for previous, current in zip(rows, rows[1:]):
        if previous["points"] and current["points"] > previous["points"] * 4:
            flags.append(f"프레임 {current['frame']:g} 에서 점 수가 {previous['points']} -> {current['points']} 로 급증")
        size_prev = previous["bbox"]["size"]
        size_now = current["bbox"]["size"]
        if size_prev and size_now and max(size_prev) > 0 and max(size_now) > max(size_prev) * 10:
            flags.append(f"프레임 {current['frame']:g} 에서 바운딩 박스가 10배 넘게 커짐(폭발 의심)")
    for row in rows:
        for name in wanted:
            value = row.get(name)
            if isinstance(value, dict) and value.get("nan"):
                flags.append(f"프레임 {row['frame']:g} 의 {name} 에 NaN {value['nan']}개")
            if isinstance(value, dict) and value.get("max") is not None and not math.isfinite(value["max"]):
                flags.append(f"프레임 {row['frame']:g} 의 {name} 에 무한대 값")
    return {
        "path": path,
        "read_from": node.path(),
        "attribs": wanted,
        "frames": rows,
        "flags": flags,
    }
