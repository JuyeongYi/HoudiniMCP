"""Create materials (materialx / karma / usdpreview / principled).

셰이더 노드를 잇고 끊는 것, 포트(입력·출력 이름과 타입)를 보는 것은 이 팩에
전용 툴을 두지 않는다. 네트워크 종류를 가리지 않는 개념이라 base 가 맡는다
(툴 중복 불허):

    잇기/끊기     base `connect_nodes` / `disconnect_input` — 포트 이름을 받고
                  VOP 는 데이터 타입을 검사한다
    포트 조회     base `node_info` 의 ports (인스턴스, 연결 상태 포함),
                  `node_type_info` 의 ports (타입)
    그래프 구조   base `network_graph` — 엣지에 포트 이름이 실린다

셰이더 파라미터 값(색·벡터 포함)도 base 의 `set_parms` 가 리스트 값을
parmTuple 로 받는다.

Houdini 22 의 머티리얼 계열은 넷이다 (실측으로 정리).

    materialx   mtlxstandard_surface + mtlxdisplacement. Karma 의 기본 경로이고
                MaterialX 문서로 내보낼 수 있다. 기본값으로 쓴다.
    karma       위에 kma_material_properties 를 더한 것. Karma 전용 속성을
                걸 수 있지만 MaterialX 로 내보낼 수 없다 (실측 확인).
    usdpreview  usdpreviewsurface. 상호운용·프리뷰용. 표현력이 가장 낮다.
    principled  principledshader::2.0. renderMask 가 "VMantra OGL" 이다 —
                Mantra 시절 경로다. 레거시 씬을 만질 때만 쓴다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Literal


from houdini_mcp import tool, undoable

from .common import (
    KIND_KARMA,
    build_material,
    KIND_MATERIALX,
    KIND_PRINCIPLED,
    KIND_USD_PREVIEW,
    material_kind,
    node_summary,
    require_comment,
    set_comment,
    terminal_shader,
    vop_container,
)

KINDS = (KIND_MATERIALX, KIND_KARMA, KIND_USD_PREVIEW, KIND_PRINCIPLED)

RENDERERS = {
    KIND_MATERIALX: "Karma (CPU/XPU), and any MaterialX-aware renderer",
    KIND_KARMA: "Karma (CPU/XPU) only",
    KIND_USD_PREVIEW: "USD Preview / Hydra Storm, and as a fallback everywhere",
    KIND_PRINCIPLED: "Mantra (legacy). Karma support is partial",
}


@tool()
@undoable("Create material")
def create_material(
    parent: str,
    name: str,
    comment: str,
    kind: Literal["materialx", "karma", "usdpreview", "principled"] = "materialx",
) -> dict[str, Any]:
    """Create a material with its shader nodes and output wiring already in place.

    Builds the same way the Houdini shelf tools do (voptoolutils), so the surface
    and displacement outputs come pre-connected instead of an empty subnet.

    If unsure about kind, use "materialx": the standard Karma path in Houdini 22,
    and it can be saved as a MaterialX document for other DCCs.

    Give name a role (wall_stone, banner_cloth), not a default like material1.
    Name and comment are stored in the scene file, so write them in English.

    Args:
        parent: Network that will hold the material, e.g. /mat, /stage/materiallibrary1.
        name: Material name showing its role, e.g. wall_stone.
        comment: Why this material exists. Required, in English.
            e.g. "Weathered sandstone for the castle wall".
        kind: Material family. materialx (default; Karma standard, saveable as .mtlx) /
            karma (adds Karma-only properties, cannot be saved as .mtlx) /
            usdpreview (interop, Storm preview) / principled (legacy Mantra).
    """
    comment = require_comment(comment, "this material")
    if kind not in KINDS:
        raise ValueError(
            f"kind is {kind!r}; it must be one of: {', '.join(KINDS)}. "
            f"If unsure, use 'materialx'."
        )

    container = vop_container(parent)
    material = build_material(container, name, kind)
    set_comment(material, comment)
    material.moveToGoodPosition()

    shaders = [
        node_summary(child)
        for child in material.children()
        if child.type().name() not in ("subinput", "suboutput", "subnetconnector")
    ]
    return {
        "path": material.path(),
        "name": material.name(),
        "kind": material_kind(material),
        "comment": material.comment(),
        "type": material.type().name(),
        "outputs": list(material.outputNames()),
        "shaders": shaders,
        "surface_shader": (
            terminal_shader(material).path()
            if terminal_shader(material) is not None
            else None
        ),
        "renderers": RENDERERS[kind],
        "materialx_exportable": kind in (KIND_MATERIALX,),
        "next": (
            "Attach textures with assign_texture, verify with validate_material, "
            "then bind to geometry with assign_material."
        ),
    }
