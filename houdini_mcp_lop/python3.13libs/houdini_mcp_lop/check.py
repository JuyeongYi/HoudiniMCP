"""Stage validation: find what is missing before rendering.

Sweeps the most common USD mistakes at once. Everything is checked on the stage after composition has finished,
so it can catch the case "the node parameters are right but the result is odd".

Each item gives both what is wrong and **how to fix it**. There are three severities.

    error    As is, the render fails or comes out blank
    warning  May be intentional, but is usually a mistake
    info     Good to know
"""

from __future__ import annotations

from typing import Any

from houdini_mcp import tool

from .usdcommon import HOUDINI_LAYER_INFO, resolve_lop, stage_of

DEFAULT_LOP = "/stage"

PER_CATEGORY = 20
"""Upper limit of prims to report per item. Hundreds of thousands can have the same problem."""


def _issue(severity: str, kind: str, message: str, fix: str, paths: list[str]):
    return {
        "severity": severity,
        "kind": kind,
        "message": message,
        "fix": fix,
        "count": len(paths),
        "paths": paths[:PER_CATEGORY],
        "truncated": len(paths) > PER_CATEGORY,
    }


@tool()
def validate_stage(
    lop: str = DEFAULT_LOP,
    check_materials: bool = True,
) -> dict[str, Any]:
    """Scan the stage for common problems: unresolved asset paths, empty prims, missing bindings, no lights.

    Start here before rendering or when the output comes out empty. Each issue has
    severity (error/warning/info), a message and a fix. Cameras, render settings and
    render readiness are not checked here; use validate_render (render package).

    Args:
        lop: LOP node or LOP network path.
        check_materials: Also report geometry with no material binding. Creating and
            fixing materials is done with the mat package tools.
    """
    from pxr import Usd, UsdGeom, UsdLux, UsdRender, UsdShade

    node = resolve_lop(lop)
    stage = stage_of(node)

    unresolved: list[str] = []
    empty: list[str] = []
    unbound: list[str] = []
    no_extent: list[str] = []
    inactive: list[str] = []
    invisible: list[str] = []
    lights: list[str] = []
    cameras: list[str] = []
    render_settings: list[str] = []
    total = 0

    # Inactive prims have to be examined too in order to answer "why can't I see it".
    predicate = Usd.PrimIsDefined & ~Usd.PrimIsAbstract
    for prim in Usd.PrimRange(stage.GetPseudoRoot(), predicate):
        if prim.IsPseudoRoot() or prim.GetTypeName() == HOUDINI_LAYER_INFO:
            continue
        total += 1
        path = str(prim.GetPath())

        if not prim.IsActive():
            inactive.append(path)
            continue

        if prim.IsA(UsdLux.BoundableLightBase) or prim.IsA(
            UsdLux.NonboundableLightBase
        ):
            lights.append(path)
        if prim.IsA(UsdGeom.Camera):
            cameras.append(path)
        if prim.IsA(UsdRender.Settings):
            render_settings.append(path)

        # If the asset path does not resolve, both textures and references silently disappear.
        for attr in prim.GetAttributes():
            if not attr.HasAuthoredValue():
                continue
            value = attr.Get()
            if hasattr(value, "path") and hasattr(value, "resolvedPath"):
                if value.path and not value.resolvedPath:
                    unresolved.append(f"{path}.{attr.GetName()} -> {value.path}")

        imageable = UsdGeom.Imageable(prim)
        if imageable and imageable.ComputeVisibility() == UsdGeom.Tokens.invisible:
            invisible.append(path)

        boundable = UsdGeom.Boundable(prim)
        if boundable and not boundable.GetExtentAttr().HasAuthoredValue():
            no_extent.append(path)

        if check_materials and prim.IsA(UsdGeom.Gprim):
            bound = UsdShade.MaterialBindingAPI(prim).ComputeBoundMaterial()[0]
            if not bound:
                unbound.append(path)

        type_name = str(prim.GetTypeName())
        if (
            type_name in ("", "Xform", "Scope")
            and not prim.GetChildren()
            and not any(a.HasAuthoredValue() for a in prim.GetAttributes())
        ):
            empty.append(path)

    issues: list[dict[str, Any]] = []

    if node.errors():
        issues.append(
            _issue(
                "error",
                "cook_error",
                f"{node.path()} has cook errors.",
                "Read the error messages (see errors below) and fix that node.",
                list(node.errors()),
            )
        )

    if unresolved:
        issues.append(
            _issue(
                "error",
                "unresolved_asset",
                "Some asset paths do not resolve; textures or references silently drop out.",
                "Check that the file exists and, for relative paths, that it is correct "
                "relative to the layer. Use prim_origin to find which layer authored the path.",
                unresolved,
            )
        )

    if not stage.GetDefaultPrim():
        issues.append(
            _issue(
                "warning",
                "no_default_prim",
                "No defaultPrim is set. When another scene references this stage, it "
                "cannot tell which prim to use.",
                "Set Default Primitive on a configurelayer LOP, or decide which "
                "top-level prim serves as the asset.",
                [],
            )
        )

    if empty:
        issues.append(
            _issue(
                "warning",
                "empty_prim",
                "Some prims are empty (no children and no authored values).",
                "Check whether they were left unfinished. Ignore them if they are intentional groups.",
                empty,
            )
        )

    if no_extent:
        issues.append(
            _issue(
                "warning",
                "no_extent",
                "Some geometry has no extent, which breaks viewport framing and bound culling.",
                "Let a UsdGeom-related LOP compute the extent, or set it directly "
                "with set_usd_attribute.",
                no_extent,
            )
        )

    if check_materials and unbound:
        issues.append(
            _issue(
                "warning",
                "unbound_geometry",
                "Some geometry has no material bound; it renders with the renderer's default shader.",
                "Create and bind a material with the mat package tools.",
                unbound,
            )
        )

    if not lights:
        issues.append(
            _issue(
                "warning",
                "no_lights",
                "There are no lights; most renderers produce a black image.",
                "For a quick check, use create_light_rig(target=..., camera=...) to make "
                "a 3-point rig plus an environment dome in one call; for final lighting, "
                "build lights one at a time with create_light.",
                [],
            )
        )

    if invisible:
        issues.append(
            _issue(
                "info",
                "invisible",
                "Some prims are set invisible.",
                "If unintended, set the visibility attribute back to inherited.",
                invisible,
            )
        )

    if inactive:
        issues.append(
            _issue(
                "info",
                "inactive",
                "Some prims are inactive; they drop out of the stage together with their children.",
                "If unintended, re-enable with set_prim_active(active=True), or find "
                "which node deactivates them with prim_origin.",
                inactive,
            )
        )

    severity_counts: dict[str, int] = {}
    for issue in issues:
        severity_counts[issue["severity"]] = severity_counts.get(issue["severity"], 0) + 1

    return {
        "lop": node.path(),
        "prims_checked": total,
        "light_count": len(lights),
        "camera_count": len(cameras),
        "render_settings_count": len(render_settings),
        "issue_count": len(issues),
        "by_severity": severity_counts,
        "issues": issues,
        "errors": list(node.errors()),
        "warnings": list(node.warnings()),
        "next": (
            "For cameras, render settings and render readiness, run "
            f"validate_render('{node.path()}') (render package)."
        ),
    }
