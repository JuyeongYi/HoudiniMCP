"""Scene-wide attribute visualizer tools.

When checking geometry by eye, shape alone does not reveal everything. How an attribute is
distributed across values can only be seen as color. This module attaches viewport visualizers
so that viewport_snapshot can show that color.

Only **scene-wide (Scene category)** visualizers are created - the ones in the Visualizers tab of
Display Options, which work whichever node is displayed. The Node category, which attaches to a node, is not
used (user decision): it would have to be re-attached every time the display node changes,
and one attribute could not be viewed alternately across several nodes.

`hou.viewportVisualizers` exists only in a UI session. It does not exist at all in hython,
so it can be used only in a Houdini launched with the GUI.

The vis_color parameter values were confirmed by measurement.

    class      vertex / point / primitive / detail / auto
    colortype  attribasis / attribramped / constant / random / attribrandom
    rangespec  auto / min-max / center-width

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

GEOMETRY_CLASSES = ("vertex", "point", "primitive", "detail", "auto")
COLOR_MODES = ("attribasis", "attribramped", "constant", "random", "attribrandom")
RANGE_MODES = ("auto", "min-max", "center-width")

COLOR_TYPE = "vis_color"


def _require_ui() -> Any:
    """Get the visualizer module. It exists only in a UI session."""
    if not hou.isUIAvailable():
        raise RuntimeError(
            "No UI in this session, so visualizers are unavailable. "
            "Run Houdini with the GUI."
        )
    visualizers = getattr(hou, "viewportVisualizers", None)
    if visualizers is None:
        raise RuntimeError("hou.viewportVisualizers not found. Run Houdini with the GUI.")
    return visualizers


SCOPE = "scene"


def _describe(vis: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "scope": SCOPE,
        "name": vis.name(),
        "label": vis.label(),
        "type": vis.type().name(),
        "active": bool(vis.isActive()),
    }
    # These parameters do not exist unless it is vis_color.
    for parm in ("attrib", "class", "colortype", "rangespec"):
        try:
            entry[parm] = vis.evalParmAsString(parm)
        except hou.OperationFailed:
            pass
    return entry


def _all(visualizers: Any) -> list[Any]:
    return list(visualizers.visualizers(category=hou.viewportVisualizerCategory.Scene))


def _find(visualizers: Any, name: str) -> Any | None:
    for vis in _all(visualizers):
        if vis.name() == name:
            return vis
    return None


def _require(visualizers: Any, name: str) -> Any:
    vis = _find(visualizers, name)
    if vis is None:
        names = [v.name() for v in _all(visualizers)]
        raise ValueError(
            f"No such scene visualizer: {name}. "
            f"Existing: {', '.join(names) or '(none)'}. Check with list_visualizers."
        )
    return vis


@tool()
@undoable("Visualize attribute")
def visualize_attribute(
    attribute: str,
    label: str,
    name: str | None = None,
    geometry_class: Literal["vertex", "point", "primitive", "detail", "auto"] = "point",
    color_mode: Literal["attribasis", "attribramped", "constant", "random", "attribrandom"] = "attribramped",
    range_mode: Literal["auto", "min-max", "center-width"] = "auto",
    min_value: float | None = None,
    max_value: float | None = None,
) -> dict[str, Any]:
    """Show an attribute as colour in the viewport.

    Take a viewport_snapshot afterwards to see how the values are distributed. An
    existing visualizer with the same name is updated instead of duplicated. It is
    created scene-wide (Display Options > Visualizers), so it works whichever node is
    displayed.

    Args:
        attribute: Attribute to display. Example: Cd, density, cluster
        label: Name shown in the viewport toolbar. Write it in English.
        name: Internal name. Defaults to the attribute name.
        geometry_class: vertex / point / primitive / detail / auto.
            Must match the class the attribute actually lives in, or no colour shows.
        color_mode: attribasis (vector used directly as colour) / attribramped (ramp) /
            constant / random / attribrandom
        range_mode: auto / min-max / center-width
        min_value: Lower bound when range_mode is min-max.
        max_value: Upper bound when range_mode is min-max.
    """
    if geometry_class not in GEOMETRY_CLASSES:
        raise ValueError(
            f"geometry_class must be one of {', '.join(GEOMETRY_CLASSES)}: "
            f"{geometry_class!r}"
        )
    if color_mode not in COLOR_MODES:
        raise ValueError(
            f"color_mode must be one of {', '.join(COLOR_MODES)}: {color_mode!r}"
        )
    if range_mode not in RANGE_MODES:
        raise ValueError(
            f"range_mode must be one of {', '.join(RANGE_MODES)}: {range_mode!r}"
        )

    visualizers = _require_ui()
    vis_name = name or attribute

    vis = _find(visualizers, vis_name)
    if vis is None:
        vis = visualizers.createVisualizer(
            visualizers.type(COLOR_TYPE), category=hou.viewportVisualizerCategory.Scene
        )
        vis.setName(vis_name)

    vis.setLabel(label)
    vis.setParm("attrib", attribute)
    vis.setParm("class", geometry_class)
    vis.setParm("colortype", color_mode)
    vis.setParm("rangespec", range_mode)
    if min_value is not None:
        vis.setParm("minscalar", min_value)
    if max_value is not None:
        vis.setParm("maxscalar", max_value)
    vis.setIsActive(True)

    return _describe(vis)


@tool()
def list_visualizers() -> dict[str, Any]:
    """List the scene-wide visualizers."""
    visualizers = _require_ui()
    found = _all(visualizers)
    return {"scope": SCOPE, "count": len(found), "visualizers": [_describe(v) for v in found]}


@tool()
@undoable("Toggle visualizer")
def set_visualizer_active(name: str, active: bool = True) -> dict[str, Any]:
    """Turn a visualizer on or off.

    Args:
        name: Visualizer name (see list_visualizers).
        active: True to turn on, False to turn off.
    """
    visualizers = _require_ui()
    vis = _require(visualizers, name)
    vis.setIsActive(bool(active))
    return _describe(vis)


@tool()
@undoable("Remove visualizer")
def remove_visualizer(name: str) -> dict[str, str]:
    """Delete a visualizer.

    Args:
        name: Visualizer name (see list_visualizers).
    """
    visualizers = _require_ui()
    vis = _require(visualizers, name)
    vis.destroy()
    return {"scope": SCOPE, "removed": name}
