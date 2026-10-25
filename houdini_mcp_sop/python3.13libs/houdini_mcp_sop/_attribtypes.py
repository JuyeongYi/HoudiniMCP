"""Attribute type info vocabulary and read-back helpers shared by attribs and typeinfo (no tools).

Type info is the **meaning** of a value. Nodes such as the Transform SOP use it to rotate and scale attributes
(measured in 22.0: with ry=90, tx=10, sx=2 on a Transform, point takes everything, vector only rotation and scale, normal
only rotation, and rest without type info stays as is. Copy to Points also rotates vector by orient and leaves none/color
alone). The primvar role (normal3f, color3f, point3f, texCoord2f) on USD export is also decided by it.

The names shown to the model are unified to the vocabulary of VEX `setattribtypeinfo`. HOM reads the same thing under other
names (`attrib.options()["type"]`: integer -> nonarithmetic_integer, integer-blend ->
arithmetic_integer, none -> no key). They are converted to the VEX vocabulary when read. Setting is done by a node (the wrangle's
addattrib + setattribtypeinfo), and only reading is done via HOM.
"""

from __future__ import annotations

from typing import Literal, get_args

import hou


TypeInfo = Literal[
    "none", "point", "hpoint", "vector", "normal", "color", "matrix",
    "quaternion", "indexpair", "integer", "integer-blend", "texturecoord",
]
"""VEX setattribtypeinfo type info vocabulary (12 names). Every name the model sees is one of these."""


TYPE_INFOS: tuple[str, ...] = get_args(TypeInfo)
"""The 12 values used in validation and hint text (same order as TypeInfo)."""


_HOM_TO_VEX = {"nonarithmetic_integer": "integer", "arithmetic_integer": "integer-blend"}
"""Name HOM reads -> VEX vocabulary. The rest (point, hpoint, vector, ...) have the same name."""


# value -> (data kind accepted, number of components accepted). Kind None means anything, components () means any size.
# VEX setattribtypeinfo silently applies and discards it on mismatching attributes (e.g. vector on a string),
# and raises no error for a missing attribute or a wrong value either (22.0 measured). So we
# filter here before creating the node.
_FITS: dict[str, tuple[str | None, tuple[int, ...]]] = {
    "none": (None, ()),
    "point": ("float", (3,)),
    "hpoint": ("float", (4,)),
    "vector": ("float", (3,)),
    "normal": ("float", (3,)),
    "color": ("float", (3, 4)),
    "matrix": ("float", (9, 16)),
    "quaternion": ("float", (4,)),
    "indexpair": ("int", ()),
    "integer": ("int", ()),
    "integer-blend": ("int", ()),
    "texturecoord": ("float", (2, 3)),
}


_CLASS_ALIASES = {
    "point": "point",
    "points": "point",
    "prim": "prim",
    "prims": "prim",
    "primitive": "prim",
    "primitives": "prim",
    "vertex": "vertex",
    "vertices": "vertex",
    "detail": "detail",
    "global": "detail",
}
"""Names accepted as the class of the typeinfo key "class:name". VEX also accepts both prim/primitive and detail/global
(measured). Snippets use the canonical form (point/prim/vertex/detail)."""


def type_info_of(attrib: hou.Attrib) -> str:
    """The attribute's type info in the VEX vocabulary. none if none is set."""
    raw = attrib.options().get("type") or "none"
    return _HOM_TO_VEX.get(raw, raw)


def _kind(attrib: hou.Attrib) -> str:
    """Data kind name (float/int/string/dict) - the attribData name in lowercase."""
    return str(attrib.dataType()).rsplit(".", 1)[-1].lower()


def _shape(attrib: hou.Attrib) -> str:
    """Shape used in hint text. 'float x3', 'int x1', 'string', 'float x3 array'."""
    kind = _kind(attrib)
    text = f"{kind} x{attrib.size()}" if kind in ("float", "int") else kind
    return f"{text} array" if attrib.isArrayType() else text


def _fits(value: str, attrib: hou.Attrib) -> bool:
    kind, sizes = _FITS[value]
    if kind is None:
        return True
    if _kind(attrib) != kind:
        return False
    return not sizes or attrib.size() in sizes


def _needs(value: str) -> str:
    kind, sizes = _FITS[value]
    if kind is None:
        return "any attribute"
    if not sizes:
        return f"an {kind} attribute"
    return f"{' or '.join(str(size) for size in sizes)} {kind}s"
