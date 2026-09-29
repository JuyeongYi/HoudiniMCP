"""Read and write USD attributes on the composed stage.

읽기는 컴포지션이 끝난 스테이지에서 바로 한다. 쓰기는 `pythonscript` LOP 을
끼워 넣어서 한다 - 자세한 이유는 usdcommon 의 모듈 docstring 을 본다.

툴 이름에 `usd` 가 붙는 이유는 `houdini_mcp_base` 에 지오메트리 어트리뷰트를
다루는 `list_attributes` 가 이미 있기 때문이다. 둘은 다른 것이다.
"""

from __future__ import annotations

import difflib
from typing import Any

from houdini_mcp import tool, undoable

from ._schemas import api_attribute, close_type_names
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
"""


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


@tool()
@undoable("Set USD attribute")
def set_usd_attribute(
    lop: str,
    primpath: str,
    name: str,
    value: UsdValue,
    comment: str,
    type_name: str | None = None,
    frame: float | None = None,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Set an attribute value by inserting a `pythonscript` LOP.

    The edit stays in the scene as a node (recook, undo and save work naturally, and the
    code shows what was written). Downstream connections of `lop` are rewired after the
    new node. Each call creates one node (one edit = one node = one undo).

    An existing attribute keeps its type. For a new one, the type is looked up from API
    schema definitions (e.g. inputs:shaping:cone:angle -> float from ShapingAPI); if that
    fails, pass `type_name`. Find attribute names and types with usd_schema_info. This
    tool does not apply API schemas; set_light applies ShapingAPI/ShadowAPI when needed.

    Args:
        lop: LOP node path that feeds the edit. A network path uses its display node.
        primpath: Prim to author the value on.
        name: Attribute name, e.g. radius, inputs:intensity, visibility.
        value: Value to set. Vectors and arrays are lists, e.g. 2.5, [1,0,0], [[0,0,0],[1,1,1]].
        comment: Why this edit is needed. Stored as the node comment (English).
        type_name: USD type for a new attribute, e.g. double, float3, token, float3[],
            asset, color3f. Ignored if the attribute already exists.
        frame: Author the value as a time sample at this time. Omit for the default value.
        node_name: Name of the created node. Omit to derive it from the attribute name.
    """
    from pxr import Sdf, Usd

    node = resolve_lop(lop)
    prim = prim_at(stage_of(node, frame), primpath)

    attr = prim.GetAttribute(name)
    schema_hint = None
    if attr:
        resolved_type = str(attr.GetTypeName())
    elif type_name:
        if not Sdf.ValueTypeNames.Find(type_name):
            raise ValueError(
                f"No such USD type: {type_name!r}. Closest: "
                f"{', '.join(close_type_names(type_name)) or '(none)'}. "
                f"Use names like double, float, float3, double3, color3f, token, "
                f"string, bool, int, asset, float3[]."
            )
        resolved_type = type_name
    else:
        # 적용되지 않은 API 스키마의 속성이면 스키마 정의에서 타입을 얻는다.
        defined = api_attribute(name)
        if not defined:
            known = [a.GetName() for a in prim.GetAttributes()]
            close = difflib.get_close_matches(name, known, n=5, cutoff=0.5)
            raise ValueError(
                f"{primpath} has no attribute {name!r}. "
                f"Similar names: {', '.join(close) or '(none)'}. To create a new one, "
                f"pass type_name (e.g. double, float3, token, float3[]). "
                f"Look up schema attribute names and types with usd_schema_info."
            )
        resolved_type = defined[0]["type"]
        schema_hint = {
            "defined_by": [d["api"] for d in defined],
            "note": "This attribute belongs to an API schema not applied to the prim. "
            "Renderers may ignore it until the API is applied.",
        }

    spec = [attr_spec(str(prim.GetPath()), name, resolved_type, value, frame)]

    safe = name.replace(":", "_")
    created = author_attributes(node, node_name or f"set_{safe}", comment, spec)
    edited = created["node"]

    # 실제로 걸렸는지 읽어서 돌려준다. 툴이 결과를 알려줘야 한다.
    result = prim_at(stage_of(edited, frame), primpath).GetAttribute(name)
    time = Usd.TimeCode(frame) if frame is not None else Usd.TimeCode.Default()

    return node_report(
        edited,
        {
            "path": primpath,
            "attribute": name,
            "attribute_type": resolved_type,
            "value": jsonify(result.Get(time)) if result else None,
            "rewired": created["rewired"],
            "schema": schema_hint,
        },
    )
