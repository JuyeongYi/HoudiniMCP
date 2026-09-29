"""UsdLux lights: list, inspect, create, edit and link.

라이트를 **프림으로** 다룬다. 노드 파라미터로 찾지 않는다 - 레퍼런스로 들어온
라이트나 다른 DCC 가 만든 라이트는 LOP 노드가 아예 없기 때문이다.
`prim.HasAPI(UsdLux.LightAPI)` 가 출처와 무관하게 라이트를 찾아 준다.

값을 읽는 것도 `UsdLux.LightAPI` 로 한다. 값을 쓰는 것은 세 갈래다.

    create_light      라이트 LOP 노드를 만든다. 프림을 새로 만드는 일이라
                      노드가 맞다. USD 속성 이름을 hou.text.encode 로
                      파라미터 이름으로 바꿔 걸고, 짝 `_control` 을 set 으로
                      올린다(섀도 속성은 기본이 none 이라 그대로면 안 쓰인다).
    set_light         이미 있는 라이트 프림의 값을 바꾼다. attrs 와 같은
                      pythonscript 경로를 쓰므로 레퍼런스로 들어온 라이트도
                      고칠 수 있다. 셰이핑·섀도 API 도 필요하면 적용한다.
    set_light_link    라이트(또는 섀도) 링킹 콜렉션을 건다.

읽기와 쓰기는 같은 속성 어휘(_lightcommon.LIGHT_PROPERTIES)를 쓴다.
검증용 기본 조명(create_light_rig)은 lightrig 모듈에 있다.
"""

from __future__ import annotations

from typing import Any, Literal

from houdini_mcp import tool, undoable

from ._lightcommon import (
    LIGHT_PROPERTIES,
    LIGHT_TYPES,
    SHADOW_ALIASES,
    SHAPE_PROPERTIES,
    SHAPING_ALIASES,
    LightType,
    light_brief,
    property_usd_name,
    set_light_parms,
)
from ._schemas import api_attribute
from .usdcommon import (
    attr_spec,
    author_attributes,
    author_python,
    jsonify,
    node_report,
    place_lop,
    prim_at,
    python_lop_code,
    resolve_lop,
    set_xform_parms,
    stage_of,
)

DEFAULT_LOP = "/stage"

LinkKind = Literal["light", "shadow"]

MAX_LINK_REPORT = 20
"""set_light_link 결과에 실을 포함/제외 지오메트리 경로 수 상한."""


def _require_light(prim, primpath: str):
    from pxr import UsdLux

    if not prim.HasAPI(UsdLux.LightAPI):
        raise ValueError(
            f"{primpath} is not a light (type {prim.GetTypeName()}). "
            f"Find real light paths with list_lights."
        )
    return UsdLux.LightAPI(prim)


def _collection_brief(collection) -> dict[str, Any]:
    include_root = collection.GetIncludeRootAttr().Get()
    return {
        "include_root": bool(include_root) if include_root is not None else None,
        "includes": [str(p) for p in collection.GetIncludesRel().GetTargets()],
        "excludes": [str(p) for p in collection.GetExcludesRel().GetTargets()],
    }


@tool()
def list_lights(lop: str = DEFAULT_LOP, limit: int = 200) -> dict[str, Any]:
    """List all lights on the stage: type, intensity, color, position.

    Finds prims with `UsdLux.LightAPI`, so lights referenced in or made by other DCCs
    appear as well as lights made by LOP nodes.

    Args:
        lop: LOP node or LOP network path.
        limit: Maximum number of lights returned.
    """
    from pxr import Usd, UsdLux

    node = resolve_lop(lop)
    stage = stage_of(node)

    lights = []
    truncated = False
    for prim in Usd.PrimRange(stage.GetPseudoRoot(), Usd.PrimDefaultPredicate):
        if not prim.HasAPI(UsdLux.LightAPI):
            continue
        if len(lights) >= limit:
            truncated = True
            break
        lights.append(light_brief(prim))

    return {
        "lop": node.path(),
        "count": len(lights),
        "truncated": truncated,
        "lights": lights,
    }


@tool()
def light_info(lop: str = DEFAULT_LOP, primpath: str = "") -> dict[str, Any]:
    """Show everything about one light: intensity, color, shape, shaping, shadow, linking, transform.

    Keys in `shaping` and `shadow` are the same aliases set_light accepts (cone_angle,
    shadow_enable ...), so read names can be passed to set_light as they are.

    Args:
        lop: LOP node or LOP network path.
        primpath: Light prim path. Find it with list_lights.
    """
    from pxr import UsdGeom, UsdLux

    if not primpath:
        raise ValueError(
            "Pass the light prim path. If you don't know it, call list_lights first."
        )

    node = resolve_lop(lop)
    prim = prim_at(stage_of(node), primpath)
    light = _require_light(prim, primpath)

    info = light_brief(prim)
    info["lop"] = node.path()

    # 스키마가 정의한 속성을 전부 훑는다. 라이트 종류마다 다르므로 프림에서 얻는다.
    properties: dict[str, Any] = {}
    for attr in prim.GetAttributes():
        name = attr.GetName()
        if name.startswith("inputs:"):
            properties[name] = jsonify(attr.Get())
    info["properties"] = properties

    def aliased(aliases):
        values = {}
        for alias in aliases:
            attr = prim.GetAttribute(LIGHT_PROPERTIES[alias][0])
            values[alias] = jsonify(attr.Get()) if attr else None
        return values

    info["shaping_applied"] = prim.HasAPI(UsdLux.ShapingAPI)
    if info["shaping_applied"]:
        info["shaping"] = aliased(SHAPING_ALIASES)
    info["shadow_applied"] = prim.HasAPI(UsdLux.ShadowAPI)
    if info["shadow_applied"]:
        info["shadow"] = aliased(SHADOW_ALIASES)

    info["light_link"] = _collection_brief(light.GetLightLinkCollectionAPI())
    info["shadow_link"] = _collection_brief(light.GetShadowLinkCollectionAPI())

    xformable = UsdGeom.Xformable(prim)
    if xformable:
        info["xform_ops"] = [op.GetOpName() for op in xformable.GetOrderedXformOps()]
        info["world_transform"] = jsonify(xformable.ComputeLocalToWorldTransform(0))

    return info


@tool()
@undoable("Create light")
def create_light(
    lop: str,
    light_type: LightType,
    primpath: str,
    comment: str,
    intensity: float | None = None,
    exposure: float | None = None,
    color: list[float] | None = None,
    translate: list[float] | None = None,
    rotate: list[float] | None = None,
    texture: str | None = None,
    properties: dict[str, Any] | None = None,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Create a UsdLux light (light / domelight LOP).

    Name lights by role, e.g. `key_light`, `rim_light`, `env_dome`, not `light1`; the
    same goes for prim paths.

    Values are set on parameters with the USD name encoded, and the paired `_control`
    is raised to set. After creation the actual values are read back from the stage, so
    you can see at once whether the intensity took. An empty LOP network creates the
    light with no input.

    Args:
        lop: Input LOP node path. A network path attaches after its display node.
        light_type: One of distant, sphere, point, disk, rect, cylinder, dome.
        primpath: Light prim path to create, e.g. /lights/key_light.
        comment: What this light does. Stored as the node comment (English).
        intensity: Intensity.
        exposure: Exposure in stops; intensity is multiplied by 2^exposure.
        color: RGB, e.g. [1.0, 0.95, 0.9].
        translate: Position [x, y, z].
        rotate: Rotation [rx, ry, rz] in degrees. Lights shine along local -Z.
        texture: Texture (HDRI) file for dome/rect lights.
        properties: Other properties, same vocabulary as set_light: aliases (cone_angle,
            shadow_enable, radius ...) or USD names (inputs:shaping:cone:angle),
            e.g. {"radius": 0.2, "shadow_color": [0.1, 0.1, 0.2]}.
        node_name: Name of the created node. Omit to derive it from the prim name.
    """
    if light_type not in LIGHT_TYPES:
        raise ValueError(
            f"Unknown light type: {light_type!r}. "
            f"Use one of: {', '.join(sorted(LIGHT_TYPES))}."
        )

    node_type, token = LIGHT_TYPES[light_type]
    leaf = primpath.rstrip("/").rsplit("/", 1)[-1] or f"{light_type}_light"
    created, _ = place_lop(lop, node_type, node_name or leaf, comment)
    created.parm("primpath").set(primpath)
    if token is not None:
        created.parm("lighttype").set(token)

    values: dict[str, Any] = {}
    for key, value in (
        ("intensity", intensity),
        ("exposure", exposure),
        ("color", color),
        ("texture", texture),
    ):
        if value is not None:
            values[key] = value
    values.update(properties or {})
    applied = set_light_parms(created, values)
    set_xform_parms(created, translate, rotate)

    prim = prim_at(stage_of(created), primpath)
    return node_report(
        created, {"light": light_brief(prim), "parms": applied}
    )


@tool()
@undoable("Set light properties")
def set_light(
    lop: str,
    primpath: str,
    comment: str,
    properties: dict[str, Any] | None = None,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Change properties of an existing light prim by inserting a `pythonscript` LOP.

    It does not look up the LOP node that made the light and edit its parameters, so
    lights referenced in or made by other DCCs can be edited too.

    Property names match those returned by light_info. Aliases: intensity, exposure,
    color, diffuse, specular, normalize, color_temperature, enable_color_temperature,
    radius, width, height, length, angle, texture, cone_angle, cone_softness, focus,
    focus_tint, ies_file, ies_normalize, ies_angle_scale, shadow_enable, shadow_color,
    shadow_distance, shadow_falloff, shadow_falloff_gamma; or a USD name starting with
    `inputs:`. Shaping/shadow properties also apply ShapingAPI / ShadowAPI if missing.

    Args:
        lop: Input LOP node path.
        primpath: Light prim to edit.
        comment: Why it is changed. Stored as the node comment (English).
        properties: Property names and values, e.g. {"intensity": 5.0,
            "color": [1, 0.9, 0.8], "cone_angle": 30, "inputs:karma:light:spread": 0.5}.
        node_name: Name of the created node. Omit to derive it from the prim name.
    """
    if not properties:
        raise ValueError(
            "Pass the properties to change, e.g. {\"intensity\": 5.0, \"exposure\": 1.0}. "
            f"Available aliases: {', '.join(sorted(LIGHT_PROPERTIES))}. "
            f"USD names starting with 'inputs:' also work."
        )

    node = resolve_lop(lop)
    prim = prim_at(stage_of(node), primpath)
    _require_light(prim, primpath)

    prim_type = str(prim.GetTypeName())
    shape_only = {name for names in SHAPE_PROPERTIES.values() for name in names}
    meaningful = SHAPE_PROPERTIES.get(prim_type, set())

    spec = []
    ignored = []
    applied_apis: set[str] = set()
    for key, value in properties.items():
        usd_name = property_usd_name(key)
        alias = LIGHT_PROPERTIES.get(key)
        attr = prim.GetAttribute(usd_name)
        api = alias[2] if alias else None
        if attr:
            type_name = str(attr.GetTypeName())
        elif alias:
            type_name = alias[1]
        else:
            defined = api_attribute(usd_name)
            if not defined:
                raise ValueError(
                    f"{primpath} ({prim_type}) has no attribute {usd_name!r}, and no API "
                    f"schema defining it was found. Check names in the properties of "
                    f"light_info or with usd_schema_info(name=\"{prim_type}\")."
                )
            type_name = defined[0]["type"]
            api = defined[0]["api"]
        if api and prim.HasAPI(api):
            api = None
        if api:
            applied_apis.add(api)
        if key in shape_only and key not in meaningful:
            # USD 는 받아 두지만 렌더러가 무시한다. 조용히 넘어가지 않고 알린다.
            ignored.append(key)
        spec.append(attr_spec(str(prim.GetPath()), usd_name, type_name, value, apply=api))

    leaf = primpath.rstrip("/").rsplit("/", 1)[-1] or "light"
    created = author_attributes(node, node_name or f"tune_{leaf}", comment, spec)
    edited = created["node"]
    after = prim_at(stage_of(edited), primpath)

    result = node_report(
        edited,
        {
            "path": primpath,
            "light": light_brief(after),
            "set": {
                item["name"]: jsonify(after.GetAttribute(item["name"]).Get())
                for item in spec
            },
            "applied_api_schemas": sorted(applied_apis),
            "rewired": created["rewired"],
        },
    )
    if ignored:
        result["warnings"] = list(result["warnings"]) + [
            f"{prim_type} ignores these shape properties: {', '.join(ignored)}"
        ]
    return result


LINK_BODY = '''\
from pxr import UsdLux

for item in spec:
    prim = stage.GetPrimAtPath(item["light"])
    if not prim:
        raise hou.NodeError("No such light: " + item["light"])
    light = UsdLux.LightAPI(prim)
    if item["link"] == "shadow":
        collection = light.GetShadowLinkCollectionAPI()
    else:
        collection = light.GetLightLinkCollectionAPI()
    collection.CreateIncludeRootAttr().Set(item["include_root"])
    collection.CreateIncludesRel().SetTargets([Sdf.Path(p) for p in item["includes"]])
    collection.CreateExcludesRel().SetTargets([Sdf.Path(p) for p in item["excludes"]])
'''
"""라이트/섀도 링킹 콜렉션을 거는 pythonscript 본문."""


@tool()
@undoable("Set light link")
def set_light_link(
    lop: str,
    light: str,
    comment: str,
    include: list[str] | None = None,
    exclude: list[str] | None = None,
    link: LinkKind = "light",
    node_name: str | None = None,
) -> dict[str, Any]:
    """Set which geometry a light illuminates (or casts shadows from): light linking.

    Authors the light's built-in `collection:lightLink` / `collection:shadowLink` with a
    `pythonscript` LOP. With include, only those prims (and descendants) are lit; if
    omitted, everything is lit except exclude. Afterwards, which stage geometry is
    actually included is computed and returned.

    Args:
        lop: Input LOP node path.
        light: Light prim path. Find it with list_lights.
        comment: Why it is linked this way. Stored as the node comment (English).
        include: Prim paths to illuminate, e.g. ["/world/hero"]. Omit for everything.
        exclude: Prim paths to leave out, e.g. ["/world/ground"].
        link: "light" (illumination) or "shadow" (shadow casting).
        node_name: Name of the created node. Omit to derive it from the light name.
    """
    from pxr import Usd, UsdGeom, UsdLux

    node = resolve_lop(lop)
    stage = stage_of(node)
    prim = prim_at(stage, light)
    _require_light(prim, light)
    for path in (include or []) + (exclude or []):
        prim_at(stage, path)

    spec = [
        {
            "light": str(prim.GetPath()),
            "link": link,
            "include_root": not include,
            "includes": list(include or []),
            "excludes": list(exclude or []),
        }
    ]
    leaf = light.rstrip("/").rsplit("/", 1)[-1] or "light"
    created = author_python(
        node, node_name or f"{link}link_{leaf}", comment, python_lop_code(LINK_BODY, spec)
    )
    edited = created["node"]
    after_stage = stage_of(edited)
    api = UsdLux.LightAPI(after_stage.GetPrimAtPath(str(prim.GetPath())))
    collection = (
        api.GetShadowLinkCollectionAPI() if link == "shadow" else api.GetLightLinkCollectionAPI()
    )
    query = collection.ComputeMembershipQuery()

    linked: list[str] = []
    unlinked: list[str] = []
    for geo in Usd.PrimRange(after_stage.GetPseudoRoot(), Usd.PrimDefaultPredicate):
        if not geo.IsA(UsdGeom.Gprim):
            continue
        (linked if query.IsPathIncluded(geo.GetPath()) else unlinked).append(
            str(geo.GetPath())
        )

    return node_report(
        edited,
        {
            "light": str(prim.GetPath()),
            "link": link,
            "collection": _collection_brief(collection),
            "linked_count": len(linked),
            "unlinked_count": len(unlinked),
            "linked": linked[:MAX_LINK_REPORT],
            "unlinked": unlinked[:MAX_LINK_REPORT],
            "rewired": created["rewired"],
        },
    )
