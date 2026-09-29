"""Scene-wide attribute visualizer tools.

지오메트리를 눈으로 확인할 때 형태만으로는 알 수 없는 것이 있다. 어트리뷰트가
어떤 값으로 퍼져 있는지는 색으로 봐야 안다. 이 모듈은 뷰포트 비주얼라이저를
붙여서, viewport_snapshot 으로 그 색을 볼 수 있게 한다.

비주얼라이저는 **씬 전역(Scene 카테고리)만** 만든다 - Display Options 의
Visualizers 탭에 있는 것으로, 어느 노드를 표시하든 동작한다. 노드에 붙는
Node 카테고리는 쓰지 않는다(사용자 결정): 표시 노드를 바꿀 때마다 다시 붙여야
하고, 어트리뷰트 하나를 여러 노드에서 번갈아 볼 수 없다.

`hou.viewportVisualizers` 는 UI 세션에만 있다. hython 에서는 아예 없으므로
GUI 로 띄운 Houdini 에서만 쓸 수 있다.

vis_color 파라미터 값은 실측으로 확인했다.

    class      vertex / point / primitive / detail / auto
    colortype  attribasis / attribramped / constant / random / attribrandom
    rangespec  auto / min-max / center-width

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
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
    """비주얼라이저 모듈을 얻는다. UI 세션에만 있다."""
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
    # vis_color 가 아니면 이 파라미터들이 없다.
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
