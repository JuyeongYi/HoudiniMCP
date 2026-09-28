"""어트리뷰트 비주얼라이저를 다루는 툴들.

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
            "UI 가 없는 세션이라 비주얼라이저를 다룰 수 없습니다. "
            "Houdini 를 GUI 로 실행하세요."
        )
    visualizers = getattr(hou, "viewportVisualizers", None)
    if visualizers is None:
        raise RuntimeError("hou.viewportVisualizers 를 찾지 못했습니다.")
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
            f"씬에 그런 비주얼라이저가 없습니다: {name}. "
            f"있는 것: {', '.join(names) or '(없음)'}. list_visualizers 로 확인하세요."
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
    """어트리뷰트를 뷰포트에 색으로 표시한다.

    붙인 뒤 viewport_snapshot 을 찍으면 값이 어떻게 퍼져 있는지 볼 수 있다.
    같은 이름이 이미 있으면 새로 만들지 않고 고쳐 쓴다. 씬 전역(Display Options
    의 Visualizers)에 만들어지므로 어느 노드를 표시하든 동작한다.

    Args:
        attribute: 표시할 어트리뷰트 이름. 예: Cd, density, cluster
        label: 뷰포트 툴바에 뜨는 이름. 영어로 쓴다.
        name: 내부 이름. 생략하면 어트리뷰트 이름을 쓴다.
        geometry_class: vertex / point / primitive / detail / auto.
            어트리뷰트가 실제로 있는 클래스와 맞아야 색이 나온다.
        color_mode: attribasis(벡터를 그대로 색으로) / attribramped(램프) /
            constant / random / attribrandom
        range_mode: auto / min-max / center-width
        min_value: range_mode 가 min-max 일 때 하한.
        max_value: range_mode 가 min-max 일 때 상한.
    """
    if geometry_class not in GEOMETRY_CLASSES:
        raise ValueError(
            f"geometry_class 는 {', '.join(GEOMETRY_CLASSES)} 중 하나여야 합니다: "
            f"{geometry_class!r}"
        )
    if color_mode not in COLOR_MODES:
        raise ValueError(
            f"color_mode 는 {', '.join(COLOR_MODES)} 중 하나여야 합니다: {color_mode!r}"
        )
    if range_mode not in RANGE_MODES:
        raise ValueError(
            f"range_mode 는 {', '.join(RANGE_MODES)} 중 하나여야 합니다: {range_mode!r}"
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
    """씬 전역 비주얼라이저를 나열한다."""
    visualizers = _require_ui()
    found = _all(visualizers)
    return {"scope": SCOPE, "count": len(found), "visualizers": [_describe(v) for v in found]}


@tool()
@undoable("Toggle visualizer")
def set_visualizer_active(name: str, active: bool = True) -> dict[str, Any]:
    """비주얼라이저를 켜거나 끈다.

    Args:
        name: 비주얼라이저 이름.
        active: 켤지 끌지.
    """
    visualizers = _require_ui()
    vis = _require(visualizers, name)
    vis.setIsActive(bool(active))
    return _describe(vis)


@tool()
@undoable("Remove visualizer")
def remove_visualizer(name: str) -> dict[str, str]:
    """비주얼라이저를 지운다.

    Args:
        name: 비주얼라이저 이름.
    """
    visualizers = _require_ui()
    vis = _require(visualizers, name)
    vis.destroy()
    return {"scope": SCOPE, "removed": name}
