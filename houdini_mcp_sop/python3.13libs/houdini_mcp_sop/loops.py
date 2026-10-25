"""Tools that create SOP loop blocks (For-Each / repeat).

A loop is a pair, not a single node. Block Begin and Block End must point at each other
through blockpath, and for a per-piece loop the End's templatepath must also point at
the Begin. Reading the metadata (iteration, numiterations) needs one more Block Begin
with method=metadata. It is easy to miss one of these wires in a script, although the shelf tool does it for you -
if one is missing the cook breaks with "Invalid sop specified".

Measured in 22.0:
- The blockpath of Block Begin, including the metadata node, all point at **Block End**.
    If the metadata node points at the Begin it is "Invalid sop specified".
- Cooking the metadata node yields the detail attributes iteration / numiterations.
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import (
    geometry_at,
    report,
    require_comment,
    rollback_on_error,
    set_comment,
    set_menu,
    snapshot,
)

DEFAULT_ITERATIONS = 10
"""When count/feedback omits iterations. Same as the default of Block End."""

_BASE_NAMES = {"feedback": "repeat", "pieces": "foreach", "count": "foreach_count"}

# kind -> (Begin method, End itermethod, End method)
_KINDS = {
    "feedback": ("feedback", "count", "feedback"),
    "pieces": ("piece", "pieces", "merge"),
    "count": ("input", "count", "merge"),
}

_PIECE_CLASS = {"prim": "primitive", "point": "point"}


@tool()
@undoable("Create loop block")
@rollback_on_error("path")
def create_loop_block(
    path: str,
    comment: str,
    kind: Literal["feedback", "pieces", "count"],
    iterations: int | None = None,
    piece_attrib: str | None = None,
    piece_class: Literal["prim", "point"] = "prim",
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Create a loop block (Block Begin/End pair + metadata node) and wire it after the input SOP.

    Right after creation the body is empty (Begin connects straight to End). To
    build the body, pass the begin path as `path` to SOP tools, wire the last node
    to input 0 of end with connect_nodes, then verify with sop_report(end). Inside
    the body, read the current iteration from the metadata node's detail attribute
    iteration (VEX: detail("../<meta>", "iteration")).

    Behaviour per kind:

    - feedback: each iteration's result feeds the next (For Loop with Feedback).
      Growing structures, iterated deformation.
    - pieces: once per piece (For-Each Named Primitive / Point). Elements with the
      same piece_attrib value form one piece.
    - count: run the whole input `iterations` times and merge the results
      (For-Each Number).

    Args:
        path: Input SOP path that goes into the loop.
        comment: Required. What this loop repeats, in English.
            E.g. "Per-piece random rotation of fractured rocks"
        kind: feedback / pieces / count.
        iterations: Iteration count. Defaults to 10 for feedback/count. For pieces
            it becomes a test cap: only the first that many pieces run.
        piece_attrib: For pieces, the attribute that splits the pieces. If omitted,
            the prim attribute name is used when present, otherwise each prim
            (point) is its own piece.
        piece_class: For pieces, the piece unit: prim / point.
        name: Node name prefix; yields <name>_begin, <name>_end, <name>_meta.
            Defaults to foreach / repeat / foreach_count. E.g. rock_pieces
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    require_comment(comment)
    if kind not in _KINDS:
        raise ValueError(f"Unknown kind {kind!r}. Valid values: {', '.join(_KINDS)}")
    if piece_class not in _PIECE_CLASS:
        raise ValueError(
            f"Unknown piece_class {piece_class!r}. Valid values: prim, point"
        )
    if iterations is not None and iterations < 1:
        raise ValueError(f"iterations must be at least 1: {iterations}")

    source, geo = geometry_at(path)
    before = snapshot(geo)
    notes: list[str] = []
    use_attrib, attrib = _piece_attrib(geo, kind, piece_attrib, piece_class, notes)

    parent = source.parent()
    base = name or _BASE_NAMES[kind]
    begin = parent.createNode("block_begin", node_name=f"{base}_begin")
    end = parent.createNode("block_end", node_name=f"{base}_end")
    meta = parent.createNode("block_begin", node_name=f"{base}_meta")

    begin_method, iter_method, gather = _KINDS[kind]
    begin.setFirstInput(source)
    meta.setFirstInput(source)
    end.setFirstInput(begin)

    set_menu(begin, "method", begin_method)
    set_menu(meta, "method", "metadata")
    set_menu(end, "itermethod", iter_method)
    set_menu(end, "method", gather)
    # On the Begin side, everything including the metadata node points at the End (measured).
    begin.parm("blockpath").set(f"../{end.name()}")
    meta.parm("blockpath").set(f"../{end.name()}")
    end.parm("blockpath").set(f"../{begin.name()}")
    end.parm("templatepath").set(f"../{begin.name()}")

    if kind == "pieces":
        set_menu(end, "class", _PIECE_CLASS[piece_class])
        end.parm("useattrib").set(int(use_attrib))
        end.parm("attrib").set(attrib)
        if iterations is not None:
            end.parm("usemaxiter").set(1)
            end.parm("maxiter").set(int(iterations))
            notes.append(
                f"iterations={iterations} is a cap on the piece count. When done "
                f"testing, turn off usemaxiter on {end.name()} with set_parms."
            )
    else:
        end.parm("iterations").set(int(iterations or DEFAULT_ITERATIONS))

    set_comment(begin, f"{comment} (loop begin)")
    set_comment(meta, f"{comment} (loop metadata: iteration, numiterations)")
    set_comment(end, comment)
    for node in (begin, meta, end):
        try:
            node.moveToGoodPosition()
        except hou.Error:
            pass
    if display:
        end.setDisplayFlag(True)
        end.setRenderFlag(True)

    result = report(end, before)
    result["loop"] = {
        "kind": kind,
        "begin": begin.path(),
        "end": end.path(),
        "metadata": meta.path(),
        "iterations": _iteration_count(meta),
    }
    if kind == "pieces":
        result["loop"]["piece"] = {
            "class": piece_class,
            "attrib": attrib if use_attrib else None,
        }
    notes.append(
        f"The body is empty. Build it by passing path={begin.path()} to SOP tools, "
        f"wire the last node to input 0 of {end.path()} with connect_nodes, then "
        f"check {end.path()} with sop_report. Read the iteration number with "
        f'detail("../{meta.name()}", "iteration").'
    )
    result["notes"] = notes
    return result


def _piece_attrib(
    geo: hou.Geometry,
    kind: str,
    piece_attrib: str | None,
    piece_class: str,
    notes: list[str],
) -> tuple[bool, str]:
    """Attributes the pieces loop uses. Checked before creating nodes."""
    if kind != "pieces":
        if piece_attrib:
            notes.append("piece_attrib is only used with kind='pieces'; ignored.")
        return False, ""

    find = geo.findPrimAttrib if piece_class == "prim" else geo.findPointAttrib
    listing = geo.primAttribs if piece_class == "prim" else geo.pointAttribs
    if piece_attrib:
        if find(piece_attrib) is None:
            existing = ", ".join(a.name() for a in listing()) or "(none)"
            raise ValueError(
                f"The input has no {piece_class} attribute {piece_attrib!r}. "
                f"Existing {piece_class} attributes: {existing}. To loop per connected "
                f"piece, first create a class attribute with a connectivity node."
            )
        return True, piece_attrib
    if piece_class == "prim" and find("name") is not None:
        notes.append("piece_attrib omitted; pieces are split by the prim attribute name.")
        return True, "name"
    notes.append(
        f"No attribute to split pieces by, so each {piece_class} is its own piece. To "
        f"loop per connected piece, create class with connectivity and pass "
        f"piece_attrib='class'."
    )
    return False, ""


def _iteration_count(meta: hou.SopNode) -> int | None:
    """Total iteration count reported by the metadata node. None if it cannot be read."""
    try:
        meta.cook(force=True)
        geo = meta.geometry()
        if geo is not None and geo.findGlobalAttrib("numiterations") is not None:
            return int(geo.attribValue("numiterations"))
    except hou.Error:
        pass
    return None
