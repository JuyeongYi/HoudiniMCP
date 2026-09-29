"""Mesh validity computation. No tools; not listed in TOOL_MODULES.

`mesh_report` 툴과 `boolean_op` 의 닫힘 검사가 같이 쓴다.

씬에 노드를 만들지 않는다. 지오메트리를 복사해서 SOP verb(blast,
attribpromote, measure, fuse)를 독립 지오메트리에 돌리고, 결과는 벌크 접근자로
받아 numpy 로 센다. 점·프림을 도는 파이썬 루프가 없다.

attribwrangle 은 verb 가 없다(22.0 실측 - nodeVerb("attribwrangle") 이 None).
그래서 에지 위상은 VEX 하프에지 함수 대신 정점->점 배열로 계산한다.

에지 검사는 **닫힌 폴리곤**만 본다. 열린 폴리라인의 에지는 원래 공유되지 않으니
열린 에지로 세면 거짓 경보다. 그 밖의 프림(볼륨, 패킹, NURBS 등)도 뺀다 —
`skipped_prims` 에 개수를 준다.
"""

from __future__ import annotations

import itertools
from typing import Any

import hou
import numpy

MAX_SAMPLES = 8
"""문제 에지를 몇 개까지 예로 보여 줄지. create_group 에 바로 넣을 수 있는 모양으로."""

_OPEN_OR_OTHER = "@intrinsic:typename!=Poly @intrinsic:closed==0"
"""blast 로 지울 것 — 폴리곤이 아니거나 닫히지 않은 프림(공백은 합집합).
그룹 문법의 `@intrinsic:` 는 verb 에서도 먹는다(실측)."""


def _verb(name: str, parms: dict[str, Any], *inputs: hou.Geometry) -> hou.Geometry:
    verb = hou.sopNodeTypeCategory().nodeVerb(name)
    verb.setParms(parms)
    out = hou.Geometry()
    verb.execute(out, list(inputs))
    return out


def _ints(data: bytes) -> numpy.ndarray:
    return numpy.frombuffer(data, dtype=numpy.int32)


def _topology(
    geo: hou.Geometry,
) -> tuple[numpy.ndarray, numpy.ndarray, int, hou.Geometry]:
    """닫힌 폴리곤의 정점별 (점 번호, 프림 번호) 배열, 뺀 프림 수, 닫힌 폴리곤만 남긴 지오메트리.

    원래 점·프림 번호를 어트리뷰트로 심어 두고 blast 로 대상 밖 프림을 지운 뒤,
    점 번호를 vertex 로 내렸다가 prim 배열로 다시 올린다.

    vertex 어트리뷰트를 벌크로 읽으면 **감김 순서가 아니라 vertex 오프셋 순서**로
    나온다(22.0 실측: Reverse 한 면도 원래 순서로 읽힌다). 그러면 뒤집힌 면을 못
    잡는다. attribpromote 의 array 방식(vertex -> prim)은 프림의 감김 순서대로
    담는다(실측).
    """
    work = hou.Geometry()
    work.merge(geo)
    work.addAttrib(hou.attribType.Point, "__mr_pt", 0)
    work.setPointIntAttribValuesFromString(
        "__mr_pt", numpy.arange(work.pointCount(), dtype=numpy.int32).tobytes()
    )
    work.addAttrib(hou.attribType.Prim, "__mr_prim", 0)
    work.setPrimIntAttribValuesFromString(
        "__mr_prim", numpy.arange(work.primCount(), dtype=numpy.int32).tobytes()
    )

    # 폴리곤이 아니거나 열린 프림을 지운다. 점은 남긴다(removegrp=0).
    # blast grouptype 4 = prims.
    polys = _verb("blast", {"group": _OPEN_OR_OTHER, "grouptype": 4, "removegrp": 0}, work)
    skipped = work.primCount() - polys.primCount()
    empty = numpy.zeros(0, dtype=numpy.int32)
    if polys.primCount() == 0:
        return empty, empty, skipped, polys

    # inclass/outclass: 0 detail, 1 primitive, 2 point, 3 vertex. method 10 = array.
    on_vertices = _verb(
        "attribpromote", {"inname": "__mr_pt", "inclass": 2, "outclass": 3}, polys
    )
    on_prims = _verb(
        "attribpromote",
        {"inname": "__mr_pt", "inclass": 3, "outclass": 1, "method": 10},
        on_vertices,
    )
    loops = on_prims.primIntListAttribValues("__mr_pt")
    counts = numpy.fromiter(map(len, loops), dtype=numpy.int64, count=len(loops))
    vertex_points = numpy.fromiter(
        itertools.chain.from_iterable(loops), dtype=numpy.int32, count=int(counts.sum())
    )
    prim_ids = _ints(on_prims.primIntAttribValuesAsString("__mr_prim"))
    vertex_prims = numpy.repeat(prim_ids, counts)
    return vertex_points, vertex_prims, skipped, polys


def _edges(vertex_points: numpy.ndarray, vertex_prims: numpy.ndarray) -> dict[str, Any]:
    """정점 배열에서 방향 에지를 만들어 공유 개수·감김 방향을 센다."""
    count = vertex_points.size
    index = numpy.arange(count)
    # 각 프림의 첫 정점 위치. 다음 정점이 다른 프림이면 그 프림의 첫 정점으로 감는다.
    starts = numpy.flatnonzero(numpy.r_[True, vertex_prims[1:] != vertex_prims[:-1]])
    first_of = numpy.repeat(starts, numpy.diff(numpy.r_[starts, count]))
    last = numpy.r_[vertex_prims[1:] != vertex_prims[:-1], True]
    following = numpy.where(last, first_of, index + 1)

    src = vertex_points
    dst = vertex_points[following]
    zero_length = src == dst

    low, high = numpy.minimum(src, dst), numpy.maximum(src, dst)
    keys = low.astype(numpy.int64) * (int(vertex_points.max()) + 1) + high
    valid = ~zero_length
    keys_v, forward_v = keys[valid], (src < dst)[valid]

    order = numpy.argsort(keys_v, kind="stable")
    sorted_keys = keys_v[order]
    unique, first_index, counts = numpy.unique(
        sorted_keys, return_index=True, return_counts=True
    )

    # 두 프림이 공유하는 에지는 서로 반대 방향이어야 한다. 같은 방향이면 한쪽
    # 면이 뒤집힌 것이다.
    pair_starts = first_index[counts == 2]
    forward_sorted = forward_v[order]
    inconsistent = int(
        numpy.count_nonzero(forward_sorted[pair_starts] == forward_sorted[pair_starts + 1])
    )

    span = int(vertex_points.max()) + 1
    return {
        "edges": int(unique.size),
        "open": unique[counts == 1],
        "non_manifold": unique[counts > 2],
        "inconsistent_winding": inconsistent,
        "zero_length_prims": numpy.unique(vertex_prims[zero_length]),
        "span": span,
    }


def _edge_samples(keys: numpy.ndarray, span: int) -> list[str]:
    """에지 키를 create_group/bevel 에 넣는 `p3-7` 모양으로."""
    return [f"p{int(k // span)}-{int(k % span)}" for k in keys[:MAX_SAMPLES]]


def _prim_samples(numbers: numpy.ndarray) -> list[int]:
    return [int(n) for n in numbers[:MAX_SAMPLES]]


def _small_area_prims(polys: hou.Geometry, threshold: float) -> numpy.ndarray:
    """면적이 threshold 이하인 닫힌 폴리곤의 원래 번호. measure verb 로 잰다.

    polys 는 `_topology` 가 닫힌 폴리곤만 남긴 것이다. 원래 번호는 `__mr_prim` 에 있다.
    """
    if polys.primCount() == 0:
        return numpy.zeros(0, dtype=numpy.int64)
    # measure: 0 perimeter, 1 area, 2 volume
    measured = _verb("measure::2.0", {"measure": 1, "attribname": "__mr_area"}, polys)
    if measured.findPrimAttrib("__mr_area") is None:
        return numpy.zeros(0, dtype=numpy.int64)
    areas = numpy.frombuffer(
        measured.primFloatAttribValuesAsString("__mr_area", hou.numericData.Float32),
        dtype=numpy.float32,
    )
    original = _ints(measured.primIntAttribValuesAsString("__mr_prim"))
    return original[areas <= threshold].astype(numpy.int64)


def _signed_volume(polys: hou.Geometry) -> float:
    """닫힌 메시의 부호 있는 부피. 음수면 노멀이 안쪽을 본다(실측: Reverse 한 상자 -1)."""
    measured = _verb(
        "measure::2.0",
        {
            "measure": 2,
            "attribname": "__mr_volume",
            "usetotalattrib": 1,
            "totalattribname": "__mr_total_volume",
        },
        polys,
    )
    if measured.findGlobalAttrib("__mr_total_volume") is None:
        return 0.0
    return float(measured.attribValue("__mr_total_volume"))


def _duplicate_points(geo: hou.Geometry, tolerance: float) -> int:
    """tolerance 안에 겹친 점 수. Fuse verb 로 합쳐 보고 줄어든 만큼이다."""
    if geo.pointCount() < 2:
        return 0
    fused = _verb(
        "fuse::2.0",
        {
            "tol3d": float(tolerance),
            "usetol3d": 1,
            "consolidatesnappedpoints": 1,
            "deldegen": 0,
            "deldegenpoints": 0,
            "delunusedpoints": 0,
        },
        geo,
    )
    return max(0, geo.pointCount() - fused.pointCount())


def open_edge_count(geo: hou.Geometry) -> int:
    """닫힌 폴리곤 사이의 열린(공유되지 않은) 에지 개수. 0 이면 닫힌 메시다."""
    vertex_points, vertex_prims, _, _ = _topology(geo)
    if vertex_points.size == 0:
        return 0
    return int(_edges(vertex_points, vertex_prims)["open"].size)


def mesh_metrics(geo: hou.Geometry, tolerance: float) -> dict[str, Any]:
    """메시 유효성 지표 전부. 결과 dict 는 JSON 으로 그대로 낼 수 있다."""
    vertex_points, vertex_prims, skipped, polys = _topology(geo)
    result: dict[str, Any] = {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "checked_prims": geo.primCount() - skipped,
        "skipped_prims": skipped,
        "tolerance": float(tolerance),
        "unused_points": int(geo.countUnusedPoints()),
        "duplicate_points": _duplicate_points(geo, tolerance),
    }
    if vertex_points.size == 0:
        result.update(
            {
                "edges": 0,
                "open_edges": {"count": 0, "samples": []},
                "non_manifold_edges": {"count": 0, "samples": []},
                "inconsistent_winding_edges": 0,
                "degenerate_prims": {"count": 0, "samples": []},
                "closed": False,
                "signed_volume": None,
                "inverted": None,
            }
        )
        return result

    edges = _edges(vertex_points, vertex_prims)
    small = _small_area_prims(polys, float(tolerance) ** 2)
    too_few = _too_few_points(vertex_points, vertex_prims)
    degenerate = numpy.union1d(
        numpy.union1d(edges["zero_length_prims"], small), too_few
    ).astype(numpy.int64)

    closed = edges["open"].size == 0 and edges["non_manifold"].size == 0
    volume = _signed_volume(polys) if closed else None
    result.update(
        {
            "edges": edges["edges"],
            "open_edges": {
                "count": int(edges["open"].size),
                "samples": _edge_samples(edges["open"], edges["span"]),
            },
            "non_manifold_edges": {
                "count": int(edges["non_manifold"].size),
                "samples": _edge_samples(edges["non_manifold"], edges["span"]),
            },
            "inconsistent_winding_edges": edges["inconsistent_winding"],
            "degenerate_prims": {
                "count": int(degenerate.size),
                "samples": _prim_samples(degenerate),
            },
            "closed": bool(closed),
            "signed_volume": volume,
            "inverted": None if volume is None else bool(volume < 0.0),
        }
    )
    return result


def _too_few_points(vertex_points: numpy.ndarray, vertex_prims: numpy.ndarray) -> numpy.ndarray:
    """서로 다른 점이 3개 미만인 폴리곤 번호. 정점이 둘뿐인 폴리곤도 여기 걸린다."""
    pairs = numpy.unique(
        vertex_prims.astype(numpy.int64) * (int(vertex_points.max()) + 1) + vertex_points
    )
    span = int(vertex_points.max()) + 1
    prims, counts = numpy.unique(pairs // span, return_counts=True)
    return prims[counts < 3]


def mesh_notes(metrics: dict[str, Any]) -> list[str]:
    """지표마다 다음에 무엇을 할지. 툴 이름과 노드 타입을 구체적으로 적는다."""
    notes: list[str] = []
    if metrics["open_edges"]["count"]:
        notes.append(
            f"{metrics['open_edges']['count']} open edge(s). To close holes add a polyfill "
            f"with create_node; if the split comes from coincident points add fuse::2.0. "
            f"Then re-check with mesh_report."
        )
    if metrics["non_manifold_edges"]["count"]:
        notes.append(
            f"{metrics['non_manifold_edges']['count']} non-manifold edge(s) shared by three or "
            f"more faces. Booleans, remeshing and export may break. Select the edges in "
            f"samples with create_group to inspect them."
        )
    if metrics["inconsistent_winding_edges"]:
        notes.append(
            f"{metrics['inconsistent_winding_edges']} edge(s) wind opposite to the neighbouring "
            f"face, so some face normals are flipped. Use polydoctor (winding fix), or "
            f"select only the flipped faces and add a reverse."
        )
    if metrics.get("inverted"):
        notes.append(
            "The closed mesh has negative signed volume: all normals point inward. "
            "Add a reverse node."
        )
    if metrics["degenerate_prims"]["count"]:
        notes.append(
            f"{metrics['degenerate_prims']['count']} degenerate prim(s) (zero area or fewer "
            f"than 3 distinct points). Remove them with clean or "
            f"fuse::2.0 (Remove Degenerate)."
        )
    if metrics["duplicate_points"]:
        notes.append(
            f"{metrics['duplicate_points']} point(s) coincide within tolerance. "
            f"Merge them with fuse::2.0."
        )
    if metrics["unused_points"]:
        notes.append(
            f"{metrics['unused_points']} point(s) are used by no prim. Unless this is an "
            f"intended point cloud, remove them with Delete Unused Points on an add node, "
            f"or with clean."
        )
    return notes
