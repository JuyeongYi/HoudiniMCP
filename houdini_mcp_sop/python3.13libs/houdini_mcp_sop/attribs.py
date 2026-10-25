"""Tools that create attributes (with their type info) and export attribute values.

The distribution statistics (`attrib_stats`) moved to base's geometry module - they are a context-independent
query. Only two things remain here: creating SOP nodes that plant attributes, and dumping the raw arrays for
analysis to a file. Fixing the meaning of existing attributes is the typeinfo module (set_attrib_typeinfo).
Whoever creates an attribute also decides its type info - here via the element's typeinfo, in a wrangle via its own code.

create_attributes does not use the attribcreate node. attribcreate has only 4 components in its value parameter, so
it cannot fill a matrix (measured in 22.0: (1,2,3,4) -> (1,2,3,4,8,8,8,8,8)), and it cannot set type info on an int.
A wrangle that runs once over the detail, with addattrib + setattribtypeinfo in a `{ }` block per attribute,
can decide class, data type and type info, and local variable names do not collide between blocks.

The read path is the `pointFloatAttribValuesAsString` family. The bytes are received whole on the C++ side
and loaded with `numpy.frombuffer`, so there is no Python point loop.
"""

from __future__ import annotations

import math
import re
from pathlib import PurePosixPath
from typing import Any, Literal, NotRequired, TypedDict

import hou
import numpy

from houdini_mcp import tool, undoable

from . import _paths as paths
from ._attribtypes import _CLASS_ALIASES, _FITS, TYPE_INFOS, TypeInfo, _kind, _needs, _shape, type_info_of
from ._common import (
    attrib_array,
    build,
    geometry_at,
    lookup_attrib,
    report,
    require_comment,
    rollback_on_error,
    set_menu,
    snapshot,
)


@tool(writes=True)
def export_attribute(
    path: str,
    name: str,
    file_path: str,
    owner: Literal["point", "prim", "vertex"] = "point",
) -> dict[str, Any]:
    """Write all values of an attribute to a .npy file and return its path (analysis dump of the raw array).

    Use it only when statistics or a few samples are not enough and you need the
    **entire raw array**. Sending 100k points through an MCP response only burns
    model context, so the values go to a file and only the shape and path come
    back. If what you want is one of these two, this is not the tool:

    - **Only the distribution (min/max/mean/stddev ...)**: `attrib_stats`, which
      returns statistics immediately without writing any values to a file.
    - **Just a few values to look at (samples)**: `attribute_values`, which returns
      the requested number of values in the response.

    This is an analysis dump; no ROP writes .npy, so it is an exception to the
    rule that output goes through ROPs. To save geometry as an asset or cache file,
    do not use this tool; use `write_cache`, which goes through a ROP.

    Args:
        path: SOP node path.
        name: Attribute name.
        file_path: Destination .npy path. The extension is added if missing.
            Variables such as $HIP are used as-is.
        owner: point / prim / vertex. detail is not accepted because it holds a
            single value.
    """
    if owner not in ("point", "prim", "vertex"):
        raise ValueError(
            f"owner {owner!r} is not valid. Valid values: point, prim, vertex. "
            f"A detail attribute holds a single value; read it directly with attribute_values."
        )

    _, geo = geometry_at(path)
    array = attrib_array(geo, owner, name)

    # Fix the extension on the original text. Making the original a Path and calling mkdir creates a `$HIP` folder
    # in the current directory (measured). Pass only the expanded form to the filesystem.
    raw = PurePosixPath(paths.to_parm(file_path))
    if raw.suffix != ".npy":
        raw = raw.with_suffix(".npy")
    paths.require_resolved(raw)
    target = paths.to_path(raw)
    paths.ensure_parent(target)
    numpy.save(target, array)

    return {
        "path": path,
        "name": name,
        "owner": owner,
        "file": paths.describe(raw),
        "shape": list(array.shape),
        "dtype": str(array.dtype),
        "bytes": target.stat().st_size,
    }


AttribType = Literal[
    "float", "int", "string", "vector2", "vector", "vector4", "matrix3", "matrix",
    "float[]", "int[]", "string[]", "vector2[]", "vector[]", "vector4[]",
]
"""Data types create_attributes can make. Same names as VEX declaration types (arrays are [])."""

Owner = Literal["point", "prim", "vertex", "detail"]

AttributeSpec = TypedDict(
    "AttributeSpec",
    {
        "name": str,
        "class": Owner,
        "type": AttribType,
        "typeinfo": NotRequired[TypeInfo],
        "value": NotRequired[Any],
    },
)
"""One element of create_attributes. "class" is a Python reserved word, so use a functional TypedDict."""

# type -> (VEX declaration type, number of components per element, data kind, whether it is an array)
_TYPES: dict[str, tuple[str, int, str, bool]] = {
    "float": ("float", 1, "float", False),
    "int": ("int", 1, "int", False),
    "string": ("string", 1, "string", False),
    "vector2": ("vector2", 2, "float", False),
    "vector": ("vector", 3, "float", False),
    "vector4": ("vector4", 4, "float", False),
    "matrix3": ("matrix3", 9, "float", False),
    "matrix": ("matrix", 16, "float", False),
    "float[]": ("float", 1, "float", True),
    "int[]": ("int", 1, "int", True),
    "string[]": ("string", 1, "string", True),
    "vector2[]": ("vector2", 2, "float", True),
    "vector[]": ("vector", 3, "float", True),
    "vector4[]": ("vector4", 4, "float", True),
}

# When no value is given (non-arrays). vector4 is (0,0,0,1) - a unit quaternion (a zero quaternion would squash copies),
# a w=1 homogeneous coordinate, and opaque black RGBA are all this. Matrices get the identity - `matrix3 m = 0`
# gives a zero matrix (measured in 22.0). The blank value for filling while looping over elements uses the same one.
_DEFAULTS = {
    "float": "0.0",
    "int": "0",
    "string": '""',
    "vector2": "{0, 0}",
    "vector": "{0, 0, 0}",
    "vector4": "{0, 0, 0, 1}",
    "matrix3": "ident()",
    "matrix": "ident()",
}

_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

# class -> (element count function, expression used for a single element). vertex uses the linear number (primnum -1).
_CLASS_VEX = {
    "point": ("npoints", 'setpointattrib(0, "{name}", i, value, "set")'),
    "prim": ("nprimitives", 'setprimattrib(0, "{name}", i, value, "set")'),
    "vertex": ("nvertices", 'setvertexattrib(0, "{name}", -1, i, value, "set")'),
}


@tool()
@undoable("Create attributes")
@rollback_on_error("path")
def create_attributes(
    path: str,
    comment: str,
    attributes: list[AttributeSpec],
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Create attributes with constant values - each with its class, data type and optional type info - in one detail wrangle.

    Use it to plant what other nodes read (pscale, orient and up for Copy to Points, a
    transform matrix, a UV set, a variant string) or to leave metadata in detail
    attributes. Several attributes go into one node. If values must differ per element,
    write VEX with create_wrangle (vex package) instead. Whoever creates an attribute sets
    its type info: here it is the `typeinfo` of each entry, in a wrangle a
    setattribtypeinfo() call in its own code.

    Each entry of `attributes`:

    - `name` (required): attribute name, letters, digits and underscores.
    - `class` (required): point / prim / vertex / detail.
    - `type` (required): float, int, string, vector2, vector, vector4, matrix3 (3x3),
      matrix (4x4), or an array: float[], int[], string[], vector2[], vector[], vector4[].
    - `typeinfo` (optional): the meaning of the values - how the Transform SOP and other
      nodes that move geometry treat them, and the USD primvar role on export:
        - none: plain numbers, never transformed (weights, masks, data).
        - point (vector) / hpoint (vector4): a position; scaled, rotated and translated.
        - vector (vector): a direction; scaled and rotated, not translated.
        - normal (vector): rotated, scaled by the inverse transpose.
        - color (vector or vector4): never transformed.
        - quaternion (vector4, x y z w): a rotation; rotated.
        - matrix (matrix3 or matrix): a transform; scaled, rotated and translated.
        - texturecoord (vector2 or vector): UVs; listed in the UV viewport menu.
        - integer / integer-blend / indexpair (int): ints that do not blend / blend
          when points are averaged / index pairs.
      Omitted: Houdini's default - well-known names get their meaning automatically (N
      normal, Cd color, v and up vector, orient quaternion, uv texturecoord, ints
      integer); every other name gets none. A custom vector such as `rest` or `dir` then
      does not follow transforms - set "point" or "vector" if it should.
    - `value` (optional): one number, a list of 2/3/4 numbers, 9 or 16 numbers for a
      matrix (flat or nested rows), a string, or a list of those for an array type. A
      single number fills every component of a vector2 or vector. Defaults: 0, "", (0, 0,
      0, 1) for vector4, the identity for matrices, an empty array.

    Every element of the class gets the value. An attribute that already exists is
    overwritten; its data type must match. The node runs over detail and writes one `{ }` block per attribute
    (`addattrib`, then `setattribtypeinfo` when typeinfo is given), so the blocks never
    clash. The result reads every attribute back from the cooked geometry.

    Args:
        path: Input SOP path.
        comment: Required. Why these attributes are needed, in English.
        attributes: The attributes to create, as described above. E.g. [{"name": "pscale",
            "class": "point", "type": "float", "value": 0.2}, {"name": "orient", "class":
            "point", "type": "vector4", "typeinfo": "quaternion"}, {"name": "up", "class":
            "point", "type": "vector", "typeinfo": "vector", "value": [0, 1, 0]}].
        name: Node name that shows its role, e.g. copy_attribs. Defaults to <source>_attribs.
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    require_comment(comment)
    if not attributes:
        raise ValueError(
            'attributes is empty. E.g. [{"name": "pscale", "class": "point", "type": "float", "value": 0.2}]'
        )
    source, geo = geometry_at(path)
    specs = _attribute_specs(geo, attributes)
    before = snapshot(geo)

    node = build(source, "attribwrangle", comment, name or f"{source.name()}_attribs", display=display)
    set_menu(node, "class", "detail")
    node.parm("snippet").set(_houdini_escape(_attributes_snippet(specs)))
    result = report(node, before)
    entries, notes = _created_back(node, specs)
    result["attributes"] = entries
    if notes:
        result.setdefault("notes", []).extend(notes)
    return result


def _attribute_specs(geo: hou.Geometry, attributes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Check the elements and turn them into a shape usable for code generation. Problems are reported all at once (before creating the node)."""
    problems: list[str] = []
    specs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for index, entry in enumerate(attributes):
        where = f"attributes[{index}]"
        try:
            spec = _one_spec(geo, entry, where)
        except ValueError as exc:
            problems.append(str(exc))
            continue
        key = (spec["class"], spec["name"])
        if key in seen:
            problems.append(f"{where}: {spec['class']} attribute {spec['name']!r} is given twice. Pass it once.")
            continue
        seen.add(key)
        specs.append(spec)
    if problems:
        raise ValueError(" ".join(problems))
    return specs


def _one_spec(geo: hou.Geometry, entry: dict[str, Any], where: str) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise ValueError(f'{where} must be an object with "name", "class" and "type".')
    unknown = sorted(set(entry) - {"name", "class", "type", "typeinfo", "value"})
    if unknown:
        raise ValueError(
            f"{where} has unknown key(s): {', '.join(unknown)}. Allowed: name, class, type, typeinfo, value. "
            f"Every element of the class gets the value."
        )
    attrib_name = entry.get("name")
    if not isinstance(attrib_name, str) or not _NAME.match(attrib_name):
        raise ValueError(f"{where}: name {attrib_name!r} is not a valid attribute name (letters, digits, underscores).")
    klass = _CLASS_ALIASES.get(str(entry.get("class", "")).lower())
    if klass is None:
        raise ValueError(f"{where} ({attrib_name}): class must be point, prim, vertex or detail.")
    kind_name = entry.get("type")
    if kind_name not in _TYPES:
        raise ValueError(f"{where} ({attrib_name}): type {kind_name!r} is not valid. Valid: {', '.join(_TYPES)}.")
    decl, size, kind, is_array = _TYPES[kind_name]
    typeinfo = entry.get("typeinfo")
    if typeinfo is not None:
        if typeinfo not in _FITS:
            raise ValueError(
                f"{where} ({attrib_name}): unknown typeinfo {typeinfo!r}. Valid: {', '.join(TYPE_INFOS)}."
            )
        need_kind, sizes = _FITS[typeinfo]
        if need_kind is not None and (need_kind != kind or (sizes and size not in sizes)):
            fitting = [v for v in TYPE_INFOS if _type_fits(v, kind, size)]
            raise ValueError(
                f"{where} ({attrib_name}): typeinfo {typeinfo!r} needs {_needs(typeinfo)}, but type is "
                f"{kind_name}. Values that fit {kind_name}: {', '.join(fitting)}."
            )
    existing = lookup_attrib(geo, klass, attrib_name)
    if existing is not None:
        same = (
            _kind(existing) == kind
            and existing.isArrayType() == is_array
            and existing.size() == size
        )
        if not same:
            raise ValueError(
                f"{where}: {klass} attribute {attrib_name!r} already exists as {_shape(existing)}, not "
                f"{kind_name}. Use another name, or the existing type to overwrite its values."
            )
    return {
        "name": attrib_name,
        "class": klass,
        "type": kind_name,
        "typeinfo": typeinfo,
        "existed": existing is not None,
        "literal": _literal(kind_name, entry.get("value"), f"{where} ({attrib_name})"),
    }


def _type_fits(typeinfo: str, kind: str, size: int) -> bool:
    need_kind, sizes = _FITS[typeinfo]
    return need_kind is None or (need_kind == kind and (not sizes or size in sizes))


def _literal(kind_name: str, value: Any, where: str) -> str:
    """Value as a VEX literal. Arrays wrap element literals in {}."""
    decl, size, kind, is_array = _TYPES[kind_name]
    if is_array:
        if value is None:
            return "{}"
        if not isinstance(value, (list, tuple)):
            raise ValueError(f"{where}: type {kind_name} needs a list of values, e.g. [1, 2, 3].")
        return "{" + ", ".join(_element(decl, size, kind, item, where) for item in value) + "}"
    if value is None:
        return _DEFAULTS[decl]
    return _element(decl, size, kind, value, where)


def _element(decl: str, size: int, kind: str, value: Any, where: str) -> str:
    if kind == "string":
        if not isinstance(value, str):
            raise ValueError(f"{where}: {decl} needs a string, got {value!r}.")
        return _vex_string(value)
    if kind == "int":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or float(value) != int(value):
            raise ValueError(f"{where}: int needs a whole number, got {value!r}.")
        return str(int(value))
    if size == 1:
        return _number(value, where)
    numbers = _flatten(value)
    if numbers is None:
        if decl in ("vector2", "vector") and isinstance(value, (int, float)) and not isinstance(value, bool):
            numbers = [value] * size  # a single number fills all components of vector2/vector
        else:
            raise ValueError(f"{where}: {decl} needs {size} numbers, got {value!r}.")
    if len(numbers) != size:
        extra = " (x, y, z, w)" if decl == "vector4" else ""
        raise ValueError(f"{where}: {decl} needs {size} numbers{extra}, got {len(numbers)}.")
    return "{" + ", ".join(_number(n, where) for n in numbers) + "}"


def _flatten(value: Any) -> list[Any] | None:
    """Flatten [1,2,3] or [[1,0,0],[0,1,0],[0,0,1]]. None if not a list."""
    if not isinstance(value, (list, tuple)):
        return None
    flat: list[Any] = []
    for item in value:
        if isinstance(item, (list, tuple)):
            flat.extend(item)
        else:
            flat.append(item)
    return flat


def _number(value: Any, where: str) -> str:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(float(value)):
        raise ValueError(f"{where}: expected a finite number, got {value!r}.")
    return repr(float(value))


def _vex_string(text: str) -> str:
    """VEX string literal. The escape for Houdini's snippet expansion is done separately by _houdini_escape."""
    escaped = (
        text.replace("\\", "\\\\").replace('"', '\\"')
        .replace("\n", "\\n").replace("\t", "\\t").replace("\r", "\\r")
    )
    return f'"{escaped}"'


def _houdini_escape(snippet: str) -> str:
    """A wrangle snippet goes through Houdini string expansion before reaching VEX (measured in 22.0: `$F` is expanded,
    backticks are run as hscript, `\\\\` becomes `\\`). Escape once more for that layer."""
    return snippet.replace("\\", "\\\\").replace("$", "\\$").replace("`", "\\`")


def _attributes_snippet(specs: list[dict[str, Any]]) -> str:
    """VEX that runs once over the detail. Each attribute is a {} block, so value, blank and i do not collide with each other."""
    lines = ["// Create attributes (one block per attribute; written by create_attributes)."]
    for spec in specs:
        lines.extend(_attribute_block(spec))
    return "\n".join(lines) + "\n"


def _attribute_block(spec: dict[str, Any]) -> list[str]:
    klass, attrib_name, kind_name = spec["class"], spec["name"], spec["type"]
    decl, _size, kind, is_array = _TYPES[kind_name]
    variable = f"{decl} value[]" if is_array else f"{decl} value"
    title = f"// {klass} {kind_name} {attrib_name}" + (f": {spec['typeinfo']}" if spec["typeinfo"] else "")
    lines = [title, "{", f"    {variable} = {spec['literal']};"]
    if klass == "detail":
        lines += [
            f'    addattrib(0, "detail", "{attrib_name}", value);',
            f'    setdetailattrib(0, "{attrib_name}", value, "set");',
        ]
    else:
        count, setter = _CLASS_VEX[klass]
        loop = f"    for (int i = 0; i < {count}(0); i++) {setter.format(name=attrib_name)};"
        if kind == "string" or is_array:
            # For strings and arrays, addattrib's default does not go into existing elements (measured in 22.0), so create it
            # with a blank value and then fill in while looping over the elements. If it already exists, addattrib does nothing.
            blank = f"{decl} blank[]" if is_array else f"{decl} blank"
            blank_literal = "{}" if is_array else _DEFAULTS[decl]
            lines += [
                f"    {blank} = {blank_literal};",
                f'    addattrib(0, "{klass}", "{attrib_name}", blank);',
                loop,
            ]
        else:
            # A new attribute is filled on all elements by addattrib's default (no loop). If it already exists, it is overwritten.
            lines += [
                f'    if (hasattrib(0, "{klass}", "{attrib_name}")) {{',
                f"    {loop}",
                "    } else {",
                f'        addattrib(0, "{klass}", "{attrib_name}", value);',
                "    }",
            ]
    if spec["typeinfo"]:
        lines.append(f'    setattribtypeinfo(0, "{klass}", "{attrib_name}", "{spec["typeinfo"]}");')
    lines.append("}")
    return lines


def _created_back(node: hou.SopNode, specs: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    """Read back from the cooked result. Fail if the data type or the chosen type info differs (rollback is done by the decorator)."""
    geo = node.geometry()
    entries: list[dict[str, Any]] = []
    wrong: list[str] = []
    untyped: list[str] = []
    for spec in specs:
        attrib = lookup_attrib(geo, spec["class"], spec["name"])
        if attrib is None:
            wrong.append(f"{spec['class']}:{spec['name']} was not created")
            continue
        decl, size, kind, is_array = _TYPES[spec["type"]]
        if _kind(attrib) != kind or attrib.isArrayType() != is_array or attrib.size() != size:
            wrong.append(f"{spec['class']}:{spec['name']} came out as {_shape(attrib)}, not {spec['type']}")
        after = type_info_of(attrib)
        if spec["typeinfo"] and after != spec["typeinfo"]:
            wrong.append(f"{spec['class']}:{spec['name']} has type info {after!r}, not {spec['typeinfo']!r}")
        if not spec["typeinfo"] and kind == "float" and size >= 2 and after == "none":
            untyped.append(spec["name"])
        entries.append({
            "class": spec["class"],
            "name": spec["name"],
            "type": spec["type"],
            "size": attrib.size(),
            "typeinfo": after,
            "existed": spec["existed"],
        })
    if wrong:
        raise ValueError(
            f"The attributes did not come out as asked on {node.path()}: {'; '.join(wrong)}. "
            f"Check the node's errors with sop_report."
        )
    notes = []
    if untyped:
        notes.append(
            f"{', '.join(untyped)} got type info none (no typeinfo given, and not a name Houdini types "
            f"itself), so transforms leave them unchanged. If they are positions or directions, call again "
            f'with "typeinfo": "point" / "vector", or fix them with set_attrib_typeinfo.'
        )
    return entries, notes


