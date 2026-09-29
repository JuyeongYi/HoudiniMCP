"""Attach textures to shader inputs, opening and checking the file first (assign_texture, reload_textures).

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
            f"Could not import OpenImageIO. Check that the Houdini installation is intact. ({exc})"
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
            f"Could not open image: {file_path}. "
            f"({oiio.geterror() or 'the format may be unsupported'}) "
            f"Use exr, png, jpg, tif, rat, etc."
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
                f"Normal map has {channels} channel(s); it needs 3 to hold XYZ. "
                f"A single channel may be a bump map rather than a normal map; "
                f"in that case use mtlxbump."
            )
        if _is_low_bitdepth(fmt):
            warnings.append(
                f"Normal map is {fmt}. 8-bit normal maps show banding. "
                f"Use 16-bit or higher (exr, 16-bit png)."
            )
        if srgb_like:
            warnings.append(
                f"Normal map colour space is {declared!r}. Normals are not colour, "
                f"so it must be Raw or linear. Fix it with set_color_space."
            )
    elif usage == USAGE_SCALAR:
        if srgb_like:
            warnings.append(
                f"Scalar map (roughness, metalness, etc.) colour space is {declared!r}. "
                f"Gamma would distort the values. Change it to Raw."
            )
        if channels > 1:
            warnings.append(
                f"Scalar input but the image has {channels} channels. Only the first "
                f"channel or an average is used. Check it is the channel you intend."
            )
    elif usage == USAGE_COLOR:
        if channels < 3:
            warnings.append(
                f"Colour input but the image has {channels} channel(s)."
            )
        if _is_low_bitdepth(fmt) and not srgb_like and declared:
            warnings.append(
                f"8-bit colour texture colour space is {declared!r}. "
                f"8-bit colour is usually sRGB-encoded. "
                f"Check with list_color_spaces and fix with set_color_space."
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
                f"No UDIM tiles found in {resolved.parent}. "
                f"Check the path and the tile numbers (from 1001)."
            )
            return info
        resolved = Path(tiles[0])
        info["inspected_tile"] = resolved.as_posix()

    if not resolved.is_file():
        info["exists"] = False
        info["error"] = (
            f"File not found: {resolved}. Check the path and that $HIP points "
            f"where you expect. list_dependencies(kinds=['Image']) shows every "
            f"image the scene references."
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
        f"The {output} output of {material.path()} has no shader attached, and "
        f"there is no output connector to build one on. Check its state with "
        f"material_info first. The MaterialX builder (create_material kind='materialx') "
        f"comes with both outputs."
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
    """Attach a texture to a shader input, **opening and checking the file first**.

    Fails without creating a node if the file is missing. Otherwise returns
    resolution, channels and bit depth, and warns if they do not match usage.
    For a closer look at the file itself (pixel stats, AOVs) use image_info
    (render package).

    If to_input is the name of a file parameter on the shader (like
    basecolor_texture on principledshader), it is set directly. For a MaterialX
    material, creates an mtlximage node, connects it to that input and chooses
    the signature to match the target input type. MaterialX wiring rules are
    followed automatically.

        usage="normal"         mtlximage(vector3) -> mtlxnormalmap -> shader input.
                               Tangent-space normal maps must go through normalmap.
        output="displacement"  connects to the mtlxdisplacement input rather than
                               the surface shader (to_input is usually
                               "displacement"). Give height maps usage="scalar".

    Args:
        material: Material node path, e.g. /mat/wall_stone.
        to_input: Input name to attach to. For surface e.g. base_color,
            specular_roughness, normal, coat_normal. For displacement usually
            "displacement".
        file: Texture path. Variables like $HIP work. Use the <UDIM> token for UDIM.
            e.g. $HIP/tex/wall_basecolor.<UDIM>.exr.
        comment: Comment for the created texture node. Required, in English.
            e.g. "Sandstone base color, 4K sRGB".
        usage: Texture purpose. color / scalar (data such as roughness, metalness,
            height) / normal (tangent-space normal map; mtlxnormalmap is inserted
            automatically). If given, checks that the file suits it (channel
            count, bit depth, colour space). If empty, no check is made.
        colorspace: Value for filecolorspace on mtlximage. Empty leaves it alone.
            See the available values with list_color_spaces(path=...). Data maps
            (scalar, normal) must use a Raw-type space.
        name: Name for the texture node, in English and showing its role.
            Empty means "<to_input>_tex".
        output: Which material output to attach to. surface (default) / displacement.
    """
    comment = require_comment(comment, "this texture node")
    if usage is not None and usage not in USAGES:
        raise ValueError(
            f"usage is {usage!r}; it must be one of: {', '.join(USAGES)}. "
            f"Leave it empty if no check is needed."
        )
    if output not in OUTPUTS:
        raise ValueError(
            f"output is {output!r}; it must be one of: {', '.join(OUTPUTS)}"
        )
    if output == DISPLACEMENT and usage == USAGE_NORMAL:
        raise ValueError(
            "A normal map attaches to the surface normal input, not displacement. "
            "Call again with output='surface', to_input='normal'. For a height "
            "map use usage='scalar', output='displacement'."
        )

    inspection = _inspect(file, usage or "", colorspace)
    if not inspection.get("exists"):
        raise ValueError(inspection.get("error", f"Could not read texture: {file}"))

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
        hint = f" Similar: {', '.join(close[:8])}." if close else ""
        raise ValueError(
            f"{shader.path()} has no input or file parameter named {to_input!r}.{hint} "
            f"Available inputs: {', '.join(names[:40])}. "
            f"See input names and types in the ports of base node_info."
        )

    input_type = list(shader.inputDataTypes())[names.index(to_input)]
    if usage == USAGE_NORMAL and input_type != "vector":
        raise ValueError(
            f"{to_input!r} on {shader.path()} is a {input_type} input. A normal map "
            f"only attaches to vector inputs (normal, coat_normal, etc.). For a "
            f"bump map (1 channel), attach with usage='scalar' and put mtlxbump in between."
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
            f"Type mismatch: {output_type} -> {input_type}. "
            f"Change the mtlximage signature or insert a conversion node."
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
    """Clear the texture caches. Use after changing a texture on disk.

    Houdini caches textures, so overwriting a file does not change the display.
    Clears both the renderer cache (texcache) and the viewport cache (glcache).
    Does not change the scene, so it leaves no Undo entry.
    """
    texture_result, texture_error = hou.hscript("texcache -c")
    gl_result, gl_error = hou.hscript("glcache -c")
    references = _image_file_references()
    return {
        "texture_cache": (texture_result or texture_error).strip(),
        "viewport_cache": (gl_result or gl_error).strip(),
        "image_references": len(references),
        "note": "Caches cleared. The next render or viewport refresh rereads from disk.",
    }
