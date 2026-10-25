"""Inspect and validate materials (list_materials, material_info, validate_material).

`validate_material` is the core of this pack. Existing implementations only create and wire shaders
and do not know whether they are valid. Here, with the MaterialX 1.39.5 bundled with Houdini,
**a document is actually built and the library validates it.** Type-mismatched connections,
missing definitions and wrong values are caught by MaterialX.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool

from . import paths

from .common import (
    MTLX_RENDER_MASK,
    SUBNET_PLUMBING,
    input_connections,
    lop_stage,
    material_kind,
    node_summary,
    require_material,
    require_node,
    shader_children,
    terminal_shader,
)

MAX_MATERIALS = 200
"""Upper limit on the number of materials returned at once. If exceeded, cut off and tell how many there are."""


# ---- listing ------------------------------------------------------------


def _vop_materials(root: hou.Node, limit: int) -> tuple[list[hou.VopNode], int]:
    """Collect the material nodes under root. Identified by the material flag."""
    found: list[hou.VopNode] = []
    total = 0
    for node in root.allSubChildren(top_down=True, recurse_in_locked_nodes=False):
        if isinstance(node, hou.VopNode) and node.isMaterialFlagSet():
            total += 1
            if len(found) < limit:
                found.append(node)
    return found, total


def _usd_materials(lop_path: str, limit: int) -> list[dict[str, Any]]:
    """Read UsdShade.Material prims from a LOP stage.

    Reads from the fully composed stage, not node parameters, so materials that came in by reference or
    sublayer are visible too.
    """
    from pxr import UsdShade

    stage = lop_stage(lop_path)
    entries: list[dict[str, Any]] = []
    for prim in stage.Traverse():
        if not prim.IsA(UsdShade.Material):
            continue
        material = UsdShade.Material(prim)
        surfaces = {}
        for context in ("mtlx", "karma", ""):
            source = material.ComputeSurfaceSource(context) if context else material.ComputeSurfaceSource()
            shader = source[0] if source else None
            if shader:
                surfaces[context or "universal"] = str(shader.GetPath())
        entries.append(
            {
                "prim": str(prim.GetPath()),
                "kind": prim.GetTypeName(),
                "surface_sources": surfaces,
                "shaders": [
                    str(child.GetPath())
                    for child in prim.GetChildren()
                    if child.IsA(UsdShade.Shader)
                ],
            }
        )
        if len(entries) >= limit:
            break
    return entries


@tool()
def list_materials(
    root: str = "/", lop: str = "", max_results: int = 100
) -> dict[str, Any]:
    """List the materials in the scene, with comment and kind.

    VOP materials are found by their material flag, not by node name or location,
    so those outside /mat are included.

    If lop is given, reads UsdShade.Material prims from the composed stage of that
    LOP node instead, which also shows materials brought in by references or sublayers.

    Args:
        root: Where to start searching. Default is the whole scene. e.g. /mat, /obj/castle.
        lop: LOP node path; if given, USD materials are read from it instead.
            e.g. /stage/assign_wood.
        max_results: Maximum number of results to return.
    """
    if lop:
        materials = _usd_materials(lop, min(max_results, MAX_MATERIALS))
        return {"source": "usd", "lop": lop, "count": len(materials), "materials": materials}

    root_node = require_node(root)
    limit = min(max_results, MAX_MATERIALS)
    nodes, total = _vop_materials(root_node, limit)
    materials = []
    for node in nodes:
        entry = node_summary(node)
        entry["kind"] = material_kind(node)
        entry["shader_count"] = len(shader_children(node))
        materials.append(entry)

    result: dict[str, Any] = {
        "source": "vop",
        "root": root_node.path(),
        "count": len(materials),
        "materials": materials,
    }
    if total > len(materials):
        result["total"] = total
        result["truncated"] = True
        result["hint"] = "Narrow root or raise max_results."
    return result


# ---- details ------------------------------------------------------------


def _texture_parms(material: hou.VopNode) -> list[dict[str, Any]]:
    """Image file parameters inside a material and their values. Including whether they exist."""
    entries: list[dict[str, Any]] = []
    nodes = [material, *material.allSubChildren(recurse_in_locked_nodes=False)]
    for node in nodes:
        for parm in node.parms():
            template = parm.parmTemplate()
            if not isinstance(template, hou.StringParmTemplate):
                continue
            if template.stringType() != hou.stringParmType.FileReference:
                continue
            if template.fileType() != hou.fileType.Image:
                continue
            raw = parm.unexpandedString()
            if not raw:
                continue
            entries.append(
                {
                    "node": node.path(),
                    "parm": parm.name(),
                    "raw": raw,
                    "resolved": paths.to_path(parm.eval()).as_posix(),
                }
            )
    return entries


def _assignment_users(material_path: str) -> list[dict[str, Any]]:
    """Nodes that assign this material. Finds the actual references by parameter values."""
    users: list[dict[str, Any]] = []
    candidates = (
        (hou.sopNodeTypeCategory(), "material"),
        (hou.lopNodeTypeCategory(), "assignmaterial"),
        (hou.objNodeTypeCategory(), "geo"),
    )
    name = material_path.rsplit("/", 1)[-1]
    for category, type_name in candidates:
        node_type = hou.nodeType(category, type_name)
        if node_type is None:
            continue
        for node in node_type.instances():
            for parm in node.parms():
                if not isinstance(parm.parmTemplate(), hou.StringParmTemplate):
                    continue
                value = parm.eval()
                if not value:
                    continue
                if value == material_path or value.rsplit("/", 1)[-1] == name:
                    users.append(
                        {
                            "node": node.path(),
                            "type": node.type().name(),
                            "parm": parm.name(),
                            "value": value,
                            "comment": node.comment(),
                        }
                    )
    return users


@tool()
def material_info(path: str) -> dict[str, Any]:
    """Show everything about one material: shaders, connections, textures and the nodes that assign it.

    Returns it all in one call. Connections use port names (from_output/to_input).
    For a light look at the graph shape use base `network_graph(path)`; for the
    input names and types of a single shader node use the ports of base `node_info`.

    Args:
        path: Material node path, e.g. /mat/wall_stone.
    """
    material = require_material(path)
    outputs = []
    for name in material.outputNames():
        shader = terminal_shader(material, name)
        outputs.append(
            {
                "output": name,
                "shader": shader.path() if shader is not None else None,
                "shader_type": shader.type().name() if shader is not None else None,
            }
        )

    children = shader_children(material)
    connections = [
        connection for child in material.children() for connection in input_connections(child)
    ]

    return {
        "path": material.path(),
        "name": material.name(),
        "type": material.type().name(),
        "kind": material_kind(material),
        "comment": material.comment(),
        "outputs": outputs,
        "shaders": [node_summary(child) for child in children],
        "connections": connections,
        "textures": _texture_parms(material),
        "assigned_by": _assignment_users(material.path()),
        "errors": list(material.errors()),
        "warnings": list(material.warnings()),
    }


# ---- validation ------------------------------------------------------------


def _non_materialx_nodes(material: hou.VopNode) -> list[dict[str, str]]:
    """Nodes that make it impossible to export to MaterialX."""
    offenders = []
    for child in material.children():
        if child.type().name() in SUBNET_PLUMBING:
            continue
        if child.isSubNetwork():
            offenders.extend(_non_materialx_nodes(child))
            continue
        if child.renderMask() != MTLX_RENDER_MASK:
            offenders.append(
                {
                    "path": child.path(),
                    "type": child.type().name(),
                    "render_mask": child.renderMask(),
                }
            )
    return offenders


def _materialx_check(material: hou.VopNode) -> dict[str, Any]:
    """Have the MaterialX library validate the graph.

    Exports the VOP graph as a MaterialX document and calls doc.validate(). Type
    mismatches and broken definitions are caught by the library, not by us.
    """
    import MaterialX as mx
    import vop2mtlx

    offenders = _non_materialx_nodes(material)
    if offenders:
        return {
            "exportable": False,
            "non_materialx_nodes": offenders,
            "reason": (
                "Non-MaterialX nodes are mixed in, so it cannot be exported as a "
                "document. The Karma Material Builder (kma_material_properties) is "
                "the typical cause. For MaterialX compatibility, create the material "
                "with kind='materialx'."
            ),
        }

    # Export to a temporary file and read it back to validate. Written only to scratch and deleted.
    with tempfile.TemporaryDirectory(prefix="houdini_mcp_mat_") as tmp:
        target = Path(tmp) / f"{material.name()}.mtlx"
        vop2mtlx.saveShaderNetwork(str(target), material)
        if not target.exists():
            return {
                "exportable": False,
                "reason": (
                    "Could not create the MaterialX document. The graph may contain "
                    "non-MaterialX nodes or have an unconnected output."
                ),
            }
        doc = mx.createDocument()
        mx.readFromXmlFile(doc, str(target))
        valid, message = doc.validate()
        return {
            "exportable": True,
            "materialx_valid": bool(valid),
            "materialx_message": message or "",
            "document_nodes": len(doc.getNodes()),
            "nodegraphs": [graph.getName() for graph in doc.getNodeGraphs()],
        }


@tool()
def validate_material(path: str) -> dict[str, Any]:
    """Validate that a material is actually valid; the MaterialX library decides.

    Checks:

    - every output (surface, displacement) has a shader attached
    - it can be exported as a MaterialX document, and if not, which nodes prevent it
    - MaterialX considers the document valid (type and definition checks)
    - referenced texture files exist
    - nodes have no errors or warnings

    Args:
        path: Material node path, e.g. /mat/wall_stone.
    """
    material = require_material(path)

    outputs = []
    for name in material.outputNames():
        shader = terminal_shader(material, name)
        outputs.append({"output": name, "connected": shader is not None})

    missing_textures = []
    for entry in _texture_parms(material):
        resolved = Path(entry["resolved"])
        # A path containing a sequence / UDIM token does not exist as such. Only check with a glob
        # that at least one tile exists (per-tile info is image_info of the render pack).
        if paths.has_sequence_token(entry["raw"]):
            tiles, _ = paths.resolve_files(entry["raw"], limit=1)
            if not tiles:
                missing_textures.append({**entry, "exists": False, "sequence": True})
            continue
        if not resolved.is_file():
            missing_textures.append({**entry, "exists": False})

    problems: list[str] = []
    for entry in outputs:
        if not entry["connected"]:
            problems.append(
                f"Output {entry['output']} has no shader attached."
            )
    for entry in missing_textures:
        problems.append(
            f"Texture file not found: {entry['raw']} ({entry['node']}/{entry['parm']})"
        )

    check = _materialx_check(material)
    if check.get("exportable") and not check.get("materialx_valid", True):
        problems.append(f"MaterialX validation failed: {check.get('materialx_message')}")

    errors = list(material.errors())
    warnings = list(material.warnings())
    problems.extend(errors)

    return {
        "path": material.path(),
        "kind": material_kind(material),
        "comment": material.comment(),
        "valid": not problems,
        "problems": problems,
        "outputs": outputs,
        "missing_textures": missing_textures,
        "materialx": check,
        "errors": errors,
        "warnings": warnings,
    }
