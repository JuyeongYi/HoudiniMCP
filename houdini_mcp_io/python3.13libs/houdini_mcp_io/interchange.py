"""Alembic, FBX and glTF export: DCC / game-engine interchange formats, all written through ROPs.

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
        return {"read": False, "error": f"Houdini could not read it: {str(exc)[:200]}"}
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
        result["error"] = "The file was not created. Check the ROP errors and the output path."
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
        result["abcinfo_error"] = f"abcinfo failed: {info.get('stderr', '')[:300]}"
    else:
        result["abcinfo_error"] = info.get("reason", "abcinfo not found.")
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
    """Export a SOP through an Alembic ROP and re-read it to verify point count and hierarchy.

    Creates (or reuses) a `<object>_<SOP>_abc` Alembic ROP (`alembic`, Use SOP Path) in
    `/out`. The ROP keeps its comment and stays in the scene.

    Verification: the file is re-read in Houdini and the sum of per-object `abcpointcount`
    is compared with the source point count; `$HFS/bin/abcinfo` shows the object hierarchy
    and types (PolyMesh / Xform).

    **The Apprentice license does not support Alembic export** (verified). In that case the
    call is rejected before any node is created, pointing to write_geometry (.bgeo.sc) or
    export_usd.

    Args:
        path: Path of the SOP node to export, e.g. /obj/castle/wall_body.
        file_path: Output .abc path. $HIP is allowed.
        comment: Comment for the created ROP; stored in the scene, so write it in English,
            e.g. "Alembic of wall body for Maya layout".
        overwrite: True to overwrite an existing file.
        frame_range: [start, end] or [start, end, step]. Default: the current frame only.
            The frames go into one Alembic file as time samples.
        background: True writes in a separate hython process and returns immediately (no
            verification). Use for long ranges. The scene must have been saved once (a copy
            of the current session is cooked; the user's .hip is not saved). Check with
            job_status and probe_file.
    """
    require_commercial("Alembic", "write_geometry with .bgeo.sc, or export_usd")
    node = require_sop(path)
    note = rop.require_comment(comment)
    target = paths.prepare_output(file_path, overwrite)
    if suffix_of(target) != ".abc":
        raise ValueError(f"{target.name} is not an .abc file. Use the Alembic extension (.abc).")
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
        job = rop.launch(driver, f"Alembic export of {node.path()}", window, [target.as_posix()])
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"Alembic export of {node.path()}")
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
        result["error"] = "The file was not created. Check the ROP errors and the output path."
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
                "Houdini's geometry readers (File SOP, loadFromFile) cannot read FBX, so only "
                "the header was checked. To inspect the content, import it in a new scene with import_fbx."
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
    """Export an OBJ subtree or a single SOP through an FBX ROP and check the header.

    - OBJ node: a `<OBJ>_fbx` Filmbox FBX ROP (`filmboxfbx`) is placed in `/out` with Export
      (startnode) set to that OBJ; everything below it is exported.
    - SOP: a `<SOP>_fbx` ROP FBX Output SOP (`rop_fbx`) is placed next to that SOP and wired
      to its input. **Only that SOP's geometry** is exported (it used to export the whole
      parent object).

    The ROP keeps its comment and stays in the scene. KineFX characters (skeleton, skin) are
    not handled here but by the rig package.

    **The Apprentice license does not support FBX export** (verified); the call is rejected
    before any node is created. Verification stops at the header because Houdini's geometry
    readers cannot read FBX.

    Args:
        path: Path of the node to export: an OBJ node (whole subtree) or a SOP (only that).
        file_path: Output .fbx path. $HIP is allowed.
        comment: Comment for the created ROP; stored in the scene, so write it in English,
            e.g. "FBX of castle props for Unity".
        overwrite: True to overwrite an existing file.
        frame_range: [start, end] or [start, end, step]. Default: the current frame only.
        ascii_format: True writes text FBX (`exportkind`); for debugging, and the file gets
            larger. Default is binary (the ROP defaults to ASCII, so it is switched off here).
        convert_units: True converts Houdini units (meters by default) to the FBX default
            centimeters (`convertunits`). Turn it on if the size looks 1/100 in Unreal or Maya.
        axis: Axis system (`axissystem`; turns on `convertaxis`). yupright (Y-up right-handed,
            Maya/Unity), yupleft (Y-up left-handed), zupright (Z-up right-handed, 3ds Max /
            Unreal side), currentup (keep Houdini's). Default: no conversion.
        deforms_as_vertex_cache: True exports objects with a Deform SOP as a vertex cache
            instead of a skin (`deformsasvcs`). Only meaningful with frame_range.
        background: True writes in a separate hython process and returns immediately (no
            verification). The scene must have been saved once (a copy of the current session
            is cooked; the user's .hip is not saved). Check with job_status and probe_file.
    """
    require_commercial("FBX", "export_gltf (.glb) or export_usd")
    node = require_node(path)
    note = rop.require_comment(comment)
    target = paths.prepare_output(file_path, overwrite)
    if suffix_of(target) != ".fbx":
        raise ValueError(f"{target.name} is not an .fbx file. Use the FBX extension (.fbx).")
    if not isinstance(node, (hou.ObjNode, hou.SopNode)):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node. Pass an OBJ node or a SOP."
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
        job = rop.launch(driver, f"FBX export of {node.path()}", window, [target.as_posix()])
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"FBX export of {node.path()}")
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
            return {"opened": False, "error": "The glb header is truncated."}
        chunk_length, chunk_type = struct.unpack_from("<I4s", data, 12)
        if chunk_type != b"JSON":
            return {"opened": False, "error": f"The first glb chunk is not JSON: {chunk_type!r}"}
        raw = data[20 : 20 + chunk_length]
    else:
        raw = data
    try:
        doc = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        return {"opened": False, "error": f"Could not read the glTF JSON: {str(exc)[:200]}"}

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
        result["error"] = "The file was not created. Check the ROP errors and the output path."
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
            "hint": "The root object is a null without a mesh. Make a geometry object the "
                    "root, or pass that SOP as path.",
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
    """Export a SOP or OBJ to .gltf/.glb through a glTF ROP and read the file back to verify.

    The default route to game engines and web viewers. Creates (or reuses) a `<node>_gltf`
    glTF ROP (`gltf`) in `/out`. A SOP is exported alone through Use SOP Path; an OBJ is
    exported together with objects parented under it. A subnet is accepted only if it holds
    a single root object, because the Houdini glTF ROP writes only the last root when there
    are several (with several, the call is rejected and alternatives are given). The ROP
    keeps its comment and stays in the scene.

    Verification: the glTF JSON (the JSON chunk for glb) is read to count meshes, POSITIONs
    and triangles; if the source is polygons only, the triangle count is compared (glTF
    holds triangles only). Point counts are not compared because vertices split at UV and
    normal seams. For an OBJ it also checks that a glTF node of that name exists and that a
    root node is attached to the scene. Works on Apprentice too (verified).

    KineFX characters (skeleton, skin, clips) are handled by the rig package.

    Args:
        path: Path of the SOP or OBJ node to export, e.g. /obj/castle/wall_body, /obj/castle.
        file_path: Output path: .glb (single file, recommended) or .gltf (JSON plus a .bin next to it).
        comment: Comment for the created ROP; stored in the scene, so write it in English,
            e.g. "glTF of castle props for the web viewer".
        overwrite: True to overwrite an existing file.
        frame_range: [start, end] or [start, end, step]. If given, the range is stored as an
            animation. Default: the current frame only.
        export_materials: False drops materials and writes only geometry.
        draco_compression: True compresses meshes with Draco; the receiver must support
            KHR_draco_mesh_compression.
        background: True writes in a separate hython process and returns immediately (no
            verification). The scene must have been saved once (a copy of the current session
            is cooked; the user's .hip is not saved). Check with job_status and probe_file.
    """
    node = require_node(path)
    note = rop.require_comment(comment)
    target = paths.prepare_output(file_path, overwrite)
    if suffix_of(target) not in GLTF_SUFFIXES:
        raise ValueError(
            f"{target.name} does not have a glTF extension. Use .glb (single file) or .gltf."
        )
    if not isinstance(node, (hou.ObjNode, hou.SopNode)):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node. Pass a SOP or an OBJ node."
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
                    f"{path} has {len(roots)} root objects ({names}). "
                    f"The Houdini glTF ROP writes only the last root object under Root Object, "
                    f"so the others would silently be dropped. Call export_gltf separately "
                    f"per object, parent them to one geometry object, or pass a SOP that "
                    f"gathers them with an Object Merge SOP as path."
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
        job = rop.launch(driver, f"glTF export of {node.path()}", window, [target.as_posix()])
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"glTF export of {node.path()}")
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
