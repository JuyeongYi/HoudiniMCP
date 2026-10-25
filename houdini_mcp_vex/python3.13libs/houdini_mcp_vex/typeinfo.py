"""Catch new attributes made by a wrangle that need type info but have it empty. It has no tools -
used by create_wrangle / update_wrangle / diagnose_wrangle of the `wrangle` module.

Principle: **whoever creates the attribute also decides its type info** - create_attributes (sop pack) does
it through data, a wrangle through the setattribtypeinfo in its own code (user decision, 2026-10-06). The fix
must end inside the wrangle - if you insert a node in front and have the connections moved, other branches that
read the same input change too.

A wrangle may create attributes freely. Only one thing is blocked: a new float attribute whose name means
position, direction, normal, orientation (rotation) or transform matrix (rest, restP, center, dir, aim, offset,
tangentu, restN, orientation, xform ...) and that has no type info. Without type info, nodes that move
geometry such as the Transform SOP leave the value as it is, so it is silently wrong with no error. The
rejection message gives the setattribtypeinfo line to put in the code as is. Colors/UVs (unrelated to
transforms), scalars, ints, strings, arrays and names whose meaning cannot be guessed are not blocked. If every
new attribute were blocked, the model would go around it and get more wrong (2026-10-05).

Judgement: among attributes that are in the output but not in input 0, reject those whose type info is empty,
whose value guessed from the name (`suggest`) is one a transform changes (TRANSFORMED), and for which the code has
no setattribtypeinfo call with that name either. There are two reasons for reading the calls in the code - 'none'
looks the same in HOM as not set, and if there is no element to run over (0 points) the call does not execute
and does not show up in the result.

Measured in Houdini 22.0.368 (attribwrangle):

- Only standard names (P, N, Cd, v, up, trans, orient, uv, w, every int) get type info automatically.
  Made-up names like v@dir, v@rest, v@restP, 3@m3, 4@xform are empty.
- HOM reads it as `attrib.options()["type"]`. VEX 'integer' appears as 'nonarithmetic_integer', and
  'integer-blend' as 'arithmetic_integer'. 'none' has no key (same as not set).
- Writing to an existing attribute does not create a new one and the type info stays as is.
- Bindings create the attribute even with no element to run over (v@dir is created even with 0 points).
- A wrangle with no input starts from an empty geometry and the output always has P.
- If there is a cook error, geometry() is None - nothing is checked then (`Verdict.checked`).
- evalAsString() of the snippet string parameter expands variables like `$HIP`. When restoring the code, use
  unexpandedString() (`raw_code`).

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/Attrib.html
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import hou

from . import snippet
from .validate import ELEMENT_CLASSES, vex_type

TRANSFORMED = ("point", "vector", "normal", "quaternion", "matrix")
"""Type info that a transform changes the value of. If the name means this and it is empty, reject. hpoint is not
guessed from the name, and color / texturecoord are unrelated to transforms so they are not blocked."""

LOOKS_LIKE: dict[str, str] = {
    "point": "a position (moved, rotated and scaled with the geometry)",
    "vector": "a direction (rotated and scaled, not moved)",
    "normal": "a normal (rotated, scaled with the inverse transpose)",
    "quaternion": "an orientation (rotated)",
    "matrix": "a transform (moved, rotated and scaled)",
}
"""A one-line meaning given to the model."""

HOM_TO_VEX = {"nonarithmetic_integer": "integer", "arithmetic_integer": "integer-blend"}
"""Two values that HOM options()['type'] names differently from VEX (measured). The rest have the same names."""

VOLUME_PREFIX = "volume"
"""Types that are SOPs but whose snippet writes a volume rather than attributes (measured: volumewrangle,
volumevop, volumewranglecore). Filtered by this prefix."""

ALWAYS_PRESENT = ("point", "P")
"""Things always present in the output even with no input (measured). Not counted as newly created."""

CLASS_ALIASES = {"primitive": "prim", "global": "detail"}
"""Class aliases setattribtypeinfo accepts (help `_common#attribclass`)."""

_CODE_CALL = re.compile(
    r"\bsetattribtypeinfo\s*\(\s*[^,;]*?,\s*(?P<cls>[^,;]*?)\s*,\s*"
    r"(?P<quote>[\"'])(?P<name>[^\"']*)(?P=quote)"
)
"""A setattribtypeinfo call in the code. Only known when the name is a string literal."""

UNCHECKED_REASON = (
    "The node has cook errors, so the attributes it creates could not be read. Fix the errors "
    "with update_wrangle; the type info of new attributes is checked then."
)

MAX_LISTED = 20
"""Number of attributes to list in the error."""


# ---- reading attributes ----------------------------------------------------


@dataclass(frozen=True)
class AttribInfo:
    """One geometry attribute and its type info."""

    cls: str
    name: str
    data: str
    """float | int | string | dict"""
    size: int
    array: bool
    vex_type: str
    typeinfo: str
    """VEX vocabulary. An empty string means none (same as not set)."""

    def to_dict(self) -> dict[str, Any]:
        return {
            "class": self.cls,
            "name": self.name,
            "type": self.vex_type,
            "size": self.size,
            "typeinfo": self.typeinfo or "none",
        }


_DATA_NAMES = {
    hou.attribData.Float: "float",
    hou.attribData.Int: "int",
    hou.attribData.String: "string",
    hou.attribData.Dict: "dict",
}


def _hom_typeinfo(attrib: hou.Attrib) -> str:
    try:
        raw = attrib.options().get("type", "")
    except hou.OperationFailed:
        return ""
    raw = str(raw or "")
    return HOM_TO_VEX.get(raw, raw)


def read_attribs(geo: hou.Geometry) -> dict[tuple[str, str], AttribInfo]:
    """Attributes per class as (class, name) -> AttribInfo."""
    sources = (
        ("point", geo.pointAttribs),
        ("prim", geo.primAttribs),
        ("vertex", geo.vertexAttribs),
        ("detail", geo.globalAttribs),
    )
    out: dict[tuple[str, str], AttribInfo] = {}
    for cls, source in sources:
        try:
            attribs = source()
        except hou.OperationFailed:
            continue
        for attrib in attribs:
            out[(cls, attrib.name())] = AttribInfo(
                cls=cls,
                name=attrib.name(),
                data=_DATA_NAMES.get(attrib.dataType(), "float"),
                size=attrib.size(),
                array=attrib.isArrayType(),
                vex_type=vex_type(attrib),
                typeinfo=_hom_typeinfo(attrib),
            )
    return out


def _geometry(node: hou.Node) -> hou.Geometry | None:
    getter = getattr(node, "geometry", None)
    if getter is None:
        return None
    try:
        return getter()
    except hou.OperationFailed:
        return None


def _messages(node: hou.Node, kind: str) -> list[str]:
    """The non-empty ones among node.errors()/warnings(). If reading fails, treated as none."""
    try:
        items = getattr(node, kind)() or ()
    except hou.OperationFailed:
        return []
    return [text.strip() for text in items if text and text.strip()]


def _input_keys(node: hou.Node) -> frozenset[tuple[str, str]]:
    """(class, name) of input 0. Empty if there is no connection - everything in the output is newly created.

    Uses inputGeometry rather than `inputs()[0].geometry()` - even when plugged into the second output
    of a node with several outputs, it gives the geometry actually coming in (None if unconnected, measured).
    """
    getter = getattr(node, "inputGeometry", None)
    if getter is None:
        return frozenset()
    try:
        geo = getter(0)
    except hou.OperationFailed:
        return frozenset()
    if geo is None:
        return frozenset()
    return frozenset(read_attribs(geo))


def _input_node(node: hou.Node) -> hou.Node | None:
    inputs = node.inputs()
    return inputs[0] if inputs else None


def _created(node: hou.Node, geo: hou.Geometry) -> list[AttribInfo]:
    """Attributes in the output but not in input 0, ordered by class and name."""
    keys = _input_keys(node)
    created = [
        attrib
        for key, attrib in read_attribs(geo).items()
        if key not in keys and key != ALWAYS_PRESENT
    ]
    return sorted(created, key=lambda a: (ELEMENT_CLASSES.index(a.cls), a.name))


def applies_to(node: hou.Node) -> bool:
    """Whether it is a SOP geometry wrangle. Not a volume wrangle, DOP/POP/CHOP wrangle, or VOP."""
    node_type = node.type()
    if node_type.category().name() != "Sop":
        return False
    return not node_type.nameComponents()[2].startswith(VOLUME_PREFIX)


def raw_code(parm: hou.Parm) -> str:
    """The snippet text with variables left unexpanded. Falls back to the evaluated value if keyframes/expressions exist."""
    try:
        return parm.unexpandedString()
    except hou.OperationFailed:
        return parm.evalAsString()


# ---- guessing from the name ------------------------------------------------

_TOKEN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
"""Split a name into words: restP -> rest, P / dirToCenter -> dir, To, Center."""

_POSITION_SUFFIX = re.compile(r"[a-z0-9_]P$")
"""A trailing P meaning position, as in restP, worldP, rest_P. Not an uppercase word like UP."""

_DIRECTION = re.compile(r"^dir|dir(s|ection|ections)?$")
"""dir, dirToCenter, direction, aimdir, updir. Not the dir inside a word like redirect."""

_COLOR_WORDS = frozenset({"cd", "col", "clr", "tint", "albedo", "rgb", "rgba"})
_POINT_WORDS = frozenset({"rest", "pos", "position", "positions", "center", "centre", "centroid", "origin"})
_VECTOR_WORDS = frozenset({"up", "vel", "velocity", "force", "accel", "side", "aim", "flow", "wind"})
_VECTOR_PREFIXES = ("tangent", "bitangent", "binormal", "axis", "offset", "disp", "delta", "grad", "forward", "fwd")
# Names containing pivot (the local pivot of Copy to Points), rot (the local rotation after orient), or local (values
# relative to a parent, like localtransform) must not move with the geometry, so they are not guessed - a wrong guess
# makes the rejection force the wrong type info.


def suggest(name: str, size: int) -> str:
    """The type info guessed from the name and component count. "none" if unknown. Reject only when it is TRANSFORMED."""
    lowered = name.lower()
    if "local" in lowered:
        return "none"
    if size in (9, 16):
        return "matrix"
    tokens = _TOKEN.findall(name)
    low = [token.lower() for token in tokens]
    color = name.startswith("Cd") or any(t in _COLOR_WORDS or t.startswith(("color", "colour")) for t in low)
    uv = any(t == "st" or t.startswith("uv") for t in low)
    if size == 4:
        if any(t.startswith(("orient", "quat")) for t in low):
            return "quaternion"
        return "color" if color else "none"
    if size == 2:
        return "texturecoord" if uv else "none"
    if size != 3:
        return "none"
    if "N" in tokens or "normal" in lowered:
        return "normal"
    if color:
        return "color"
    if uv:
        return "texturecoord"
    if _POSITION_SUFFIX.search(name) or any(t in _POINT_WORDS for t in low):
        return "point"
    if any(_DIRECTION.search(t) or t in _VECTOR_WORDS or t.startswith(_VECTOR_PREFIXES) for t in low):
        return "vector"
    return "none"


def needs_typeinfo(attrib: AttribInfo) -> str | None:
    """The guessed value if type info is required but empty, otherwise None.

    Only non-array floats with 2 or more components are considered. If type info already exists (standard
    name, setattribtypeinfo in the code), whatever it is is left as is.
    """
    if attrib.data != "float" or attrib.array or attrib.size < 2 or attrib.typeinfo:
        return None
    value = suggest(attrib.name, attrib.size)
    return value if value in TRANSFORMED else None


def code_declarations(code: str) -> set[tuple[str | None, str]]:
    """(class, name) set by setattribtypeinfo calls in the code. None if the class is a variable (any class).

    Searched in a copy with comments masked and strings kept - because the name is a string literal. The
    value is not looked at: 'none' is also a declaration.
    """
    found: set[tuple[str | None, str]] = set()
    for match in _CODE_CALL.finditer(snippet.mask(code, strings=False)):
        raw = match["cls"].strip()
        cls: str | None = None
        if raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2:
            literal = raw[1:-1].strip().lower()
            cls = CLASS_ALIASES.get(literal, literal)
            if cls not in ELEMENT_CLASSES:
                continue
        found.add((cls, match["name"]))
    return found


def _missing(created: list[AttribInfo], code: str) -> list[tuple[AttribInfo, str]]:
    """Those that need type info but lack it in the result and are not set in the code, with the guessed value."""
    declared = code_declarations(code)
    return [
        (attrib, value)
        for attrib in created
        if (value := needs_typeinfo(attrib))
        and (attrib.cls, attrib.name) not in declared
        and (None, attrib.name) not in declared
    ]


# ---- rejection text ----------------------------------------------------------


def _fix(node: hou.Node, missing: list[tuple[AttribInfo, str]], retry: str) -> list[str]:
    """How to fix: the setattribtypeinfo lines to put in the creating code. Creating one in front is only an alternative.

    retry is the tool to call again with the lines in (create_wrangle / update_wrangle). The alternative is
    given only when input 0 exists - put a create_attributes node there and connect only this one wrangle to
    that node (other branches of the input node are not touched).
    """
    lines = [
        "The code that creates an attribute sets its type info. Add these lines to the code and "
        f"call {retry} again:",
        *(f'setattribtypeinfo(0, "{a.cls}", "{a.name}", "{value}");' for a, value in missing),
    ]
    source = _input_node(node)
    if source is not None:
        if retry == "create_wrangle":
            lines.append(
                f"Or create them first with create_attributes (sop package) on {source.path()}, "
                f"with the type info, and use that node as input_paths[0]."
            )
        else:
            lines.append(
                f"Or create them first with create_attributes (sop package) on {source.path()}, "
                f"with the type info, and connect that node to input 0 of {node.path()} "
                f"(connect_nodes)."
            )
    return lines


GUESS_NOTE = (
    'The value is a guess from the name; check it. Use "none" for plain data that must not change '
    'with the geometry. Writing an attribute that already exists keeps its type info. Other new '
    'attributes (scalars, ints, strings, arrays, colors, UVs) need no type info.'
)


def rejection_message(
    node: hou.Node, missing: list[tuple[AttribInfo, str]], *, what: str, retry: str
) -> str:
    lines = [
        f"The code creates attributes that need type info but have none, {what}.",
        "Type info tells the Transform SOP and anything else that moves geometry how to change an "
        "attribute. Without it the values stay put while the geometry moves, so a custom position "
        "or direction silently goes wrong, and USD export loses the role. Houdini sets it only for "
        "standard names (P, N, v, up, orient, Cd, uv).",
        "Needs type info:",
    ]
    for attrib, value in missing[:MAX_LISTED]:
        lines.append(
            f"  - {attrib.cls} '{attrib.name}' ({attrib.vex_type}): looks like "
            f'{LOOKS_LIKE[value]} -> "{value}"'
        )
    if len(missing) > MAX_LISTED:
        lines.append(f"  (+{len(missing) - MAX_LISTED} more)")
    lines += _fix(node, missing, retry)
    lines.append(GUESS_NOTE)
    return "\n".join(lines)


# ---- check flow ---------------------------------------------------------------


@dataclass(frozen=True)
class Verdict:
    """The conclusion of enforce. If checked=False, the cook failed and nothing could be seen."""

    checked: bool
    reason: str = ""


def enforce(node: hou.Node, code: str, *, what: str, retry: str) -> Verdict:
    """Cook it, and raise ValueError if there are new attributes that need type info but are empty.

    code is the code put into the node - setattribtypeinfo calls in it also count as declarations.

    On rejection the caller deletes the node (create) or restores the code (update). If the cook fails the
    output cannot be read, so nothing is checked.
    """
    try:
        node.cook(force=True)
    except hou.OperationFailed:
        pass
    geo = _geometry(node)
    if geo is None or _messages(node, "errors"):
        return Verdict(checked=False, reason=UNCHECKED_REASON)
    missing = _missing(_created(node, geo), code)
    if missing:
        raise ValueError(rejection_message(node, missing, what=what, retry=retry))
    return Verdict(checked=True)


def report_fields(node: hou.Node, verdict: Verdict) -> dict[str, Any]:
    """Read after the last cook: new attributes and their type info. If it could not be seen, the reason."""
    if not verdict.checked:
        return {"typeinfo_check": {"checked": False, "reason": verdict.reason}}
    geo = _geometry(node)
    if geo is None:
        return {}
    return {"attributes_created": [a.to_dict() for a in _created(node, geo)]}


def diagnose_fields(node: hou.Node, code: str) -> dict[str, Any]:
    """Read from an already cooked node (does not cook): new attributes and those missing type info."""
    geo = _geometry(node)
    if geo is None:
        return {}
    created = _created(node, geo)
    fields: dict[str, Any] = {"attributes_created": [a.to_dict() for a in created]}
    missing = _missing(created, code)
    if missing:
        fields["typeinfo_missing"] = [
            {"class": a.cls, "name": a.name, "type": a.vex_type, "suggested": value}
            for a, value in missing
        ]
        fields["typeinfo_hint"] = "\n".join(
            [
                "These look like positions or directions but have no type info, so transforms "
                "leave them behind. create_wrangle/update_wrangle refuse code that creates them "
                "without it.",
                *_fix(node, missing, "update_wrangle"),
                GUESS_NOTE,
            ]
        )
    return fields
