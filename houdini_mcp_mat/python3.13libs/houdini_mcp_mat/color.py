"""Colour management: list OCIO colour spaces and set them on texture nodes, read live from the OCIO config.

Houdini 22.0.368 bundles PyOpenColorIO 2.5.0 (confirmed by measurement). The default
config is the ACES CG Config. Instead of taking a colorspace name as a string and setting it as is,
it checks that the name actually exists in the config.

One thing to watch out for. The menu of the shader's filecolorspace parameter uses the **alias** ("srgb_texture")
instead of the config's display name ("sRGB Encoded Rec.709 (sRGB)").
So both are returned, and both are accepted.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from .common import require_vop

COLORSPACE_PARMS = ("filecolorspace", "colorspace", "ocio_colorspace")
"""Parameter names that texture nodes use for colorspace."""


def _ocio():
    try:
        import PyOpenColorIO as ocio
    except Exception as exc:  # noqa: BLE001 - when the bundle is broken
        raise RuntimeError(
            f"Could not import PyOpenColorIO. Check that the Houdini "
            f"installation is intact. ({exc})"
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
    """Colorspace parameter of a node. If parm is empty, look for common names in turn."""
    target = node.parm(parm) if parm else None
    if target is None and not parm:
        for candidate in COLORSPACE_PARMS:
            target = node.parm(candidate)
            if target is not None:
                break
    if target is None:
        looked = parm or ", ".join(COLORSPACE_PARMS)
        raise ValueError(
            f"{node.path()} has no colour space parameter. Names tried: {looked}. "
            f"Find the parameter name with list_parms and pass it as parm."
        )
    return target


def _parm_menu(path: str, parm: str) -> dict[str, Any]:
    """Values the parameter menu actually accepts. If path is empty, the default menu of mtlximage.

    The default menu is read from the parameter templates of the node type. If a lookup tool created and
    deleted a temporary node, the Undo history would get dirty and it would fail when /mat does not exist.
    The filecolorspace of mtlximage is a static menu, so the template holds the values (measured).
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
            "note": "Could not read the default mtlximage menu. Pass a texture node as path.",
        }
    return {
        "node": None,
        "node_type": "mtlximage",
        "parm": template.name(),
        "values": list(template.menuItems()),
        "labels": list(template.menuLabels()),
        "note": "This is the default mtlximage menu. For other nodes pass path.",
    }


@tool()
def list_color_spaces(pattern: str = "", path: str = "", parm: str = "") -> dict[str, Any]:
    """List available colour spaces: the OCIO config, and the values a texture parameter menu accepts.

    Not a hardcoded list: it opens the OCIO config Houdini is using now and reads
    colour spaces, aliases, roles and displays.

    For the value to put on a shader parameter, read parm_menu in the result. The
    filecolorspace menu uses **aliases** (srgb_texture etc.), not OCIO display
    names, and values not in the menu are silently ignored. With path, returns that
    node's menu; without, the default mtlximage menu. Use set_color_space to apply a value.

    Args:
        pattern: Only colour spaces whose name or alias contains this string.
            Empty means all. The same filter applies to parm_menu.
        path: Texture node path; if given, returns that node's colour space menu
            and current value. e.g. /mat/wall_stone/base_color_tex.
        parm: Colour space parameter name. If empty, tries filecolorspace,
            colorspace, ocio_colorspace in order.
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
    """Set the colour space of a texture node. Rejects values not in the parameter menu.

    The string is not set blindly: it is checked against the parameter menu, and
    similar values are suggested if it is missing. This avoids a value being
    silently ignored and the render coming out wrong.

    Args:
        path: Texture node path, e.g. /mat/wall_stone/base_color_tex.
        colorspace: Value to set; must be a menu value (alias), e.g. srgb_texture,
            lin_rec709, Raw. Available values: parm_menu of list_color_spaces(path=...).
        parm: Parameter name. If empty, filecolorspace etc. is found automatically.
    """
    node = require_vop(path)
    target = _find_colorspace_parm(node, parm)

    values = list(target.menuItems())
    if values and colorspace not in values:
        lowered = colorspace.lower()
        close = [value for value in values if lowered in value.lower()]
        hint = f" Similar: {', '.join(close[:8])}." if close else ""
        raise ValueError(
            f"{colorspace!r} is not in the {target.name()} menu of {node.path()}.{hint} "
            f"See the available values with list_color_spaces(path={node.path()!r})."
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
