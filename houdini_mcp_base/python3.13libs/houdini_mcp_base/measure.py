"""Measure anything about a node's geometry with a VEX snippet, without changing the scene.

전용 툴이 없는 측정을 모델이 run_python 의 파이썬 루프로 하던 일(조각별 낙하 판정, 주름의
라플라시안, 루프 이음매 연속성, 가닥 방향 히스토그램 ...)을 VEX 로 하게 한다. Attribute VOP
verb 로 지오메트리 사본 위에서 돌리므로 씬에 노드도 값도 남지 않는다(_vexrun). 계산은 VEX 가
하고 파이썬은 결과 어트리뷰트를 통계로 줄이기만 한다 - 값 배열을 응답으로 보내지 않는다.

overrides 는 측정하는 동안만 파라미터를 바꾸고 끝나면(실패해도) 되돌린다. "이 값이면 어떻게
되나" 를 씬을 바꾸지 않고 본다. 키프레임·식이 걸린 파라미터도 그대로 되돌린다. Undo 기록은
남기지 않는다(hou.undos.disabler).

그룹을 주면 그 밖의 요소에는 새 어트리뷰트가 기본값(0)으로 생긴다. 통계에 섞이지 않게 실제로
계산된 요소에 표식(SEEN)을 달아 그것만 집계한다.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

import hou
import numpy

from houdini_mcp import tool

from ._common import jsonable, require, resolve_geometry
from ._stats import check_percentiles, component_stats
from ._vexrun import VexRunError, run_snippet
from .parmset import _plan_one, _set

MAX_FRAMES = 48
MAX_SAMPLE = 20
MAX_INPUTS = 3
MAX_OUTPUTS = 16
TOP_STRINGS = 10

SEEN = "__houdini_mcp_seen"
"""스니펫이 실제로 돈 요소에 다는 표식. 그룹 밖 요소를 통계에서 뺀다."""

RunOver = Literal["point", "prim", "vertex", "detail"]

_ATTRIBS = {
    "point": ("findPointAttrib", "pointFloatAttribValuesAsString", "pointIntAttribValuesAsString",
              "pointStringAttribValues", "pointCount"),
    "prim": ("findPrimAttrib", "primFloatAttribValuesAsString", "primIntAttribValuesAsString",
             "primStringAttribValues", "primCount"),
    "vertex": ("findVertexAttrib", "vertexFloatAttribValuesAsString", "vertexIntAttribValuesAsString",
               "vertexStringAttribValues", "vertexCount"),
}


# --------------------------------------------------------------------------
# overrides - 잠시 바꾸고 반드시 되돌린다
# --------------------------------------------------------------------------


def _snapshot(parm: hou.Parm) -> dict[str, Any]:
    keys = parm.keyframes()
    if keys:
        return {"parm": parm, "keys": keys}
    if parm.parmTemplate().type() == hou.parmTemplateType.String:
        return {"parm": parm, "value": parm.unexpandedString()}
    return {"parm": parm, "value": parm.eval()}


def _restore(saved: list[dict[str, Any]]) -> list[str]:
    """되돌리지 못한 파라미터 경로. 비어 있으면 전부 되돌렸다."""
    failed = []
    with hou.undos.disabler():
        for entry in reversed(saved):
            parm = entry["parm"]
            try:
                parm.deleteAllKeyframes()
                if "keys" in entry:
                    parm.setKeyframes(entry["keys"])
                else:
                    parm.set(entry["value"])
            except hou.Error:
                failed.append(parm.path())
    return failed


def _apply_overrides(overrides: dict[str, dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """(되돌릴 기록, 적용한 값). 하나라도 실패하면 이미 바꾼 것을 되돌리고 에러."""
    saved: list[dict[str, Any]] = []
    applied: list[dict[str, Any]] = []
    try:
        with hou.undos.disabler():
            for path, parms in overrides.items():
                node = require(path)
                if not parms:
                    raise ValueError(f"overrides[{path!r}] is empty. Give parm/value pairs or leave the node out.")
                for name, value in parms.items():
                    try:
                        plan = _plan_one(node, name, value)
                    except ValueError as exc:
                        raise ValueError(f"overrides[{path!r}]: {exc}") from exc
                    targets = list(plan.target) if isinstance(plan.target, hou.ParmTuple) else [plan.target]
                    for parm in targets:
                        saved.append(_snapshot(parm))
                        if parm.keyframes():
                            parm.deleteAllKeyframes()
                    _set(plan)
                    applied.append({"parm": f"{node.path()}/{plan.name}", "value": jsonable(value)})
    except Exception:
        _restore(saved)
        raise
    return saved, applied


# --------------------------------------------------------------------------
# 결과 어트리뷰트 읽기
# --------------------------------------------------------------------------


def _find(geo: hou.Geometry, run_over: str, name: str) -> tuple[str, hou.Attrib] | None:
    """run_over 클래스에서 먼저 찾고, 없으면 다른 클래스에서(스니펫이 setpointattrib 등으로 쓴 경우)."""
    order = [run_over] + [c for c in ("point", "prim", "vertex", "detail") if c != run_over]
    for owner in order:
        attrib = geo.findGlobalAttrib(name) if owner == "detail" else getattr(geo, _ATTRIBS[owner][0])(name)
        if attrib is not None:
            return owner, attrib
    return None


def _values(geo: hou.Geometry, owner: str, attrib: hou.Attrib) -> numpy.ndarray | list[str]:
    find, floats, ints, strings, _count = _ATTRIBS[owner]
    name = attrib.name()
    kind = attrib.dataType()
    if kind == hou.attribData.String:
        return list(getattr(geo, strings)(name))
    if kind == hou.attribData.Float:
        raw = getattr(geo, floats)(name, hou.numericData.Float64)
        array = numpy.frombuffer(raw, dtype=numpy.float64)
    elif kind == hou.attribData.Int:
        raw = getattr(geo, ints)(name, hou.numericData.Int64)
        array = numpy.frombuffer(raw, dtype=numpy.int64).astype(numpy.float64)
    else:
        raise ValueError(f"{name!r} is a {str(kind).rsplit('.', 1)[-1]} attribute; outputs must be numbers or strings.")
    return array.reshape(-1, max(attrib.size(), 1))


def _summary(values: numpy.ndarray | list[str], percentiles: tuple[float, ...], sample: int) -> dict[str, Any]:
    if isinstance(values, list):
        counts = Counter(values)
        out: dict[str, Any] = {
            "count": len(values),
            "unique": len(counts),
            "most_common": [[value, n] for value, n in counts.most_common(TOP_STRINGS)],
        }
        if sample:
            out["sample"] = values[:sample]
        return out
    count, size = values.shape
    out = {"count": int(count), "size": int(size)}
    if count:
        source = numpy.linalg.norm(values, axis=1) if size > 1 else values[:, 0]
        stats = component_stats(source, None, percentiles)
        out.update(stats.pop("quantiles", {}))
        out.update(stats)
        if size > 1:
            out["measured"] = "length of the vector"
            out["components"] = [
                {"min": float(numpy.nanmin(values[:, i])), "max": float(numpy.nanmax(values[:, i])),
                 "mean": float(numpy.nanmean(values[:, i]))}
                for i in range(size)
            ]
    if sample:
        rows = values[:sample]
        out["sample"] = [float(v[0]) if size == 1 else [float(x) for x in v] for v in rows]
    return out


def _measure_once(
    path: str, code: str, outputs: list[str], run_over: str, frame: float | None, group: str,
    inputs: list[str], percentiles: tuple[float, ...], sample: int, output: int,
) -> dict[str, Any]:
    source, geo = resolve_geometry(path, output, frame)
    extra = [resolve_geometry(p, 0, frame)[1].freeze() for p in inputs]
    snippet = code if run_over == "detail" else f"{code}\ni@{SEEN} = 1;"
    try:
        result = run_snippet([geo.freeze(), *extra], snippet, run_over, group)
    except VexRunError as exc:
        raise ValueError(
            f"The VEX snippet failed (positions are line,column in your code):\n{exc}\n"
            f"Check function signatures with vex_function_info (vex package). ch() reads 0 here - "
            f"write numbers into the code."
        ) from exc

    row: dict[str, Any] = {"frame": float(frame) if frame is not None else hou.frame(), "read_from": source.path()}
    keep: numpy.ndarray | None = None
    if run_over != "detail":
        marker = getattr(result, _ATTRIBS[run_over][0])(SEEN)
        if marker is not None:
            seen = _values(result, run_over, marker)
            keep = seen[:, 0] > 0 if not isinstance(seen, list) else None
        total = getattr(result, _ATTRIBS[run_over][4])()
        row["elements"] = int(keep.sum()) if keep is not None else int(total)

    summaries: dict[str, Any] = {}
    for name in outputs:
        found = _find(result, run_over, name)
        if found is None:
            raise ValueError(
                f"Output {name!r} was not written by the code. Assign it, e.g. f@{name} = ...; "
                f"(or v@{name} for a vector, s@{name} for a string)."
            )
        owner, attrib = found
        if attrib.isArrayType():
            summaries[name] = {"unsupported": "array attribute - reduce it to a number in the code"}
            continue
        if owner == "detail":
            summaries[name] = {"class": "detail", "value": jsonable(result.attribValue(name))}
            continue
        values = _values(result, owner, attrib)
        if keep is not None and owner == run_over:
            values = [v for v, k in zip(values, keep) if k] if isinstance(values, list) else values[keep]
        summary = _summary(values, percentiles, sample)
        if owner != run_over:
            summary["class"] = owner
        summaries[name] = summary
    row["outputs"] = summaries
    return row


# --------------------------------------------------------------------------
# 툴
# --------------------------------------------------------------------------


@tool()
def measure_geometry(
    path: str,
    code: str,
    outputs: list[str],
    run_over: RunOver = "point",
    frames: list[float] | None = None,
    group: str | None = None,
    inputs: list[str] | None = None,
    percentiles: list[float] | None = None,
    sample: int = 0,
    overrides: dict[str, dict[str, Any]] | None = None,
    output: int = 0,
) -> dict[str, Any]:
    """Compute your own measurement over a node's geometry with a VEX snippet; nothing in the scene changes.

    Use it when no dedicated tool measures what you need: distance to another object, motion
    between frames, curvature, edge lengths, how many elements meet a condition. The snippet
    runs like a wrangle over each element of `run_over` on a copy of the geometry. Assign
    each result to an attribute and list its name in `outputs`. Each output comes back as
    statistics per frame (count, min/max/mean/std, percentiles, NaN count; vectors are
    reduced to their length, strings to the most common values) - never as a raw array.
    `sample` adds the first few values.

    Examples:
      - speed: code='f@speed = length(v@v);', outputs=["speed"]
      - gap to a collider given as input 1: code='f@gap = xyzdist(1, @P);',
        inputs=["/obj/ground/OUT"], outputs=["gap"]
      - share of points below the floor: code='i@below = @P.y < 0;', outputs=["below"]
        (the mean is the share)
      - one total: run_over="detail", code='f@area = 0; for (int i = 0; i < nprimitives(0); i++)
        f@area += primintrinsic(0, "measuredarea", i);', outputs=["area"]

    `overrides` changes parameters only while measuring and restores them afterwards (also on
    failure), with no undo entry - to ask "what if this were 0.5" without touching the scene.
    Every listed frame is cooked, so simulations cook from their start; keep frames few. To
    read stored attributes without computing anything, attrib_stats is enough.

    Args:
        path: SOP node, or an OBJ node whose display SOP is read.
        code: VEX snippet in wrangle syntax (@P, v@v, @opinput1_P, point(1, ...)). Results go
            into the attributes named in outputs; nothing is written back to the scene.
            ch() reads 0 here, so write numbers into the code.
        outputs: Attribute names the code writes (or existing ones to summarise), e.g.
            ["speed"]. Max 16.
        run_over: point / prim / vertex / detail.
        frames: Frames to evaluate. Default: the current frame. Max 48.
        group: Only these elements: a group name or a pattern such as "0-99".
        inputs: Up to 3 more SOPs bound as inputs 1-3 (point(1, ...), xyzdist(1, ...), @opinput1_P).
        percentiles: Percentiles to report, 0-100. Default [5, 25, 50, 75, 95].
        sample: Also return the first N values of each output. Max 20.
        overrides: Temporary parameter values, node path -> {parm: value}, e.g.
            {"/obj/sim/glue": {"strength": 5000}}. Restored afterwards.
        output: Output port of `path` to read. Default 0.
    """
    if not code or not code.strip():
        raise ValueError('code is empty. E.g. code="f@speed = length(v@v);", outputs=["speed"].')
    if not outputs:
        raise ValueError('outputs is empty. Name the attributes your code writes, e.g. ["speed"].')
    if len(outputs) > MAX_OUTPUTS:
        raise ValueError(f"{len(outputs)} outputs given. Max is {MAX_OUTPUTS}.")
    if not 0 <= sample <= MAX_SAMPLE:
        raise ValueError(f"sample must be between 0 and {MAX_SAMPLE}: {sample}")
    if inputs and len(inputs) > MAX_INPUTS:
        raise ValueError(f"At most {MAX_INPUTS} extra inputs (1-3): got {len(inputs)}.")
    if frames is not None and not frames:
        raise ValueError("frames is empty. Omit it for the current frame, or list frames, e.g. [1, 12, 24].")
    if frames and len(frames) > MAX_FRAMES:
        raise ValueError(f"{len(frames)} frames given. Max is {MAX_FRAMES}; pick frames at a wider interval.")
    wanted = check_percentiles(percentiles)
    for ref in inputs or []:
        require(ref)

    saved, applied = _apply_overrides(overrides) if overrides else ([], [])
    try:
        rows = [
            _measure_once(path, code, list(outputs), run_over, frame, group or "", list(inputs or []),
                          wanted, sample, output)
            for frame in (frames or [None])
        ]
    finally:
        not_restored = _restore(saved) if saved else []

    result: dict[str, Any] = {"path": path, "run_over": run_over, "results": rows}
    if applied:
        result["overrides"] = applied
        result["restored"] = not not_restored
        if not_restored:
            result["not_restored"] = not_restored
    return result
