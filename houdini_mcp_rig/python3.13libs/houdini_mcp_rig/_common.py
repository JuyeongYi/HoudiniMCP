"""Shared helpers for the whole pack (no tools here).

다섯 가지를 모아 뒀다. 이 팩은 다른 툴 팩을 import 하지 않으므로(팩 독립) 필요한
헬퍼는 전부 여기와 `_output.py` 에 있다.

1. **노드 해석과 조립** — SOP 경로를 받아 지오메트리를 꺼내고, 입력 옆에 노드를
   만들어 잇는다(`build`).
2. **스켈레톤 읽기** — KineFX 스켈레톤은 특수 자료구조가 아니라 **점과
   폴리라인**이다. `read_skeleton` 이 이름·부모·월드 위치·회전행렬을 numpy 배열로
   한 번에 꺼낸다.
3. **캡처 웨이트 읽기** — `boneCapture` 는 인덱스 페어 어트리뷰트다. 레이아웃은
   실측으로 확인했다(아래 `read_capture` 주석). 점 10만 개를 numpy 로 한 번에
   받는다. `weight_summary` 가 합·영향 수 분포를 낸다.
4. **부모 인덱스 유도** — `parent_idx` 가 없는 스켈레톤(FBX 로 들여온 것 등)은
   폴리라인에서 부모를 찾는다. 조인트 수만큼만 도는 작은 파이썬 루프다
   (`_derive_parents` 주석 참고).
5. **클립 정보** — `clipinfo` detail 딕셔너리를 씬 프레임으로 푼다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import difflib
from dataclasses import dataclass
from typing import Any, Sequence

import hou
import numpy

BONE_CAPTURE = "boneCapture"
"""스킨 웨이트가 들어 있는 점 어트리뷰트 이름. Houdini 전역 규약이다."""

CAPTURE_PATH_PROP = "pCaptPath"
CAPTURE_DATA_PROP = "pCaptData"
"""인덱스 페어 테이블의 프로퍼티 이름. 각각 조인트 이름과 역 바인드 행렬이다."""

TRANSFORM_ATTRIB = "transform"
"""조인트의 월드 회전/스케일. matrix3(9개 float) 이다. 위치는 P 가 갖는다."""

PARENT_ATTRIB = "parent_idx"
"""rigdoctor 가 켜 주는 부모 점 번호. 없으면 폴리라인에서 유도한다."""

NAME_ATTRIB = "name"
"""조인트 이름. 이것이 없으면 스켈레톤으로 볼 수 없다."""

WEIGHT_TOLERANCE = 1e-4
"""웨이트 합이 1 에서 이만큼 벗어나면 문제로 본다. float32 누적 오차보다는 크게."""


# --------------------------------------------------------------------------
# 노드 해석과 조립
# --------------------------------------------------------------------------


def require_sop(path: str) -> hou.SopNode:
    """SOP 노드를 얻는다. 아니면 무엇을 주면 되는지 알려 주고 실패한다."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check the parent network with list_children first."
        )
    if not isinstance(node, hou.SopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a SOP. "
            f"Pass a SOP path, e.g. /obj/character/skeleton"
        )
    return node


def geometry_of(node: hou.SopNode) -> hou.Geometry:
    """SOP 을 쿡해서 지오메트리를 꺼낸다. 쿡 실패는 노드 에러를 그대로 전한다."""
    try:
        node.cook()
    except hou.Error as exc:
        detail = " ".join(node.errors()) or str(exc)
        raise ValueError(
            f"{node.path()} ({node.type().name()}) failed to cook: {detail} "
            f"Fix its parameters and input connections, then call again."
        ) from exc

    geo = node.geometry()
    if geo is None:
        raise ValueError(
            f"Could not read geometry from {node.path()}. "
            f"Check that its inputs are connected."
        )
    return geo


def geometry_at(path: str) -> tuple[hou.SopNode, hou.Geometry]:
    """경로 하나로 노드와 지오메트리를 함께 얻는다."""
    node = require_sop(path)
    return node, geometry_of(node)


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. State why this node exists, specifically, e.g. "
            "'Capture tube skin to 3 joints, 2 influences'."
        )


def set_comment(node: hou.Node, comment: str) -> None:
    """코멘트를 달고 네트워크 뷰에 보이게 한다."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def set_parms(node: hou.Node, parms: dict[str, Any]) -> None:
    """값이 None 인 것은 건너뛴다. 벡터는 parmTuple 로 건다."""
    for name, value in parms.items():
        if value is None:
            continue
        parm = node.parm(name)
        if parm is not None:
            parm.set(value)
            continue
        tuple_parm = node.parmTuple(name)
        if tuple_parm is None:
            raise ValueError(
                f"{node.type().name()} has no parameter {name!r}. "
                f"{_parm_hint(node, name)}"
            )
        tuple_parm.set(tuple(value))


def _parm_hint(node: hou.Node, name: str) -> str:
    """틀린 파라미터 이름에 붙일 후보. 한 번 더 조회하지 않아도 고칠 수 있게 한다."""
    names = sorted({p.name() for p in node.parms()} | {t.name() for t in node.parmTuples()})
    close = difflib.get_close_matches(name, names, n=5, cutoff=0.5)
    if close:
        return f"Similar names: {', '.join(close)}."
    return f"Some existing names: {', '.join(names[:12])}. See list_parms for all."


def build(
    source: hou.SopNode,
    node_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, Any] | None = None,
    extra_inputs: Sequence[hou.SopNode | None | tuple[hou.SopNode, int]] = (),
    source_output: int = 0,
    display: bool = False,
) -> hou.SopNode:
    """입력 SOP 옆에 노드를 만들어 잇는다.

    코멘트를 달고 네트워크 뷰에 보이게 한다. 디스플레이/렌더 플래그는 display=True
    일 때만 새 노드로 옮긴다 - 기본은 지금 보이는 노드를 그대로 둔다.

    출력이 여럿인 노드(fbxcharacterimport, rigmatchpose 등)는 `source_output` 과
    `extra_inputs` 의 `(노드, 출력 번호)` 로 어느 출력을 이을지 고른다.
    """
    require_comment(comment)

    parent = source.parent()
    try:
        node = parent.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} node in {parent.path()}. "
            f"Check with node_type_info that the type is valid in that network. ({exc})"
        ) from exc

    node.setInput(0, source, source_output)
    for index, extra in enumerate(extra_inputs, start=1):
        if extra is None:
            continue
        if isinstance(extra, tuple):
            node.setInput(index, extra[0], extra[1])
        else:
            node.setInput(index, extra)

    set_comment(node, comment)
    if parms:
        set_parms(node, parms)

    try:
        node.moveToGoodPosition()
    except hou.Error:
        # 배치는 결과에 영향이 없다. 실패해도 툴을 실패시키지 않는다.
        pass
    if display:
        node.setDisplayFlag(True)
        node.setRenderFlag(True)
    return node


def same_parent_hint(first: hou.Node, second: hou.Node) -> None:
    """두 노드가 같은 네트워크에 있는지 확인한다.

    Houdini 는 네트워크를 가로질러 입력을 잇지 못한다. 그대로 두면 `setInput` 이
    조용히 실패하고 노드가 입력 없이 쿡돼 엉뚱한 에러가 나므로, 여기서 막는다.

    HOM 은 같은 노드에도 매번 새 래퍼 객체를 주기 때문에 `is` 나 `==` 가 아니라
    경로로 비교한다.
    """
    if first.parent().path() != second.parent().path():
        raise ValueError(
            f"{first.path()} and {second.path()} are in different networks "
            f"({first.parent().path()} vs {second.parent().path()}). "
            f"Houdini cannot wire inputs across networks. Move them into the same geo "
            f"node or pull one in with an object_merge, then call again."
        )


def bbox_dict(bbox: hou.BoundingBox) -> dict[str, list[float]]:
    """바운딩 박스를 JSON 으로 낼 수 있는 모양으로."""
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


def node_brief(node: hou.SopNode) -> dict[str, Any]:
    """만든 노드를 가리키는 최소 정보. 코멘트를 반드시 포함한다."""
    return {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "warnings": list(node.warnings()),
    }


# --------------------------------------------------------------------------
# 벌크 어트리뷰트 읽기
# --------------------------------------------------------------------------


def point_floats(geo: hou.Geometry, name: str, size: int) -> numpy.ndarray:
    """점 float 어트리뷰트를 (점 수, size) numpy 배열로.

    `*AsString` 으로 바이트를 통째로 받아 `numpy.frombuffer` 로 꽂는다. 파이썬
    점 루프를 돌지 않는다(README 제3원칙).
    """
    raw = geo.pointFloatAttribValuesAsString(name, hou.numericData.Float32)
    array = numpy.frombuffer(raw, dtype=numpy.float32)
    return array.reshape(-1, size) if size > 1 else array.reshape(-1)


def point_ints(geo: hou.Geometry, name: str) -> numpy.ndarray:
    """점 int 어트리뷰트를 numpy 배열로."""
    raw = geo.pointIntAttribValuesAsString(name, hou.numericData.Int32)
    return numpy.frombuffer(raw, dtype=numpy.int32)


# --------------------------------------------------------------------------
# 스켈레톤
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Skeleton:
    """스켈레톤 지오메트리를 numpy 로 읽어 둔 것.

    KineFX 스켈레톤의 실제 스키마는 이렇다(실측):

        P             점 위치 = 조인트의 월드 위치
        name          조인트 이름 (string)
        transform     월드 회전/스케일 matrix3 (float 9개)
        parent_idx    부모 점 번호. rigdoctor 가 켜 줬을 때만 있다
        폴리라인 프림  부모 -> 자식 순서로 점을 잇는다
    """

    names: list[str]
    parents: numpy.ndarray  # (n,) int32, 루트는 -1
    positions: numpy.ndarray  # (n, 3) float32
    transforms: numpy.ndarray | None  # (n, 3, 3) float32
    parent_source: str

    @property
    def count(self) -> int:
        return len(self.names)

    def roots(self) -> list[int]:
        return [int(i) for i in numpy.flatnonzero(self.parents < 0)]

    def children(self) -> list[list[int]]:
        """부모별 자식 목록. 부모 배열 한 번 훑기로 만든다."""
        out: list[list[int]] = [[] for _ in range(self.count)]
        for child, parent in enumerate(self.parents.tolist()):
            if 0 <= parent < self.count:
                out[parent].append(child)
        return out

    def depths(self) -> numpy.ndarray:
        """루트부터의 깊이. 사이클에 걸린 조인트는 -1 로 남는다."""
        depth = numpy.full(self.count, -1, dtype=numpy.int32)
        children = self.children()
        stack = [(root, 0) for root in self.roots()]
        while stack:
            index, level = stack.pop()
            if depth[index] >= 0:
                continue
            depth[index] = level
            stack.extend((child, level + 1) for child in children[index])
        return depth

    def index_of(self, name: str) -> int:
        """이름으로 조인트 번호를 찾는다. 없으면 비슷한 이름을 알려 준다."""
        try:
            return self.names.index(name)
        except ValueError:
            pass
        lowered = name.lower()
        close = [n for n in self.names if lowered in n.lower()][:8]
        hint = ", ".join(close) if close else ", ".join(self.names[:10])
        raise ValueError(
            f"No joint {name!r}. Check names with list_joints. "
            f"Similar names: {hint}"
        )

    def descendants(self, index: int, inclusive: bool = True) -> list[int]:
        """자기 자신과 모든 자손. 포즈를 걸 때 함께 움직여야 하는 점들이다."""
        children = self.children()
        out: list[int] = []
        stack = [index]
        seen = set()
        while stack:
            current = stack.pop()
            if current in seen:
                continue
            seen.add(current)
            out.append(current)
            stack.extend(children[current])
        if not inclusive:
            out = [i for i in out if i != index]
        return sorted(out)

    def chain_to_root(self, index: int) -> list[str]:
        """루트에서 이 조인트까지의 이름 경로. 사이클이면 거기서 멈춘다."""
        path: list[int] = []
        seen: set[int] = set()
        current = index
        while 0 <= current < self.count and current not in seen:
            seen.add(current)
            path.append(current)
            current = int(self.parents[current])
        return [self.names[i] for i in reversed(path)]


def read_skeleton(geo: hou.Geometry, path: str = "") -> Skeleton:
    """스켈레톤 지오메트리를 numpy 배열로 읽는다.

    `name` 점 어트리뷰트가 없으면 스켈레톤이 아니다. 그 경우 무엇을 주면 되는지
    알려 주고 실패한다.
    """
    if geo.findPointAttrib(NAME_ATTRIB) is None:
        existing = ", ".join(a.name() for a in geo.pointAttribs()) or "(none)"
        raise ValueError(
            f"{path or 'This geometry'} is not a skeleton: it has no point attribute "
            f"{NAME_ATTRIB!r} holding joint names. Point attributes present: {existing}. "
            f"Build one with create_skeleton or pass a node downstream of kinefx::rigdoctor."
        )

    names = list(geo.pointStringAttribValues(NAME_ATTRIB))
    positions = point_floats(geo, "P", 3)

    if geo.findPointAttrib(PARENT_ATTRIB) is not None:
        parents = point_ints(geo, PARENT_ATTRIB).astype(numpy.int32)
        source = PARENT_ATTRIB
    else:
        parents = _derive_parents(geo)
        source = "polyline prims"

    transforms = None
    attrib = geo.findPointAttrib(TRANSFORM_ATTRIB)
    if attrib is not None and attrib.size() == 9:
        transforms = point_floats(geo, TRANSFORM_ATTRIB, 9).reshape(-1, 3, 3)

    return Skeleton(
        names=names,
        parents=parents,
        positions=positions,
        transforms=transforms,
        parent_source=source,
    )


def _derive_parents(geo: hou.Geometry) -> numpy.ndarray:
    """폴리라인에서 부모 점 번호를 유도한다. 한 폴리라인 안에서 바로 앞 점이 부모다.

    여기만 파이썬 프림 루프를 돈다. 벌크 경로가 없어서다 — 지오메트리 인트린식에
    정점-점 대응을 통째로 주는 것이 없고(실측), attribwrangle 은 서브넷이라
    verb 가 없다(`nodeVerb("attribwrangle")` 이 None 이다).

    그래도 문제가 되지 않는 이유는 **스켈레톤이 작기 때문**이다. 본 수는 조인트
    수와 같아서 많아야 수백이다. 이 팩에서 실제로 커지는 데이터는 스킨 웨이트
    (점 10만 개 x 영향 수)이고, 그쪽은 `read_capture` 가 전부 numpy 로 읽는다.

    `parent_idx` 가 있는 스켈레톤(kinefx::rigdoctor 를 거친 것)은 이 경로로 아예
    오지 않는다.
    """
    count = geo.pointCount()
    parents = numpy.full(count, -1, dtype=numpy.int32)
    if count == 0:
        return parents
    for prim in geo.prims():
        points = prim.points()
        for slot in range(1, len(points)):
            parents[points[slot].number()] = points[slot - 1].number()
    return parents


def skeleton_at(path: str) -> tuple[hou.SopNode, hou.Geometry, Skeleton]:
    """경로 하나로 노드·지오메트리·스켈레톤을 함께 얻는다."""
    node, geo = geometry_at(path)
    return node, geo, read_skeleton(geo, path)


# --------------------------------------------------------------------------
# 캡처 웨이트
# --------------------------------------------------------------------------


@dataclass(frozen=True)
class Capture:
    """`boneCapture` 를 numpy 로 읽어 둔 것.

    레이아웃은 실측으로 확인했다. `boneCapture` 는 **Index Pair** 자격을 가진
    float 점 어트리뷰트이고, 크기는 `2 * 최대영향수` 다. 값은

        [조인트번호0, 웨이트0, 조인트번호1, 웨이트1, ...]

    처럼 **끼워 넣기(interleave)** 돼 있다. 쓰이지 않는 슬롯의 조인트 번호는
    -1 이다.

    조인트 번호가 가리키는 이름은 어트리뷰트에 딸린 인덱스 페어 테이블
    (`hou.Attrib.indexPairPropertyTables`)의 `pCaptPath` 에 있다. 같은 테이블의
    `pCaptData` 는 float 20개인데, 앞 16개가 그 조인트의 **역 바인드 월드 행렬**
    (행 우선, 이동 성분이 3행)이다. 뒤 4개는 테이퍼/캡 값으로 스키닝에 쓰이지
    않는다.
    """

    joints: list[str]
    bind_inverse: numpy.ndarray  # (m, 4, 4) float64
    indices: numpy.ndarray  # (n, k) int32, 빈 슬롯은 -1
    weights: numpy.ndarray  # (n, k) float32

    @property
    def point_count(self) -> int:
        return int(self.indices.shape[0])

    @property
    def max_influences(self) -> int:
        return int(self.indices.shape[1])

    def bind_positions(self) -> numpy.ndarray:
        """각 조인트의 바인드 포즈 월드 위치. 역 바인드 행렬을 뒤집어 얻는다."""
        if not len(self.joints):
            return numpy.zeros((0, 3))
        out = numpy.zeros((len(self.joints), 3))
        for i, matrix in enumerate(self.bind_inverse):
            try:
                out[i] = numpy.linalg.inv(matrix)[3, :3]
            except numpy.linalg.LinAlgError:
                # 특이 행렬이면 바인드 위치를 알 수 없다. validate_rig 가 잡는다.
                out[i] = numpy.nan
        return out


def read_capture(geo: hou.Geometry, path: str = "") -> Capture:
    """스킨 지오메트리에서 캡처 웨이트를 numpy 로 읽는다."""
    attrib = geo.findPointAttrib(BONE_CAPTURE)
    if attrib is None:
        existing = ", ".join(a.name() for a in geo.pointAttribs()) or "(none)"
        raise ValueError(
            f"{path or 'This geometry'} has no skin weights ({BONE_CAPTURE}). "
            f"Point attributes present: {existing}. Bind it to a skeleton with "
            f"capture_skin first."
        )
    if attrib.size() % 2:
        raise ValueError(
            f"{BONE_CAPTURE} has size {attrib.size()}, which cannot be split into "
            f"index/weight pairs. The attribute is corrupt; recapture with capture_skin."
        )

    raw = point_floats(geo, BONE_CAPTURE, attrib.size())
    pairs = raw.reshape(geo.pointCount(), -1, 2)
    indices = pairs[:, :, 0].astype(numpy.int32)
    weights = numpy.ascontiguousarray(pairs[:, :, 1])

    joints: list[str] = []
    bind: list[numpy.ndarray] = []
    tables = attrib.indexPairPropertyTables()
    if tables:
        table = tables[0]
        for i in range(table.numIndices()):
            joints.append(table.stringPropertyValueAtIndex(CAPTURE_PATH_PROP, i))
            try:
                data = table.floatListPropertyValueAtIndex(CAPTURE_DATA_PROP, i)
            except hou.OperationFailed:
                data = ()
            if len(data) >= 16:
                bind.append(numpy.array(data[:16], dtype=numpy.float64).reshape(4, 4))
            else:
                bind.append(numpy.eye(4))

    bind_inverse = (
        numpy.stack(bind) if bind else numpy.zeros((0, 4, 4), dtype=numpy.float64)
    )
    return Capture(
        joints=joints, bind_inverse=bind_inverse, indices=indices, weights=weights
    )


def capture_at(path: str) -> tuple[hou.SopNode, hou.Geometry, Capture]:
    """경로 하나로 노드·지오메트리·캡처를 함께 얻는다."""
    node, geo = geometry_at(path)
    return node, geo, read_capture(geo, path)


def effective_weights(capture: Capture) -> numpy.ndarray:
    """빈 슬롯(조인트 번호 -1)을 0 으로 지운 웨이트 배열."""
    return numpy.where(capture.indices >= 0, capture.weights, 0.0)


def sample_indices(count: int, limit: int) -> list[int]:
    """개수가 많으면 고르게 솎아 낸다. 원본을 그대로 돌려주지 않는다."""
    if count <= limit:
        return list(range(count))
    return [int(i) for i in numpy.linspace(0, count - 1, limit).round().astype(int)]


def weight_summary(capture: Capture) -> dict[str, Any]:
    """합·영향 수 분포. capture_skin·weight_stats·fix_weights·import_character 가 같이 쓴다."""
    weights = effective_weights(capture)
    if not capture.point_count:
        return {"points": 0}

    totals = weights.sum(axis=1)
    influences = (weights > 0).sum(axis=1)
    off = numpy.abs(totals - 1.0) > WEIGHT_TOLERANCE
    counts = numpy.bincount(influences, minlength=capture.max_influences + 1)

    return {
        "points": capture.point_count,
        "sum": {
            "min": float(totals.min()),
            "max": float(totals.max()),
            "mean": float(totals.mean()),
            "not_one": int(off.sum()),
            "tolerance": WEIGHT_TOLERANCE,
        },
        "influences_per_point": {
            "min": int(influences.min()),
            "max": int(influences.max()),
            "mean": float(influences.mean()),
            "histogram": {str(i): int(c) for i, c in enumerate(counts) if c},
        },
        "unweighted_points": int((totals <= 0).sum()),
        "negative_weights": int((weights < 0).sum()),
    }


# --------------------------------------------------------------------------
# 클립 정보
# --------------------------------------------------------------------------

CLIPINFO_ATTRIB = "clipinfo"
"""KineFX 가 애니메이션 범위를 적어 두는 detail 딕셔너리 어트리뷰트.

실측(22.0.368): `{'name': ..., 'range': Vector2(시작초, 끝초), 'rate': 24.0,
'source_range': ..., 'source_rate': 30.0}`. range 는 **초 단위 씬 시간**이다.
FBX 캐릭터 임포트의 Animated Pose 와 MotionClip 이 이것을 단다.
"""


def clip_info(geo: hou.Geometry | None) -> dict[str, Any] | None:
    """clipinfo 를 씬 프레임으로 풀어 준다. 없으면 None.

    프레임은 `시간 * 씬 fps + 1` 이다(Houdini 의 시간-프레임 규약).
    """
    if geo is None or geo.findGlobalAttrib(CLIPINFO_ATTRIB) is None:
        return None
    raw = geo.attribValue(CLIPINFO_ATTRIB)
    if not isinstance(raw, dict):
        return None
    fps = hou.fps()
    out: dict[str, Any] = {
        "name": str(raw.get("name", "")),
        "rate": float(raw.get("rate", fps)),
    }
    span = raw.get("range")
    if span is not None and len(span) >= 2:
        start_time, end_time = float(span[0]), float(span[1])
        out["time_range"] = [start_time, end_time]
        out["frame_range"] = [
            round(start_time * fps + 1.0, 4),
            round(end_time * fps + 1.0, 4),
        ]
        out["animated"] = end_time > start_time
    source_rate = raw.get("source_rate")
    if source_rate is not None:
        out["source_rate"] = float(source_rate)
    return out


def orthonormal(matrices: numpy.ndarray) -> numpy.ndarray:
    """(n, 3, 3) 회전행렬에서 스케일을 걷어 낸다. 행마다 길이를 1로 맞춘다.

    KineFX `transform` 은 회전에 스케일이 섞여 있을 수 있다(FBX 단위 변환 등).
    각도를 잴 때는 순수 회전만 본다.
    """
    matrices = matrices.astype(numpy.float64)
    lengths = numpy.linalg.norm(matrices, axis=2, keepdims=True)
    lengths[lengths < 1e-12] = 1.0
    return matrices / lengths


def rotation_angles(first: numpy.ndarray, second: numpy.ndarray) -> numpy.ndarray:
    """두 (n, 3, 3) 회전 묶음 사이의 각도(도). R1 * R2^T 의 트레이스로 낸다."""
    delta = first @ numpy.transpose(second, (0, 2, 1))
    trace = numpy.clip((numpy.trace(delta, axis1=1, axis2=2) - 1.0) / 2.0, -1.0, 1.0)
    return numpy.degrees(numpy.arccos(trace))
