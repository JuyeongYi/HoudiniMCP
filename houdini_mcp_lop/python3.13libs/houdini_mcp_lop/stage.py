"""Read-only queries on the composed USD stage: summary, hierarchy, search, prim details.

Read-only. Everything looks at the `pxr.Usd.Stage` that `hou.LopNode.stage()` gives.
It does not look at LOP node parameters - parameters are instructions before composition, not
the result.

Stages are big. Hundreds of thousands of prims are common, so every traversal tool has depth and count
limits. When a limit is hit, `truncated` is attached to the result.

For a light prim, prim_info also gives a `light` section (values, shaping, shadow, linking, world position and direction).
There is no separate light-specific query tool - there is one entry point for looking at a prim.
The section's keys are USD names, so they can be fed back as is into set_usd_attribute(values=...).
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool

from ._lightcommon import light_section
from .usdcommon import (
    HOUDINI_LAYER_INFO,
    brief_prim,
    jsonify,
    prim_at,
    resolve_lop,
    stage_of,
)

DEFAULT_LOP = "/stage"
"""Default path of the LOP network. If a network is given, the display node's stage is used."""

Traversal = Literal["default", "all", "defined", "active", "loaded"]
"""Traversal conditions of find_prims. Corresponds to hou.lopTraversalDemands."""

MAX_PROTOTYPES = 20
"""Upper limit of PointInstancer prototype paths prim_info returns."""


def _predicate(include_inactive: bool, include_unloaded: bool):
    """Build the predicate to give to `Usd.PrimRange`.

    The default is `Usd.PrimDefaultPredicate` - only active, defined and loaded prims.
    When debugging, inactive prims need to be seen too.
    """
    from pxr import Usd

    predicate = Usd.PrimIsDefined & ~Usd.PrimIsAbstract
    if not include_inactive:
        predicate = predicate & Usd.PrimIsActive
    if not include_unloaded:
        predicate = predicate & Usd.PrimIsLoaded
    return predicate


@tool()
def stage_info(lop: str = DEFAULT_LOP, frame: float | None = None) -> dict[str, Any]:
    """Summarize the stage: prim count, per-type distribution, layer count, up axis, units, time range.

    Start here when looking at a stage for the first time; knowing which types exist
    tells you what to search for with find_prims.

    Args:
        lop: LOP node path. A LOP network (default /stage) uses its display node's stage.
        frame: Inspect the stage cooked at this frame. Omit for the current frame.
    """
    from pxr import UsdGeom

    node = resolve_lop(lop)
    stage = stage_of(node, frame)

    default_prim = stage.GetDefaultPrim()
    root = stage.GetRootLayer()

    return {
        "lop": node.path(),
        "comment": node.comment(),
        "prim_counts": node.stagePrimStats(do_kind_counts=True),
        "up_axis": str(UsdGeom.GetStageUpAxis(stage)),
        "meters_per_unit": UsdGeom.GetStageMetersPerUnit(stage),
        "time_codes_per_second": stage.GetTimeCodesPerSecond(),
        "frames_per_second": stage.GetFramesPerSecond(),
        "has_authored_time_range": stage.HasAuthoredTimeCodeRange(),
        "start_time_code": stage.GetStartTimeCode(),
        "end_time_code": stage.GetEndTimeCode(),
        "default_prim": str(default_prim.GetPath()) if default_prim else None,
        "root_layer": root.identifier,
        "root_sublayers": list(root.subLayerPaths),
        "layer_stack_size": len(stage.GetLayerStack()),
        "errors": list(node.errors()),
        "warnings": list(node.warnings()),
    }


@tool()
def list_prims(
    lop: str = DEFAULT_LOP,
    root: str = "/",
    depth: int = 2,
    limit: int = 200,
    include_inactive: bool = False,
    frame: float | None = None,
) -> dict[str, Any]:
    """Walk the prim hierarchy with depth and count limits.

    Use it to learn the shape of the scene graph. When a limit is hit, `truncated` is
    True; move root deeper and look in pieces.

    Args:
        lop: LOP node or LOP network path.
        root: Prim path to start from. "/" is the whole stage.
        depth: How many levels to descend below root. 1 returns only immediate children.
        limit: Maximum number of prims returned. Stages are large, so always set it.
        include_inactive: True also includes inactive prims.
        frame: Inspect the stage cooked at this frame.
    """
    from pxr import Usd

    node = resolve_lop(lop)
    stage = stage_of(node, frame)

    start = stage.GetPseudoRoot() if root in ("", "/") else prim_at(stage, root)
    base_depth = start.GetPath().pathElementCount

    rng = Usd.PrimRange(start, _predicate(include_inactive, True))
    prims: list[dict[str, Any]] = []
    truncated = False

    for prim in rng:
        if prim == start or prim.GetTypeName() == HOUDINI_LAYER_INFO:
            continue
        level = prim.GetPath().pathElementCount - base_depth
        if level > depth:
            rng.PruneChildren()
            continue
        if len(prims) >= limit:
            truncated = True
            break
        prims.append(brief_prim(prim))

    return {
        "lop": node.path(),
        "root": root,
        "depth": depth,
        "count": len(prims),
        "truncated": truncated,
        "prims": prims,
    }


@tool()
def find_prims(
    lop: str = DEFAULT_LOP,
    pattern: str = "/**",
    limit: int = 200,
    traversal: Traversal = "default",
) -> dict[str, Any]:
    """Find prims with a Houdini prim pattern.

    Uses `hou.LopSelectionRule`; besides wildcards, predicates work too.

        /world/**                   everything under /world
        %type:Sphere                all Sphere prims
        %type:UsdLuxDistantLight    all distant lights
        /world/lights/*             one level only
        %kind:component             by kind
        /world/** & %type:Mesh      intersection

    Args:
        lop: LOP node or LOP network path.
        pattern: Prim pattern, e.g. "/world/**", "%type:Mesh", "/world/** & %kind:component".
        limit: Maximum number of prims returned.
        traversal: Traversal condition: "default" (active, defined, loaded), "all"
            (everything including inactive), "defined", "active" or "loaded".
    """
    node = resolve_lop(lop)
    stage = stage_of(node)

    demands = {
        "default": hou.lopTraversalDemands.Default,
        "all": hou.lopTraversalDemands.NoDemands,
        "defined": hou.lopTraversalDemands.Defined,
        "active": hou.lopTraversalDemands.Active,
        "loaded": hou.lopTraversalDemands.Loaded,
    }
    if traversal not in demands:
        raise ValueError(
            f"Invalid traversal: {traversal!r}. "
            f"Use one of: {', '.join(sorted(demands))}."
        )

    rule = hou.LopSelectionRule()
    rule.setPathPattern(pattern)
    rule.setTraversalDemands(demands[traversal])

    try:
        paths = rule.expandedPaths(node)
    except hou.Error as exc:
        raise ValueError(
            f"Could not expand the pattern: {pattern!r} ({exc}). "
            f"Check that it looks like '/world/**' or '%type:Sphere'."
        ) from exc

    error = rule.lastError()
    prims = [brief_prim(stage.GetPrimAtPath(p)) for p in paths[:limit]]

    return {
        "lop": node.path(),
        "pattern": pattern,
        "count": len(prims),
        "total_matched": len(paths),
        "truncated": len(paths) > limit,
        "pattern_error": error or None,
        "prims": prims,
    }


@tool()
def prim_info(
    lop: str = DEFAULT_LOP,
    primpath: str = "/",
    include_attributes: bool = True,
    frame: float | None = None,
) -> dict[str, Any]:
    """Show everything about one prim: type, schemas, visibility, bounds, material binding, variants, and light settings for a light.

    This is the state after composition; use prim_origin to see where values come from.
    Variant sets appear in `variant_sets` with choices and the current selection (change
    with set_variant). A PointInstancer adds `instancer` with prototypes and instance
    count. For all properties a type or API schema defines, use usd_schema_info.

    A UsdLux light adds `light`:
    - `light_type`: sphere, point, disk, rect, cylinder, distant or dome (as in
      create_light), otherwise the prim type.
    - `attributes`: intensity, exposure, color, color temperature, normalize, diffuse,
      specular and the shape values of this light type (inputs:radius, inputs:width,
      inputs:height, inputs:length, inputs:angle, inputs:texture:file).
    - `shaping` / `shadow`: `applied` (whether ShapingAPI / ShadowAPI is on the prim)
      and their `attributes` (inputs:shaping:cone:angle, inputs:shadow:enable ...);
      when the API is not applied these are the schema defaults.
    - `light_link` / `shadow_link`: include_root, includes and excludes of the linking
      collections (change them with set_light_link).
    - `world_position` and `world_direction` (lights shine along local -Z).
    Attribute keys are USD names, so edited values can go straight back to
    set_usd_attribute(values={...}), which also applies ShapingAPI / ShadowAPI when needed.

    Args:
        lop: LOP node or LOP network path.
        primpath: Prim path, e.g. /world/ball.
        include_attributes: True also lists attribute names and whether they have
            values. Read the values with get_usd_attribute.
        frame: Inspect the stage cooked at this frame.
    """
    from pxr import Usd, UsdGeom, UsdLux, UsdShade

    node = resolve_lop(lop)
    stage = stage_of(node, frame)
    prim = prim_at(stage, primpath)
    time = Usd.TimeCode(frame) if frame is not None else Usd.TimeCode.Default()

    info: dict[str, Any] = {
        "lop": node.path(),
        "path": str(prim.GetPath()),
        "name": prim.GetName(),
        "type": str(prim.GetTypeName()) or None,
        "specifier": str(prim.GetSpecifier()).rsplit(".", 1)[-1],
        "kind": Usd.ModelAPI(prim).GetKind() or None,
        "active": prim.IsActive(),
        "loaded": prim.IsLoaded(),
        "instanceable": prim.IsInstanceable(),
        "is_instance": prim.IsInstance(),
        "has_payload": prim.HasAuthoredPayloads(),
        "applied_schemas": list(prim.GetAppliedSchemas()),
        "children": [child.GetName() for child in prim.GetChildren()],
        "documentation": prim.GetDocumentation() or None,
    }

    imageable = UsdGeom.Imageable(prim)
    if imageable:
        info["visibility"] = str(imageable.ComputeVisibility())
        info["purpose"] = str(imageable.ComputePurpose())
        cache = UsdGeom.BBoxCache(
            time, [UsdGeom.Tokens.default_, UsdGeom.Tokens.render]
        )
        rng = cache.ComputeWorldBound(prim).ComputeAlignedRange()
        info["world_bbox"] = (
            None if rng.IsEmpty() else [list(rng.GetMin()), list(rng.GetMax())]
        )

    xformable = UsdGeom.Xformable(prim)
    if xformable:
        info["xform_ops"] = [op.GetOpName() for op in xformable.GetOrderedXformOps()]

    if prim.IsA(UsdGeom.PointInstancer):
        instancer = UsdGeom.PointInstancer(prim)
        prototypes = [str(p) for p in instancer.GetPrototypesRel().GetTargets()]
        indices = instancer.GetProtoIndicesAttr().Get(time)
        info["instancer"] = {
            "prototype_count": len(prototypes),
            "prototypes": prototypes[:MAX_PROTOTYPES],
            "instance_count": len(indices) if indices is not None else 0,
        }

    binding = UsdShade.MaterialBindingAPI(prim)
    if binding:
        bound = binding.ComputeBoundMaterial()[0]
        info["material_binding"] = str(bound.GetPath()) if bound else None

    variant_sets = prim.GetVariantSets()
    names = variant_sets.GetNames()
    if names:
        info["variant_sets"] = {
            name: {
                "selection": variant_sets.GetVariantSet(name).GetVariantSelection()
                or None,
                "variants": list(
                    variant_sets.GetVariantSet(name).GetVariantNames()
                ),
            }
            for name in names
        }

    if prim.HasAPI(UsdLux.LightAPI):
        info["light"] = light_section(prim, time)

    if include_attributes:
        info["attributes"] = [
            {
                "name": attr.GetName(),
                "type": str(attr.GetTypeName()),
                "authored": attr.HasAuthoredValue(),
                "time_varying": attr.ValueMightBeTimeVarying(),
            }
            for attr in prim.GetAttributes()
        ]
        info["relationships"] = [rel.GetName() for rel in prim.GetRelationships()]

    return info


@tool()
def prim_stats(
    lop: str = DEFAULT_LOP,
    primpath: str = "/",
    geometry_counts: bool = True,
    frame: float | None = None,
) -> dict[str, Any]:
    """Statistics under a prim: per-type counts, geometry amounts, kinds, payload load state.

    Houdini counts them in one pass on the C++ side, much faster than iterating in
    Python, and includes point and polygon counts.

    Args:
        lop: LOP node or LOP network path.
        primpath: Prim to compute statistics for. "/" is the whole stage.
        geometry_counts: True also counts points and polygons. Turn off if it is slow.
        frame: Inspect the stage cooked at this frame.
    """
    node = resolve_lop(lop)
    kwargs: dict[str, Any] = {
        "do_geometry_counts": geometry_counts,
        "do_kind_counts": True,
        "do_separate_purposes": True,
    }
    if primpath not in ("", "/"):
        # Check first that the path really exists, so a useful error goes out instead of empty statistics.
        prim_at(stage_of(node, frame), primpath)
        kwargs["primpath"] = primpath
    if frame is not None:
        kwargs["frame"] = frame

    return {
        "lop": node.path(),
        "primpath": primpath,
        "stats": jsonify(node.stagePrimStats(**kwargs)),
    }
