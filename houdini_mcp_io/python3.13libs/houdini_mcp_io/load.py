"""Import tools: bring files into the scene, and open a file to inspect it before importing.

모듈 이름이 `import` 가 아닌 이유는 그것이 파이썬 예약어라 모듈로 쓸 수 없기
때문이다.

`probe_file` 이 이 모듈의 핵심이다. 기존 구현의 `probe_file` 은 경로와 확장자로
추측한다. 여기서는 **실제로 연다** — USD 는 `pxr` 로, Alembic 은 `abcinfo` 로,
지오메트리는 `hou.Geometry` 로. 임포트하기 전에 한 번 부르면 잘못된 파일을
씬에 들이는 왕복이 없어진다.

이미지 파일은 `houdini_mcp_render` 의 `image_info` 가 해상도·채널·컬러스페이스까지
읽는다. 여기서는 이미지라고 알려 주고 그쪽으로 보낸다.

FBX 는 두 갈래다. 씬 FBX(카메라·라이트·오브젝트 계층)는 `import_fbx` 가
`hou.hipFile.importFBX` 로 서브넷 하나에 들인다. 캐릭터 FBX(KineFX 스켈레톤·스킨·
애니메이션)는 `houdini_mcp_rig` 의 `import_character` 가 맡는다. File SOP 과
`hou.Geometry.loadFromFile` 은 FBX 를 **읽지 못한다**(22.0.368 실측: "Could not read
from the specified file") — 그래서 `import_geometry` 는 .fbx 를 거절하고 두 툴로
안내한다.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import _paths as paths

from ._common import (
    NATIVE_FORMATS,
    SCENE_SUFFIXES,
    USD_SUFFIXES,
    geometry_summary,
    require_comment,
    require_node,
    set_comment,
    suffix_of,
    truncate,
)

IMAGE_SUFFIXES = (
    ".exr", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".tga", ".hdr",
    ".rat", ".pic", ".psd", ".bmp", ".gif", ".dds",
)

HDA_SUFFIXES = (".hda", ".otl", ".hdanc", ".otlnc", ".hdalc", ".otllc")

# 확장자 -> 읽을 SOP 타입. 여기 없는 것은 File SOP 이 확장자를 보고 처리한다.
READER_SOPS = {
    ".abc": "alembic",
    ".usd": "usdimport",
    ".usda": "usdimport",
    ".usdc": "usdimport",
    ".usdz": "usdimport",
    ".gltf": "gltf",
    ".glb": "gltf",
}

# SOP 타입 -> 파일 경로 파라미터 이름.
READER_FILE_PARM = {
    "alembic": "fileName",
    "usdimport": "filepath1",
    "gltf": "gltffile",
    "file": "file",
}

READER_SETUP = {"gltf": {"importnodegeometryas": 1}}
"""리더별로 더 걸 파라미터. glTF SOP 은 기본이 packed 프림 하나라(실측: boombox.glb
가 1점 1프림) 펼친 지오메트리로 바꿔야 점·프림 요약이 뜻을 갖는다."""

FBX_ROUTES = (
    "For scene FBX (cameras, lights, object hierarchy) use import_fbx; for character FBX "
    "(skeleton, skin, animation) use import_character (rig package)."
)

MAX_LISTED = 40


# --------------------------------------------------------------------------
# probe_file
# --------------------------------------------------------------------------


def _classify(target: Path) -> str:
    suffix = suffix_of(target)
    if suffix in USD_SUFFIXES:
        return "usd"
    if suffix == ".abc":
        return "alembic"
    if suffix in SCENE_SUFFIXES:
        return "scene"
    if suffix in HDA_SUFFIXES:
        return "hda"
    if suffix in IMAGE_SUFFIXES:
        return "image"
    if suffix == ".fbx":
        return "fbx"
    if suffix in (".gltf", ".glb"):
        return "gltf"
    if suffix in NATIVE_FORMATS:
        return "geometry"
    return "unknown"


def _probe_usd(target: Path, detail: bool) -> dict[str, Any]:
    try:
        from pxr import Usd, UsdGeom
    except ImportError as exc:  # pragma: no cover - 번들에 항상 있다
        return {"opened": False, "error": f"pxr could not be imported: {exc}"}

    try:
        stage = Usd.Stage.Open(str(target))
    except Exception as exc:
        return {"opened": False, "error": f"The file does not open as USD: {str(exc).strip()[:400]}"}
    if stage is None:
        return {"opened": False, "error": "The file does not open as USD (stage is None)."}

    type_counts: dict[str, int] = {}
    paths: list[str] = []
    for prim in stage.Traverse():
        type_counts[str(prim.GetTypeName() or "(untyped)")] = (
            type_counts.get(str(prim.GetTypeName() or "(untyped)"), 0) + 1
        )
        paths.append(prim.GetPath().pathString)

    default_prim = stage.GetDefaultPrim()
    info: dict[str, Any] = {
        "opened": True,
        "prim_count": len(paths),
        "prim_types": dict(sorted(type_counts.items())),
        "up_axis": str(UsdGeom.GetStageUpAxis(stage)),
        "meters_per_unit": UsdGeom.GetStageMetersPerUnit(stage),
        "default_prim": default_prim.GetPath().pathString if default_prim else None,
        "start_time": stage.GetStartTimeCode(),
        "end_time": stage.GetEndTimeCode(),
        "sublayers": list(stage.GetRootLayer().subLayerPaths),
    }
    shown, total = truncate(paths, MAX_LISTED)
    info["prims"] = shown
    info["prims_truncated"] = max(0, total - len(shown))
    if detail:
        # 참조가 실제로 풀렸는지 본다. 깨진 참조는 프림이 조용히 비는 식으로
        # 드러나므로, 해석된 에셋 경로를 그대로 보여 준다.
        info["resolved_assets"] = [
            str(layer.realPath) for layer in stage.GetUsedLayers()[:MAX_LISTED]
        ]
    return info


def _probe_alembic(target: Path, detail: bool) -> dict[str, Any]:
    from .interchange import alembic_points, parse_abcinfo  # 규칙을 한 곳에만 둔다

    args = ["-o", "-b", str(target)]
    if detail:
        args = ["-o", "-b", "-g", "-f", str(target)]
    info = paths.run_hfs_tool("abcinfo", args)
    if not info.get("available"):
        return {"opened": False, "error": info.get("reason")}
    if not info.get("ok"):
        return {"opened": False, "error": f"abcinfo failed: {info.get('stderr', '')[:300]}"}
    parsed = parse_abcinfo(info.get("stdout", ""))
    result: dict[str, Any] = {"opened": True, **parsed}
    counted = alembic_points(target)
    if counted.get("read"):
        result["shapes"] = counted["shapes"]
        result["points"] = counted["points"]
    if detail:
        result["abcinfo"] = info.get("stdout", "")[:4000]
    return result


def _probe_geometry(target: Path) -> dict[str, Any]:
    geo = hou.Geometry()
    try:
        geo.loadFromFile(str(target))
    except hou.Error as exc:
        return {"opened": False, "error": f"Houdini could not read it: {str(exc)[:300]}"}
    summary = geometry_summary(geo)
    summary["opened"] = True
    summary["groups"] = {
        "point": [g.name() for g in geo.pointGroups()][:MAX_LISTED],
        "prim": [g.name() for g in geo.primGroups()][:MAX_LISTED],
    }
    return summary


def _probe_fbx(target: Path) -> dict[str, Any]:
    from .interchange import fbx_header

    header = fbx_header(target)
    return {
        "opened": False,
        **header,
        "note": (
            "Houdini's geometry readers (File SOP, loadFromFile) cannot read FBX, so only "
            f"the header was checked. {FBX_ROUTES}"
        ),
    }


def _probe_gltf(target: Path) -> dict[str, Any]:
    from .interchange import read_gltf

    info = read_gltf(target)
    if info.get("opened"):
        info["note"] = (
            "import_geometry brings it in as flattened geometry through the glTF SOP. For a "
            "KineFX character (skins > 0) use the rig package tools."
        )
    return info


def _probe_hda(target: Path) -> dict[str, Any]:
    try:
        definitions = hou.hda.definitionsInFile(str(target))
    except hou.OperationFailed as exc:
        return {"opened": False, "error": f"Could not read it as an HDA: {str(exc)[:300]}"}
    return {
        "opened": True,
        "definition_count": len(definitions),
        "definitions": [
            {
                "type": d.nodeTypeName(),
                "category": d.nodeTypeCategory().name(),
                "library": d.libraryFilePath(),
            }
            for d in definitions[:MAX_LISTED]
        ],
        "note": "Internal structure and parameters of an HDA are handled by the hda package tools.",
    }


@tool()
def probe_file(file_path: str, detail: bool = False) -> dict[str, Any]:
    """**Actually open** a file and report what is in it.

    Never guesses from the extension; each format is read with its proper reader.

    - USD: opens the stage with `pxr` and reports prim count and types, up axis, default
      prim, time range and sublayers
    - Alembic: object hierarchy and types via `$HFS/bin/abcinfo` (the bundle has no Python binding)
    - Geometry (.bgeo/.geo/.obj/.ply/.stl/.vdb etc.): read with `hou.Geometry` for points,
      prims, attributes and groups
    - glTF (.gltf/.glb): reads the JSON for mesh, node, material, animation and skin counts
    - FBX: header only (binary/ASCII, version), because Houdini's geometry readers cannot
      read FBX. Scene FBX goes to import_fbx, character FBX to import_character (rig package)
    - HDA: the list of definitions inside
    - Images: only the kind is reported here; resolution, channels and color space are read
      by `image_info` (render package)
    - Scene (.hip): not opened, size only; use import_scene to see the content

    For a path containing $F4 or <UDIM> it counts how many files really exist and opens the
    first one.

    Calling this before an import avoids the round trip of importing an empty or wrong file
    into the scene.

    Args:
        file_path: Path of the file to inspect. Houdini variables such as $HIP are allowed.
        detail: True looks deeper (resolved layer list for USD; attributes and face sets for
            Alembic). Slower.
    """
    raw = file_path
    files, is_sequence = paths.resolve_files(raw)
    result: dict[str, Any] = {
        "requested": raw,
        "resolved": paths.to_path(raw).as_posix(),
        "sequence": is_sequence,
    }
    if is_sequence:
        shown, total = truncate((str(f) for f in files), MAX_LISTED)
        result["file_count"] = total
        result["files"] = shown

    if not files:
        result["exists"] = False
        result["error"] = (
            f"No such file: {result['resolved']}. "
            f"Check the paths the scene references with list_dependencies, or check "
            f"that the Houdini variables in the path ($HIP, $JOB) resolve correctly."
        )
        return result

    target = files[0]
    kind = _classify(target)
    result.update({"exists": True, "kind": kind, "suffix": suffix_of(target), **paths.file_stat(target)})
    if is_sequence:
        result["probed"] = target.as_posix()

    if kind == "usd":
        result["content"] = _probe_usd(target, detail)
    elif kind == "alembic":
        result["content"] = _probe_alembic(target, detail)
    elif kind == "geometry":
        result["content"] = _probe_geometry(target)
    elif kind == "fbx":
        result["content"] = _probe_fbx(target)
    elif kind == "gltf":
        result["content"] = _probe_gltf(target)
    elif kind == "hda":
        result["content"] = _probe_hda(target)
    elif kind == "image":
        result["content"] = {
            "opened": False,
            "note": (
                "Image content is read by image_info (render package). "
                "Call it for resolution, channels, bit depth and color space."
            ),
        }
    elif kind == "scene":
        result["content"] = {
            "opened": False,
            "note": (
                "A scene file has to be opened to know its content. To merge it into the "
                "current scene use import_scene; to open it whole use load_scene."
            ),
        }
    else:
        result["content"] = {
            "opened": False,
            "note": (
                f"{suffix_of(target)!r} is not a format this tool knows. "
                f"Only size and modification time were checked."
            ),
        }
    return result


# --------------------------------------------------------------------------
# import_geometry
# --------------------------------------------------------------------------


@tool()
@undoable("Import geometry file")
def import_geometry(
    parent: str,
    file_path: str,
    comment: str,
    name: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Import a geometry file from disk as a SOP (file -> SOP) and cook it to report what came in.

    Not to be confused with the opposite direction: bringing a SOP in the scene onto a USD
    stage (SOP -> stage) is `import_sop` (lop package). This tool only reads files.

    Picks the reader by extension: `.abc` uses the Alembic SOP, `.usd` the USD Import SOP,
    `.gltf`/`.glb` the glTF SOP (flattened geometry), anything else the File SOP.

    `.fbx` is rejected because the File SOP cannot read FBX (verified). Use import_fbx for
    scene FBX and import_character (rig package) for character FBX.

    After creating the node it cooks it and returns points, prims and attributes, so an
    empty file or a wrong path shows up immediately.

    If parent is an object network such as /obj, a geometry container is created first. If
    it is a SOP network, the node is created directly inside it.

    Name the node after its role, e.g. `scanned_wall_cache`, not `file1`.

    Args:
        parent: Path of the network to create the node in, e.g. /obj or /obj/castle.
        file_path: Path of the file to read. Houdini variables such as $HIP are allowed.
        comment: Why this node exists, in English; read by whoever opens the scene.
        name: Node name. Default: chosen by Houdini. Pick a name that shows the role.
        display: When adding to an existing SOP network, True moves the display and render
            flags to the reader. Default False. When parent is /obj and a new geo is created,
            it is always displayed.
    """
    require_comment(comment)
    parent_node = require_node(parent)

    files, is_sequence = paths.resolve_files(file_path)
    if not files and not is_sequence:
        raise ValueError(
            f"No such file: {paths.to_path(file_path).as_posix()}. "
            f"Check with probe_file that the path resolves correctly."
        )

    suffix = suffix_of(files[0] if files else paths.to_path(file_path))
    if suffix == ".fbx":
        raise ValueError(
            f"import_geometry cannot read .fbx: the File SOP cannot read FBX and would "
            f"silently lose skeleton and hierarchy. {FBX_ROUTES}"
        )
    sop_type = READER_SOPS.get(suffix, "file")

    category = parent_node.childTypeCategory()
    container = None
    if category == hou.objNodeTypeCategory():
        container = parent_node.createNode("geo", node_name=name)
        set_comment(container, comment)
        host = container
    elif category == hou.sopNodeTypeCategory():
        host = parent_node
    else:
        raise ValueError(
            f"Cannot create a SOP inside {parent} "
            f"(child category: {category.name() if category else 'none'}). "
            f"Pass /obj or a geometry object (e.g. /obj/castle)."
        )

    try:
        reader = host.createNode(sop_type, node_name=None if container else name)
    except hou.OperationFailed as exc:
        if container is not None:
            container.destroy()
        raise ValueError(
            f"Could not create a {sop_type!r} node in {host.path()}: {exc}"
        ) from exc

    reader.parm(READER_FILE_PARM[sop_type]).set(paths.to_parm(file_path))
    for parm_name, value in READER_SETUP.get(sop_type, {}).items():
        reader.parm(parm_name).set(value)
    set_comment(reader, comment)
    # 새로 만든 geo 안에는 보던 노드가 없으니 늘 표시한다. 기존 SOP 네트워크에 넣을 때는
    # display=True 일 때만 옮긴다 - 사용자가 걸어 둔 표시 노드를 빼앗지 않는다.
    if display or container is not None:
        reader.setDisplayFlag(True)
        reader.setRenderFlag(True)
    try:
        reader.moveToGoodPosition()
    except hou.Error:
        # 배치는 결과에 영향이 없다. 실패해도 툴을 실패시키지 않는다.
        pass

    result: dict[str, Any] = {
        "path": reader.path(),
        "name": reader.name(),
        "type": reader.type().name(),
        "comment": reader.comment(),
        "container": container.path() if container is not None else None,
        "file": file_path,
        "resolved": files[0].as_posix() if files else None,
        "sequence": is_sequence,
        "file_count": len(files) if is_sequence else None,
    }

    try:
        reader.cook(force=True)
    except hou.Error as exc:
        result["cooked"] = False
        result["errors"] = list(reader.errors()) or [str(exc)]
        return result

    geo = reader.geometry()
    result["cooked"] = True
    result["errors"] = list(reader.errors())
    result["warnings"] = list(reader.warnings())
    if geo is not None:
        result["geometry"] = geometry_summary(geo)
        if geo.pointCount() == 0 and geo.primCount() == 0:
            result["note"] = (
                "The file was read but the geometry is empty. Check what the file "
                "contains with probe_file."
            )
    return result


# --------------------------------------------------------------------------
# import_fbx
# --------------------------------------------------------------------------

FBX_SUMMARY_TYPES = {
    "geo": "geometry", "cam": "cameras", "hlight": "lights", "envlight": "lights",
    "light": "lights", "null": "nulls", "bone": "bones", "subnet": "subnets",
}


def _fbx_node_name(target: Path, name: str | None) -> str:
    """importFBX 는 서브넷 이름을 전체 경로로 짓는다(`C__Users_..._tri_fbx`). 줄인다."""
    if name:
        return name
    stem = re.sub(r"[^A-Za-z0-9_]", "_", target.stem).strip("_") or "scene"
    if stem[0].isdigit():
        stem = f"fbx_{stem}"
    return f"{stem}_fbx"


def _summarize_fbx_nodes(roots: list[hou.Node]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    listed: list[dict[str, Any]] = []
    points = 0
    for root in roots:
        for node in (root, *root.allSubChildren()):
            if not isinstance(node, hou.ObjNode):
                continue
            type_name = node.type().name().split("::")[0]
            key = FBX_SUMMARY_TYPES.get(type_name, type_name)
            counts[key] = counts.get(key, 0) + 1
            entry: dict[str, Any] = {"path": node.path(), "type": node.type().name()}
            if type_name == "geo":
                display = node.displayNode()
                geo = display.geometry() if display is not None else None
                if geo is not None:
                    entry["points"] = geo.pointCount()
                    entry["prims"] = geo.primCount()
                    points += geo.pointCount()
            if len(listed) < MAX_LISTED:
                listed.append(entry)
    return {"counts": dict(sorted(counts.items())), "nodes": listed, "total_points": points}


@tool()
@undoable("Import FBX scene")
def import_fbx(
    file_path: str,
    comment: str,
    as_subnet: bool = True,
    name: str | None = None,
    import_animation: bool = True,
    import_materials: bool = True,
    convert_units: bool = False,
) -> dict[str, Any]:
    """Import a scene FBX (cameras, lights, object hierarchy, animation) into /obj and count what came in.

    Uses `hou.hipFile.importFBX` (same as File > Import > FBX). By default everything goes
    into one subnet so it does not mix with the current scene. Imported objects are counted
    by kind (geometry, cameras, lights, nulls, bones), and geometry objects come with point
    and prim counts.

    Character FBX (KineFX skeleton, skin, animation clips) does not go through here but
    through import_character (rig package). Importing it with this tool yields old-style
    bone objects that do not connect to KineFX tools; if the result shows bones, a hint
    points to that tool.

    The File SOP and import_geometry cannot read FBX (verified).

    Args:
        file_path: Path of the .fbx to import. Houdini variables such as $HIP are allowed.
        comment: Comment for the imported subnet (or top-level nodes), in English,
            e.g. "Layout cameras and lights from the client FBX".
        as_subnet: True (default) puts everything in one subnet under /obj. False unpacks
            straight into /obj; Houdini renames on name clashes.
        name: Subnet name. Default: derived from the file name (e.g. layout_fbx). Pick a
            name that shows the role.
        import_animation: False imports without animation.
        import_materials: False skips materials.
        convert_units: True converts FBX units (usually cm) to Houdini units. Turn it on if
            the import turns out 100x too large.
    """
    require_comment(comment)
    target = paths.to_path(file_path)
    if not target.is_file():
        raise ValueError(
            f"No such file: {target.as_posix()}. Check with probe_file that the path "
            f"resolves."
        )
    if suffix_of(target) != ".fbx":
        raise ValueError(
            f"{target.name} is not an .fbx file. Use import_geometry for geometry files and "
            f"import_scene for .hip files."
        )
    obj = hou.node("/obj")
    before = {child.path() for child in obj.children()}
    census_before = _network_census()
    try:
        subnet, messages = hou.hipFile.importFBX(
            str(target),
            suppress_save_prompt=True,
            merge_into_scene=True,
            import_animation=import_animation,
            import_materials=import_materials,
            convert_units=convert_units,
            import_into_object_subnet=as_subnet,
        )
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not import {target.name}: {str(exc)[:300]} Check the FBX header with "
            f"probe_file."
        ) from exc

    if as_subnet and subnet is not None:
        subnet.setName(_fbx_node_name(target, name), unique_name=True)
        roots = [subnet]
    else:
        roots = [child for child in obj.children() if child.path() not in before]
    for root in roots:
        set_comment(root, comment)

    summary = _summarize_fbx_nodes(roots)
    census_after = _network_census()
    result: dict[str, Any] = {
        "file": target.as_posix(),
        "subnet": roots[0].path() if as_subnet and roots else None,
        "comment": comment.strip(),
        "roots": [root.path() for root in roots][:MAX_LISTED],
        **summary,
        "added": {
            network: census_after[network] - census_before.get(network, 0)
            for network in census_after
            if census_after[network] != census_before.get(network, 0)
        },
        "messages": (messages or "").strip()[:1500] or None,
    }
    if summary["counts"].get("bones"):
        result["hint"] = (
            "Bone objects were imported. For a character rig, importing it as a KineFX "
            "skeleton and skin with import_character (rig package) connects to the later tools."
        )
    if not roots:
        result["note"] = "No objects came in from the FBX. Check the file with probe_file."
    return result


# --------------------------------------------------------------------------
# import_scene
# --------------------------------------------------------------------------


@tool()
@undoable("Merge scene file")
def import_scene(
    file_path: str,
    node_pattern: str = "*",
    overwrite_on_conflict: bool = False,
) -> dict[str, Any]:
    """Merge nodes from another .hip into the current scene and count what came in.

    `load_scene` **discards** the current scene and opens the file. This tool keeps the
    current scene and only brings nodes in, for assembling assets into one scene.

    Name clashes are never overwritten silently: overwrite_on_conflict must be turned on to
    overwrite; otherwise Houdini renames the incoming nodes.

    Node counts before and after merging show what actually grew.

    Args:
        file_path: Path of the .hip / .hipnc / .hiplc to merge.
        node_pattern: Only nodes matching this pattern are brought in. Default: all.
        overwrite_on_conflict: Overwrite nodes with the same path. Hard to undo, so it must
            be requested explicitly.
    """
    # hou.hipFile 은 `$HIP` 원문을 받지 않는다(실측).
    target = paths.to_path(file_path)
    if not target.is_file():
        raise ValueError(
            f"No such file: {target}. Check the path and extension (.hip/.hipnc/.hiplc)."
        )

    before = _network_census()
    warnings: str | None = None
    try:
        hou.hipFile.merge(
            str(target),
            node_pattern=node_pattern,
            overwrite_on_conflict=overwrite_on_conflict,
        )
    except hou.LoadWarning as warning:
        # 경고는 치명적이지 않다. 대개 없는 에셋 참조다. 그대로 알려 주고 계속한다.
        warnings = str(warning)[:1500]
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not merge {target}: {str(exc)[:300]} "
            f"Check first with probe_file that the file can be read."
        ) from exc

    after = _network_census()
    added = {
        network: after[network] - before.get(network, 0)
        for network in after
        if after[network] != before.get(network, 0)
    }
    return {
        "file": target.as_posix(),
        "node_pattern": node_pattern,
        "added": added,
        "total_added": sum(added.values()),
        "warnings": warnings,
        "has_unsaved_changes": hou.hipFile.hasUnsavedChanges(),
    }


def _network_census() -> dict[str, int]:
    """주요 네트워크의 직계 자식 수. 합치기 전후를 비교하는 데 쓴다."""
    census: dict[str, int] = {}
    for path in ("/obj", "/out", "/mat", "/stage", "/ch", "/shop", "/tasks"):
        node = hou.node(path)
        if node is not None:
            census[path] = len(node.children())
    return census
