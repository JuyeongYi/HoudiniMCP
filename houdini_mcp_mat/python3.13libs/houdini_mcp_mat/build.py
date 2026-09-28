"""머티리얼을 만드는 툴.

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
    """머티리얼을 만든다. 셰이더 노드와 출력 배선까지 갖춘 채로 나온다.

    빈 서브넷을 만들고 사용자가 배선하게 두지 않는다. Houdini 셸프가 쓰는
    조립 로직(voptoolutils)을 그대로 써서, surface 와 displacement 출력이 이미
    연결된 상태로 만든다.

    kind 를 정하기 어려우면 "materialx" 를 쓴다. Houdini 22 의 기본 렌더러인
    Karma 의 표준 경로이고, MaterialX 문서로 저장해 다른 DCC 에서 읽을 수 있다.

    name 은 무엇을 위한 머티리얼인지 드러나게 짓는다. material1 같은 기본 이름은
    나중에 그래프를 읽을 수 없게 만든다. 좋은 예: wall_stone, banner_cloth.
    이름과 코멘트는 씬 파일에 저장되므로 영어로 쓴다.

    Args:
        parent: 머티리얼을 담을 네트워크. 예: /mat, /stage/materiallibrary1
        name: 머티리얼 이름. 역할이 드러나게. 예: wall_stone
        comment: 이 머티리얼이 무엇을 위한 것인지. 필수. 영어로.
            예: "Weathered sandstone for the castle wall"
        kind: 머티리얼 계열. materialx(기본, Karma 표준·.mtlx 저장 가능) /
            karma(Karma 전용 속성 포함, .mtlx 로 저장 불가) / usdpreview(상호운용·
            Storm 프리뷰) / principled(Mantra 레거시).
    """
    comment = require_comment(comment, "이 머티리얼")
    if kind not in KINDS:
        raise ValueError(
            f"kind 가 {kind!r} 입니다. 다음 중 하나여야 합니다: {', '.join(KINDS)}. "
            f"모르겠으면 'materialx' 를 쓰세요."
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
            "assign_texture 로 텍스처를 붙이고, validate_material 로 검증한 뒤, "
            "assign_material 로 지오메트리에 겁니다."
        ),
    }
