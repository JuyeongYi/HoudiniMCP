"""UsdLux lights: list, create and link.

Treats lights **as prims**. Does not look for them via node parameters - a light brought in by a reference
or made by another DCC has no LOP node at all.
`prim.HasAPI(UsdLux.LightAPI)` finds lights regardless of origin.

    create_light      Creates a light LOP node. Since this makes a new prim,
                      a node is right. USD attribute names are turned into
                      parameter names with hou.text.encode and set, and the paired `_control` is raised to
                      set (shadow attributes default to none, so left alone they are unused).
                      Attributes put in a parameter but not written to the stage are reported as a warning.
    set_light_link    Sets a light (or shadow) linking collection.

There is no light-specific read/edit tool (one tool per concept). Light attributes are USD
attributes too, so the values of an existing light are edited with set_usd_attribute(values=...) in attrs
- that tool finds and applies the shaping/shadow APIs via the schema registry. The details of one light
(values, shaping/shadow, linking, world position and direction) are given by prim_info of stage
as the `light` section. Attribute names are the USD names everywhere. The default lighting for verification (create_light_rig)
is in the lightrig module.
"""

from __future__ import annotations

from typing import Any, Literal

from houdini_mcp import tool, undoable

from ._lightcommon import LIGHT_TYPES, LightType, collection_brief, light_brief
from .usdcommon import (
    author_python,
    node_report,
    place_lop,
    prim_at,
    python_lop_code,
    resolve_lop,
    set_usd_parm,
    set_xform_parms,
    stage_of,
)

DEFAULT_LOP = "/stage"

LinkKind = Literal["light", "shadow"]

MAX_LINK_REPORT = 20
"""Upper limit of included/excluded geometry paths to put in the result of set_light_link."""


def _require_light(prim, primpath: str):
    from pxr import UsdLux

    if not prim.HasAPI(UsdLux.LightAPI):
        raise ValueError(
            f"{primpath} is not a light (type {prim.GetTypeName()}). "
            f"Find real light paths with list_lights."
        )
    return UsdLux.LightAPI(prim)


def _authored(prim, name: str) -> bool:
    attr = prim.GetAttribute(name)
    return bool(attr) and attr.HasAuthoredValue()


@tool()
def list_lights(lop: str = DEFAULT_LOP, limit: int = 200) -> dict[str, Any]:
    """List all lights on the stage: type, intensity, color, position.

    Finds prims with `UsdLux.LightAPI`, so lights referenced in or made by other DCCs
    appear as well as lights made by LOP nodes. For one light's full settings (shape,
    shaping, shadow, linking, direction) use prim_info; change values with
    set_usd_attribute.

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

    Values are set on the LOP's parameters by USD attribute name, and the paired
    `_control` is raised to set. After creation the actual values are read back from the
    stage, so you can see at once whether the intensity took; an attribute that did not
    reach the stage is named in `warnings`. An empty LOP network creates the light with
    no input.

    Spot cone and IES shaping (inputs:shaping:*) are written by the light LOP only with
    its Spotlight toggle on, so set them after creating the light with
    set_usd_attribute(values={"inputs:shaping:cone:angle": 30, ...}), which also
    applies ShapingAPI. Change an existing light the same way; prim_info shows its
    current values under the same USD names.

    Args:
        lop: Input LOP node path. A network path attaches after its display node.
        light_type: One of distant, sphere, point, disk, rect, cylinder, dome.
        primpath: Light prim path to create, e.g. /lights/key_light.
        comment: What this light does. Stored as the node comment (English).
        intensity: Intensity (inputs:intensity).
        exposure: Exposure in stops (inputs:exposure); intensity is multiplied by 2^exposure.
        color: RGB (inputs:color), e.g. [1.0, 0.95, 0.9].
        translate: Position [x, y, z].
        rotate: Rotation [rx, ry, rz] in degrees. Lights shine along local -Z.
        texture: Texture (HDRI) file for dome/rect lights (inputs:texture:file).
        properties: Other light attributes by USD name, e.g. {"inputs:radius": 0.2,
            "inputs:shadow:color": [0.1, 0.1, 0.2], "inputs:normalize": True}. The names
            are the ones prim_info returns under `light`; usd_schema_info(name="SphereLight")
            lists them per light type.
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
    for usd_name, value in (
        ("inputs:intensity", intensity),
        ("inputs:exposure", exposure),
        ("inputs:color", color),
        ("inputs:texture:file", texture),
    ):
        if value is not None:
            values[usd_name] = value
    values.update(properties or {})
    applied = [set_usd_parm(created, usd_name, value) for usd_name, value in values.items()]
    set_xform_parms(created, translate, rotate)

    prim = prim_at(stage_of(created), primpath)
    result = node_report(created, {"light": light_brief(prim), "parms": applied})

    # Some attributes put in a parameter are still not written to the stage. Shaping (inputs:shaping:*)
    # is used only when the Spotlight toggle (spotlightenable) is on (measured on 22.0.368). Do not pass over it silently;
    # say what to fix it with.
    missed = [usd_name for usd_name in values if not _authored(prim, usd_name)]
    if missed:
        result["warnings"] = list(result["warnings"]) + [
            f"Set on {created.name()} but not written to the stage: {', '.join(missed)}. "
            f"The light LOP writes some attributes only when a related toggle is on "
            f"(inputs:shaping:* needs its Spotlight toggle). Author them on the prim with "
            f"set_usd_attribute(lop=\"{created.path()}\", primpath=\"{primpath}\", "
            f"values={{...}}), which also applies ShapingAPI / ShadowAPI."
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
"""The pythonscript body that sets a light/shadow linking collection."""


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
    actually included is computed and returned. prim_info on the light shows both
    collections under `light`.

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
            "collection": collection_brief(collection),
            "linked_count": len(linked),
            "unlinked_count": len(unlinked),
            "linked": linked[:MAX_LINK_REPORT],
            "unlinked": unlinked[:MAX_LINK_REPORT],
            "rewired": created["rewired"],
        },
    )
