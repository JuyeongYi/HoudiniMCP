"""Layer stack and value provenance (which layer and LOP node authored a value).

`prim_origin` is the core of this pack. In USD, "why is this value this value" is a composition
result, not something you can learn by reading one place. When sublayers, references and variants
overlap, it tells which opinion of which layer won and, in Houdini, even **which LOP
node made that layer**.

Even if a layer is anonymous, `husd.GetEditorNodesForLayer` returns the LOP node that wrote that layer,
so it can answer even "this value was set by /stage/mat_override".
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from houdini_mcp import tool

from .usdcommon import arc_brief, jsonify, layer_brief, prim_at, resolve_lop, stage_of

DEFAULT_LOP = "/stage"

MAX_LAYER_CHARS = 20000
"""Upper limit when exporting a layer as text. A single layer can be hundreds of MB."""


def _arc_index(prim) -> dict[tuple[str, str], dict[str, Any]]:
    """(layer identifier, prim path) -> the arc that made that spot."""
    from pxr import Usd

    index: dict[tuple[str, str], dict[str, Any]] = {}
    for arc in Usd.PrimCompositionQuery(prim).GetCompositionArcs():
        layer = arc.GetTargetLayer()
        if layer is None:
            continue
        index.setdefault(
            (layer.identifier, str(arc.GetTargetPrimPath())), arc_brief(arc)
        )
    return index


@tool()
def layer_stack(lop: str = DEFAULT_LOP, include_session: bool = False) -> dict[str, Any]:
    """List the stage's root layer stack: which layers are stacked, in what order.

    Layers in a LOP stage are mostly anonymous, so identifiers are just addresses; the
    label given by `husd` and the LOP node that created each layer are included too.

    Earlier entries are stronger (win first).

    Args:
        lop: LOP node or LOP network path.
        include_session: True also lists session layers (viewport overrides, solo,
            visibility toggles). Usually not needed.
    """
    import husd

    node = resolve_lop(lop)
    stage = stage_of(node)
    root = stage.GetRootLayer()

    layers = []
    for entry in husd.GetRootLayerStackInfo(root):
        brief = layer_brief(entry.layer)
        brief["parent_layer"] = (
            entry.parentLayer.identifier if entry.parentLayer else None
        )
        brief["offset"] = entry.offset.offset
        brief["scale"] = entry.offset.scale
        brief["prim_specs"] = len(entry.layer.rootPrims)
        layers.append(brief)

    # A node with no edit layer, like sublayer, has activeLayer() of None (measured).
    active = node.activeLayer()
    result: dict[str, Any] = {
        "lop": node.path(),
        "root_layer": root.identifier,
        "active_layer": active.identifier if active else None,
        "count": len(layers),
        "layers": layers,
    }

    if include_session:
        session = stage.GetSessionLayer()
        result["session_layer"] = session.identifier
        result["session_layers"] = [
            layer_brief(entry.layer) for entry in husd.GetRootLayerStackInfo(session)
        ]

    return result


@tool()
def layer_contents(
    lop: str = DEFAULT_LOP,
    identifier: str = "",
    primpath: str | None = None,
    max_chars: int = MAX_LAYER_CHARS,
) -> dict[str, Any]:
    """Show a layer's own contents as USDA text.

    Shows what the layer says by itself, not the composed result. The fastest way to
    check what a node actually authored.

    Args:
        lop: LOP node or LOP network path.
        identifier: Layer identifier, exactly as returned by layer_stack or prim_origin.
            Empty uses the LOP node's active layer (the root layer for nodes with no
            editable layer).
        primpath: Only this prim spec. Omit for the whole layer.
        max_chars: Maximum length of the returned text.
    """
    from pxr import Sdf

    node = resolve_lop(lop)
    stage = stage_of(node)

    if identifier:
        layer = Sdf.Layer.Find(identifier)
        if layer is None:
            known = [entry.layer.identifier for entry in _all_layers(stage)]
            raise ValueError(
                f"No such open layer: {identifier!r}. "
                f"Use an identifier exactly as returned by layer_stack. "
                f"Currently open: {', '.join(known[:10])}"
            )
    else:
        # A node with no edit layer, like sublayer, has activeLayer() of None.
        layer = node.activeLayer() or stage.GetRootLayer()

    if primpath:
        spec = layer.GetPrimAtPath(primpath)
        if spec is None:
            raise ValueError(
                f"This layer has no opinion on {primpath}. "
                f"Use prim_origin first to find which layer speaks about that prim."
            )
        # Sdf.PrimSpec has no ExportToString. Copy to a temporary layer and extract.
        # CopySpec needs the parent spec to exist in the destination first, so build the path beforehand.
        scratch = Sdf.Layer.CreateAnonymous("houdini_mcp_lop_extract")
        Sdf.CreatePrimInLayer(scratch, primpath)
        Sdf.CopySpec(layer, primpath, scratch, primpath)
        text = scratch.ExportToString()
    else:
        text = layer.ExportToString()

    truncated = len(text) > max_chars
    return {
        "lop": node.path(),
        "layer": layer.identifier,
        "label": layer_brief(layer)["label"],
        "primpath": primpath,
        "truncated": truncated,
        "chars": len(text),
        "text": text[:max_chars],
    }


def _all_layers(stage):
    """Join the layer-stack info of both the root and the session."""
    import husd

    return list(husd.GetRootLayerStackInfo(stage.GetRootLayer())) + list(
        husd.GetRootLayerStackInfo(stage.GetSessionLayer())
    )


@tool()
def prim_origin(
    lop: str = DEFAULT_LOP,
    primpath: str = "/",
    attribute: str | None = None,
    frame: float | None = None,
) -> dict[str, Any]:
    """Trace which layer and composition arc a prim's (or attribute's) value comes from.

    The core USD debugging tool. When a value is not what you expect, node parameters
    cannot explain it because the final value is the strongest of several layers'
    opinions. This lists all opinions, strongest first.

    Each opinion carries its layer, the LOP node that created that layer, and the
    composition arc (reference / payload / variant / inherit / sublayer) that brought it in.

    Args:
        lop: LOP node or LOP network path.
        primpath: Prim path.
        attribute: Attribute name to see that attribute's opinion stack. Omit for the
            prim's own spec stack.
        frame: Evaluate attribute opinions at this time.
    """
    from pxr import Usd

    node = resolve_lop(lop)
    stage = stage_of(node, frame)
    prim = prim_at(stage, primpath)
    arcs = _arc_index(prim)

    opinions: list[dict[str, Any]] = []

    if attribute:
        attr = prim.GetAttribute(attribute)
        if not attr:
            authored = [
                a.GetName() for a in prim.GetAttributes() if a.HasAuthoredValue()
            ]
            raise ValueError(
                f"No such attribute on {primpath}: {attribute!r}. "
                f"Authored attributes: {', '.join(authored[:20]) or '(none)'}"
            )
        time = Usd.TimeCode(frame) if frame is not None else Usd.TimeCode.Default()
        for rank, spec in enumerate(attr.GetPropertyStack(time)):
            entry = _opinion(spec.layer, spec.path, rank, arcs)
            entry["value"] = jsonify(spec.default)
            entry["time_samples"] = spec.layer.GetNumTimeSamplesForPath(spec.path)
            opinions.append(entry)
        winning = {"value": jsonify(attr.Get(time))}
    else:
        for rank, spec in enumerate(prim.GetPrimStack()):
            entry = _opinion(spec.layer, spec.path, rank, arcs)
            entry["specifier"] = str(spec.specifier).rsplit(".", 1)[-1]
            entry["type"] = spec.typeName or None
            opinions.append(entry)
        winning = {"type": str(prim.GetTypeName()) or None}

    return {
        "lop": node.path(),
        "path": str(prim.GetPath()),
        "attribute": attribute,
        "winning": winning,
        "opinion_count": len(opinions),
        "opinions": opinions,
        "arcs": sorted(
            (a for a in arcs.values()),
            key=lambda a: (a["arc"], a["target_path"]),
        ),
    }


def _opinion(layer, path, rank: int, arcs: dict) -> dict[str, Any]:
    """One opinion - the layer, the LOP node that made that layer, and the arc it came through."""
    brief = layer_brief(layer)
    key = (layer.identifier, str(path.GetPrimPath()))
    return {
        "rank": rank,
        "strongest": rank == 0,
        "layer": brief["identifier"],
        "label": brief["label"],
        "anonymous": brief["anonymous"],
        "editor_nodes": brief["editor_nodes"],
        "file": Path(layer.realPath).name if layer.realPath else None,
        "spec_path": str(path),
        "arc": arcs.get(key, {}).get("arc"),
        "arc_introduced_at": arcs.get(key, {}).get("introducing_path"),
    }
