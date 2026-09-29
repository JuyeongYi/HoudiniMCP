"""Diagnose RBD pieces before a sim and read the simulation frame by frame to see why it collapses.

대상은 **dopnet 안의 RBD Bullet Solver DOP 뿐이다**(확정 결정). SOP 레벨
"RBD Bullet Solver" SOP(rbdbulletsolver)은 안에 DOP 을 통째로 감춰 사용자가
dopnet 을 직접 못 보고 houdini_mcp_dop 의 test_simulation 으로도 못 잡으므로
지원하지 않는다 - `_common._require_sop` 가 그 타입을 거절한다. dopnet 을 만들고
안에 Bullet RBD Solver DOP 을 놓은 뒤, dopnet 의 출력 SOP 이나 dopimport SOP 을
여기 툴에 주면 된다. 조각을 내는 SOP 이면 모양은 가리지 않는다 - packed 프림,
name 으로 묶인 폴리곤, name 붙은 점(_common._pieces 참고).

    rbd_piece_stats      시뮬 전에 조각을 본다 - 실제 부피와 질량, 얇은 파편,
                         제약이 안 걸린 조각, 이웃 조각 사이 거리
    rbd_sim_report       시뮬을 프레임별로 읽는다 - 움직인 조각, 끊긴 제약,
                         부딪히기 전에 움직인 것. 컨텍스트 무관 범용 프레임별
                         어트리뷰트 통계는 base 의 geometry_over_time 이 한다 -
                         이쪽은 RBD 특화 리더다. quiet_until 로 충돌 전 조기
                         붕괴를 잡고, 첫 스텝 제약 붕괴를 따로 경고하고, 조각
                         표현 셋(packed/polygons/points)과 점 출력의 pivot 기준
                         자세 보정을 직접 안다. 이 팩은 완전 독립이라 base 를
                         import 하지 않는다.
    (제약 종류·강도는 constraints.rbd_constraint_stats 참고)

만든 계기(2026-09-13, 성 파괴 씬): 성이 투사체에 맞기 전부터 무너졌다. 원인을
겹침, 바닥 접촉, 오목 조각 순으로 세 번 잘못 짚었고, 실제로는 부피가 거의 0인
얇은 파편과 glue 가 걸리지 않은 조각이었다. 조각 부피 분포와 제약 수를 처음에
봤다면 한 번에 끝났다. bbox 크기는 얇은 판을 크게 보이게 하므로 판단에 쓰지
않는다.

실측 메모 (Houdini 22.0.368)
- PackedFragment 의 intrinsic measuredvolume 은 0 이고 getEmbeddedGeometry 도
  없다. unpack verb 로 풀어(조각 1,062개에 0.02초) 폴리곤의 measuredvolume 을
  이름별로 합하면 정확하다(사면체 합과 소수점 넷째 자리까지 같다).
- 조각 이름은 assemble 출력에서 점 어트리뷰트, 솔버 출력에서 프림 어트리뷰트다.
- geometryAtFrame(frame, output) 은 사용자의 현재 프레임을 바꾸지 않는다.
- 조각마다 점 하나를 내는 출력(DOP Import 의 Import Style = Create Points to
  Represent Objects, 곧 Bullet 솔버의 Simulation Points 와 같은 것)의 P(=pivot)는
  시작 프레임에 bbox 중심이고 첫 스텝에 질량 중심으로 옮겨진다. 가만히 있는 조각이 2m 튄 것처럼 보였다(v 는
  0.005). 그래서 점 출력은 다음 프레임을 기준 자세로 삼는다.
- dopnet SOP 과 dopimport/dopimportrecords SOP 은 출력이 하나뿐이다(실측,
  outputLabels == ('Output 1',)). 그래서 제약 수는 조각과 같은 노드의 다른 포트가
  아니라 **제약을 따로 가져오는 SOP**(rbd_sim_report 의 constraints)에서 읽는다.
  SOP 레벨 솔버는 안에서 DOP Import(Import Style=Fetch, Geometry Data Path=
  ConstraintGeometry)로 Constraint Network 지오메트리를 가져온다 - 같은 셋업을
  dopnet 옆에 직접 두면 된다.
- 조각이 거의 안 움직여도 glue 는 첫 스텝에 대량으로 끊길 수 있다(성 씬: 강도
  200000 에서 이동 0.01m 인데 62% 끊김). 끊김 수와 이동을 따로 봐야 한다.
- 폴리곤 조각을 받을 때 솔버는 투사체의 density 어트리뷰트(점·프림)를 무시했다.
  솔버의 Density 파라미터는 먹는다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import time
from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool

from ._common import (
    MAX_LIMIT,
    Pieces,
    _geometry,
    _matches,
    _names,
    _patterns,
    _percentiles,
    _pieces,
    _port,
    _require_sop,
    _sig,
    constraint_counts_per_piece,
    constraint_type_values,
)

NEIGHBOUR_CHUNK = 512
"""이웃 거리를 셀 때 한 번에 비교할 조각 수. 조각이 많아도 메모리가 터지지 않게."""

THIN_RATIO = 0.1
"""가장 짧은 변 / 가장 긴 변이 이보다 작으면 얇은 판으로 본다."""

START_BREAK_WARN = 0.2
"""첫 두 표본 사이에 제약이 이만큼 넘게 끊기면 시작하자마자 깨지는 것으로 본다."""


# --------------------------------------------------------------------------
# rbd_piece_stats
# --------------------------------------------------------------------------


def _instanced_volumes(geo: hou.Geometry, names: list[str]) -> dict[str, float] | None:
    """PackedGeometry(copytopoints 인스턴스 등)는 내장 지오메트리 부피 × 변환 행렬식.

    블록 6,141개를 unpack 하면 폴리곤이 16만 개가 되지만, 인스턴스는 모양이
    몇 개뿐이라 geometryid 로 한 번씩만 잰다. PackedFragment 는 내장 지오메트리를
    주지 않으므로(실측) None 을 돌려 unpack 으로 넘긴다.
    """
    cache: dict[Any, float] = {}
    volumes: dict[str, float] = {}
    for prim, name in zip(geo.prims(), names):
        getter = getattr(prim, "getEmbeddedGeometry", None)
        if getter is None:
            return None
        key = prim.intrinsicValue("geometryid")
        if key not in cache:
            embedded = getter()
            if embedded is None:
                return None
            cache[key] = abs(sum(p.intrinsicValue("measuredvolume") for p in embedded.prims()))
        m = numpy.asarray(prim.intrinsicValue("packedfulltransform"), dtype=numpy.float64).reshape(4, 4)
        volumes[name] = volumes.get(name, 0.0) + cache[key] * abs(float(numpy.linalg.det(m[:3, :3])))
    return volumes


def _volumes(geo: hou.Geometry, kind: str) -> dict[str, float]:
    unpacked = geo
    if kind == "packed":
        try:
            instanced = _instanced_volumes(geo, _names(geo))
        except hou.Error:
            instanced = None
        if instanced is not None:
            return instanced
        unpacked = hou.Geometry()
        verb = hou.sopNodeTypeCategory().nodeVerb("unpack")
        # 기본값은 어트리뷰트를 넘기지 않는다(transfer_attributes ""). 그러면 조각
        # 이름이 사라져 모든 부피가 0 으로 보인다(실측).
        verb.setParms({"transfer_attributes": "name"})
        verb.execute(unpacked, [geo])
    if unpacked.findPrimAttrib("name") is None:
        return {}
    names = unpacked.primStringAttribValues("name")
    volumes: dict[str, float] = {}
    for prim in unpacked.prims():
        key = names[prim.number()]
        volumes[key] = volumes.get(key, 0.0) + prim.intrinsicValue("measuredvolume")
    return {key: abs(value) for key, value in volumes.items()}


def _nearest_distances(centers: numpy.ndarray) -> numpy.ndarray:
    nearest = numpy.full(len(centers), numpy.inf)
    for start in range(0, len(centers), NEIGHBOUR_CHUNK):
        block = centers[start : start + NEIGHBOUR_CHUNK]
        dist = numpy.linalg.norm(block[:, None, :] - centers[None, :, :], axis=-1)
        rows = numpy.arange(len(block))
        dist[rows, rows + start] = numpy.inf
        nearest[start : start + len(block)] = dist.min(axis=1)
    return nearest


@tool()
def rbd_piece_stats(
    path: str,
    constraints: str | None = None,
    constraints_output: int = 0,
    density: float = 1000.0,
    sliver_volume: float = 0.05,
    output: int = 0,
    limit: int = 10,
) -> dict[str, Any]:
    """Check RBD pieces before the sim and find pieces that would fall apart at the start.

    Per piece it measures the **real volume** (not bbox: thin plates have large bboxes),
    estimated mass, thinness, and how many constraints attach, and gives the distance
    between neighbouring piece centers. The constraints argument here is enough for plain
    constraint counts; for the distribution by constraint **kind** (glue/hard/soft) or
    strength, use rbd_constraint_stats.

    It catches:
    - Thin slivers: pieces with volume below sliver_volume. Attached to a heavy neighbour,
      their constraints snap on the start impact and they fall.
    - Pieces with no constraints at all: they just sit stacked and then collapse. Happens
      when the constraint search radius is smaller than the p99 neighbour distance.
    - Pieces with no name, or mixing packed and regular prims: they will not split into
      rigid bodies.

    Pieces may be packed prims or polygons grouped by name.

    Args:
        path: SOP that outputs the pieces, e.g. rbdmaterialfracture, voronoifracture, assemble
        constraints: SOP that outputs the constraint geometry. If given, constraints per
            piece are counted, e.g. connectadjacentpieces
        constraints_output: Output number of the constraints node. 1 for RBD Constraint Properties.
        density: Density used to estimate mass (kg/m^3). A per-piece density attribute wins.
        sliver_volume: Pieces below this volume count as slivers (m^3).
        output: Output number of the path node.
        limit: Number of pieces in the lists. Max 50.
    """
    if density <= 0:
        raise ValueError(f"density must be greater than 0: {density}")
    limit = max(1, min(int(limit), MAX_LIMIT))
    node = _require_sop(path)
    geo = _geometry(node, output)
    pieces = _pieces(geo, path)
    if pieces.extents is None:
        raise ValueError(
            f"Output {output} of {path} has only one point per piece, so volume cannot be measured. "
            f"Pass an output that carries the piece shapes (usually output 0, Geometry)."
        )

    names = pieces.names
    extents = pieces.extents
    volumes_by_name = _volumes(geo, pieces.kind)
    volumes = numpy.array([volumes_by_name.get(n, 0.0) for n in names])
    if pieces.kind == "packed" and geo.findPointAttrib("density") is not None:
        densities = numpy.asarray(geo.pointFloatAttribValues("density"), dtype=numpy.float64)
    else:
        densities = numpy.full(len(names), float(density))
    masses = volumes * densities

    thinness = extents.min(axis=1) / numpy.maximum(extents.max(axis=1), 1e-9)
    nearest = _nearest_distances(pieces.centers)

    slivers = numpy.where(volumes < sliver_volume)[0]
    thin = numpy.where(thinness < THIN_RATIO)[0]
    order = numpy.argsort(volumes)

    result: dict[str, Any] = {
        "path": node.path(),
        "pieces": len(names),
        "volume_m3": _percentiles(volumes),
        "mass_kg": _percentiles(masses),
        "mass_ratio_max_to_p50": round(float(masses.max() / max(numpy.median(masses), 1e-9)), 1),
        "nearest_neighbour_m": _percentiles(nearest),
        "slivers": {"threshold_m3": sliver_volume, "count": int(slivers.size)},
        "thin": {"ratio_below": THIN_RATIO, "count": int(thin.size)},
        "smallest": [
            {"name": names[i], "volume_m3": _sig(volumes[i]),
             "extent_m": [round(float(v), 2) for v in extents[i]]}
            for i in order[:limit]
        ],
    }

    hints: list[str] = []
    if constraints:
        cnode = _require_sop(constraints)
        cgeo = _geometry(cnode, constraints_output)
        # 제약 종류를 실제로 읽는다 - 전부 'glue' 로 가정하지 않는다(2026-09-28
        # 감사 RBD-01). 종류별 세부 분포는 rbd_constraint_stats 몫이다.
        type_found = constraint_type_values(cgeo)
        type_label = "constraints"
        types: list[str] | None = None
        if type_found is not None:
            _, type_values, _ = type_found
            types = sorted(set(type_values))
            if len(types) == 1:
                type_label = repr(types[0])
        try:
            counts = constraint_counts_per_piece(cgeo)
        except ValueError as exc:
            result["constraints"] = {
                "path": cnode.path(), "types": types,
                "error": (
                    f"Could not read per-piece connection counts: {exc} Pass a stage that still "
                    f"has the point name, like the output of connectadjacentpieces, as constraints."
                ),
            }
        else:
            per_piece = numpy.array([counts.get(n, 0) for n in names])
            unconstrained = [names[i] for i in numpy.where(per_piece == 0)[0]]
            result["constraints"] = {
                "path": cnode.path(),
                "types": types,
                "per_piece": _percentiles(per_piece.astype(float)),
                "unconstrained_count": len(unconstrained),
                "unconstrained": unconstrained[:limit],
            }
            if unconstrained:
                hints.append(
                    f"{len(unconstrained)} pieces have no {type_label} at all; they will sit stacked "
                    f"and then collapse. Set the constraint search radius above the p99 neighbour "
                    f"distance ({result['nearest_neighbour_m']['p99']}m). See the distribution by kind "
                    f"with rbd_constraint_stats('{cnode.path()}', output={constraints_output})."
                )
    if slivers.size:
        hints.append(
            f"{slivers.size} thin slivers are below {sliver_volume}m^3. Their constraints tend to "
            f"snap on the start impact and they fall. Select by volume and delete them, or merge them into neighbours."
        )
    if not hints:
        hints.append("No notable problems in the piece setup.")
    result["hints"] = hints
    return result


# --------------------------------------------------------------------------
# rbd_sim_report
# --------------------------------------------------------------------------


def _sample_frames(frames: Sequence[float] | None, start: float, end: float) -> list[float]:
    if frames:
        picked = sorted({float(f) for f in frames})
    else:
        if end < start:
            raise ValueError(f"end ({end}) is before start ({start}).")
        count = min(12, int(end - start) + 1)
        picked = sorted({float(round(v)) for v in numpy.linspace(start, end, count)})
    if len(picked) > MAX_LIMIT:
        raise ValueError(f"{len(picked)} frames requested. Pick {MAX_LIMIT} or fewer.")
    return picked


def _constraint_source(
    node: hou.SopNode, constraints: str | None, requested: int | None, output: int
) -> tuple[hou.SopNode, int] | None:
    """제약 수를 읽을 (노드, 포트). 없으면 None.

    constraints 가 주어지면 그 SOP 의 requested 포트(생략 시 0)다 - dopnet 기반
    워크플로에서 쓰는 길이다(dopnet·dopimport 는 출력이 하나뿐이라 조각과 같은
    노드에서 제약을 못 꺼낸다). 없으면 path 노드 자신의 다른 출력에서 찾는다 -
    출력이 여럿인 SOP(예: subnet)용이다.
    """
    if constraints:
        cnode = _require_sop(constraints)
        port = 0 if requested is None else requested
        _port(cnode, port)
        return cnode, port
    if requested is not None:
        _port(node, requested)
        return node, requested
    for index, label in enumerate(node.outputLabels()):
        if index != output and "constraint" in label.lower():
            return node, index
    return None


def _groups(geo: hou.Geometry, attrib: str) -> dict[str, str]:
    """조각 이름 → 그룹 값(문자열 어트리뷰트). 프림에 있으면 프림, 없으면 점에서 읽는다."""
    try:
        if geo.findPrimAttrib(attrib) is not None and geo.findPrimAttrib("name") is not None:
            return dict(zip(geo.primStringAttribValues("name"), geo.primStringAttribValues(attrib)))
        if geo.findPrimAttrib(attrib) is not None and geo.countPrimType(hou.primType.PackedPrim):
            return dict(zip(_names(geo), geo.primStringAttribValues(attrib)))
        if geo.findPointAttrib(attrib) is not None and geo.findPointAttrib("name") is not None:
            return dict(zip(geo.pointStringAttribValues("name"), geo.pointStringAttribValues(attrib)))
    except hou.OperationFailed as exc:
        raise ValueError(f"The group_by attribute {attrib!r} must be a string: {exc}") from exc
    raise ValueError(
        f"Output 0 has no per-piece string attribute {attrib!r}. Add s@{attrib} where the "
        f"pieces are made, or leave group_by empty."
    )


def _lowest(pieces: Pieces) -> float | None:
    """조각 바닥의 가장 낮은 y. 점 출력이면 중심으로 본다."""
    if not len(pieces.centers):
        return None
    ys = pieces.centers[:, 1]
    if pieces.extents is not None:
        ys = ys - pieces.extents[:, 1] / 2
    return round(float(ys.min()), 3)


@tool()
def rbd_sim_report(
    path: str,
    frames: list[float] | None = None,
    start: float = 1,
    end: float = 24,
    exclude: str = "",
    quiet_until: float | None = None,
    constraints: str | None = None,
    constraints_output: int | None = None,
    moved_threshold: float = 0.1,
    output: int = 0,
    group_by: str = "",
    limit: int = 10,
) -> dict[str, Any]:
    """Read an RBD simulation frame by frame: what moves and what breaks, and when.

    Takes the result of a Bullet RBD Solver DOP inside a dopnet, read back as a SOP (for the
    dopnet's own progress/divergence check use test_simulation (dop package)). Pieces may be
    packed prims, polygons grouped by name, or points with a name. The position of polygon
    pieces is the bbox center. The first sampled frame is the rest pose; per-piece
    displacement is measured against it, and with constraints given, broken constraints are
    counted. The user's current frame is not changed.

    For generic per-frame attribute statistics use geometry_over_time in base; use this tool
    for RBD-specific judgments (early collapse via quiet_until, first-step constraint
    collapse, pivot rest-pose correction for point outputs).

    dopnet and dopimport SOPs have a single output, so constraints must be fetched
    separately. Put one more DOP Import SOP next to the dopnet with Import Style=Fetch
    Geometry, Object Mask=the RBD object, Geometry Data Path=ConstraintGeometry (the data
    name on the Constraint Network DOP); it outputs the remaining constraint prims per frame.
    Pass that path as constraints.

    Ways to hunt the cause of a collapse:
    - Give quiet_until the impact frame; pieces that moved before it are listed with name
      and direction, turning "collapses before anything hits it" into numbers.
    - If constraints break heavily between the first two samples, it is reported as a
      start-impact problem. Then use rbd_piece_stats for slivers and unconstrained pieces
      and rbd_constraint_stats for the distribution by constraint kind.

    Args:
        path: SOP that outputs the simulated pieces, e.g. dopimport, or a SOP-level dopnet node
        frames: Frames to look at. Omit to split start..end into about 12.
        start: Start frame when frames is omitted.
        end: End frame when frames is omitted.
        exclude: Space-separated piece-name patterns to leave out of the statistics,
            e.g. "projectile". Excluded pieces still show their positions.
        quiet_until: Pieces must stay still up to this frame (usually just before impact).
        constraints: SOP that outputs the constraint geometry per frame, e.g. a dopimport with
            Geometry Data Path=ConstraintGeometry. If omitted, looks for another output of the
            path node whose label contains Constraint; if none, constraints are not counted.
        constraints_output: Output number to read constraints from. With constraints given,
            the port of that node (default 0); otherwise a port of the path node.
        moved_threshold: Pieces displaced more than this count as moved (m).
        output: Output number to read pieces from. dopimport/dopnet have only 0. One point per
            piece is fastest: set DOP Import to Import Style=Create Points to Represent
            Objects and pass that as path.
        group_by: Name of a per-piece string attribute. If given, moved counts are split by
            its value each frame (read from output 0), e.g. "part" to tell whether only the
            roof falls or the walls get pushed too.
        limit: Number of pieces in the lists. Max 50.
    """
    limit = max(1, min(int(limit), MAX_LIMIT))
    node = _require_sop(path)
    picked = _sample_frames(frames, start, end)
    csource = _constraint_source(node, constraints, constraints_output, output)
    skip = _patterns(exclude)

    rest: dict[str, numpy.ndarray] = {}
    rest_frame_used = picked[0]
    tracked_names: list[str] = []
    excluded_names: list[str] = []
    rows: list[dict[str, Any]] = []
    first_constraints: int | None = None
    quiet_movers: list[dict[str, Any]] = []
    last_disp: dict[str, numpy.ndarray] = {}
    groups = _groups(_geometry(node, 0, picked[0]), group_by) if group_by else {}

    for frame in picked:
        began = time.perf_counter()
        geo = _geometry(node, output, frame)
        elapsed = time.perf_counter() - began
        pieces = _pieces(geo, path)
        names = pieces.names
        pos = pieces.centers
        index = {name: i for i, name in enumerate(names)}

        if not rest:
            rest_pos = pos
            rest_frame_used = frame
            if pieces.kind == "points":
                # 조각별 점 출력(DOP Import Points 스타일)의 P 는 pivot 이다. 시작 프레임에는 bbox 중심이고 첫
                # 스텝부터 질량 중심으로 옮겨져, 가만히 있는 조각도 수 m 튄 것처럼 보인다
                # (실측: v 가 0.005 인데 P 가 2m 이동). 다음 프레임을 기준 자세로 삼는다.
                rest_frame_used = frame + 1
                rest_pieces = _pieces(_geometry(node, output, rest_frame_used), path)
                rest_index = {name: i for i, name in enumerate(rest_pieces.names)}
                rest_pos = numpy.array([
                    rest_pieces.centers[rest_index[n]] if n in rest_index else pos[i]
                    for n, i in index.items()
                ])
            for name, i in index.items():
                rest[name] = rest_pos[i].copy()
            tracked_names = [n for n in names if not _matches(n, skip)]
            excluded_names = [n for n in names if _matches(n, skip)]
            disp_source = rest_pos
        else:
            disp_source = pos

        present = [n for n in tracked_names if n in index]
        disp_vec = numpy.array([disp_source[index[n]] - rest[n] for n in present]) if present else numpy.zeros((0, 3))
        disp = numpy.linalg.norm(disp_vec, axis=1) if present else numpy.zeros(0)

        row: dict[str, Any] = {
            "frame": frame,
            "cook_s": round(elapsed, 2),
            "bodies": len(names),
            "moved": int((disp > moved_threshold).sum()),
            "moved_1m": int((disp > 1.0).sum()),
            "max_disp_m": round(float(disp.max()), 3) if disp.size else 0.0,
            "lowest_y": _lowest(pieces),
        }
        if groups:
            by_group: dict[str, dict[str, Any]] = {}
            sums: dict[str, numpy.ndarray] = {}
            for k, n in enumerate(present):
                key = groups.get(n, "?")
                entry = by_group.setdefault(key, {"count": 0, "moved": 0, "moved_1m": 0, "max_disp_m": 0.0})
                entry["count"] += 1
                entry["moved"] += int(disp[k] > moved_threshold)
                entry["moved_1m"] += int(disp[k] > 1.0)
                entry["max_disp_m"] = max(entry["max_disp_m"], round(float(disp[k]), 3))
                sums[key] = sums.get(key, numpy.zeros(3)) + disp_vec[k]
            for key, entry in by_group.items():
                # 평균 이동이 크고 고르면 부서진 게 아니라 통째로 밀린 것이다(벽돌 성 실측:
                # 본관 전체가 +x 로 1.2m 밀렸는데 moved_1m 만 보면 붕괴처럼 보였다).
                entry["mean_disp"] = [round(float(v), 2) for v in sums[key] / entry["count"]]
            row["by_group"] = by_group
        if csource is not None:
            count = _geometry(csource[0], csource[1], frame).intrinsicValue("primitivecount")
            if first_constraints is None:
                first_constraints = count
            row["constraints"] = count
            row["broken"] = first_constraints - count
        if excluded_names:
            row["excluded_positions"] = {
                n: [round(float(v), 2) for v in pos[index[n]]] for n in excluded_names if n in index
            }
        rows.append(row)

        last_disp = {n: disp_vec[k] for k, n in enumerate(present)}
        if quiet_until is not None and frame <= quiet_until:
            order = numpy.argsort(-disp)
            quiet_movers = [
                {"name": present[k], "disp_m": round(float(disp[k]), 3),
                 "direction": [round(float(v), 2) for v in disp_vec[k]],
                 "rest": [round(float(v), 2) for v in rest[present[k]]],
                 **({"group": groups.get(present[k], "?")} if groups else {})}
                for k in order[:limit] if disp[k] > moved_threshold
            ]

    result: dict[str, Any] = {
        "path": node.path(),
        "rest_frame": rest_frame_used,
        "constraints_path": csource[0].path() if csource else None,
        "constraint_output": csource[1] if csource else None,
        "frames": rows,
    }

    warnings: list[str] = []
    if csource is not None and len(rows) > 1 and first_constraints:
        lost = first_constraints - rows[1]["constraints"]
        if lost / first_constraints > START_BREAK_WARN:
            span = (
                f"Between frames {rows[0]['frame']:g} and {rows[1]['frame']:g}, {lost} of "
                f"{first_constraints} constraints ({lost / first_constraints:.0%}) broke. "
            )
            if rows[1]["moved"]:
                warnings.append(
                    span + f"{rows[1]['moved']} pieces also moved. If nothing has hit yet, this is a "
                    f"start impact; check slivers and unconstrained pieces with rbd_piece_stats."
                )
            else:
                # 성 씬 실측: 강도 3e6 에서 32% 가 끊겼지만 이동은 0.036m 였다. 조각을
                # 지워도 끊김은 남으므로 파편 탓으로 안내하면 틀린 곳을 고치게 된다.
                warnings.append(
                    span + f"However, no piece moved more than {moved_threshold}m, so the shape is intact. "
                    f"This looks like first-step contact impact between touching pieces. If destruction "
                    f"after the impact is weak, fewer remaining constraints may be the cause; watch the broken trend too."
                )
    if quiet_until is not None:
        result["moved_before_quiet_until"] = quiet_movers
        if quiet_movers:
            warnings.append(
                f"{len(quiet_movers)} or more pieces that should stay still until frame {quiet_until:g} "
                f"moved more than {moved_threshold}m. Names and directions are in moved_before_quiet_until."
            )
    order = sorted(last_disp.items(), key=lambda item: -float(numpy.linalg.norm(item[1])))
    result["top_movers_last_frame"] = [
        {"name": n, "disp_m": round(float(numpy.linalg.norm(v)), 3),
         "direction": [round(float(x), 2) for x in v]}
        for n, v in order[:limit]
    ]
    result["warnings"] = warnings or ["No notable problems."]
    return result
