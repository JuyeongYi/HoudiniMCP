"""RBD 조각과 시뮬을 진단한다 - 무너지면 왜 무너졌는지 수치로 안다.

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
    """RBD 조각을 시뮬 전에 점검한다. 시작하자마자 떨어질 조각을 미리 찾는다.

    조각마다 **실제 부피**(bbox 가 아니다 - 얇은 판은 bbox 가 크다)와 추정 질량,
    얇기, 제약이 몇 개 걸렸는지를 재고, 이웃 조각 중심 사이 거리를 준다. 제약
    개수만 필요하면 여기 constraints 인자로 충분하다 - 제약 **종류**(glue/hard/
    soft)별 분포나 강도까지 보려면 rbd_constraint_stats 를 쓴다.

    다음을 잡는다.
    - 얇은 파편: 부피가 sliver_volume 보다 작은 조각. 무거운 이웃과 붙어 있으면
      시작 충격에 제약이 통째로 끊겨 떨어진다.
    - 제약이 하나도 없는 조각: 그냥 쌓여만 있다가 무너진다. 이웃 거리 p99 보다
      제약 검색 반경이 작으면 생긴다.
    - name 이 없거나 packed 와 일반 프림이 섞인 조각: 강체로 나뉘지 않는다.

    조각은 packed 프림이든 name 으로 묶인 폴리곤이든 된다.

    Args:
        path: 조각을 내는 SOP. 예: rbdmaterialfracture, voronoifracture, assemble
        constraints: 제약 지오메트리를 내는 SOP. 주면 조각마다 제약 수를 센다.
            예: connectadjacentpieces
        constraints_output: constraints 노드의 출력 번호. RBD Constraint
            Properties 는 1.
        density: 질량 추정에 쓸 밀도(kg/m³). 조각에 density 가 있으면 그것을 쓴다.
        sliver_volume: 이보다 부피가 작으면 얇은 파편으로 센다(m³).
        output: path 노드의 출력 번호.
        limit: 목록에 담을 조각 수. 최대 50.
    """
    if density <= 0:
        raise ValueError(f"density 는 0보다 커야 합니다: {density}")
    limit = max(1, min(int(limit), MAX_LIMIT))
    node = _require_sop(path)
    geo = _geometry(node, output)
    pieces = _pieces(geo, path)
    if pieces.extents is None:
        raise ValueError(
            f"{path} 의 {output}번 출력은 조각마다 점 하나뿐이라 부피를 잴 수 없습니다. "
            f"조각 모양이 든 출력(보통 0번 Geometry)을 주세요."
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
        type_label = "제약"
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
                    f"조각별 연결 수는 못 읽었습니다: {exc} connectadjacentpieces 의 "
                    f"출력처럼 point name 이 남아 있는 단계를 constraints 로 주세요."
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
                    f"{type_label} 가 하나도 없는 조각이 {len(unconstrained)}개입니다. 쌓여만 있다가 "
                    f"무너집니다. 제약 검색 반경을 이웃 거리 p99({result['nearest_neighbour_m']['p99']}m)"
                    f" 보다 크게 잡으세요. 종류별 분포는 rbd_constraint_stats('{cnode.path()}', "
                    f"output={constraints_output}) 로 보세요."
                )
    if slivers.size:
        hints.append(
            f"부피 {sliver_volume}m³ 미만인 얇은 파편이 {slivers.size}개입니다. 시작 충격에 "
            f"제약이 통째로 끊겨 떨어지기 쉽습니다. 부피로 골라 지우거나 이웃에 합치세요."
        )
    if not hints:
        hints.append("조각 구성에서 눈에 띄는 문제는 없습니다.")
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
            raise ValueError(f"end({end}) 가 start({start}) 보다 앞섭니다.")
        count = min(12, int(end - start) + 1)
        picked = sorted({float(round(v)) for v in numpy.linspace(start, end, count)})
    if len(picked) > MAX_LIMIT:
        raise ValueError(f"프레임이 {len(picked)}개입니다. {MAX_LIMIT}개 이하로 고르세요.")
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
        raise ValueError(f"group_by 어트리뷰트 {attrib!r} 는 문자열이어야 합니다: {exc}") from exc
    raise ValueError(
        f"0번 출력에 조각별 {attrib!r} 문자열 어트리뷰트가 없습니다. 조각을 만든 곳에서 "
        f"s@{attrib} 를 붙이거나 group_by 를 비우세요."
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
    """RBD 시뮬을 프레임별로 읽어 무엇이 언제 움직이고 끊겼는지 돌려준다.

    dopnet 안의 Bullet RBD Solver DOP 이 낸 결과를 SOP 으로 읽어 온 것을 받는다
    (dopnet 자체의 진행·발산 확인은 houdini_mcp_dop 의 test_simulation). 조각은
    packed 프림, name 으로 묶인 폴리곤, name 이 붙은 점 어느 것이든 된다. 폴리곤
    조각의 위치는 bbox 중심이다. 첫 표본 프레임을 기준 자세로 삼아 조각마다 이동
    거리를 재고, constraints 를 주면 끊긴 제약 수를 센다. 사용자의 현재 프레임은
    바꾸지 않는다.

    범용 프레임별 어트리뷰트 통계는 base 의 geometry_over_time 을, RBD 특화 판단
    (quiet_until 조기 붕괴, 첫 스텝 제약 붕괴, 점 출력 pivot 기준 자세 보정)은 이
    툴을 쓴다.

    dopnet·dopimport SOP 은 출력이 하나뿐이라 제약은 따로 가져와야 한다. dopnet
    옆에 DOP Import SOP 을 하나 더 두고 Import Style=Fetch Geometry, Object
    Mask=RBD 오브젝트, Geometry Data Path=ConstraintGeometry(Constraint Network
    DOP 의 데이터 이름)로 두면 프레임마다 남은 제약 프림이 나온다 - 그 경로를
    constraints 에 준다.

    무너지는 원인을 찾을 때 이렇게 쓴다.
    - quiet_until 에 충돌 프레임을 주면, 그 전에 움직인 조각을 이름·이동 방향과
      함께 알려 준다. "부딪히기 전부터 무너진다" 를 수치로 잡는다.
    - 첫 두 표본 사이에 제약이 크게 끊기면 시작 충격 문제로 알린다. 그때는
      rbd_piece_stats 로 얇은 파편과 제약 없는 조각을, rbd_constraint_stats 로
      제약 종류별 분포를 본다.

    Args:
        path: 시뮬 결과 조각을 내는 SOP. 예: dopimport, SOP 레벨 dopnet 노드
        frames: 볼 프레임들. 생략하면 start~end 를 12개쯤으로 나눈다.
        start: frames 를 생략했을 때 시작 프레임.
        end: frames 를 생략했을 때 끝 프레임.
        exclude: 통계에서 뺄 조각 이름 패턴. 공백으로 여러 개. 예: "projectile".
            빠진 조각은 위치만 따로 보여 준다.
        quiet_until: 이 프레임까지는 조각이 가만히 있어야 한다(보통 충돌 직전).
        constraints: 제약 지오메트리를 프레임별로 내는 SOP. 예: Geometry Data Path
            =ConstraintGeometry 로 둔 dopimport. 생략하면 path 노드의 다른 출력 중
            라벨에 Constraint 가 든 것을 찾고, 없으면 제약은 세지 않는다.
        constraints_output: 제약을 읽을 출력 번호. constraints 를 주면 그 노드의
            포트(생략 시 0), 아니면 path 노드의 포트다.
        moved_threshold: 이보다 많이 움직이면 "움직였다" 로 센다(m).
        output: 조각을 읽을 출력 번호. dopimport·dopnet 은 0 뿐이다. 조각마다 점
            하나만 보면 가장 빠르다 - DOP Import 를 Import Style=Create Points to
            Represent Objects 로 두고 그 경로를 path 로 준다.
        group_by: 조각별 문자열 어트리뷰트 이름. 주면 프레임마다 그 값별로 움직인 수를
            나눠 준다(0번 출력에서 읽는다). 예: "part" - 지붕만 떨어지는지 벽도
            밀리는지 가른다.
        limit: 목록에 담을 조각 수. 최대 50.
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
                f"프레임 {rows[0]['frame']:g} → {rows[1]['frame']:g} 사이에 제약 "
                f"{first_constraints}개 중 {lost}개({lost / first_constraints:.0%})가 끊겼습니다. "
            )
            if rows[1]["moved"]:
                warnings.append(
                    span + f"조각 {rows[1]['moved']}개도 움직였습니다. 아무것도 부딪히기 전이라면 "
                    f"시작 충격입니다 - rbd_piece_stats 로 얇은 파편과 제약 없는 조각을 보세요."
                )
            else:
                # 성 씬 실측: 강도 3e6 에서 32% 가 끊겼지만 이동은 0.036m 였다. 조각을
                # 지워도 끊김은 남으므로 파편 탓으로 안내하면 틀린 곳을 고치게 된다.
                warnings.append(
                    span + f"다만 {moved_threshold}m 넘게 움직인 조각은 없어 형태는 그대로입니다. "
                    f"맞붙은 조각의 첫 스텝 접촉 충격으로 보입니다. 충돌 뒤 파괴가 약하다면 "
                    f"남은 제약이 적어진 탓일 수 있으니 broken 추이를 함께 보세요."
                )
    if quiet_until is not None:
        result["moved_before_quiet_until"] = quiet_movers
        if quiet_movers:
            warnings.append(
                f"프레임 {quiet_until:g} 까지 가만히 있어야 할 조각 중 {len(quiet_movers)}개 이상이 "
                f"{moved_threshold}m 넘게 움직였습니다. moved_before_quiet_until 에 이름과 방향이 있습니다."
            )
    order = sorted(last_disp.items(), key=lambda item: -float(numpy.linalg.norm(item[1])))
    result["top_movers_last_frame"] = [
        {"name": n, "disp_m": round(float(numpy.linalg.norm(v)), 3),
         "direction": [round(float(x), 2) for x in v]}
        for n, v in order[:limit]
    ]
    result["warnings"] = warnings or ["눈에 띄는 문제는 없습니다."]
    return result
