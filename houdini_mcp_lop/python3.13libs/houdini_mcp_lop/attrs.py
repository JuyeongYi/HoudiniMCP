"""Read and write USD attributes on the composed stage.

읽기는 컴포지션이 끝난 스테이지에서 바로 한다. 쓰기는 `pythonscript` LOP 을
끼워 넣어서 한다 - 자세한 이유는 usdcommon 의 모듈 docstring 을 본다.

쓰기는 한 번 부를 때 노드 하나(Undo 하나)다. 속성 하나는 name/value 로, 여럿은
values 로 받는다. 새 속성의 타입은 스키마 레지스트리(_schemas)에서 정하고, 그 속성을
정의하는 API 스키마가 프림에 아직 없으면 먼저 적용한다 - 셰이핑·섀도 속성은 API 가
붙어 있어야 렌더러가 읽는다. 라이트 값 고치기도 이 툴 하나로 한다(라이트 속성도
어트리뷰트다). 이름은 USD 이름 그대로 받는다.

툴 이름에 `usd` 가 붙는 이유는 `houdini_mcp_base` 에 지오메트리 어트리뷰트를
다루는 `list_attributes` 가 이미 있기 때문이다. 둘은 다른 것이다.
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
"""어트리뷰트에 넣을 수 있는 값. 벡터와 배열은 리스트로 준다.

    3.5                     double / float
    [1, 2, 3]               float3 / double3
    [[0,0,0], [1,1,1]]      float3[]
    "over"                  token / string

None 은 "주지 않음"이다. USD 는 None 을 값으로 받지 않는다(Set 이 타입 불일치로
실패한다, 22.0.368 실측).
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
"""타입을 정하지 못했을 때 메시지 끝에 붙이는 "어떻게 고치나". 형식마다 다르다."""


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
    """name+value 와 values 중 정확히 하나를 받았는지 보고 {이름: 값} 으로 맞춘다."""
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
    """속성 하나의 (USD 타입, 먼저 적용할 API 스키마 또는 None). 못 정하면 ValueError.

    순서:
      1. 프림에 이미 있는 속성. 값이 없어도 프림 타입이나 적용된 API 가 정의하면 있다.
      2. 그 이름을 정의하는 단일 적용 API 스키마 중 이 프림에 적용할 수 있는 것이
         하나뿐이면 그 타입을 쓰고 API 를 먼저 적용한다(inputs:shaping:* -> ShapingAPI).
      3. type_name(단일 형식에서만 온다). 스키마가 정하지 못한 새 속성이다.
    다른 구체 프림 타입만 정의하는 이름(DistantLight 에 inputs:radius)은 쓰지 않고
    실패시킨다. 렌더러가 무시하는 값이 씬에 남을 뿐이고, 160 여 개 타입 중 어딘가에는
    있을 법한 오타도 통과한다(inputs:brightness 는 KarmaGelLightFilter 의 것이다 -
    22.0.368 실측). 그 타입 이름은 메시지에 실어 무엇이 틀렸는지 보이게 한다.
    `fix` 는 실패 메시지 끝에 붙일 "어떻게 고치나" 문구다.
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
            # 하나씩 고치며 여러 번 다시 부르지 않게 실패를 모아 한 번에 알린다.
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

    # 실제로 걸렸는지 읽어서 돌려준다. 툴이 결과를 알려줘야 한다.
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
