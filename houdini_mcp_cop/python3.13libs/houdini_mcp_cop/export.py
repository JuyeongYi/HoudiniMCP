"""Copernicus 결과를 디스크로 굽는다.

    export_cop_layers  COP 노드의 출력 하나 이상을 `image` ROP 으로 파일에 쓰고, 다시 읽어 검증한다

저장소 규칙("디스크로 나가는 결과물은 ROP 으로 만든다")을 따른다 - 레이어 버퍼를
직접 파일에 쓰지 않는다. `hou.ImageLayer.setAllBufferElements` / `hou.saveImageDataToFile`
로 직접 쓰면 Apprentice/Education 라이선스의 워터마크를 피할 수 있지만, 그것은
라이선스 제한을 우회하는 일이라 하지 않는다(cop.md 참고). `preview` 모듈이 레이어
버퍼를 읽는 것은 미리보기·수치 확인(툴 응답)에만 쓰고 파일로는 내보내지 않는다.

실측(Houdini 22.0.368): COP 을 내보내는 ROP 의 노드 타입 이름은 **`image`**다
("Comp" 카테고리 라벨이 아니라 Driver 카테고리의 `image`). 세이브셸프·문서에
흔히 나오는 "rop_image"는 이 노드의 별명이 아니라 착오였다(구현 중 hython 실측으로
바로잡음 - cop.md, 마켓플레이스 스킬도 같이 고쳤다). 멀티-AOV 멀티파라미터
(`outputaovs`/`aov{N}`/`port{N}`/`raw{N}`/`useport{N}`)가 있지만 `$AOV` 같은
파일명 토큰은 지원하지 않는다 - 한 ROP 에 여러 AOV 를 걸면 채널이 여럿인 파일 하나가
나온다(실측). 그래서 이 툴은 출력마다 별도의 `image` ROP 을 하나씩 둬서 출력마다
별도 파일이 나오게 한다.

색 변환: `hou.imageLayerTypeInfo` 값 중 `Color` 인 출력만 컬러(관례상 sRGB 계열)로
보고, 나머지(Raw/Height/ID/Mask/Normal/OffsetNormal/Position/SDF/Texture/Vector)는
데이터로 보아 원값 그대로(raw) 쓴다(cop.md "데이터 맵은 raw, 컬러 맵은 sRGB" 절과
실측이 일치한다 - heighttonormal 의 노멀 출력은 outputDataTypes 로는 RGB 지만
layer.typeInfo() 는 OffsetNormal 이라 raw 로 처리해야 한다).

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import ensure_rop, frame_list, has_frame_token, sanitize_name, set_range

MAX_VERIFY_FRAMES = 20
"""읽어서 검증해 줄 프레임 수 상한. 그보다 긴 시퀀스는 앞에서부터 이만큼만 본다."""

_COLOR_ENUM = "Color"


def _to_parm(text: str) -> str:
    """노드 파라미터에 넣을 원문. 변수는 그대로, 구분자는 슬래시로 정규화한다.

    역슬래시가 든 경로를 ROP 파라미터에 넣으면 쓰기가 실패한다(base/paths.py 실측과 같다).
    """
    normalized = str(text).strip()
    if os.sep != "/":
        normalized = normalized.replace(os.sep, "/")
    return normalized


def _enum_name(value: Any) -> str:
    return str(value).rsplit(".", 1)[-1]


def _cop_node(path: str) -> hou.CopNode:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}")
    if not isinstance(node, hou.CopNode):
        raise ValueError(
            f"{path} 는 Copernicus COP 노드가 아닙니다({node.type().category().name()}). "
            f"copnet 안의 노드 경로를 주세요."
        )
    try:
        node.cook()
    except hou.OperationFailed:
        pass
    return node


def _resolve_outputs(node: hou.CopNode, outputs: list[str]) -> list[tuple[int, str]]:
    labels = list(node.outputLabels())
    if not labels:
        raise ValueError(
            f"{node.path()} 에는 출력이 없습니다. file COP 처럼 경로가 아직 안 걸렸으면 "
            f"먼저 파라미터를 걸고 쿡하세요."
        )
    resolved: list[tuple[int, str]] = []
    for spec in outputs:
        if spec.isdigit():
            index = int(spec)
        elif spec in labels:
            index = labels.index(spec)
        else:
            index = -1
        if not 0 <= index < len(labels):
            listed = ", ".join(f"{i}={name}" for i, name in enumerate(labels))
            raise ValueError(f"{node.path()} 에 '{spec}' 출력이 없습니다. 출력: {listed}")
        resolved.append((index, labels[index]))
    return resolved


def _type_info(node: hou.CopNode, index: int) -> str | None:
    try:
        layer = node.layer(index)
    except hou.OperationFailed:
        return None
    if layer is None:
        return None
    return _enum_name(layer.typeInfo())


def _raw_flag(color: str, type_info: str | None) -> tuple[bool, str]:
    if color == "raw":
        return True, "override: color=\"raw\""
    if color == "converted":
        return False, "override: color=\"converted\""
    if type_info == _COLOR_ENUM:
        return False, f"auto: typeInfo={type_info} -> 색 데이터로 보고 변환"
    return True, f"auto: typeInfo={type_info or '읽지 못함'} -> raw 로 그대로 씀"


def _verify_file(rop: hou.RopNode, frame: float) -> dict[str, Any]:
    parm = rop.parm("copoutput")
    try:
        resolved = parm.evalAtFrame(frame)
    except hou.OperationFailed as exc:
        return {"frame": frame, "exists": False, "error": str(exc)}
    path = Path(resolved)
    entry: dict[str, Any] = {"frame": frame, "path": path.as_posix(), "exists": path.is_file()}
    if not entry["exists"]:
        return entry
    try:
        import OpenImageIO as oiio

        buf = oiio.ImageBuf(str(path))
        spec = buf.spec()
        if spec.width <= 0 or spec.height <= 0:
            entry["read_error"] = buf.geterror() or "읽지 못했습니다"
            return entry
        stats = oiio.ImageBufAlgo.computePixelStats(buf)
        entry.update({
            "resolution": [spec.width, spec.height],
            "channels": spec.nchannels,
            "channel_names": list(spec.channelnames),
            "format": str(spec.format),
            "stats": {"min": list(stats.min), "max": list(stats.max), "avg": list(stats.avg)},
        })
    except Exception as exc:  # noqa: BLE001 - 파일은 있으니 존재는 알리고 읽기 오류만 담는다
        entry["read_error"] = f"{type(exc).__name__}: {exc}"
    return entry


@tool()
@undoable("Export COP layers")
def export_cop_layers(
    cop_path: str,
    outputs: list[str],
    file_pattern: str,
    frame_range: list[float] | None,
    comment: str,
    color: Literal["auto", "raw", "converted"] = "auto",
    resolution: list[int] | None = None,
) -> dict[str, Any]:
    """COP 노드의 출력을 `image` ROP 으로 파일에 굽고, 다시 읽어 검증한다.

    출력마다 별도의 `image` ROP 을 만들거나(이미 있으면 재사용) 파일을 하나씩
    낸다 - 한 ROP 에 여러 AOV 를 걸면 파일 이름 토큰이 없어 채널이 섞인 파일
    하나로 합쳐진다(실측). 레이어 버퍼를 직접 쓰지 않고 ROP 을 눌러서 굽고,
    구운 뒤 OpenImageIO 로 다시 읽어 해상도·채널·통계를 확인한다.

    Args:
        cop_path: 내보낼 COP 노드 경로. 예: "/img/tex/worley1"
        outputs: 내보낼 출력들. 이름(`cop_layer_info` 나 `cop_node_ports` 로 확인)
            이나 숫자 인덱스 문자열. 예: ["dist1", "2"]
        file_pattern: 출력 파일 경로 원문($HIP 등 변수 가능). 출력이 둘 이상이면
            "{output}" 자리표시자가 있어야 한다(출력 이름으로 채운다). 여러
            프레임을 구우면 "$F4" 같은 프레임 토큰도 있어야 한다. 예:
            "$HIP/tex/{output}.$F4.exr"
        frame_range: [start] / [start, end] / [start, end, step]. 생략하면
            현재 프레임 한 장만 굽는다.
        comment: 만들거나 재사용하는 각 ROP 에 달 코멘트. 왜 이 내보내기가
            있는지 나중에 씬을 여는 사람이 알 수 있어야 한다.
        color: "auto"(출력의 typeInfo 로 판단 - Color 만 색 변환, 나머지는 raw),
            "raw"(전부 색 변환 없이), "converted"(전부 ROP 의 기본 OCIO 변환).
            데이터 맵(높이·거칠기·노멀·마스크)은 raw 로 둬야 값이 그대로 남는다.
        resolution: [가로, 세로]. 주면 COP 네트워크 기본 해상도 대신 이 크기로 굽는다.
    """
    node = _cop_node(cop_path)
    if not outputs:
        raise ValueError(
            'outputs 가 비어 있습니다. cop_node_ports(node_type) 나 cop_layer_info(path) 로 '
            "출력 이름을 먼저 확인하세요."
        )
    resolved = _resolve_outputs(node, outputs)

    if resolution is not None and len(resolution) != 2:
        raise ValueError(f"resolution 은 [가로, 세로] 두 값이어야 합니다: {resolution}")

    start: float | None
    end: float | None
    if frame_range:
        start = float(frame_range[0])
        end = float(frame_range[1]) if len(frame_range) > 1 else start
        step = float(frame_range[2]) if len(frame_range) > 2 else 1.0
    else:
        start = end = None
        step = 1.0

    multi_frame = start is not None and end is not None and end > start
    per_output = "{output}" in file_pattern
    if not per_output and len(resolved) > 1:
        raise ValueError(
            f'출력이 {len(resolved)}개인데 file_pattern 에 "{{output}}" 이 없습니다. '
            f'출력마다 다른 파일이 되도록 예: "$HIP/tex/{{output}}.$F4.exr"'
        )
    if multi_frame and not has_frame_token(file_pattern):
        raise ValueError(
            f"frame_range 가 여러 프레임({start:g}-{end:g})인데 file_pattern 에 프레임 토큰이 "
            f'없습니다. "$F4" 같은 것을 넣으세요. 안 그러면 마지막 프레임이 앞의 것을 덮어씁니다.'
        )

    node_name = sanitize_name(node.name())
    results: list[dict[str, Any]] = []
    for index, label in resolved:
        out_name = sanitize_name(label)
        rop = ensure_rop("/out", "image", f"export_{node_name}_{out_name}", comment)
        rop.parm("coppath").set(node.path())
        rop.parm("outputaovs").set(1)
        rop.parm("useport1").set(1)
        rop.parm("port1").set(index)
        rop.parm("aov1").set(out_name)

        type_info = _type_info(node, index)
        raw, reason = _raw_flag(color, type_info)
        rop.parm("raw1").set(1 if raw else 0)
        # ROP 을 재사용할 때마다 매번 명시적으로 건다 - 이전 호출에서 켠 값이
        # 이번 호출(예: resolution 생략)에 남아 있으면 안 된다(감사 지적).
        rop.parm("colorconversion").set("raw" if raw else "ocio")
        rop.parm("setres").set(1 if resolution else 0)
        if resolution:
            rop.parm("res1").set(int(resolution[0]))
            rop.parm("res2").set(int(resolution[1]))

        # str.format 은 file_pattern 안의 다른 중괄호(Houdini 토큰이 아니라
        # 사용자 패턴에 우연히 섞인 것)에도 반응해 알 수 없는 KeyError 를 낸다.
        # "{output}" 하나만 노려 바꾼다.
        target = file_pattern.replace("{output}", out_name) if per_output else file_pattern
        rop.parm("copoutput").set(_to_parm(target))
        rop.parm("mkpath").set(1)

        window = set_range(rop, start, end, step)

        try:
            rop.render(verbose=False)
        except hou.OperationFailed as exc:
            raise ValueError(f"{rop.path()} 내보내기가 실패했습니다: {exc}") from exc

        w_start = window.get("start", window.get("frame"))
        w_end = window.get("end", window.get("frame"))
        w_step = window.get("step", 1.0)
        frame_count = int((w_end - w_start) / w_step + 1e-6) + 1 if w_end > w_start else 1
        frames = frame_list(w_start, w_end, w_step, MAX_VERIFY_FRAMES)
        files = [_verify_file(rop, frame) for frame in frames]

        results.append({
            "output": label,
            "index": index,
            "rop": rop.path(),
            "type_info": type_info,
            "raw": raw,
            "color_reason": reason,
            "file_pattern": rop.parm("copoutput").unexpandedString(),
            "frame_count": frame_count,
            "files_verified": len(files),
            "files_truncated": frame_count > len(files),
            "files": files,
        })

    return {
        "cop": node.path(),
        "comment": comment,
        "frames": (
            {"mode": "current_frame", "frame": hou.frame()}
            if start is None
            else {"mode": "range", "start": start, "end": end, "step": step}
        ),
        "outputs": results,
    }
