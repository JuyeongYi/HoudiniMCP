"""Measure anything about a node's geometry with a VEX snippet, without changing the scene.

Measurements that have no dedicated tool, which the model used to do with Python loops in run_python
(per-piece fall judgment, Laplacian of wrinkles, loop seam continuity, strand direction histograms ...),
are done in VEX. It runs on a copy of the geometry with an Attribute VOP verb, so neither nodes nor values
are left in the scene (_vexrun). VEX does the computation and Python only reduces the result attributes
to stats - value arrays are not sent in the response.

overrides changes parameters only during the measurement and restores them when done (even on failure). Lets you see
"what happens with this value" without changing the scene. Parameters with keyframes or expressions are restored as they were.
No Undo record is kept (hou.undos.disabler). This tool is visible even in read-only sessions, so values that
could become code (script and command-line parameters, backticks) are always refused regardless of the code
execution policy - set and cook, and it would run as is.

When a group is given, the new attribute is created with the default (0) on elements outside it. To keep them out of the stats,
elements that were actually computed are marked (SEEN) and only those are aggregated.
"""

from __future__ import annotations

from collections import Counter
from typing import Any, Literal

import hou
import numpy

from houdini_mcp import codeguard, tool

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
"""Marker put on elements the snippet actually ran on. Takes elements outside the group out of the stats."""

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
# overrides - change briefly and always restore
# --------------------------------------------------------------------------


def _snapshot(parm: hou.Parm) -> dict[str, Any]:
    keys = parm.keyframes()
    if keys:
        return {"parm": parm, "keys": keys}
    if parm.parmTemplate().type() == hou.parmTemplateType.String:
        return {"parm": parm, "value": parm.unexpandedString()}
    return {"parm": parm, "value": parm.eval()}


def _restore(saved: list[dict[str, Any]]) -> list[str]:
    """Paths of parameters that could not be restored. Empty means all were restored."""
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
    """(Restore records, values applied). If even one fails, restore what was already changed and raise an error."""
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
                    _refuse_code(path, targets, value)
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


def _refuse_code(path: str, targets: list[hou.Parm], value: Any) -> None:
    values = list(value) if isinstance(value, (list, tuple)) and len(targets) > 1 else [value] * len(targets)
    for parm, item in zip(targets, values):
        reason = codeguard.parm_value_reason(parm, item)
        if reason:
            raise ValueError(
                f"overrides[{path!r}]: {parm.name()} cannot be overridden because {reason}. "
                f"Overrides try values for a measurement; they never set code."
            )


# --------------------------------------------------------------------------
# Reading result attributes
# --------------------------------------------------------------------------


def _find(geo: hou.Geometry, run_over: str, name: str) -> tuple[str, hou.Attrib] | None:
    """Look first in the run_over class, then in other classes (when the snippet wrote with setpointattrib etc.)."""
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
# Tools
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
