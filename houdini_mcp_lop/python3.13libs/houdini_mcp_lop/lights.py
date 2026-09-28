"""UsdLux 라이트.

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
            f"{primpath} 는 라이트가 아닙니다(타입 {prim.GetTypeName()}). "
            f"list_lights 로 실제 라이트 경로를 확인하세요."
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
    """스테이지의 라이트 전부 - 타입, 세기, 색, 위치.

    `UsdLux.LightAPI` 가 붙은 프림을 찾는다. 그래서 LOP 노드로 만든 라이트뿐
    아니라 레퍼런스로 들어온 라이트, 다른 DCC 가 만든 라이트도 다 나온다.

    Args:
        lop: LOP 노드 또는 LOP 네트워크 경로.
        limit: 돌려줄 라이트 수 상한.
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
    """라이트 하나의 전부 - 세기, 색, 모양, 셰이핑, 그림자, 링킹, 변환.

    `shaping` 과 `shadow` 의 키는 set_light 가 받는 별칭과 같다(cone_angle,
    shadow_enable ...). 읽은 이름 그대로 set_light 에 넣으면 된다.

    Args:
        lop: LOP 노드 또는 LOP 네트워크 경로.
        primpath: 라이트 프림 경로. list_lights 로 찾는다.
    """
    from pxr import UsdGeom, UsdLux

    if not primpath:
        raise ValueError(
            "라이트 프림 경로를 주세요. 경로를 모르면 list_lights 를 먼저 부릅니다."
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
    """UsdLux 라이트를 만든다(light / domelight LOP).

    이름은 역할이 드러나게 짓는다 - `light1` 이 아니라 `key_light`,
    `rim_light`, `env_dome` 처럼. 프림 경로도 마찬가지다.

    값은 USD 이름을 인코딩한 파라미터로 걸고 짝 `_control` 을 set 으로 올린다.
    만든 뒤 스테이지에서 실제 값을 읽어 돌려주므로, 세기가 걸렸는지 바로 알 수
    있다. 빈 LOP 네트워크를 주면 입력 없이 만든다.

    Args:
        lop: 입력이 될 LOP 노드 경로. 네트워크를 주면 디스플레이 노드 뒤에 붙는다.
        light_type: distant, sphere, point, disk, rect, cylinder, dome 중 하나.
        primpath: 만들 라이트 프림 경로. 예: /lights/key_light
        comment: 이 라이트가 무엇을 하는지. 노드 코멘트로 남는다. 영어로 쓴다.
        intensity: 세기.
        exposure: 노출(스톱). 세기에 2^exposure 가 곱해진다.
        color: RGB. 예: [1.0, 0.95, 0.9]
        translate: 위치 [x, y, z].
        rotate: 회전 [rx, ry, rz] (도). 라이트는 로컬 -Z 로 비춘다.
        texture: 돔/렉트 라이트의 텍스처(HDRI) 파일 경로.
        properties: 그 밖의 속성. set_light 와 같은 어휘 - 별칭(cone_angle,
            shadow_enable, radius ...) 이나 USD 이름(inputs:shaping:cone:angle).
            예: {"radius": 0.2, "shadow_color": [0.1, 0.1, 0.2]}
        node_name: 만들 노드 이름. 생략하면 프림 이름에서 짓는다.
    """
    if light_type not in LIGHT_TYPES:
        raise ValueError(
            f"그런 라이트 종류가 없습니다: {light_type!r}. "
            f"{', '.join(sorted(LIGHT_TYPES))} 중 하나를 주세요."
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
    """이미 있는 라이트 프림의 속성을 바꾼다. `pythonscript` LOP 을 끼워 넣는다.

    라이트를 만든 LOP 노드를 찾아 파라미터를 고치는 방식이 아니다. 그래서
    레퍼런스로 들어온 라이트나 다른 DCC 가 만든 라이트도 그대로 고칠 수 있다.

    속성 이름은 light_info 가 돌려주는 것과 같다. 별칭 - intensity, exposure,
    color, diffuse, specular, normalize, color_temperature,
    enable_color_temperature, radius, width, height, length, angle, texture,
    cone_angle, cone_softness, focus, focus_tint, ies_file, ies_normalize,
    ies_angle_scale, shadow_enable, shadow_color, shadow_distance,
    shadow_falloff, shadow_falloff_gamma - 또는 `inputs:` 로 시작하는 USD 이름.
    셰이핑·섀도 속성은 ShapingAPI / ShadowAPI 가 없으면 함께 적용한다.

    Args:
        lop: 입력이 될 LOP 노드 경로.
        primpath: 고칠 라이트 프림 경로.
        comment: 왜 이렇게 바꾸는지. 노드 코멘트로 남는다. 영어로 쓴다.
        properties: 속성 이름과 값. 예: {"intensity": 5.0, "color": [1, 0.9, 0.8],
            "cone_angle": 30, "inputs:karma:light:spread": 0.5}
        node_name: 만들 노드 이름. 생략하면 프림 이름에서 짓는다.
    """
    if not properties:
        raise ValueError(
            "바꿀 속성을 주세요. 예: {\"intensity\": 5.0, \"exposure\": 1.0}. "
            f"쓸 수 있는 별칭: {', '.join(sorted(LIGHT_PROPERTIES))}. "
            f"'inputs:' 로 시작하는 USD 이름도 됩니다."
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
                    f"{primpath}({prim_type}) 에 {usd_name!r} 속성이 없고, 그것을 "
                    f"정의하는 API 스키마도 찾지 못했습니다. light_info 의 "
                    f"properties 나 usd_schema_info(name=\"{prim_type}\") 로 이름을 "
                    f"확인하세요."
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
    """라이트가 비출(또는 그림자를 드리울) 지오메트리를 정한다 - 라이트 링킹.

    UsdLux 라이트에 내장된 `collection:lightLink` / `collection:shadowLink` 를
    `pythonscript` LOP 으로 건다. include 를 주면 그 프림들(과 자손)만 비추고,
    생략하면 전부 비추되 exclude 를 뺀다. 건 뒤 스테이지의 지오메트리가 실제로
    포함되는지 계산해 돌려준다.

    Args:
        lop: 입력이 될 LOP 노드 경로.
        light: 라이트 프림 경로. list_lights 로 찾는다.
        comment: 왜 이렇게 링크하는지. 노드 코멘트로 남는다. 영어로 쓴다.
        include: 비출 프림 경로 목록. 예: ["/world/hero"]. 생략하면 전부.
        exclude: 뺄 프림 경로 목록. 예: ["/world/ground"].
        link: "light"(조명) 또는 "shadow"(그림자 드리우기).
        node_name: 만들 노드 이름. 생략하면 라이트 이름에서 짓는다.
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
