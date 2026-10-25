"""Composition arcs: references, payloads, sublayers, variants, inherits.

Reads use `Usd.PrimCompositionQuery`. Writes create the LOP node for each arc
- `reference`, `sublayer`, `setvariant`. The reason arcs are not stamped directly into the stage
is that they would not remain as nodes and would vanish on recook.
"""

from __future__ import annotations

from typing import Any, Literal, get_args

from houdini_mcp import tool, undoable

from . import _paths as paths
from .usdcommon import (
    arc_brief,
    insert_lop,
    node_report,
    prim_at,
    resolve_lop,
    stage_of,
)

DEFAULT_LOP = "/stage"

ReferenceType = Literal["file", "payload", "prim", "inherit", "specialize"]
"""The reftype tokens of the `reference` LOP. Exactly as confirmed by measurement."""

REF_TYPES = get_args(ReferenceType)

ArcType = Literal[
    "reference", "payload", "variant", "inherit", "specialize", "relocate", "root"
]
"""`Pcp.ArcType*.displayName` values (measured on 22.0.368)."""


@tool()
def composition_arcs(
    lop: str = DEFAULT_LOP,
    primpath: str = "/",
    arc_types: list[ArcType] | None = None,
    include_ancestral: bool = True,
) -> dict[str, Any]:
    """List every composition arc on a prim: what was pulled in, and from where.

    Uses `Usd.PrimCompositionQuery`. This information is not available from node
    parameters, notably arcs on an ancestor prim that bring in their children (ancestral).

    Args:
        lop: LOP node or LOP network path.
        primpath: Prim path.
        arc_types: Only these arc types, from reference, payload, variant, inherit,
            specialize, relocate, root. E.g. ["reference", "variant"]. Omit for all.
        include_ancestral: False drops arcs inherited from ancestors, leaving only
            those authored directly on this prim.
    """
    from pxr import Usd

    node = resolve_lop(lop)
    prim = prim_at(stage_of(node), primpath)

    arcs = []
    for arc in Usd.PrimCompositionQuery(prim).GetCompositionArcs():
        brief = arc_brief(arc)
        if arc_types and brief["arc"] not in arc_types:
            continue
        if not include_ancestral and brief["ancestral"]:
            continue
        arcs.append(brief)

    by_type: dict[str, int] = {}
    for brief in arcs:
        by_type[brief["arc"]] = by_type.get(brief["arc"], 0) + 1

    return {
        "lop": node.path(),
        "path": str(prim.GetPath()),
        "count": len(arcs),
        "by_type": by_type,
        "arcs": arcs,
    }


@tool()
@undoable("Set variant")
def set_variant(
    lop: str,
    primpath: str,
    variant_set: str,
    variant: str,
    comment: str,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Select a variant by inserting a `setvariant` LOP.

    Find the available variant sets and choices in `variant_sets` from prim_info. After
    selecting, the stage is re-read and the actual selection and prim count change are returned.

    Args:
        lop: Input LOP node path.
        primpath: Prim that owns the variant set.
        variant_set: Variant set name.
        variant: Variant to select.
        comment: Why this variant. Stored as the node comment (English).
        node_name: Name of the created node. Omit to derive it from the variant set name.
    """
    node = resolve_lop(lop)
    prim = prim_at(stage_of(node), primpath)

    variant_sets = prim.GetVariantSets()
    if variant_set not in variant_sets.GetNames():
        raise ValueError(
            f"{primpath} has no variant set {variant_set!r}. "
            f"Available: {', '.join(variant_sets.GetNames()) or '(none)'}"
        )
    choices = variant_sets.GetVariantSet(variant_set).GetVariantNames()
    if variant not in choices:
        raise ValueError(
            f"Variant set {variant_set!r} has no variant {variant!r}. "
            f"Choices: {', '.join(choices)}"
        )

    created, _ = insert_lop(
        node, "setvariant", node_name or f"pick_{variant_set}", comment
    )
    created.parm("num_variants").set(1)
    created.parm("primpattern1").set(primpath)
    created.parm("variantset1").set(variant_set)
    created.parm("variantname1").set(variant)

    after = prim_at(stage_of(created), primpath)
    return node_report(
        created,
        {
            "path": primpath,
            "variant_set": variant_set,
            "selection": after.GetVariantSets()
            .GetVariantSet(variant_set)
            .GetVariantSelection(),
            "prim_counts": created.stagePrimStats(),
        },
    )


@tool()
@undoable("Add reference")
def add_reference(
    lop: str,
    primpath: str,
    comment: str,
    file_path: str | None = None,
    reference_type: ReferenceType = "file",
    source_prim: str | None = None,
    create_prims: bool = True,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Add a reference, payload, inherit or specialize arc by inserting a `reference` LOP.

    Two kinds of arc:

        file / payload               pull in an external USD file; needs file_path.
        prim / inherit / specialize  pull in a prim of the same stage; needs source_prim
                                     and does not use file_path.

    The result reports what actually came in: prim counts and the immediate children.
    Use prim_origin to see where values come from.

    Args:
        lop: Input LOP node path.
        primpath: Prim to author the arc on, e.g. /world/props/chair.
        comment: What this arc is. Stored as the node comment (English).
        file_path: USD file to pull in. Only for file / payload.
        reference_type: "file" (reference), "payload" (deferred load), "prim" (a prim in
            the same stage), "inherit" or "specialize".
        source_prim: For file / payload, the prim to pull from the file (defaults to the
            file's defaultPrim). For prim / inherit / specialize, the source prim path in
            the same stage (required).
        create_prims: Create the target prim if it does not exist.
        node_name: Name of the created node. Omit to derive it from the target prim name.
    """
    if reference_type not in REF_TYPES:
        raise ValueError(
            f"Invalid reference_type: {reference_type!r}. "
            f"Use one of: {', '.join(REF_TYPES)}."
        )

    node = resolve_lop(lop)
    from_file = reference_type in ("file", "payload")

    if from_file:
        if not file_path:
            raise ValueError(
                f"reference_type={reference_type!r} requires file_path. "
                f"To pull in a prim from the same stage, set reference_type to "
                f"'prim' / 'inherit' / 'specialize' and pass source_prim."
            )
        # A missing file silently becomes an empty prim, so catch it here beforehand.
        try:
            paths.require_file(file_path)
        except ValueError as exc:
            raise ValueError(
                f"{exc} Check the USD file path (.usd/.usda/.usdc/.usdz). "
                f"Houdini variables such as $HIP are allowed."
            ) from exc
    else:
        if not source_prim:
            raise ValueError(
                f"reference_type={reference_type!r} requires source_prim: the "
                f"source prim path in the same stage. To pull in an external file, "
                f"set reference_type to 'file' or 'payload' and pass file_path."
            )
        prim_at(stage_of(node), source_prim)

    leaf = primpath.rstrip("/").rsplit("/", 1)[-1] or "root"
    created, _ = insert_lop(node, "reference", node_name or f"ref_{leaf}", comment)
    created.parm("num_files").set(1)
    created.parm("primpath1").set(primpath)
    created.parm("reftype1").set(reference_type)
    created.parm("createprims1").set("on" if create_prims else "off")
    if from_file:
        created.parm("filepath1").set(paths.to_parm(file_path))
    if source_prim:
        # An empty string means "use the path below as is" (not automaticPrim/defaultPrim).
        created.parm("filerefprim1").set("")
        created.parm("filerefprimpath1").set(source_prim)

    stage = stage_of(created)
    prim = stage.GetPrimAtPath(primpath)

    return node_report(
        created,
        {
            "path": primpath,
            "file": file_path,
            "source_prim": source_prim,
            "reference_type": reference_type,
            "resolved": bool(prim),
            "children": [c.GetName() for c in prim.GetChildren()] if prim else [],
            "prim_counts": created.stagePrimStats(),
        },
    )


@tool()
@undoable("Add sublayer")
def add_sublayer(
    lop: str,
    file_path: str,
    comment: str,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Add a USD file as a sublayer by inserting a `sublayer` LOP.

    Unlike a reference, a sublayer stacks the whole file onto the root layer stack, so
    prim paths stay as authored; use it to merge entire scenes. To bring content under a
    specific prim, use add_reference.

    Args:
        lop: Input LOP node path.
        file_path: USD file to add.
        comment: What this layer is. Stored as the node comment (English).
        node_name: Name of the created node. Omit to derive it from the file name.
    """
    node = resolve_lop(lop)

    try:
        expanded = paths.require_file(file_path)
    except ValueError as exc:
        raise ValueError(
            f"{exc} Check the USD file path (.usd/.usda/.usdc/.usdz)."
        ) from exc

    stem = expanded.stem or "layer"
    created, _ = insert_lop(node, "sublayer", node_name or f"sub_{stem}", comment)
    created.parm("num_files").set(1)
    created.parm("filepath1").set(paths.to_parm(file_path))

    stage = stage_of(created)
    return node_report(
        created,
        {
            "file": paths.describe(file_path),
            "root_sublayers": list(stage.GetRootLayer().subLayerPaths),
            "prim_counts": created.stagePrimStats(),
        },
    )
