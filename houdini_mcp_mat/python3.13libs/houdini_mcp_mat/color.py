"""컬러 매니지먼트 툴. 목록을 하드코딩하지 않고 OCIO 설정에서 읽는다.

Houdini 22.0.368 은 PyOpenColorIO 2.5.0 을 번들하고 있다(실측 확인). 기본
설정은 ACES CG Config 다. 컬러스페이스 이름을 문자열로 넘겨받아 그대로 거는
대신, 설정에 실제로 있는 이름인지 확인한다.

주의할 점이 하나 있다. 셰이더의 filecolorspace 파라미터 메뉴는 설정의
표시 이름("sRGB Encoded Rec.709 (sRGB)")이 아니라 **별칭**("srgb_texture")을
쓴다. 그래서 둘 다 돌려주고, 둘 다 받는다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from .common import require_vop

COLORSPACE_PARMS = ("filecolorspace", "colorspace", "ocio_colorspace")
"""텍스처 노드가 컬러스페이스에 쓰는 파라미터 이름들."""


def _ocio():
    try:
        import PyOpenColorIO as ocio
    except Exception as exc:  # noqa: BLE001 - 번들이 깨진 경우
        raise RuntimeError(
            f"PyOpenColorIO 를 읽지 못했습니다. Houdini 설치가 온전한지 "
            f"확인하세요. ({exc})"
        ) from exc
    return ocio


def _colorspace_entries(config) -> list[dict[str, Any]]:
    entries = []
    for space in config.getColorSpaces():
        entries.append(
            {
                "name": space.getName(),
                "aliases": list(space.getAliases()),
                "family": space.getFamily(),
                "is_data": space.isData(),
            }
        )
    return entries


def _find_colorspace_parm(node: hou.VopNode, parm: str) -> hou.Parm:
    """노드의 컬러스페이스 파라미터. parm 을 비우면 흔한 이름을 차례로 찾는다."""
    target = node.parm(parm) if parm else None
    if target is None and not parm:
        for candidate in COLORSPACE_PARMS:
            target = node.parm(candidate)
            if target is not None:
                break
    if target is None:
        looked = parm or ", ".join(COLORSPACE_PARMS)
        raise ValueError(
            f"{node.path()} 에 컬러스페이스 파라미터가 없습니다. 찾아본 이름: {looked}. "
            f"list_parms 로 파라미터 이름을 확인하고 parm 으로 주세요."
        )
    return target


def _parm_menu(path: str, parm: str) -> dict[str, Any]:
    """파라미터 메뉴가 실제로 받는 값. path 가 비면 mtlximage 의 기본 메뉴.

    기본 메뉴는 노드 타입의 파라미터 템플릿에서 읽는다. 조회 툴이 임시 노드를
    만들었다 지우면 Undo 히스토리가 더러워지고 /mat 이 없을 때 실패한다.
    mtlximage 의 filecolorspace 는 정적 메뉴라 템플릿에 값이 들어 있다(실측).
    """
    if path:
        node = require_vop(path)
        target = _find_colorspace_parm(node, parm)
        return {
            "node": node.path(),
            "comment": node.comment(),
            "parm": target.name(),
            "current": target.eval(),
            "values": list(target.menuItems()),
            "labels": list(target.menuLabels()),
        }

    node_type = hou.nodeType(hou.vopNodeTypeCategory(), "mtlximage")
    template = (
        node_type.parmTemplateGroup().find(parm or "filecolorspace")
        if node_type is not None
        else None
    )
    if template is None or not hasattr(template, "menuItems"):
        return {
            "node": None,
            "values": [],
            "note": "mtlximage 의 기본 메뉴를 읽지 못했습니다. path 로 텍스처 노드를 주세요.",
        }
    return {
        "node": None,
        "node_type": "mtlximage",
        "parm": template.name(),
        "values": list(template.menuItems()),
        "labels": list(template.menuLabels()),
        "note": "mtlximage 의 기본 메뉴입니다. 다른 노드는 path 로 주세요.",
    }


@tool()
def list_color_spaces(pattern: str = "", path: str = "", parm: str = "") -> dict[str, Any]:
    """쓸 수 있는 컬러스페이스 - OCIO 설정과, 텍스처 파라미터 메뉴가 받는 값.

    하드코딩된 목록이 아니다. 지금 Houdini 가 쓰고 있는 OCIO 설정을 열어
    컬러스페이스, 별칭, 롤(role), 디스플레이를 읽는다.

    셰이더 파라미터에 실제로 넣을 값은 parm_menu 를 본다. filecolorspace 메뉴는
    OCIO 의 표시 이름이 아니라 **별칭**(srgb_texture 등)을 쓰고, 메뉴에 없는 값은
    조용히 무시된다. path 를 주면 그 노드의 메뉴를, 비우면 mtlximage 의 기본
    메뉴를 준다. 값을 거는 것은 set_color_space 다.

    Args:
        pattern: OCIO 컬러스페이스 이름이나 별칭에 이 문자열이 든 것만. 비우면 전부.
            parm_menu 에도 같은 필터를 건다.
        path: 텍스처 노드 경로. 주면 그 노드의 컬러스페이스 메뉴와 현재 값을 준다.
            예: /mat/wall_stone/base_color_tex
        parm: 컬러스페이스 파라미터 이름. 비우면 filecolorspace, colorspace,
            ocio_colorspace 를 차례로 찾는다.
    """
    ocio = _ocio()
    config = ocio.GetCurrentConfig()

    entries = _colorspace_entries(config)
    menu = _parm_menu(path, parm)
    if pattern:
        lowered = pattern.lower()
        entries = [
            entry
            for entry in entries
            if lowered in entry["name"].lower()
            or any(lowered in alias.lower() for alias in entry["aliases"])
        ]
        if menu.get("values"):
            pairs = [
                (value, label)
                for value, label in zip(menu["values"], menu.get("labels", menu["values"]))
                if lowered in value.lower() or lowered in label.lower()
            ]
            menu["values"] = [value for value, _ in pairs]
            menu["labels"] = [label for _, label in pairs]

    roles = {role: space for role, space in config.getRoles()}
    displays = list(config.getDisplays())

    return {
        "config_file": hou.text.expandString("$OCIO"),
        "config_name": config.getName(),
        "count": len(entries),
        "color_spaces": entries,
        "roles": roles,
        "displays": displays,
        "parm_menu": menu,
    }


@tool()
@undoable("Set color space")
def set_color_space(path: str, colorspace: str, parm: str = "") -> dict[str, Any]:
    """텍스처 노드의 컬러스페이스를 건다. 메뉴에 없는 값이면 거절한다.

    문자열을 그대로 넣지 않는다. 파라미터 메뉴에 있는 값인지 확인하고, 없으면
    비슷한 것을 알려 준다. 조용히 무시돼 렌더가 틀어지는 것을 막기 위해서다.

    Args:
        path: 텍스처 노드 경로. 예: /mat/wall_stone/base_color_tex
        colorspace: 걸 값. 메뉴의 값(별칭)이어야 한다. 예: srgb_texture,
            lin_rec709, Raw. 쓸 수 있는 값은 list_color_spaces(path=...) 의 parm_menu.
        parm: 파라미터 이름. 비우면 filecolorspace 등을 자동으로 찾는다.
    """
    node = require_vop(path)
    target = _find_colorspace_parm(node, parm)

    values = list(target.menuItems())
    if values and colorspace not in values:
        lowered = colorspace.lower()
        close = [value for value in values if lowered in value.lower()]
        hint = f" 비슷한 것: {', '.join(close[:8])}" if close else ""
        raise ValueError(
            f"{colorspace!r} 은 {node.path()} 의 {target.name()} 메뉴에 없습니다.{hint} "
            f"list_color_spaces(path={node.path()!r}) 로 쓸 수 있는 값을 보세요."
        )

    previous = target.eval()
    target.set(colorspace)
    return {
        "path": node.path(),
        "parm": target.name(),
        "previous": previous,
        "colorspace": target.eval(),
        "comment": node.comment(),
    }
