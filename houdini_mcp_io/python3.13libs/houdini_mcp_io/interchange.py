"""Alembic, FBX and glTF export: DCC / game-engine interchange formats, all written through ROPs.

A ROP is left in the scene with a name and a comment (it is not created temporarily and then deleted). The range is
set with `_rop.set_range` - the old code put it in with `parmTuple("f").set()`, lost to the
`$FSTART`/`$FEND` expressions, and frame_range was silently ignored (reproduced with the
Geometry ROP, 22.0.368).

The verification route differs per format (measured):

- Alembic: reading with `hou.Geometry.loadFromFile` gives one AlembicRef packed
  prim per object, and the point count is in the intrinsic `abcpointcount`. The sum is compared with the source
  point count. Hierarchy and types are checked with `$HFS/bin/abcinfo` (no Python binding).
- FBX: `loadFromFile` and the File SOP **cannot read** FBX ("Could not read from
  the specified file"). The only way to read is `hou.hipFile.importFBX`, but it brings
  nodes into the scene. So only the header (signature, version) and the size are checked.
- glTF: the JSON (for glb, the JSON chunk) is read directly to count meshes, POSITION and triangles.
  `loadFromFile` reads a glb as a single packed prim, so no comparison is possible.

Apprentice blocks Alembic and FBX export (measured). glTF works.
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
    """Read the output of abcinfo -o -b. It is a CLI because the Alembic Python binding is not in the bundle."""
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
    """Read the .abc in Houdini and add up the per-object point counts (`abcpointcount`).

    loadFromFile makes one AlembicRef packed prim per object (measured).
    Even without unpacking, the point count is in the intrinsic.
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
    """Reread the hierarchy with abcinfo and the point count with Houdini, and compare with the source."""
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
    """Read the FBX header. For binary, the version (uint32 after 23 bytes); for ASCII, the first line."""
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
    """Check the FBX signature, version and size. Does not compare content (module docstring)."""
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
        cooked_geometry(node)  # Cook errors first, more readable than ROP errors.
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
    """Read glTF 2.0 as JSON and summarize it. For glb, the first chunk after the 12-byte header is the JSON.

    Reading in Houdini gives a single packed prim (measured), so this is the real verification route.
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
    """The triangle count if triangulated, when there are only polygons. Otherwise None (no comparison)."""
    polys = geo.countPrimType(hou.primType.Polygon)
    if polys == 0 or polys != geo.primCount():
        return None
    return geo.vertexCount() - 2 * polys


def _root_objects(container: hou.Node) -> list[hou.ObjNode]:
    """Objects directly under the container that are not parented to another object of the same container.

    These are what the glTF 2.0 ROP sees as "roots" under the Root Object. The display flag is
    not discriminated (a turned-off null also takes a root slot, measured on 22.0.368).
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
        # The glTF 2.0 ROP empties scene.nodes if the root object has no mesh (a null etc.)
        # (measured on 22.0.368). Viewers draw only scene.nodes, so it looks like an empty scene.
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
        # Always set the Root Object to that node itself. The glTF 2.0 ROP (22.0.368)
        # uses **only the last one** of the root objects directly under the Root Object and ignores the Objects
        # pattern (measured). With the old objpath=/obj, objects=<name>, even one extra null in
        # /obj meant only that null went out and the mesh count became 0.
        # For a leaf object it is the only root, so it is safe (children parented to it go out with it).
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
    # With Draco compression the POSITION accessor stays the same, but the comparison baseline is hard to trust.
    # If an OBJ was given, a glTF node of that name must exist (watching for the ROP bug where another object goes out instead).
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
