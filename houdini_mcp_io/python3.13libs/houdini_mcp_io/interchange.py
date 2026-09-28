"""Alembic·FBX·glTF 내보내기 - DCC·게임엔진 교환 포맷. 전부 ROP 으로 쓴다.

ROP 은 이름·코멘트를 달아 씬에 남긴다(임시로 만들고 지우지 않는다). 범위는
`_rop.set_range` 로 건다 — 예전 코드는 `parmTuple("f").set()` 으로 넣어
`$FSTART`/`$FEND` 식에 져서 frame_range 가 조용히 무시됐다(Geometry ROP 으로
재현, 22.0.368).

검증 경로가 포맷마다 다르다(실측):

- Alembic: `hou.Geometry.loadFromFile` 로 읽으면 오브젝트마다 AlembicRef packed
  프림이 하나씩 나오고, 인트린식 `abcpointcount` 에 점 수가 있다. 그 합을 소스
  점 수와 대조한다. 계층과 타입은 `$HFS/bin/abcinfo` 로 본다(파이썬 바인딩 없음).
- FBX: `loadFromFile` 과 File SOP 은 FBX 를 **읽지 못한다**("Could not read from
  the specified file"). 읽는 길은 `hou.hipFile.importFBX` 뿐인데 씬에 노드를
  들인다. 그래서 헤더(시그니처·버전)와 크기까지만 본다.
- glTF: JSON(glb 는 JSON 청크)을 직접 읽어 메시·POSITION·삼각형 수를 센다.
  `loadFromFile` 은 glb 를 packed 프림 하나로 읽어 대조가 안 된다.

Apprentice 는 Alembic·FBX 내보내기가 막혀 있다(실측). glTF 는 된다.
"""

from __future__ import annotations

import json
import re
import struct
from pathlib import Path
from typing import Any, Literal, Sequence

import hou

from houdini_mcp import tool, undoable

from . import _paths as paths
from . import _rop as rop
from ._common import (
    cooked_geometry,
    geometry_summary,
    require_commercial,
    require_node,
    require_sop,
    suffix_of,
)

SOURCE_KEYS = ("points", "prims", "vertices")


# --------------------------------------------------------------------------
# Alembic
# --------------------------------------------------------------------------

_ABC_OBJECT = re.compile(r"^(/\S*)\s+\((\w+)\)\s*$")
_ABC_COUNT = re.compile(r"^(\d+)\s+Objects displayed")


def parse_abcinfo(stdout: str) -> dict[str, Any]:
    """abcinfo -o -b 출력을 읽는다. Alembic 파이썬 바인딩이 번들에 없어서 CLI 다."""
    objects: list[dict[str, str]] = []
    type_counts: dict[str, int] = {}
    declared = None
    for line in stdout.splitlines():
        match = _ABC_OBJECT.match(line.strip())
        if match:
            objects.append({"path": match.group(1), "type": match.group(2)})
            type_counts[match.group(2)] = type_counts.get(match.group(2), 0) + 1
            continue
        count = _ABC_COUNT.match(line.strip())
        if count:
            declared = int(count.group(1))
    return {
        "objects": objects[:40],
        "object_count": declared if declared is not None else len(objects),
        "object_types": dict(sorted(type_counts.items())),
    }


def alembic_points(target: Path) -> dict[str, Any]:
    """Houdini 로 .abc 를 읽어 오브젝트별 점 수(`abcpointcount`)를 더한다.

    loadFromFile 은 오브젝트마다 AlembicRef packed 프림을 하나 만든다(실측).
    풀지 않아도 인트린식에 점 수가 있다.
    """
    geo = hou.Geometry()
    try:
        geo.loadFromFile(str(target))
    except hou.Error as exc:
        return {"read": False, "error": f"Houdini 로 읽지 못했습니다: {str(exc)[:200]}"}
    total = 0
    shapes = 0
    for prim in geo.prims():
        try:
            count = prim.intrinsicValue("abcpointcount")
        except hou.OperationFailed:
            continue
        shapes += 1
        total += int(count or 0)
    return {"read": True, "shapes": shapes, "points": total}


def _verify_alembic(target: Path, source: dict[str, Any]) -> dict[str, Any]:
    """abcinfo 로 계층을, Houdini 로 점 수를 다시 읽어 소스와 대조한다."""
    result: dict[str, Any] = {"reread": False, "verified": False}
    if not target.is_file():
        result["error"] = "파일이 생기지 않았습니다. ROP 에러와 출력 경로를 확인하세요."
        return result

    with target.open("rb") as handle:
        header = handle.read(8)
    result["signature_ok"] = header.startswith(b"Ogawa") or header.startswith(b"\x89HDF")

    counted = alembic_points(target)
    result["houdini_read"] = counted
    mismatches: list[dict[str, Any]] = []
    if counted.get("read") and counted["points"] != source["points"]:
        mismatches.append(
            {"field": "points", "expected": source["points"], "actual": counted["points"]}
        )

    info = paths.run_hfs_tool("abcinfo", ["-o", "-b", str(target)])
    if info.get("available") and info.get("ok"):
        parsed = parse_abcinfo(info.get("stdout", ""))
        result.update({"reread": True, **parsed})
        if not parsed["object_count"]:
            mismatches.append({"field": "object_count", "expected": ">0", "actual": 0})
    elif info.get("available"):
        result["abcinfo_error"] = f"abcinfo 가 실패했습니다: {info.get('stderr', '')[:300]}"
    else:
        result["abcinfo_error"] = info.get("reason", "abcinfo 를 찾지 못했습니다.")
    result["reread"] = bool(result["reread"] or counted.get("read"))
    result["mismatches"] = mismatches
    result["verified"] = bool(result["signature_ok"] and result["reread"] and not mismatches)
    return result


@tool()
@undoable("Export Alembic")
def export_alembic(
    path: str,
    file_path: str,
    comment: str,
    overwrite: bool = False,
    frame_range: Sequence[float] | None = None,
    background: bool = False,
) -> dict[str, Any]:
    """SOP 을 Alembic ROP 으로 내보내고, 다시 읽어 점 수와 계층을 확인한다.

    `/out` 에 `<오브젝트>_<SOP>_abc` Alembic ROP(`alembic`, Use SOP Path)을 만들거나
    다시 쓴다. ROP 은 comment 를 달고 씬에 남는다.

    검증: Houdini 로 다시 읽어 오브젝트별 `abcpointcount` 합을 소스 점 수와
    대조하고, `$HFS/bin/abcinfo` 로 오브젝트 계층과 타입(PolyMesh / Xform)을 본다.

    **Apprentice 라이선스는 Alembic 내보내기를 지원하지 않는다**(실측 확인).
    그 경우 노드를 만들기 전에 거절하고, write_geometry(.bgeo.sc) 나 export_usd 를
    쓰라고 알려 준다.

    Args:
        path: 내보낼 SOP 노드 경로. 예: /obj/castle/wall_body
        file_path: 저장할 .abc 경로. $HIP 사용 가능.
        comment: 만들 ROP 에 달 코멘트. 씬에 저장되므로 영어로.
            예: "Alembic of wall body for Maya layout"
        overwrite: 이미 있는 파일을 덮어쓸 때 True.
        frame_range: [start, end] 또는 [start, end, step]. 생략하면 현재 프레임만.
            Alembic 한 파일 안에 프레임들이 시간 샘플로 들어간다.
        background: True 면 별도 hython 프로세스에서 쓰고 바로 돌아온다(검증 없음).
            긴 범위에 쓴다. 씬이 한 번은 저장돼 있어야 한다(현재 세션의 사본을 떠서
            굽고 사용자의 .hip 은 저장하지 않는다). job_status·probe_file 로 확인한다.
    """
    require_commercial("Alembic", "write_geometry 로 .bgeo.sc 를 쓰거나 export_usd")
    node = require_sop(path)
    note = rop.require_comment(comment)
    target = paths.prepare_output(file_path, overwrite)
    if suffix_of(target) != ".abc":
        raise ValueError(f"{target.name} 은 .abc 가 아닙니다. Alembic 확장자(.abc)를 주세요.")
    window = rop.parse_range(frame_range)
    rop.guard_foreground(window, background, "export_alembic")

    source = geometry_summary(cooked_geometry(node))
    driver = rop.ensure_rop(rop.out_network(), "alembic", rop.rop_name(node, "abc"), note)
    raw = rop.set_output(driver, "filename", file_path)
    rop.set_parm_checked(driver, "use_sop_path", 1)
    rop.set_parm_checked(driver, "sop_path", node.path())
    range_info = rop.set_range(driver, window)

    base = {
        "path": node.path(),
        "comment": node.comment(),
        "rop": driver.path(),
        "rop_comment": driver.comment(),
        "output": raw,
        "source": {key: source[key] for key in SOURCE_KEYS},
        "frames": range_info,
    }
    if background:
        job = rop.launch(driver, f"{node.path()} Alembic 내보내기", window, [target.as_posix()])
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"{node.path()} Alembic 내보내기")
    verification = _verify_alembic(target, source)
    return {
        **base,
        "file": target.as_posix(),
        **paths.file_stat(target),
        "verification": verification,
        "verified": verification["verified"],
    }


# --------------------------------------------------------------------------
# FBX
# --------------------------------------------------------------------------

FbxAxis = Literal["yupright", "yupleft", "zupright", "currentup"]


def fbx_header(target: Path) -> dict[str, Any]:
    """FBX 헤더를 읽는다. 바이너리면 버전(23바이트 뒤 uint32), ASCII 면 첫 줄."""
    with target.open("rb") as handle:
        head = handle.read(512)
    binary = head.startswith(b"Kaydara FBX Binary")
    info: dict[str, Any] = {"binary": binary, "signature_ok": False, "version": None}
    if binary and len(head) >= 27:
        info["version"] = struct.unpack_from("<I", head, 23)[0]
        info["signature_ok"] = True
    else:
        text = head.decode("latin-1", errors="replace")
        match = re.search(r"FBX (\d+)\.(\d+)", text)
        if match:
            info["version"] = int(match.group(1)) * 1000 + int(match.group(2)) * 100
        info["signature_ok"] = "FBXHeaderExtension" in text or match is not None
    return info


def _verify_fbx(target: Path, ascii_format: bool) -> dict[str, Any]:
    """FBX 시그니처·버전·크기를 본다. 내용 대조는 하지 않는다(모듈 docstring)."""
    result: dict[str, Any] = {"reread": False, "verified": False}
    if not target.is_file():
        result["error"] = "파일이 생기지 않았습니다. ROP 에러와 출력 경로를 확인하세요."
        return result
    header = fbx_header(target)
    size = target.stat().st_size
    mismatches = []
    if header["binary"] == ascii_format:
        mismatches.append(
            {"field": "encoding", "expected": "ascii" if ascii_format else "binary",
             "actual": "binary" if header["binary"] else "ascii"}
        )
    result.update(
        {
            "reread": True,
            **header,
            "bytes": size,
            "mismatches": mismatches,
            "note": (
                "Houdini 지오메트리 리더(File SOP·loadFromFile)는 FBX 를 읽지 못해 헤더까지만 "
                "확인했습니다. 내용을 보려면 새 씬에서 import_fbx 로 들이세요."
            ),
        }
    )
    result["verified"] = bool(header["signature_ok"] and size > 0 and not mismatches)
    return result


@tool()
@undoable("Export FBX")
def export_fbx(
    path: str,
    file_path: str,
    comment: str,
    overwrite: bool = False,
    frame_range: Sequence[float] | None = None,
    ascii_format: bool = False,
    convert_units: bool = False,
    axis: FbxAxis | None = None,
    deforms_as_vertex_cache: bool = False,
    background: bool = False,
) -> dict[str, Any]:
    """OBJ 서브트리나 SOP 하나를 FBX ROP 으로 내보내고, 헤더를 확인한다.

    - OBJ 노드: `/out` 에 `<OBJ>_fbx` Filmbox FBX ROP(`filmboxfbx`)을 두고 Export
      (startnode)를 그 OBJ 로 건다. 그 아래가 통째로 나간다.
    - SOP: 그 SOP 옆에 `<SOP>_fbx` ROP FBX 출력 SOP(`rop_fbx`)을 두고 입력을 연결한다.
      **그 SOP 의 지오메트리만** 나간다(예전에는 부모 오브젝트 전체가 나갔다).

    ROP 은 comment 를 달고 씬에 남는다. KineFX 캐릭터(스켈레톤·스킨)는 여기가 아니라
    houdini_mcp_rig 가 맡는다.

    **Apprentice 라이선스는 FBX 내보내기를 지원하지 않는다**(실측 확인). 그 경우
    노드를 만들기 전에 거절한다. 검증이 헤더까지인 이유는 모듈 docstring 에 있다.

    Args:
        path: 내보낼 노드 경로. OBJ 노드(서브트리 통째로) 또는 SOP(그것만).
        file_path: 저장할 .fbx 경로. $HIP 사용 가능.
        comment: 만들 ROP 에 달 코멘트. 씬에 저장되므로 영어로.
            예: "FBX of castle props for Unity"
        overwrite: 이미 있는 파일을 덮어쓸 때 True.
        frame_range: [start, end] 또는 [start, end, step]. 생략하면 현재 프레임만.
        ascii_format: True 면 텍스트 FBX(`exportkind`)로 쓴다. 디버깅용이고 파일이
            커진다. 기본은 바이너리. (ROP 의 기본값은 ASCII 라 여기서 끈다.)
        convert_units: True 면 Houdini 단위(기본 미터)를 FBX 기본 단위 센티미터로
            바꾼다(`convertunits`). Unreal·Maya 로 보낼 때 크기가 1/100 로 보이면 켠다.
        axis: 축 체계(`axissystem`, `convertaxis` 를 켠다). yupright(Y-up 오른손,
            Maya·Unity), yupleft(Y-up 왼손), zupright(Z-up 오른손, 3ds Max·Unreal
            쪽), currentup(Houdini 그대로). 생략하면 변환하지 않는다.
        deforms_as_vertex_cache: True 면 Deform SOP 이 있는 오브젝트를 스킨 대신
            버텍스 캐시로 쓴다(`deformsasvcs`). frame_range 가 있어야 의미가 있다.
        background: True 면 별도 hython 프로세스에서 쓰고 바로 돌아온다(검증 없음).
            씬이 한 번은 저장돼 있어야 한다(현재 세션의 사본을 떠서
            굽고 사용자의 .hip 은 저장하지 않는다). job_status·probe_file 로 확인한다.
    """
    require_commercial("FBX", "export_gltf(.glb) 나 export_usd")
    node = require_node(path)
    note = rop.require_comment(comment)
    target = paths.prepare_output(file_path, overwrite)
    if suffix_of(target) != ".fbx":
        raise ValueError(f"{target.name} 은 .fbx 가 아닙니다. FBX 확장자(.fbx)를 주세요.")
    if not isinstance(node, (hou.ObjNode, hou.SopNode)):
        raise ValueError(
            f"{path} 는 {node.type().category().name()} 노드입니다. OBJ 노드나 SOP 을 주세요."
        )
    window = rop.parse_range(frame_range)
    rop.guard_foreground(window, background, "export_fbx")

    if isinstance(node, hou.SopNode):
        cooked_geometry(node)  # 쿡 에러를 ROP 에러보다 먼저, 읽기 쉽게.
        driver = rop.ensure_rop(node.parent(), "rop_fbx", rop.rop_name(node, "fbx"), note,
                                input_node=node)
        scope = "sop"
    else:
        driver = rop.ensure_rop(rop.out_network(), "filmboxfbx", rop.rop_name(node, "fbx"), note)
        rop.set_parm_checked(driver, "startnode", node.path())
        scope = "object"

    raw = rop.set_output(driver, "sopoutput", file_path)
    rop.set_parm_checked(driver, "exportkind", 1 if ascii_format else 0)
    rop.set_parm_checked(driver, "convertunits", 1 if convert_units else 0)
    rop.set_parm_checked(driver, "convertaxis", 1 if axis else 0)
    if axis:
        rop.set_parm_checked(driver, "axissystem", axis)
    rop.set_parm_checked(driver, "deformsasvcs", 1 if deforms_as_vertex_cache else 0)
    range_info = rop.set_range(driver, window)

    base = {
        "path": node.path(),
        "comment": node.comment(),
        "scope": scope,
        "rop": driver.path(),
        "rop_comment": driver.comment(),
        "output": raw,
        "options": {
            "ascii": ascii_format, "convert_units": convert_units, "axis": axis,
            "deforms_as_vertex_cache": deforms_as_vertex_cache,
        },
        "frames": range_info,
    }
    if background:
        job = rop.launch(driver, f"{node.path()} FBX 내보내기", window, [target.as_posix()])
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"{node.path()} FBX 내보내기")
    verification = _verify_fbx(target, ascii_format)
    return {
        **base,
        "file": target.as_posix(),
        **paths.file_stat(target),
        "verification": verification,
        "verified": verification["verified"],
    }


# --------------------------------------------------------------------------
# glTF
# --------------------------------------------------------------------------

GLTF_SUFFIXES = (".gltf", ".glb")


def read_gltf(target: Path) -> dict[str, Any]:
    """glTF 2.0 을 JSON 으로 읽어 요약한다. glb 는 12바이트 헤더 뒤 첫 청크가 JSON 이다.

    Houdini 로 읽으면 packed 프림 하나라(실측) 이쪽이 실질 검증 경로다.
    """
    data = target.read_bytes()
    container = "gltf"
    if data[:4] == b"glTF":
        container = "glb"
        if len(data) < 20:
            return {"opened": False, "error": "glb 헤더가 잘렸습니다."}
        chunk_length, chunk_type = struct.unpack_from("<I4s", data, 12)
        if chunk_type != b"JSON":
            return {"opened": False, "error": f"glb 첫 청크가 JSON 이 아닙니다: {chunk_type!r}"}
        raw = data[20 : 20 + chunk_length]
    else:
        raw = data
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"opened": False, "error": f"glTF JSON 을 읽지 못했습니다: {str(exc)[:200]}"}

    accessors = doc.get("accessors", [])

    def count_of(index: Any) -> int:
        if isinstance(index, int) and 0 <= index < len(accessors):
            return int(accessors[index].get("count", 0))
        return 0

    nodes = doc.get("nodes", [])
    scene_index = doc.get("scene", 0)
    scenes = doc.get("scenes", [])
    scene_roots = (
        scenes[scene_index].get("nodes", [])
        if isinstance(scene_index, int) and 0 <= scene_index < len(scenes)
        else []
    )

    positions = 0
    triangles = 0
    primitives = 0
    for mesh in doc.get("meshes", []):
        for prim in mesh.get("primitives", []):
            primitives += 1
            vertex_count = count_of(prim.get("attributes", {}).get("POSITION"))
            positions += vertex_count
            if prim.get("mode", 4) == 4:  # TRIANGLES
                triangles += (count_of(prim["indices"]) if "indices" in prim else vertex_count) // 3

    missing_buffers = []
    for buffer in doc.get("buffers", []):
        uri = buffer.get("uri")
        if uri and not uri.startswith("data:") and not (target.parent / uri).is_file():
            missing_buffers.append(uri)

    return {
        "opened": True,
        "container": container,
        "version": doc.get("asset", {}).get("version"),
        "generator": doc.get("asset", {}).get("generator"),
        "scenes": len(doc.get("scenes", [])),
        "nodes": len(nodes),
        "node_names": [n.get("name") for n in nodes[:40]],
        "scene_roots": len(scene_roots),
        "meshes": len(doc.get("meshes", [])),
        "mesh_primitives": primitives,
        "position_count": positions,
        "triangles": triangles,
        "materials": len(doc.get("materials", [])),
        "textures": len(doc.get("textures", [])),
        "animations": len(doc.get("animations", [])),
        "skins": len(doc.get("skins", [])),
        "cameras": len(doc.get("cameras", [])),
        "missing_buffers": missing_buffers,
    }


def _source_triangles(geo: hou.Geometry) -> int | None:
    """폴리곤만 있으면 삼각화했을 때의 삼각형 수. 아니면 None(대조하지 않는다)."""
    polys = geo.countPrimType(hou.primType.Polygon)
    if polys == 0 or polys != geo.primCount():
        return None
    return geo.vertexCount() - 2 * polys


def _root_objects(container: hou.Node) -> list[hou.ObjNode]:
    """컨테이너 바로 아래에서 같은 컨테이너의 다른 오브젝트에 부모로 걸리지 않은 오브젝트.

    glTF 2.0 ROP 이 Root Object 아래에서 "뿌리" 로 보는 것들이다. 표시 플래그는
    가리지 않는다(꺼진 null 도 뿌리 자리를 차지한다, 22.0.368 실측).
    """
    roots = []
    for child in container.children():
        if not isinstance(child, hou.ObjNode):
            continue
        parents = [n for n in child.inputs() if isinstance(n, hou.ObjNode) and n.parent() == container]
        if not parents:
            roots.append(child)
    return roots


def _verify_gltf(
    target: Path, source_triangles: int | None, expected_node: str | None = None
) -> dict[str, Any]:
    result: dict[str, Any] = {"reread": False, "verified": False}
    if not target.is_file():
        result["error"] = "파일이 생기지 않았습니다. ROP 에러와 출력 경로를 확인하세요."
        return result
    summary = read_gltf(target)
    if not summary.get("opened"):
        result["error"] = summary.get("error")
        return result
    mismatches: list[dict[str, Any]] = []
    if summary["position_count"] == 0:
        mismatches.append({"field": "position_count", "expected": ">0", "actual": 0})
    if source_triangles is not None and summary["triangles"] != source_triangles:
        mismatches.append(
            {"field": "triangles", "expected": source_triangles, "actual": summary["triangles"]}
        )
    if summary["nodes"] and summary["scene_roots"] == 0:
        # glTF 2.0 ROP 은 뿌리 오브젝트에 메시가 없으면(null 등) scene.nodes 를 비운다
        # (22.0.368 실측). 뷰어는 scene.nodes 만 그리므로 빈 장면으로 보인다.
        mismatches.append({
            "field": "scene_roots", "expected": ">0", "actual": 0,
            "hint": "뿌리 오브젝트가 메시 없는 null 입니다. 지오메트리 오브젝트를 뿌리로 "
                    "두거나 그 SOP 을 path 로 주세요.",
        })
    if expected_node is not None and expected_node not in summary["node_names"]:
        mismatches.append({
            "field": "node_names", "expected": expected_node, "actual": summary["node_names"],
        })
    if summary["missing_buffers"]:
        mismatches.append({"field": "buffers", "missing": summary["missing_buffers"]})
    result.update({"reread": True, **summary, "mismatches": mismatches})
    result["verified"] = not mismatches
    return result


@tool()
@undoable("Export glTF")
def export_gltf(
    path: str,
    file_path: str,
    comment: str,
    overwrite: bool = False,
    frame_range: Sequence[float] | None = None,
    export_materials: bool = True,
    draco_compression: bool = False,
    background: bool = False,
) -> dict[str, Any]:
    """SOP 이나 OBJ 를 glTF ROP 으로 .gltf/.glb 로 내보내고, 파일을 읽어 확인한다.

    게임엔진·웹 뷰어로 보내는 기본 경로다. `/out` 에 `<노드>_gltf` glTF ROP(`gltf`)을
    만들거나 다시 쓴다. SOP 이면 Use SOP Path 로 그 SOP 만, OBJ 면 그 오브젝트와
    그 아래 부모로 연결된 오브젝트를 내보낸다. 서브넷이면 그 안 뿌리 오브젝트가
    하나일 때만 받는다 — Houdini glTF ROP 은 뿌리가 여럿이면 마지막 하나만 쓰기
    때문이다(여럿이면 거절하고 대안을 알려 준다). ROP 은 comment 를 달고 씬에 남는다.

    검증: glTF JSON(glb 는 JSON 청크)을 읽어 메시·POSITION·삼각형 수를 세고, 소스가
    폴리곤뿐이면 삼각형 수를 대조한다(glTF 는 삼각형만 담는다). 버텍스는 UV·노멀
    이음새에서 쪼개지므로 점 수는 대조하지 않는다. OBJ 면 그 이름의 glTF 노드가
    있는지, scene 에 뿌리 노드가 걸렸는지도 본다. Apprentice 에서도 된다(실측).

    KineFX 캐릭터(스켈레톤·스킨·클립)는 houdini_mcp_rig 가 맡는다.

    Args:
        path: 내보낼 SOP 또는 OBJ 노드 경로. 예: /obj/castle/wall_body, /obj/castle
        file_path: 저장할 경로. .glb(한 파일, 권장) 또는 .gltf(JSON + 옆에 .bin).
        comment: 만들 ROP 에 달 코멘트. 씬에 저장되므로 영어로.
            예: "glTF of castle props for the web viewer"
        overwrite: 이미 있는 파일을 덮어쓸 때 True.
        frame_range: [start, end] 또는 [start, end, step]. 주면 그 범위를 애니메이션
            으로 담는다. 생략하면 현재 프레임만.
        export_materials: False 면 머티리얼을 빼고 지오메트리만 쓴다.
        draco_compression: True 면 Draco 로 메시를 압축한다. 받는 쪽이
            KHR_draco_mesh_compression 을 지원해야 한다.
        background: True 면 별도 hython 프로세스에서 쓰고 바로 돌아온다(검증 없음).
            씬이 한 번은 저장돼 있어야 한다(현재 세션의 사본을 떠서
            굽고 사용자의 .hip 은 저장하지 않는다). job_status·probe_file 로 확인한다.
    """
    node = require_node(path)
    note = rop.require_comment(comment)
    target = paths.prepare_output(file_path, overwrite)
    if suffix_of(target) not in GLTF_SUFFIXES:
        raise ValueError(
            f"{target.name} 은 glTF 확장자가 아닙니다. .glb(한 파일) 나 .gltf 를 주세요."
        )
    if not isinstance(node, (hou.ObjNode, hou.SopNode)):
        raise ValueError(
            f"{path} 는 {node.type().category().name()} 노드입니다. SOP 이나 OBJ 노드를 주세요."
        )
    window = rop.parse_range(frame_range)
    rop.guard_foreground(window, background, "export_gltf")

    driver = rop.ensure_rop(rop.out_network(), "gltf", rop.rop_name(node, "gltf"), note)
    raw = rop.set_output(driver, "outputfile", file_path)
    source_triangles = None
    if isinstance(node, hou.SopNode):
        geo = cooked_geometry(node)
        source_triangles = _source_triangles(geo)
        rop.set_parm_checked(driver, "usesoppath", 1)
        rop.set_parm_checked(driver, "soppath", node.path())
        source: dict[str, Any] = {"kind": "sop", **{k: geometry_summary(geo)[k] for k in SOURCE_KEYS}}
    else:
        # Root Object 를 항상 그 노드 자신으로 건다. glTF 2.0 ROP(22.0.368)은
        # Root Object 바로 아래 뿌리 오브젝트 중 **마지막 하나만** 쓰고 Objects
        # 패턴은 무시한다(실측). 예전처럼 objpath=/obj, objects=<이름> 으로 걸면
        # /obj 에 null 하나만 더 있어도 그 null 만 나가 메시가 0 개가 됐다.
        # 잎 오브젝트면 그 자신이 유일한 뿌리라 안전하다(부모로 걸린 자식도 따라 나간다).
        if isinstance(node, hou.ObjNode) and any(
            isinstance(child, hou.ObjNode) for child in node.children()
        ):
            roots = _root_objects(node)
            if len(roots) > 1:
                names = ", ".join(r.name() for r in roots[:8])
                raise ValueError(
                    f"{path} 아래 뿌리 오브젝트가 {len(roots)} 개입니다({names}). "
                    f"Houdini glTF ROP 은 Root Object 아래 뿌리 오브젝트 중 마지막 하나만 "
                    f"쓰므로 나머지가 조용히 빠집니다. 오브젝트마다 따로 export_gltf 를 "
                    f"부르거나, 한 지오메트리 오브젝트에 부모로 연결하거나, Object Merge "
                    f"SOP 으로 모은 SOP 을 path 로 주세요."
                )
        rop.set_parm_checked(driver, "usesoppath", 0)
        rop.set_parm_checked(driver, "objpath", node.path())
        rop.set_parm_checked(driver, "objects", "*")
        source = {"kind": "object"}
    rop.set_parm_checked(driver, "exportmaterials", 1 if export_materials else 0)
    rop.set_parm_checked(driver, "usedracocompression", 1 if draco_compression else 0)
    range_info = rop.set_range(driver, window)

    base = {
        "path": node.path(),
        "comment": node.comment(),
        "rop": driver.path(),
        "rop_comment": driver.comment(),
        "output": raw,
        "source": source,
        "frames": range_info,
    }
    if background:
        job = rop.launch(driver, f"{node.path()} glTF 내보내기", window, [target.as_posix()])
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"{node.path()} glTF 내보내기")
    # Draco 로 압축하면 POSITION 접근자는 그대로지만 대조 기준을 믿기 어렵다.
    # OBJ 를 줬으면 그 이름의 glTF 노드가 있어야 한다(다른 오브젝트가 대신 나가는 ROP 버그 감시).
    expected_node = (
        node.name()
        if isinstance(node, hou.ObjNode) and not any(isinstance(c, hou.ObjNode) for c in node.children())
        else None
    )
    verification = _verify_gltf(target, None if draco_compression else source_triangles, expected_node)
    return {
        **base,
        "file": target.as_posix(),
        **paths.file_stat(target),
        "verification": verification,
        "verified": verification["verified"],
    }
