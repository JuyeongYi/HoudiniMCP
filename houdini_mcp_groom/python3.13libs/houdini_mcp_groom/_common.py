"""Shared helpers for the groom pack (no tools here).

Three groups of helpers are collected here.

1. **Node resolution** - take a SOP path, cook it and fetch the geometry.
2. **VEX execution** - run the `attribvop` SOP verb in snippet mode. It runs VEX on a copy of
   the geometry without creating nodes in the scene, so read tools do not dirty the scene.
   The heavy computation (curve length, nearest distance) is all done by VEX here.
3. **Bulk reads and summaries** - receive bytes through the `*AsString` accessors, load them
   into numpy and reduce distributions to a few numbers. No Python point loops.

Packs are independent - this does not import other tool packs (including `houdini_mcp_base`).
Even if the helpers here overlap with another pack's, they are left as they are (code duplication allowed).
"""

from __future__ import annotations

import re
from typing import Any, Sequence

import hou
import numpy

ATTRIB_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
"""Attribute names to insert into a VEX snippet. Only identifiers are accepted (prevents code injection)."""

MAX_SAMPLES = 10
"""Upper limit on the number of prim numbers sent in an outlier list. The rest is given only as a count."""

# Order of the attribvop bindclass menu (measured in Houdini 22:
# detail, primitive, point, vertex, number)
_RUN_OVER = {"detail": 0, "prim": 1, "point": 2}

_VEX_SNIPPET_SOURCE = 3
"""Index of 'snippet' in the attribvop vexsrc menu (myself, shop, script, snippet)."""


# --------------------------------------------------------------------------
# Node resolution
# --------------------------------------------------------------------------


def require_sop(path: str) -> hou.SopNode:
    """Get a SOP node. Otherwise fail and say what to pass instead."""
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
    """Cook a SOP and fetch a copy of the geometry of output `output`.

    Groom nodes have three outputs (Guides/Skin/Skin VDB), so which output is taken as an argument.
    It returns a copy (freeze), so it can be passed straight to a verb as input.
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
    """The common shape used when returning a node. The comment is always included."""
    return {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
    }


def check_attrib_name(name: str, what: str) -> str:
    """Check an attribute name to be put into VEX."""
    if not ATTRIB_NAME.match(name):
        raise ValueError(
            f"{what} '{name}' is not a valid attribute name. "
            f"Use only letters, digits and underscores, e.g. card_id"
        )
    return name


# --------------------------------------------------------------------------
# VEX execution
# --------------------------------------------------------------------------


def run_vex(
    snippet: str,
    inputs: Sequence[hou.Geometry],
    run_over: str,
    group: str | None = None,
) -> hou.Geometry:
    """Run a VEX snippet with the attribvop verb and return the resulting geometry.

    Does not create nodes in the scene. Input 0 is the basis of the result, and inputs 1 and 2
    are read by number, as in `xyzdist(1, ...)`.

    Args:
        snippet: VEX code with the same syntax as an Attribute Wrangle.
        inputs: Input geometries. The first is the basis of the result.
        run_over: "detail" | "prim" | "point".
        group: Runs only over elements of this group. The group type follows run_over.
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
# Bulk reads and summaries
# --------------------------------------------------------------------------


def prim_floats(geo: hou.Geometry, name: str, size: int = 1) -> numpy.ndarray:
    """A prim float attribute as numpy. If it is a vector, flatten to (n, size)."""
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
    """A distribution as a few numbers. Only finite values are considered. None if empty."""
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
    """A histogram for values whose shape matters, like the length distribution."""
    finite = values[numpy.isfinite(values)]
    if finite.size == 0:
        return None
    counts, edges = numpy.histogram(finite, bins=bins)
    return {
        "counts": [int(c) for c in counts],
        "edges": [float(e) for e in edges],
    }


def sample_indices(mask: numpy.ndarray, index: numpy.ndarray | None = None) -> dict[str, Any]:
    """The count of elements that hit the condition and the numbers of the first few."""
    hits = numpy.nonzero(mask)[0]
    numbers = hits if index is None else index[hits]
    return {
        "count": int(hits.size),
        "samples": [int(n) for n in numbers[:MAX_SAMPLES]],
    }


def bbox_of(points: numpy.ndarray) -> dict[str, list[float]] | None:
    """Bounding box of (n, 3) coordinates. Only finite values are considered."""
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
