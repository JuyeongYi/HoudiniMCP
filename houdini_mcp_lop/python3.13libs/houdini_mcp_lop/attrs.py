"""Read and write USD attributes on the composed stage.

Reads go straight to the stage after composition has finished. Writes are done by
inserting a `pythonscript` LOP - see the usdcommon module docstring for the reasons.

A write is one node (one Undo) per call. One attribute is given as name/value, several as
values. The type of a new attribute is decided from the schema registry (_schemas), and if the prim does not yet have the API schema
that defines the attribute, it is applied first - the renderer reads shaping/shadow attributes only when the API
is attached. Editing light values is also done with this one tool (light attributes are
attributes too). Names are accepted as the USD names.

The tool names carry `usd` because `houdini_mcp_base` already has `list_attributes`,
which handles geometry attributes. They are different things.
"""

from __future__ import annotations

import difflib
from typing import Any

from houdini_mcp import tool, undoable

from ._schemas import api_attribute, close_type_names, typed_owners
from .usdcommon import (
    attr_spec,
    author_attributes,
    jsonify,
    node_report,
    prim_at,
    resolve_lop,
    stage_of,
)

DEFAULT_LOP = "/stage"

UsdValue = float | int | str | bool | list[Any] | None
"""A value that can be put in an attribute. Vectors and arrays are given as lists.

    3.5                     double / float
    [1, 2, 3]               float3 / double3
    [[0,0,0], [1,1,1]]      float3[]
    "over"                  token / string

None means "not given". USD does not accept None as a value (Set fails with a type
mismatch, measured on 22.0.368).
"""

TYPE_NAME_EXAMPLES = "double, float, float3, double3, color3f, token, string, bool, int, asset, float3[]"

FIX_SINGLE = (
    "To author it as a plain attribute, pass type_name (e.g. double, float3, token, "
    "float3[]). Look up schema attribute names and types with usd_schema_info."
)
FIX_VALUES = (
    "Fix the name, or set this attribute alone with name, value and type_name to author "
    "it as a plain attribute. Look up schema attribute names and types with usd_schema_info."
)
"""The "how to fix" appended to the end of the message when the type could not be decided. Differs per form."""


@tool()
def list_usd_attributes(
    lop: str = DEFAULT_LOP,
    primpath: str = "/",
    authored_only: bool = True,
    frame: float | None = None,
) -> dict[str, Any]:
    """List a prim's attributes: name, type, whether authored, whether time-varying.

    Values are not included (an attribute can be a huge array); use get_usd_attribute for a value.

    Args:
        lop: LOP node or LOP network path.
        primpath: Prim path.
        authored_only: True lists only attributes with authored values; False also lists
            schema-defined ones (dozens).
        frame: Inspect the stage cooked at this frame.
    """
    node = resolve_lop(lop)
    prim = prim_at(stage_of(node, frame), primpath)

    attrs = []
    for attr in prim.GetAttributes():
        if authored_only and not attr.HasAuthoredValue():
            continue
        attrs.append(
            {
                "name": attr.GetName(),
                "type": str(attr.GetTypeName()),
                "authored": attr.HasAuthoredValue(),
                "time_varying": attr.ValueMightBeTimeVarying(),
                "time_sample_count": attr.GetNumTimeSamples(),
                "variability": str(attr.GetVariability()).rsplit(".", 1)[-1],
            }
        )

    return {
        "lop": node.path(),
        "path": str(prim.GetPath()),
        "type": str(prim.GetTypeName()) or None,
        "count": len(attrs),
        "attributes": attrs,
    }


@tool()
def get_usd_attribute(
    lop: str = DEFAULT_LOP,
    primpath: str = "/",
    name: str = "",
    frame: float | None = None,
    max_array: int = 16,
) -> dict[str, Any]:
    """Read an attribute value from the composed stage.

    Time-sample range and count are included when present. Use prim_origin to see which layer a value comes from.

    Args:
        lop: LOP node or LOP network path.
        primpath: Prim path.
        name: Attribute name, e.g. radius, points, inputs:intensity.
        frame: Read the value at this time. Omit for the default value.
        max_array: Maximum number of array elements returned.
    """
    from pxr import Usd

    if not name:
        raise ValueError(
            "Pass the attribute name to read. "
            "If you don't know it, list attributes first with list_usd_attributes."
        )

    node = resolve_lop(lop)
    prim = prim_at(stage_of(node, frame), primpath)

    attr = prim.GetAttribute(name)
    if not attr:
        available = [a.GetName() for a in prim.GetAttributes() if a.HasAuthoredValue()]
        raise ValueError(
            f"No such attribute on {primpath}: {name!r}. "
            f"Authored attributes: {', '.join(available[:20]) or '(none)'}"
        )

    time = Usd.TimeCode(frame) if frame is not None else Usd.TimeCode.Default()
    samples = attr.GetTimeSamples()

    return {
        "lop": node.path(),
        "path": str(prim.GetPath()),
        "name": attr.GetName(),
        "type": str(attr.GetTypeName()),
        "authored": attr.HasAuthoredValue(),
        "value": jsonify(attr.Get(time), max_array),
        "time_varying": attr.ValueMightBeTimeVarying(),
        "time_samples": [samples[0], samples[-1]] if samples else None,
        "time_sample_count": len(samples),
    }


def _requested(
    name: str | None, value: Any, values: dict[str, Any] | None, type_name: str | None
) -> dict[str, Any]:
    """Check that exactly one of name+value and values was received, and shape it into {name: value}."""
    if values:
        if name is not None or value is not None:
            raise ValueError(
                "Pass either name + value (one attribute) or values (several), not both. "
                "To set several, put them all in values, e.g. "
                'values={"inputs:intensity": 5.0, "inputs:exposure": 1.0}.'
            )
        if type_name:
            raise ValueError(
                "type_name only works with name + value (one attribute). In values, each "
                "type comes from the prim or from the schema that defines the attribute. "
                "Set an attribute that needs an explicit type in its own call with name, "
                "value and type_name."
            )
        empty = [key for key, item in values.items() if item is None]
        if empty:
            raise ValueError(
                f"values has no value for: {', '.join(empty)}. Give every attribute a "
                f'value (an empty string "" clears an asset path such as '
                f"inputs:texture:file), or leave it out."
            )
        return dict(values)
    if not name:
        raise ValueError(
            "Pass what to set: name + value for one attribute, or values for several, e.g. "
            'values={"inputs:intensity": 5.0, "inputs:color": [1, 0.9, 0.8]}. '
            "Find attribute names with list_usd_attributes or prim_info."
        )
    if value is None:
        raise ValueError(
            f"Pass value together with name {name!r}, e.g. value=2.5 or value=[1, 0, 0]. "
            f"To set several attributes, use values instead."
        )
    return {name: value}


def _check_type_name(type_name: str) -> None:
    from pxr import Sdf

    if not Sdf.ValueTypeNames.Find(type_name):
        raise ValueError(
            f"No such USD type: {type_name!r}. Closest: "
            f"{', '.join(close_type_names(type_name)) or '(none)'}. "
            f"Use names like {TYPE_NAME_EXAMPLES}."
        )


def _resolve(prim, name: str, type_name: str | None, fix: str) -> tuple[str, str | None]:
    """One attribute's (USD type, API schema to apply first or None). ValueError if it cannot be decided.

    Order:
      1. An attribute already on the prim. Even with no value it exists if the prim type or an applied API defines it.
      2. Among the single-apply API schemas that define that name, if exactly one can be applied to this prim,
         use its type and apply the API first (inputs:shaping:* -> ShapingAPI).
      3. type_name (comes only from the single form). A new attribute the schemas could not decide.
    A name defined only by another concrete prim type (inputs:radius on a DistantLight) is not used
    and fails. It would only leave a value in the scene that the renderer ignores, and a typo that could
    plausibly exist somewhere among the 160 or so types would also pass (inputs:brightness belongs to
    KarmaGelLightFilter - measured on 22.0.368). That type name is put in the message so it is visible what was wrong.
    `fix` is the "how to fix" text to append to the end of the failure message.
    """
    attr = prim.GetAttribute(name)
    if attr:
        return str(attr.GetTypeName()), None

    prim_type = str(prim.GetTypeName())
    where = f"{prim.GetPath()} ({prim_type or 'no type'})"
    if prim.GetRelationship(name):
        raise ValueError(
            f"{name!r} on {where} is a relationship, not an attribute; set_usd_attribute "
            f"writes attributes only. For light links use set_light_link."
        )

    defined = api_attribute(name)
    checks = [(d, prim.CanApplyAPI(d["api"])) for d in defined]
    usable = [d for d, ok in checks if ok]
    if len(usable) == 1:
        return usable[0]["type"], usable[0]["api"]
    if type_name:
        _check_type_name(type_name)
        return type_name, None
    if usable:
        apis = ", ".join(d["api"] for d in usable)
        raise ValueError(
            f"{name!r} is defined by several API schemas ({apis}) and {where} has none "
            f"of them, so which one to apply is unclear. {fix}"
        )
    if defined:
        reasons = "; ".join(f"{d['api']}: {ok.whyNot or 'not allowed'}" for d, ok in checks)
        raise ValueError(
            f"{name!r} is defined by API schemas that cannot be applied to {where} "
            f"({reasons}). {fix}"
        )

    owners = typed_owners(name)
    reason = (
        f"only other prim types define it ({', '.join(owners)}), and renderers ignore "
        f"it on this one"
        if owners
        else "no USD schema defines it"
    )
    known = [a.GetName() for a in prim.GetAttributes()]
    close = difflib.get_close_matches(name, known, n=5, cutoff=0.5)
    raise ValueError(
        f"{where} has no attribute {name!r}; {reason}. "
        f"Similar names on this prim: {', '.join(close) or '(none)'}. {fix}"
    )


@tool()
@undoable("Set USD attributes")
def set_usd_attribute(
    lop: str,
    primpath: str,
    comment: str,
    name: str | None = None,
    value: UsdValue = None,
    values: dict[str, UsdValue] | None = None,
    type_name: str | None = None,
    frame: float | None = None,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Set one or several USD attributes on a prim by inserting one `pythonscript` LOP.

    Give either `name` + `value` for one attribute, or `values` for several at once, e.g.
    values={"inputs:intensity": 5.0, "inputs:color": [1, 0.9, 0.8],
    "inputs:shaping:cone:angle": 30}. Either way the call creates one node (one undo
    step). The edit stays in the scene as a node (recook, undo and save work naturally,
    and the code shows what was written), and downstream connections of `lop` are
    rewired after it.

    Names are USD attribute names. This is also how to change a light: inputs:intensity,
    inputs:exposure, inputs:color, inputs:enableColorTemperature, inputs:colorTemperature,
    inputs:normalize, inputs:diffuse, inputs:specular; shape inputs:radius, inputs:width,
    inputs:height, inputs:length, inputs:angle, inputs:texture:file; shaping
    inputs:shaping:cone:angle, inputs:shaping:cone:softness, inputs:shaping:focus,
    inputs:shaping:ies:file; shadow inputs:shadow:enable, inputs:shadow:color,
    inputs:shadow:distance. prim_info returns a light's current values under these
    names, so they can be edited and passed back as values.

    Each attribute's type is found for you:
    - An attribute the prim already has keeps its type.
    - An attribute defined by an API schema the prim lacks gets the schema's type, and
      the schema is applied first (inputs:shaping:* applies ShapingAPI, inputs:shadow:*
      applies ShadowAPI). `applied_api_schemas` in the result lists them.
    - Anything else fails: a typo, or a name only other prim types define (e.g.
      inputs:radius on a DistantLight, whose size is inputs:angle). To author such an
      attribute on purpose, pass `type_name` with name + value. Look up names and types
      with usd_schema_info.

    The result has the values read back from the stage (`set`) and their USD types
    (`types`). If any name in values fails, nothing is authored and the error lists
    every failing name.

    Args:
        lop: LOP node path that feeds the edit. A network path uses its display node.
        primpath: Prim to author the values on.
        comment: Why this edit is needed. Stored as the node comment (English).
        name: One attribute name, e.g. radius, inputs:intensity, visibility. Use with
            value; leave out when using values.
        value: Value for name. Vectors and arrays are lists, e.g. 2.5, [1,0,0],
            [[0,0,0],[1,1,1]].
        values: Several attributes in one node as {name: value}, e.g.
            {"inputs:intensity": 5.0, "inputs:exposure": 1.0}. Use instead of name and value.
        type_name: USD type for a new attribute no schema defines, e.g. double, float3,
            token, float3[], asset, color3f. Only with name + value; ignored when the
            prim or a schema already defines the attribute.
        frame: Author the values as time samples at this time. Omit for default values.
        node_name: Name of the created node. Omit to derive it from the attribute name
            (one attribute) or the prim name (several).
    """
    from pxr import Usd

    requested = _requested(name, value, values, type_name)
    single = not values

    node = resolve_lop(lop)
    prim = prim_at(stage_of(node, frame), primpath)
    path = str(prim.GetPath())

    spec: list[dict[str, Any]] = []
    applied: set[str] = set()
    failures: list[str] = []
    for attr_name, attr_value in requested.items():
        try:
            resolved, api = _resolve(
                prim, attr_name, type_name, FIX_SINGLE if single else FIX_VALUES
            )
        except ValueError as exc:
            if single:
                raise
            # Collect failures and report them at once so the caller is not made to fix them one by one and call again.
            failures.append(str(exc))
            continue
        if api:
            applied.add(api)
        spec.append(attr_spec(path, attr_name, resolved, attr_value, frame, apply=api))
    if failures:
        raise ValueError(
            f"Nothing was authored: {len(failures)} of {len(requested)} attributes could "
            f"not be resolved.\n- " + "\n- ".join(failures)
        )

    if node_name:
        label = node_name
    elif len(spec) == 1:
        label = "set_" + spec[0]["name"].replace(":", "_")
    else:
        label = f"set_{prim.GetName()}_attrs"
    created = author_attributes(node, label, comment, spec)
    edited = created["node"]

    # Read back whether it was actually applied and return that. The tool must report the result.
    after = prim_at(stage_of(edited, frame), path)
    time = Usd.TimeCode(frame) if frame is not None else Usd.TimeCode.Default()
    readback: dict[str, Any] = {}
    for item in spec:
        attr = after.GetAttribute(item["name"])
        readback[item["name"]] = jsonify(attr.Get(time)) if attr else None

    return node_report(
        edited,
        {
            "path": path,
            "set": readback,
            "types": {item["name"]: item["type"] for item in spec},
            "applied_api_schemas": sorted(applied),
            "rewired": created["rewired"],
        },
    )
