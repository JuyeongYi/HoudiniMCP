"""렌더 설정을 쓰는 툴과, 쓸 수 있는 AOV 를 알려 주는 툴.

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
            f"이 설치본에 {SETTINGS_TYPE} LOP 이 없습니다. Karma 가 설치돼 있는지 확인하세요."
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
        raise RuntimeError(f"loptoolutils 를 읽지 못했습니다: {exc}") from exc
    return [
        dict(entry)
        for entry in loptoolutils.getAdditionalRenderVars()
        if entry.get("name") and entry.get("name") != "_separator_"
    ]


@tool()
def list_aov_sources(
    renderer: Literal["karma"] = "karma", pattern: str | None = None
) -> dict[str, Any]:
    """이 설치본의 Karma 가 내보낼 수 있는 AOV(RenderVar) 이름과 소스를 나열한다.

    이름을 기억에 기대지 않기 위한 툴이다. 두 갈래로 돌려준다.

    - `toggles`: Karma Render Settings LOP 의 AOV 토글(파라미터 이름·라벨·묶음).
    - `render_vars`: Extra Render Vars 메뉴의 항목. 이름과 sourceName(LPE 나
      `ray:hitP` 같은 raw 이름), sourceType, dataType, format.

    어느 쪽의 `name` 이든 `set_render_settings(aovs=[...])` 에 그대로 넣을 수 있다
    (토글에 있는 이름은 토글로 켠다). 결과 파일에 실제로 들어간 AOV 는
    `image_info(stats=False)` 의 `aovs` 로 확인한다.

    Args:
        renderer: 렌더러. 지금은 karma 만 지원한다(CPU·XPU 가 같은 AOV 정의를 쓴다).
        pattern: 이름·라벨·sourceName 에 들어 있어야 할 글자(대소문자 무시). 예:
            "diffuse", "crypto". 생략하면 전부.
    """
    if renderer != "karma":
        raise ValueError(f"renderer 는 'karma' 만 지원합니다: {renderer!r}")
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
        problem = f"{camera} 는 카메라가 아닙니다 (type={prim.GetTypeName()})."
    else:
        problem = f"스테이지에 그런 카메라 프림이 없습니다: {camera}."
    raise ValueError(
        f"{problem} 쓸 수 있는 카메라: {', '.join(cameras[:20]) or '없음 - camera LOP 을 먼저 만드세요'}. "
        f"카메라는 노드 경로가 아니라 USD 프림 경로다(예: /cameras/camera1)."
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
            f"모르는 AOV 입니다: {', '.join(unknown)}. list_aov_sources() 로 이 설치본에서 "
            f"쓸 수 있는 이름을 확인하세요(토글 예: combineddiffuse, albedo, hitP / "
            f"Render Var 예: P, N, depth, CryptoObject)."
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
            f"해상도가 {settings.get('resolution')} 로 찍혔습니다(요청 {requested['resolution']})."
        )
    if "camera" in requested and requested["camera"] not in settings.get("camera", []):
        problems.append(
            f"카메라가 {settings.get('camera')} 로 찍혔습니다(요청 {requested['camera']})."
        )
    if "output" in requested:
        names = [p.get("product_name") for p in settings.get("products", [])]
        want = paths.to_path(requested["output"], hou.frame())
        if not any(name and paths.to_path(str(name)) == want for name in names):
            problems.append(f"RenderProduct 경로가 {names} 입니다(요청 {want.as_posix()}).")
    if "samples" in requested:
        # renderer_settings 는 40개에서 잘리므로 프림에서 직접 찾는다.
        found = [
            value_now(attr) for attr in settings_schema.GetPrim().GetAttributes()
            if attr.GetName().endswith(":samplesperpixel")
        ]
        settings["samplesperpixel"] = found[0] if found else None
        if not found:
            problems.append("스테이지에서 samplesperpixel 어트리뷰트를 찾지 못했습니다.")
        elif found[0] != requested["samples"]:
            problems.append(f"samplesperpixel 이 {found[0]} 입니다(요청 {requested['samples']}).")
    if "aovs" in requested:
        present: set[str] = set()
        for product in settings.get("products", []):
            for var in product.get("vars", []):
                present.add(var["prim"].rsplit("/", 1)[-1])
        missing = [name for name in requested["aovs"] if name not in present]
        if missing:
            problems.append(
                f"RenderVar 프림 이름으로 찾지 못한 AOV: {', '.join(missing)}. "
                f"토글형은 프림 이름이 다를 수 있으니 products[].vars 를 보세요."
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
    """Karma Render Settings LOP 을 만들거나 고치고, 스테이지에서 다시 읽어 검증한다.

    `lop` 이 `karmarendersettings` 면 그 노드를 고친다. 다른 LOP 이면 그 뒤에 새
    `karmarendersettings` 를 만들어 연결한다(그 LOP 이 표시 중이었으면 표시 플래그도
    옮긴다). 준 인자만 바꾸고 나머지는 둔다.

    다 건 뒤 스테이지의 UsdRender 프림을 `render_settings` 와 같은 방식으로 다시 읽어
    `settings` 로 돌려주고, 요청과 어긋난 것이 있으면 `mismatches` 에 적는다.
    렌더는 `start_render(<이 노드 경로>, comment)` 로 건다.

    Args:
        lop: 고칠 karmarendersettings 경로, 또는 그 뒤에 새로 붙일 LOP 경로.
            예: /stage/karma_settings, /stage/lights
        comment: 노드에 달 영어 코멘트. 이 설정이 무엇을 위한 것인지.
            예: "Preview settings: 640x360, 8 spp, beauty + diffuse".
        camera: 렌더 카메라의 USD 프림 경로(노드 경로 아님). 예: /cameras/shot_cam.
            입력 스테이지에 실제로 있는 카메라인지 확인한다.
        resolution: [가로, 세로]. 해상도 모드를 manual 로 바꾼다.
        samples: 픽셀당 기본(primary) 샘플 수(`samplesperpixel`). 확인용은 4~16.
        output: 출력 이미지 경로(`picture`). 원문 그대로 건다($HIP/render/beauty.$F4.exr).
        aovs: 켤 AOV 이름들. `list_aov_sources` 의 toggles 나 render_vars 의 name.
            예: ["combineddiffuse", "albedo", "P", "CryptoObject"]. 끄지는 않는다.
        name: 새로 만들 때의 노드 이름. 역할이 드러나게(preview_settings). 생략하면
            karma_settings.
    """
    if not comment or not comment.strip():
        raise ValueError("comment 가 비어 있습니다. 이 렌더 설정이 무엇을 위한 것인지 영어로 적어 주세요.")
    source = require_lop(lop)

    # 쓰기 전에 전부 검증한다. 중간에 실패해 반쯤 고친 노드를 남기지 않는다.
    if resolution is not None and (len(resolution) != 2 or min(int(v) for v in resolution) <= 0):
        raise ValueError(f"resolution 은 [가로, 세로] 형태의 양수 둘이어야 합니다: {resolution}")
    if samples is not None and int(samples) <= 0:
        raise ValueError(f"samples 는 1 이상이어야 합니다: {samples}")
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
        f"validate_render('{node.path()}') 로 점검한 뒤 start_render('{node.path()}', comment) "
        f"로 렌더하세요."
    )
    return result
