"""Shared helpers for the groom pack (no tools here).

세 가지를 모아 뒀다.

1. **노드 해석** — SOP 경로를 받아 쿡하고 지오메트리를 꺼낸다.
2. **VEX 실행** — `attribvop` SOP 동사(verb)를 스니펫 모드로 돌린다. 씬에 노드를
   만들지 않고 지오메트리 사본 위에서 VEX 를 돌리므로 읽기 툴이 씬을 더럽히지
   않는다. 무거운 계산(곡선 길이, 최근접 거리)은 전부 여기서 VEX 가 한다.
3. **벌크 읽기와 요약** — `*AsString` 접근자로 바이트를 받아 numpy 로 꽂고,
   분포를 몇 개의 수치로 줄인다. 파이썬 점 루프를 돌지 않는다.

팩은 독립이다 — 다른 툴 팩(`houdini_mcp_base` 포함)을 import 하지 않는다.
여기 헬퍼가 다른 팩의 것과 겹쳐도 그대로 둔다(코드 중복 허용).
"""

from __future__ import annotations

import re
from typing import Any, Sequence

import hou
import numpy

ATTRIB_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
"""VEX 스니펫에 끼워 넣을 어트리뷰트 이름. 식별자만 받는다(코드 주입 방지)."""

MAX_SAMPLES = 10
"""이상치 목록에 실어 보낼 프림 번호 수 상한. 나머지는 개수로만 준다."""

# attribvop 의 bindclass 메뉴 순서 (Houdini 22 실측:
# detail, primitive, point, vertex, number)
_RUN_OVER = {"detail": 0, "prim": 1, "point": 2}

_VEX_SNIPPET_SOURCE = 3
"""attribvop 의 vexsrc 메뉴에서 'snippet' 의 인덱스 (myself, shop, script, snippet)."""


# --------------------------------------------------------------------------
# 노드 해석
# --------------------------------------------------------------------------


def require_sop(path: str) -> hou.SopNode:
    """SOP 노드를 얻는다. 아니면 무엇을 주면 되는지 알려 주고 실패한다."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No node at {path}. "
            f"Check the parent network with list_children first."
        )
    if not isinstance(node, hou.SopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a SOP. "
            f"Pass the path of a SOP that outputs curves or a mesh, e.g. /obj/groom/guide_groom"
        )
    return node


def geometry_at(path: str, output: int = 0) -> tuple[hou.SopNode, hou.Geometry]:
    """SOP 을 쿡해 출력 `output` 의 지오메트리 사본을 꺼낸다.

    그룸 노드는 출력이 셋(Guides/Skin/Skin VDB)이라 몇 번째 출력인지 받는다.
    사본(freeze)을 돌려주므로 동사(verb)의 입력으로 그대로 넘길 수 있다.
    """
    node = require_sop(path)
    outputs = max(node.type().maxNumOutputs(), 1)
    if not 0 <= output < outputs:
        raise ValueError(
            f"{path} has outputs 0..{outputs - 1} (got {output}). "
            f"For a groom node: 0=Guides, 1=Skin, 2=Skin VDB."
        )
    try:
        node.cook()
    except hou.Error as exc:
        errors = "; ".join(node.errors()) or str(exc)
        raise ValueError(
            f"Cook of {path} failed: {errors}. Fix the node errors first."
        ) from exc
    geo = node.geometry(output)
    if geo is None:
        raise ValueError(f"{path} has no geometry on output {output}.")
    return node, geo.freeze()


def node_entry(node: hou.Node) -> dict[str, Any]:
    """노드를 돌려줄 때 쓰는 공통 모양. 코멘트를 반드시 싣는다."""
    return {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
    }


def check_attrib_name(name: str, what: str) -> str:
    """VEX 에 넣을 어트리뷰트 이름을 검사한다."""
    if not ATTRIB_NAME.match(name):
        raise ValueError(
            f"{what} '{name}' is not a valid attribute name. "
            f"Use only letters, digits and underscores, e.g. card_id"
        )
    return name


# --------------------------------------------------------------------------
# VEX 실행
# --------------------------------------------------------------------------


def run_vex(
    snippet: str,
    inputs: Sequence[hou.Geometry],
    run_over: str,
    group: str | None = None,
) -> hou.Geometry:
    """VEX 스니펫을 attribvop 동사로 돌려 결과 지오메트리를 돌려준다.

    씬에 노드를 만들지 않는다. 입력 0 이 결과의 바탕이 되고, 입력 1·2 는
    `xyzdist(1, ...)` 처럼 번호로 읽는다.

    Args:
        snippet: Attribute Wrangle 과 같은 문법의 VEX 코드.
        inputs: 입력 지오메트리들. 첫 번째가 결과의 바탕이다.
        run_over: "detail" | "prim" | "point".
        group: 이 그룹 원소에서만 돈다. 그룹 종류는 run_over 를 따른다.
    """
    verb = hou.sopNodeTypeCategory().nodeVerb("attribvop")
    parms: dict[str, Any] = {
        "vexsrc": _VEX_SNIPPET_SOURCE,
        "vexsnippet": snippet,
        "bindclass": _RUN_OVER[run_over],
    }
    if group:
        parms["bindgroup"] = group
    verb.setParms(parms)
    out = hou.Geometry()
    try:
        verb.execute(out, list(inputs))
    except hou.OperationFailed as exc:
        raise ValueError(
            f"VEX computation failed: {exc}. Check the group name ({group!r}) and the input geometry."
        ) from exc
    return out


# --------------------------------------------------------------------------
# 벌크 읽기와 요약
# --------------------------------------------------------------------------


def prim_floats(geo: hou.Geometry, name: str, size: int = 1) -> numpy.ndarray:
    """프림 float 어트리뷰트를 numpy 로. 벡터면 (n, size) 로 편다."""
    data = numpy.frombuffer(geo.primFloatAttribValuesAsString(name), dtype=numpy.float32)
    return data.reshape(-1, size) if size > 1 else data


def prim_ints(geo: hou.Geometry, name: str) -> numpy.ndarray:
    return numpy.frombuffer(geo.primIntAttribValuesAsString(name), dtype=numpy.int32)


def point_floats(geo: hou.Geometry, name: str, size: int = 1) -> numpy.ndarray:
    data = numpy.frombuffer(geo.pointFloatAttribValuesAsString(name), dtype=numpy.float32)
    return data.reshape(-1, size) if size > 1 else data


def point_ints(geo: hou.Geometry, name: str) -> numpy.ndarray:
    return numpy.frombuffer(geo.pointIntAttribValuesAsString(name), dtype=numpy.int32)


def distribution(values: numpy.ndarray) -> dict[str, float] | None:
    """분포를 몇 개의 수치로. 유한값만 본다. 비었으면 None."""
    finite = values[numpy.isfinite(values)]
    if finite.size == 0:
        return None
    p5, median, p95 = numpy.percentile(finite, (5, 50, 95))
    return {
        "min": float(finite.min()),
        "p5": float(p5),
        "median": float(median),
        "mean": float(finite.mean()),
        "p95": float(p95),
        "max": float(finite.max()),
    }


def histogram(values: numpy.ndarray, bins: int = 10) -> dict[str, list] | None:
    """길이 분포처럼 모양을 봐야 하는 값의 히스토그램."""
    finite = values[numpy.isfinite(values)]
    if finite.size == 0:
        return None
    counts, edges = numpy.histogram(finite, bins=bins)
    return {
        "counts": [int(c) for c in counts],
        "edges": [float(e) for e in edges],
    }


def sample_indices(mask: numpy.ndarray, index: numpy.ndarray | None = None) -> dict[str, Any]:
    """조건에 걸린 원소의 개수와 앞쪽 몇 개의 번호."""
    hits = numpy.nonzero(mask)[0]
    numbers = hits if index is None else index[hits]
    return {
        "count": int(hits.size),
        "samples": [int(n) for n in numbers[:MAX_SAMPLES]],
    }


def bbox_of(points: numpy.ndarray) -> dict[str, list[float]] | None:
    """(n, 3) 좌표의 바운딩 박스. 유한값만 본다."""
    finite = points[numpy.isfinite(points).all(axis=1)]
    if finite.shape[0] == 0:
        return None
    lo = finite.min(axis=0)
    hi = finite.max(axis=0)
    return {
        "min": [float(v) for v in lo],
        "max": [float(v) for v in hi],
        "size": [float(v) for v in hi - lo],
    }
