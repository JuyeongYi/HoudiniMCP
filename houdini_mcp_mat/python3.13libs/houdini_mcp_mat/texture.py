"""텍스처를 붙이고, 붙이기 전에 **파일을 실제로 열어 확인하는** 툴.

경로 문자열을 파라미터에 넣고 끝내지 않는다. 파일이 있는지, 노멀맵에 채널이
3개 있는지, 8비트 sRGB 를 러프니스에 물리고 있는지는 렌더를 돌려야 드러나고,
그때는 원인을 찾기 어렵다.

여기서는 Houdini 에 번들된 OpenImageIO 로 파일을 열어 해상도, 채널, 비트뎁스,
컬러스페이스 메타데이터를 읽고 용도와 맞는지 판정한다(내부 헬퍼 `_inspect`).
UDIM 은 경로의 토큰을 실제 타일 글롭으로 바꿔 몇 장이 있는지 센다.

파일만 따로 들여다보는 툴은 이 팩에 두지 않는다. 이미지 헤더·통계·용도 판정은
render 팩의 `image_info(usage=...)` 가 맡는다(툴 중복 불허).

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from . import paths

from .common import (
    DISPLACEMENT,
    SURFACE,
    require_comment,
    require_material,
    set_comment,
    terminal_shader,
)


USAGE_COLOR = "color"
USAGE_SCALAR = "scalar"
USAGE_NORMAL = "normal"
USAGES = (USAGE_COLOR, USAGE_SCALAR, USAGE_NORMAL)
OUTPUTS = (SURFACE, DISPLACEMENT)

SIGNATURE_FOR_TYPE = {
    "float": "default",
    "color": "color3",
    "vector": "vector3",
    "vector2": "vector2",
    "vector4": "vector4",
}
"""mtlximage 의 출력 타입을 대상 입력 타입에 맞춘다 (실측으로 확인한 대응)."""

SRGB_HINTS = ("srgb", "sRGB", "Gamma", "gamma", "g22", "g18", "g24")


def _oiio():
    try:
        import OpenImageIO as oiio
    except Exception as exc:  # noqa: BLE001 - 번들이 깨진 경우
        raise RuntimeError(
            f"OpenImageIO 를 읽지 못했습니다. Houdini 설치가 온전한지 확인하세요. ({exc})"
        ) from exc
    return oiio


def _udim_tiles(raw: str) -> tuple[str | None, list[str]]:
    """UDIM 토큰과 실제로 있는 타일들. 토큰이 없으면 (None, []).

    토큰 인식과 글롭은 base 의 paths 가 한다 - 네 자리 숫자만 타일로 센다.
    """
    token = paths.UDIM_TOKENS.search(paths.to_parm(raw))
    if token is None:
        return None, []
    tiles, _ = paths.resolve_files(raw)
    return token.group(), [tile.as_posix() for tile in tiles]


def _read_spec(file_path: Path) -> dict[str, Any]:
    """OIIO 로 파일을 열어 스펙을 읽는다."""
    oiio = _oiio()
    source = oiio.ImageInput.open(str(file_path))
    if source is None:
        raise ValueError(
            f"이미지를 열지 못했습니다: {file_path}. "
            f"({oiio.geterror() or '지원하지 않는 포맷일 수 있습니다'}) "
            f"exr, png, jpg, tif, rat 등을 씁니다."
        )
    try:
        spec = source.spec()
        attribs = {
            attrib.name: attrib.value for attrib in spec.extra_attribs
        }
        mip_levels = 0
        while source.seek_subimage(0, mip_levels):
            mip_levels += 1
        return {
            "width": spec.width,
            "height": spec.height,
            "channels": spec.nchannels,
            "channel_names": list(spec.channelnames),
            "format": str(spec.format),
            "mip_levels": mip_levels,
            "colorspace_metadata": attribs.get("oiio:ColorSpace", ""),
            "compression": attribs.get("compression", ""),
            "metadata": {
                name: value
                for name, value in attribs.items()
                if name not in ("oiio:ColorSpace", "compression")
            },
        }
    finally:
        source.close()


def _is_low_bitdepth(format_name: str) -> bool:
    return format_name in ("uint8", "int8", "uchar", "char")


def _usage_warnings(info: dict[str, Any], usage: str, colorspace: str) -> list[str]:
    """용도와 파일이 맞는지 본다. 렌더를 돌리기 전에 잡아 준다."""
    warnings: list[str] = []
    channels = info.get("channels", 0)
    fmt = info.get("format", "")
    declared = colorspace or info.get("colorspace_metadata", "")
    srgb_like = any(hint in declared for hint in SRGB_HINTS)

    if usage == USAGE_NORMAL:
        if channels < 3:
            warnings.append(
                f"노멀맵인데 채널이 {channels} 개입니다. XYZ 를 담으려면 3채널이어야 "
                f"합니다. 채널이 하나라면 노멀맵이 아니라 범프맵일 수 있습니다 — "
                f"그 경우 mtlxbump 를 쓰세요."
            )
        if _is_low_bitdepth(fmt):
            warnings.append(
                f"노멀맵이 {fmt} 입니다. 8비트 노멀맵은 밴딩이 생깁니다. "
                f"16비트 이상(exr, 16bit png)을 쓰세요."
            )
        if srgb_like:
            warnings.append(
                f"노멀맵의 컬러스페이스가 {declared!r} 입니다. 노멀은 색이 아니므로 "
                f"Raw 또는 linear 여야 합니다. set_color_space 로 고치세요."
            )
    elif usage == USAGE_SCALAR:
        if srgb_like:
            warnings.append(
                f"러프니스·메탈니스 같은 스칼라 맵의 컬러스페이스가 {declared!r} 입니다. "
                f"감마가 먹어 값이 틀어집니다. Raw 로 바꾸세요."
            )
        if channels > 1:
            warnings.append(
                f"스칼라 입력인데 채널이 {channels} 개입니다. 첫 채널만 쓰이거나 "
                f"평균이 쓰입니다. 의도한 채널이 맞는지 확인하세요."
            )
    elif usage == USAGE_COLOR:
        if channels < 3:
            warnings.append(
                f"컬러 입력인데 채널이 {channels} 개입니다."
            )
        if _is_low_bitdepth(fmt) and not srgb_like and declared:
            warnings.append(
                f"8비트 컬러 텍스처의 컬러스페이스가 {declared!r} 입니다. "
                f"8비트 컬러는 보통 sRGB 로 인코딩돼 있습니다. "
                f"list_color_spaces 로 확인하고 set_color_space 로 고치세요."
            )
    return warnings


def _inspect(raw: str, usage: str = "", colorspace: str = "") -> dict[str, Any]:
    """텍스처 하나를 조사한다. UDIM 이면 타일을 세고 첫 타일을 연다."""
    resolved = paths.to_path(raw)
    info: dict[str, Any] = {
        "raw": raw,
        "resolved": resolved.as_posix(),
    }

    token, tiles = _udim_tiles(raw)
    if token is not None:
        info["udim"] = True
        info["udim_token"] = token
        info["tile_count"] = len(tiles)
        info["tiles"] = tiles[:20]
        if not tiles:
            info["exists"] = False
            info["error"] = (
                f"UDIM 타일이 한 장도 없습니다: {resolved.parent}. "
                f"경로와 타일 번호(1001 부터)를 확인하세요."
            )
            return info
        resolved = Path(tiles[0])
        info["inspected_tile"] = resolved.as_posix()

    if not resolved.is_file():
        info["exists"] = False
        info["error"] = (
            f"파일이 없습니다: {resolved}. 경로가 맞는지, $HIP 이 기대한 곳을 "
            f"가리키는지 확인하세요. list_dependencies(kinds=['Image']) 로 씬이 참조하는 이미지를 "
            f"전부 볼 수 있습니다."
        )
        return info

    info["exists"] = True
    info["size_bytes"] = resolved.stat().st_size
    info.update(_read_spec(resolved))
    if usage:
        info["usage"] = usage
        warnings = _usage_warnings(info, usage, colorspace)
        if warnings:
            info["warnings"] = warnings
    return info


def _file_parm(node: hou.VopNode, name: str) -> hou.Parm | None:
    """그 이름이 이미지 파일 파라미터인지."""
    parm = node.parm(name)
    if parm is None:
        return None
    template = parm.parmTemplate()
    if not isinstance(template, hou.StringParmTemplate):
        return None
    if template.stringType() != hou.stringParmType.FileReference:
        return None
    return parm


def _output_shader(material: hou.VopNode, output: str) -> hou.VopNode:
    """출력(surface/displacement)에 물린 셰이더. displacement 가 비어 있으면 세운다.

    MaterialX 빌더는 mtlxdisplacement 를 이미 물고 나온다. 사용자가 지웠거나
    끊었으면 mtlxdisplacement 를 새로 만들어 displacement 출력에 잇는다.
    """
    shader = terminal_shader(material, output)
    if shader is not None:
        return shader

    if output == DISPLACEMENT and material.isSubNetwork():
        try:
            connector, _ = material.subnetTerminalChild(DISPLACEMENT)
        except (hou.OperationFailed, TypeError):
            connector = None
        if connector is not None:
            displacement = material.createNode("mtlxdisplacement", node_name="mtlxdisplacement")
            set_comment(displacement, "Displacement shader created for a height texture")
            if connector.type().name() == "subnetconnector":
                connector.setInput(0, displacement, 0)
            else:
                names = list(material.outputNames())
                connector.setInput(names.index(DISPLACEMENT), displacement, 0)
            displacement.moveToGoodPosition()
            return displacement

    raise ValueError(
        f"{material.path()} 의 {output} 출력에 셰이더가 물려 있지 않고, 세울 "
        f"출력 커넥터도 없습니다. material_info 로 상태를 먼저 보세요. "
        f"MaterialX 빌더(create_material kind='materialx')는 두 출력을 모두 갖고 나옵니다."
    )


@tool()
@undoable("Assign texture")
def assign_texture(
    material: str,
    to_input: str,
    file: str,
    comment: str,
    usage: Literal["color", "scalar", "normal"] | None = None,
    colorspace: str = "",
    name: str = "",
    output: Literal["surface", "displacement"] = "surface",
) -> dict[str, Any]:
    """텍스처를 셰이더 입력에 붙인다. 붙이기 전에 **파일을 열어 확인한다.**

    파일이 없으면 노드를 만들지 않고 실패한다. 있으면 해상도·채널·비트뎁스를
    읽어 함께 돌려주고, usage 와 맞지 않으면 경고한다. 파일 자체를 더 자세히
    보려면(픽셀 통계·AOV) render 팩의 image_info 를 쓴다.

    to_input 이 셰이더의 파일 파라미터 이름이면(principledshader 의
    basecolor_texture 처럼) 그 파라미터에 바로 건다. MaterialX 머티리얼이면
    mtlximage 노드를 만들어 그 입력에 잇고, 출력 타입을 대상 입력 타입에 맞춰
    signature 를 정한다. MaterialX 배선 규칙은 알아서 따른다.

        usage="normal"         mtlximage(vector3) -> mtlxnormalmap -> 셰이더 입력.
                               탄젠트 공간 노멀맵은 normalmap 을 거쳐야 한다.
        output="displacement"  surface 셰이더가 아니라 mtlxdisplacement 의 입력에
                               잇는다(to_input 은 보통 "displacement").
                               높이맵은 usage="scalar" 로 준다.

    Args:
        material: 머티리얼 노드 경로. 예: /mat/wall_stone
        to_input: 붙일 입력 이름. surface 면 예: base_color, specular_roughness,
            normal, coat_normal. displacement 면 보통 "displacement".
        file: 텍스처 경로. $HIP 같은 변수를 써도 된다. UDIM 은 <UDIM> 토큰으로.
            예: $HIP/tex/wall_basecolor.<UDIM>.exr
        comment: 만들어지는 텍스처 노드의 코멘트. 필수. 영어로.
            예: "Sandstone base color, 4K sRGB"
        usage: 텍스처 용도. color(색) / scalar(러프니스·메탈니스·높이 같은 데이터) /
            normal(탄젠트 공간 노멀맵 - mtlxnormalmap 을 자동으로 끼운다).
            주면 파일이 용도에 맞는지(채널 수·비트뎁스·컬러스페이스) 판정한다.
            비우면 판정하지 않는다.
        colorspace: mtlximage 의 filecolorspace 에 걸 값. 비우면 건드리지 않는다.
            쓸 수 있는 값은 list_color_spaces(path=...) 로 본다. 데이터 맵(scalar,
            normal)은 Raw 계열이어야 한다.
        name: 만들 텍스처 노드 이름. 역할이 드러나게, 영어로. 비우면
            "<to_input>_tex" 로 짓는다.
        output: 어느 머티리얼 출력에 붙일지. surface(기본) / displacement.
    """
    comment = require_comment(comment, "이 텍스처 노드")
    if usage is not None and usage not in USAGES:
        raise ValueError(
            f"usage 가 {usage!r} 입니다. 다음 중 하나여야 합니다: {', '.join(USAGES)}. "
            f"판정이 필요 없으면 비우세요."
        )
    if output not in OUTPUTS:
        raise ValueError(
            f"output 이 {output!r} 입니다. 다음 중 하나여야 합니다: {', '.join(OUTPUTS)}"
        )
    if output == DISPLACEMENT and usage == USAGE_NORMAL:
        raise ValueError(
            "노멀맵은 displacement 가 아니라 surface 의 normal 입력에 붙입니다. "
            "output='surface', to_input='normal' 로 다시 부르세요. 높이맵이면 "
            "usage='scalar', output='displacement' 입니다."
        )

    inspection = _inspect(file, usage or "", colorspace)
    if not inspection.get("exists"):
        raise ValueError(inspection.get("error", f"텍스처를 읽지 못했습니다: {file}"))

    material_node = require_material(material)
    shader = _output_shader(material_node, output)

    # 1) 셰이더 자신이 파일 파라미터를 가진 경우 (principledshader 등).
    direct = _file_parm(shader, to_input)
    if direct is not None:
        direct.set(paths.to_parm(file))
        return {
            "material": material_node.path(),
            "shader": shader.path(),
            "output": output,
            "parm": to_input,
            "file": file,
            "mode": "parameter",
            "texture": inspection,
        }

    # 2) MaterialX 계열이면 mtlximage 를 만들어 잇는다.
    names = list(shader.inputNames())
    if to_input not in names:
        close = [candidate for candidate in names if to_input.lower() in candidate.lower()]
        hint = f" 비슷한 것: {', '.join(close[:8])}" if close else ""
        raise ValueError(
            f"{shader.path()} 에 {to_input!r} 이라는 입력도, 같은 이름의 파일 "
            f"파라미터도 없습니다.{hint} 쓸 수 있는 입력: {', '.join(names[:40])}. "
            f"base node_info 의 ports 로 입력 이름과 타입을 보세요."
        )

    input_type = list(shader.inputDataTypes())[names.index(to_input)]
    if usage == USAGE_NORMAL and input_type != "vector":
        raise ValueError(
            f"{shader.path()} 의 {to_input!r} 은 {input_type} 입력입니다. 노멀맵은 "
            f"vector 입력(normal, coat_normal 등)에만 붙입니다. 범프맵(1채널)이면 "
            f"usage='scalar' 로 붙인 뒤 mtlxbump 를 사이에 넣으세요."
        )

    node_name = name or f"{to_input}_tex"
    image = material_node.createNode("mtlximage", node_name=node_name)
    # 노멀맵은 normalmap 의 in(vector3) 에 물리므로 대상 입력 타입과 같다.
    signature = SIGNATURE_FOR_TYPE.get(input_type, "default")
    image.parm("signature").set(signature)
    image.parm("file").set(paths.to_parm(file))
    if colorspace:
        image.parm("filecolorspace").set(colorspace)
    set_comment(image, comment)

    inserted: list[str] = []
    source: hou.VopNode = image
    if usage == USAGE_NORMAL:
        normalmap = material_node.createNode(
            "mtlxnormalmap", node_name=f"{to_input}_normalmap"
        )
        set_comment(normalmap, "Tangent-space normal map decode")
        normalmap.setNamedInput("in", image, "out")
        normalmap.moveToGoodPosition()
        inserted.append(normalmap.path())
        source = normalmap

    shader.setNamedInput(to_input, source, "out")
    image.moveToGoodPosition()

    output_type = list(source.outputDataTypes())[0] if source.outputDataTypes() else ""
    result: dict[str, Any] = {
        "material": material_node.path(),
        "shader": shader.path(),
        "output": output,
        "texture_node": image.path(),
        "comment": image.comment(),
        "inserted": inserted,
        "to_input": to_input,
        "to_type": input_type,
        "from_type": output_type,
        "signature": signature,
        "colorspace": image.parm("filecolorspace").eval(),
        "mode": "node",
        "texture": inspection,
    }
    if output_type and input_type and output_type != input_type:
        result["warning"] = (
            f"타입이 다릅니다: {output_type} -> {input_type}. "
            f"mtlximage 의 signature 를 바꾸거나 변환 노드를 사이에 넣으세요."
        )
    errors = [*image.errors(), *(source.errors() if source is not image else ())]
    if errors:
        result["errors"] = errors
    return result


def _image_file_references() -> list[tuple[hou.Parm, str]]:
    """씬이 참조하는 이미지 파일 파라미터만 추린다."""
    entries = []
    for parm, raw in hou.fileReferences():
        if parm is None:
            continue
        template = parm.parmTemplate()
        if not isinstance(template, hou.StringParmTemplate):
            continue
        if template.stringType() != hou.stringParmType.FileReference:
            continue
        if template.fileType() != hou.fileType.Image:
            continue
        if not raw:
            continue
        entries.append((parm, raw))
    return entries


@tool()
def reload_textures() -> dict[str, Any]:
    """텍스처 캐시를 비운다. 디스크에서 텍스처를 바꿨을 때 쓴다.

    Houdini 는 텍스처를 캐시하므로 파일을 덮어써도 화면이 바뀌지 않는다.
    렌더러용 캐시(texcache)와 뷰포트용 캐시(glcache)를 함께 비운다.
    씬을 바꾸지 않으므로 Undo 항목을 남기지 않는다.
    """
    texture_result, texture_error = hou.hscript("texcache -c")
    gl_result, gl_error = hou.hscript("glcache -c")
    references = _image_file_references()
    return {
        "texture_cache": (texture_result or texture_error).strip(),
        "viewport_cache": (gl_result or gl_error).strip(),
        "image_references": len(references),
        "note": "캐시를 비웠습니다. 다음 렌더·뷰포트 갱신에서 디스크를 다시 읽습니다.",
    }
