"""Write Karma render settings and list the AOVs that can be enabled (set_render_settings, list_aov_sources).

렌더 설정 쓰기는 이 팩이 맡는다(lop 팩과의 소유권 정리). Karma Render Settings LOP
(`karmarendersettings`)을 만들거나 고치고, 쓴 결과를 **스테이지의 UsdRender 프림에서
다시 읽어** 요청과 맞는지 확인한다. 파라미터에 값을 넣은 것과 렌더에 실제로 쓰이는
것은 다를 수 있기 때문이다.

실측(Houdini 22.0.368):

- `karmarendersettings` 의 해상도 세로(`resolutiony`)는 기본으로 식이 걸려 있고
  **잠겨 있다**(`res_mode=autoheight`). `res_mode` 를 manual 로 바꾸는 콜백은
  `Parm.set` 으로는 돌지 않으므로 직접 잠금을 풀고 식을 지운다.
- AOV 는 두 갈래다. 자주 쓰는 것은 노드의 토글(`combineddiffuse`, `albedo`, `hitP`
  ...)이고, 나머지는 Extra Render Vars 멀티파름(`name#` 메뉴)이다. 멀티파름의 메뉴와
  그 항목별 sourceName/sourceType/dataType/format 은 설치본의
  `loptoolutils.getAdditionalRenderVars()` 가 정의한다(노드의 `setAOV` 콜백이 같은
  함수를 읽어 파라미터를 채운다). 이름을 여기 하드코딩하지 않는다.
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from . import _paths as paths
from ._common import lop_stage, require_lop
from ._usdrender import describe_settings, resolve_settings, value_now

SETTINGS_TYPE = "karmarendersettings"

AOV_FOLDER = "AOVs (Render Vars)"
AOV_GROUPS = ("Component Level Output", "Utility")
"""토글형 AOV 가 들어 있는 폴더. 이 폴더 바로 아래의 토글은 AOV 가 아니라 옵션
(`doomitlpes` 등)이라 한 단계 더 아래(Beauty, Diffuse ...) 또는 Utility 만 본다."""

TOGGLE_SUFFIX_EXCLUDED = ("perlpe", "farclip")
"""AOV 가 아니라 AOV 옵션인 토글(LPE 태그 분할, 먼 클립 배경값)."""


# ---- 설치본에서 AOV 목록 읽기 ---------------------------------------------


def _aov_toggles() -> list[dict[str, str]]:
    """karmarendersettings 의 AOV 토글. 노드 타입의 파라미터 템플릿에서 읽는다."""
    node_type = hou.nodeType(hou.lopNodeTypeCategory(), SETTINGS_TYPE)
    if node_type is None:
        raise RuntimeError(
            f"This installation has no {SETTINGS_TYPE} LOP. Check that Karma is installed."
        )
    found: list[dict[str, str]] = []

    def walk(templates, trail: tuple[str, ...]) -> None:
        for template in templates:
            if template.type() == hou.parmTemplateType.Folder:
                walk(template.parmTemplates(), trail + (template.label(),))
                continue
            if template.type() != hou.parmTemplateType.Toggle or AOV_FOLDER not in trail:
                continue
            below = trail[trail.index(AOV_FOLDER) + 1 :]
            if not below or below[0] not in AOV_GROUPS:
                continue
            if below[0] == "Component Level Output" and len(below) < 2:
                continue  # 옵션 토글
            name = template.name()
            if name.endswith(TOGGLE_SUFFIX_EXCLUDED) or "#" in name:
                continue
            found.append({
                "name": name,
                "label": template.label(),
                "group": below[-1],
            })

    walk(node_type.parmTemplateGroup().parmTemplates(), ())
    return found


def _extra_render_vars() -> list[dict[str, Any]]:
    """Extra Render Vars 메뉴가 쓰는 정의. 설치본의 loptoolutils 에서 읽는다."""
    try:
        import loptoolutils
    except Exception as exc:  # noqa: BLE001 - 설치본이 깨졌으면 원인을 그대로 알린다
        raise RuntimeError(f"Could not import loptoolutils: {exc}") from exc
    return [
        dict(entry)
        for entry in loptoolutils.getAdditionalRenderVars()
        if entry.get("name") and entry.get("name") != "_separator_"
    ]


@tool()
def list_aov_sources(
    renderer: Literal["karma"] = "karma", pattern: str | None = None
) -> dict[str, Any]:
    """List the AOV (RenderVar) names and sources that Karma in this installation can output.

    Exists so AOV names are looked up, not recalled from memory. Returns two groups:

    - `toggles`: AOV toggles on the Karma Render Settings LOP (parameter name, label, group).
    - `render_vars`: entries of the Extra Render Vars menu: name and sourceName
      (an LPE or a raw name like `ray:hitP`), sourceType, dataType, format.

    The `name` from either group can be passed as is to `set_render_settings(aovs=[...])`
    (names in toggles are enabled via the toggle). To see which AOVs actually ended
    up in a result file, check `aovs` from `image_info(stats=False)`.

    Args:
        renderer: Renderer. Only karma is supported for now (CPU and XPU share the
            same AOV definitions).
        pattern: Text that must appear in the name, label or sourceName
            (case-insensitive), e.g. "diffuse", "crypto". Omit for all.
    """
    if renderer != "karma":
        raise ValueError(f"renderer only supports 'karma': {renderer!r}")
    toggles = _aov_toggles()
    render_vars = [
        {
            "name": entry.get("name"),
            "label": entry.get("label"),
            "source_name": entry.get("sourceName"),
            "source_type": entry.get("sourceType"),
            "data_type": entry.get("dataType"),
            "format": entry.get("format"),
        }
        for entry in _extra_render_vars()
    ]
    if pattern:
        needle = pattern.lower()

        def hit(entry: dict[str, Any]) -> bool:
            return any(needle in str(value).lower() for value in entry.values() if value)

        toggles = [t for t in toggles if hit(t)]
        render_vars = [r for r in render_vars if hit(r)]
    return {
        "renderer": renderer,
        "toggle_count": len(toggles),
        "toggles": toggles,
        "render_var_count": len(render_vars),
        "render_vars": render_vars,
        "usage": "set_render_settings(lop, comment, aovs=['combineddiffuse', 'P', 'CryptoObject'])",
    }


# ---- 설정 쓰기 -----------------------------------------------------------


def _check_camera(stage, camera: str) -> None:
    from pxr import Sdf, UsdGeom

    prim = stage.GetPrimAtPath(Sdf.Path(camera)) if camera.startswith("/") else None
    if prim and prim.IsValid() and prim.IsA(UsdGeom.Camera):
        return
    cameras = [
        p.GetPath().pathString for p in stage.TraverseAll() if p.IsA(UsdGeom.Camera)
    ]
    if prim and prim.IsValid():
        problem = f"{camera} is not a camera (type={prim.GetTypeName()})."
    else:
        problem = f"No such camera prim on the stage: {camera}."
    raise ValueError(
        f"{problem} Available cameras: {', '.join(cameras[:20]) or 'none - create a camera LOP first (lop package: create_camera)'}. "
        f"The camera is a USD prim path, not a node path (e.g. /cameras/camera1)."
    )


def _plan_aovs(aovs: list[str]) -> tuple[list[str], dict[str, dict[str, Any]]]:
    """요청한 AOV 를 토글과 Extra Render Var 로 나눈다. 모르는 이름이면 거절한다."""
    toggle_names = {t["name"] for t in _aov_toggles()}
    extras = {entry["name"]: entry for entry in _extra_render_vars()}
    toggles: list[str] = []
    extra: dict[str, dict[str, Any]] = {}
    unknown: list[str] = []
    for name in aovs:
        if name in toggle_names:
            toggles.append(name)
        elif name in extras:
            extra[name] = extras[name]
        else:
            unknown.append(name)
    if unknown:
        raise ValueError(
            f"Unknown AOV: {', '.join(unknown)}. Check the names available in this "
            f"installation with list_aov_sources() (toggle examples: combineddiffuse, "
            f"albedo, hitP / Render Var examples: P, N, depth, CryptoObject)."
        )
    return toggles, extra


def _add_extra_var(node: hou.Node, entry: dict[str, Any]) -> str:
    """Extra Render Vars 멀티파름에 하나를 더한다. 이미 있으면 그 번호를 쓴다.

    노드의 `setAOV` 콜백이 하는 일을 그대로 한다: 정의의 name/label 을 뺀 키를
    같은 이름의 `<key>#` 파라미터에 넣는다.
    """
    count_parm = node.parm("extrarendervars")
    count = count_parm.evalAsInt()
    for index in range(1, count + 1):
        if node.evalParm(f"name{index}") == entry["name"]:
            node.parm(f"enable{index}").set(1)
            return f"extrarendervars#{index}"
    index = count + 1
    count_parm.set(index)
    node.parm(f"enable{index}").set(1)
    node.parm(f"name{index}").set(entry["name"])
    for key, value in entry.items():
        if key in ("name", "label"):
            continue
        parm = node.parm(f"{key}{index}")
        if parm is not None:
            parm.set(value)
    crypto = node.parm(f"cryptomatte{index}")
    if crypto is not None:
        crypto.set(int(str(entry["name"]).startswith("Crypto")))
    return f"extrarendervars#{index}"


def _set_resolution(node: hou.Node, resolution: list[int]) -> None:
    node.parm("res_mode").set("manual")
    node.parm("resolutionx").set(int(resolution[0]))
    height = node.parm("resolutiony")
    # autoheight 모드가 걸어 둔 잠금과 식. manual 콜백이 Parm.set 으로는 돌지 않는다.
    height.lock(False)
    height.deleteAllKeyframes()
    height.set(int(resolution[1]))


def _verify(stage, requested: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """스테이지에서 다시 읽어 요청과 대조한다. (읽은 설정, 어긋난 것들)."""
    settings_schema = resolve_settings(stage, None)
    settings = describe_settings(stage, settings_schema)
    problems: list[str] = []
    if "resolution" in requested and settings.get("resolution") != requested["resolution"]:
        problems.append(
            f"Resolution is {settings.get('resolution')} on the stage (requested {requested['resolution']})."
        )
    if "camera" in requested and requested["camera"] not in settings.get("camera", []):
        problems.append(
            f"Camera is {settings.get('camera')} on the stage (requested {requested['camera']})."
        )
    if "output" in requested:
        names = [p.get("product_name") for p in settings.get("products", [])]
        want = paths.to_path(requested["output"], hou.frame())
        if not any(name and paths.to_path(str(name)) == want for name in names):
            problems.append(f"RenderProduct path is {names} (requested {want.as_posix()}).")
    if "samples" in requested:
        # renderer_settings 는 40개에서 잘리므로 프림에서 직접 찾는다.
        found = [
            value_now(attr) for attr in settings_schema.GetPrim().GetAttributes()
            if attr.GetName().endswith(":samplesperpixel")
        ]
        settings["samplesperpixel"] = found[0] if found else None
        if not found:
            problems.append("Could not find a samplesperpixel attribute on the stage.")
        elif found[0] != requested["samples"]:
            problems.append(f"samplesperpixel is {found[0]} (requested {requested['samples']}).")
    if "aovs" in requested:
        present: set[str] = set()
        for product in settings.get("products", []):
            for var in product.get("vars", []):
                present.add(var["prim"].rsplit("/", 1)[-1])
        missing = [name for name in requested["aovs"] if name not in present]
        if missing:
            problems.append(
                f"AOVs not found by RenderVar prim name: {', '.join(missing)}. "
                f"Toggle-type AOVs may have different prim names; see products[].vars."
            )
    return settings, problems


@tool()
@undoable("Set render settings")
def set_render_settings(
    lop: str,
    comment: str,
    camera: str | None = None,
    resolution: list[int] | None = None,
    samples: int | None = None,
    output: str | None = None,
    aovs: list[str] | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """Create or edit a Karma Render Settings LOP, then reread the stage to verify it.

    If `lop` is a `karmarendersettings`, that node is edited. For any other LOP, a
    new `karmarendersettings` is created and wired after it (the display flag moves
    too if that LOP was displayed). Only the arguments you pass are changed.

    After setting everything, the UsdRender prims of the stage are reread the same
    way as `render_settings` and returned as `settings`; anything that differs from
    the request is listed in `mismatches`. Render with
    `start_render(<this node path>, comment)`.

    Args:
        lop: Path of the karmarendersettings to edit, or of a LOP to attach a new
            one after. e.g. /stage/karma_settings, /stage/lights.
        comment: English comment for the node, saying why these settings exist.
            e.g. "Preview settings: 640x360, 8 spp, beauty + diffuse".
        camera: USD prim path of the render camera (not a node path), e.g.
            /cameras/shot_cam. Checked to be a camera that exists on the input stage.
        resolution: [width, height]. Switches resolution mode to manual.
        samples: Primary samples per pixel (`samplesperpixel`). 4-16 for previews.
        output: Output image path (`picture`). Set as written, e.g.
            $HIP/render/beauty.$F4.exr.
        aovs: AOV names to enable: a name from toggles or render_vars of
            `list_aov_sources`, e.g. ["combineddiffuse", "albedo", "P", "CryptoObject"].
            Never turns AOVs off.
        name: Node name when creating, showing its role (preview_settings).
            Defaults to karma_settings.
    """
    if not comment or not comment.strip():
        raise ValueError("comment is empty. State in English what these render settings are for.")
    source = require_lop(lop)

    # 쓰기 전에 전부 검증한다. 중간에 실패해 반쯤 고친 노드를 남기지 않는다.
    if resolution is not None and (len(resolution) != 2 or min(int(v) for v in resolution) <= 0):
        raise ValueError(f"resolution must be two positive numbers as [width, height]: {resolution}")
    if samples is not None and int(samples) <= 0:
        raise ValueError(f"samples must be at least 1: {samples}")
    if output:
        paths.require_resolved(output)
    toggles, extras = _plan_aovs(list(aovs or []))

    creating = source.type().name() != SETTINGS_TYPE
    upstream = source if creating else (source.inputs()[0] if source.inputs() else None)
    if camera and upstream is not None:
        _check_camera(lop_stage(upstream), camera)

    if creating:
        node = source.parent().createNode(SETTINGS_TYPE, name or "karma_settings")
        node.setInput(0, source)
        node.moveToGoodPosition()
        if source.isDisplayFlagSet():
            node.setDisplayFlag(True)
    else:
        node = source
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)

    requested: dict[str, Any] = {}
    if camera:
        node.parm("camera").set(camera)
        requested["camera"] = camera
    if resolution is not None:
        _set_resolution(node, resolution)
        requested["resolution"] = [int(resolution[0]), int(resolution[1])]
    if samples is not None:
        node.parm("samplesperpixel").set(int(samples))
        requested["samples"] = int(samples)
    if output:
        node.parm("picture").set(paths.to_parm(output))
        requested["output"] = paths.to_parm(output)
    enabled: list[dict[str, str]] = []
    for toggle in toggles:
        node.parm(toggle).set(1)
        enabled.append({"aov": toggle, "via": toggle})
    for extra_name, entry in extras.items():
        enabled.append({"aov": extra_name, "via": _add_extra_var(node, entry)})
    if extras:
        requested["aovs"] = list(extras)

    stage = lop_stage(node)
    settings, problems = _verify(stage, requested)
    result: dict[str, Any] = {
        "node": node.path(),
        "comment": node.comment(),
        "created": creating,
        "applied": requested,
        "aovs_enabled": enabled,
        "settings": settings,
        "verified": not problems,
    }
    if problems:
        result["mismatches"] = problems
    result["next"] = (
        f"Check with validate_render('{node.path()}'), then render with "
        f"start_render('{node.path()}', comment)."
    )
    return result
