"""Save materials to MaterialX (.mtlx) documents and load them back (save_material, list_material_presets, load_material).

Does not use its own JSON format. A preset saved in a custom format can be read by nobody
outside this MCP server. Saved as MaterialX, it is read as is by Blender, Maya, USD,
and every renderer that reads MaterialX.

Export uses the vop2mtlx that Houdini has (the same path as the shelf's "Save MaterialX").
Import does not exist in Houdini, so it was built here - the nodes of the MaterialX document
are stood up as the corresponding mtlx VOP nodes, and values and connections are restored.

No tool that deletes files is made. It cannot be undone, and there is no reason to expose it as an MCP tool.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import paths

from .common import (
    KIND_MATERIALX,
    build_material,
    material_kind,
    require_comment,
    require_material,
    set_comment,
    vop_container,
)

MTLX_SUFFIX = ".mtlx"

OUTPUT_FOR_TYPE = {
    "surfaceshader": "surface",
    "displacementshader": "displacement",
}
"""MaterialX output type to the output connector name of the material builder."""

SIGNATURE_FOR_MTLX_TYPE = {
    "float": "default",
    "integer": "default",
    "boolean": "default",
    "filename": "default",
    "string": "default",
}
"""MaterialX type to the signature parameter value of a VOP node.

The signature menu of mtlx VOP nodes calls float "default". And the default signature of a newly
created mtlximage is color3 (confirmed by measurement) - left as is it would plug a color into a float
input, so it must be set back to the type in the document."""


def _materialx():
    try:
        import MaterialX as mx
    except Exception as exc:  # noqa: BLE001 - when the bundle is broken
        raise RuntimeError(
            f"Could not import MaterialX. Check that the Houdini installation is intact. ({exc})"
        ) from exc
    return mx


def _vop2mtlx():
    try:
        import vop2mtlx
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError(
            f"Could not import vop2mtlx. Check that the Houdini installation is intact. ({exc})"
        ) from exc
    return vop2mtlx


def _target_file(file: str) -> Path:
    paths.require_resolved(file)
    path = paths.to_path(file)
    if path.suffix.lower() != MTLX_SUFFIX:
        path = path.with_suffix(MTLX_SUFFIX)
    return path


@tool(writes=True)
def save_material(material: str, file: str) -> dict[str, Any]:
    """Save a material as a MaterialX document (.mtlx), then reread and validate the saved file.

    Does not stop at saving: the written file is read back with the MaterialX
    library to check it is valid, and the number of nodes in the document is returned.

    Only MaterialX-family materials can be exported. The Karma Material Builder
    cannot, because of kma_material_properties; in that case the error names the
    blocking nodes.

    Writes directly with vop2mtlx.saveShaderNetwork (same as the shelf "Save
    MaterialX"), since no ROP writes .mtlx.

    Args:
        material: Material node path, e.g. /mat/wall_stone.
        file: Path to save to. .mtlx is appended if there is no extension.
            e.g. $HIP/materials/wall_stone.mtlx.
    """
    mx = _materialx()
    vop2mtlx = _vop2mtlx()

    node = require_material(material)
    if not vop2mtlx.canSaveMaterialX(node):
        offenders = [
            child.path()
            for child in node.children()
            if child.renderMask() not in ("mtlx", "")
        ]
        raise ValueError(
            f"{material} cannot be exported as MaterialX: non-MaterialX nodes are "
            f"mixed in{': ' + ', '.join(offenders) if offenders else ''}. "
            f"Only materials created with kind='materialx' can be exported. "
            f"validate_material shows what is blocking it."
        )

    path = _target_file(file)
    path.parent.mkdir(parents=True, exist_ok=True)
    vop2mtlx.saveShaderNetwork(str(path), node)
    if not path.is_file():
        raise ValueError(
            f"Could not write the MaterialX document: {path}. "
            f"Check with validate_material that the graph outputs are connected."
        )

    document = mx.createDocument()
    mx.readFromXmlFile(document, str(path))
    valid, message = document.validate()
    graphs = document.getNodeGraphs()

    return {
        "material": node.path(),
        "kind": material_kind(node),
        "file": path.as_posix(),
        "size_bytes": path.stat().st_size,
        "materialx_valid": bool(valid),
        "materialx_message": message or "",
        "nodegraphs": [graph.getName() for graph in graphs],
        "node_count": sum(len(graph.getNodes()) for graph in graphs),
        "outputs": [
            {"name": output.getName(), "type": output.getType()}
            for graph in graphs
            for output in graph.getOutputs()
        ],
    }


@tool()
def list_material_presets(directory: str = "$HIP/materials") -> dict[str, Any]:
    """List the MaterialX (.mtlx) documents in a directory, including what each contains.

    These are not node-type parameter presets (Houdini's Save Preset); base
    `list_node_presets` covers those. Use this tool to choose a material file saved
    with save_material before restoring it with load_material.

    Returns more than file names: each document is opened to read its nodegraph
    names, node count and outputs, and to validate it.

    Args:
        directory: Directory to scan, e.g. $HIP/materials.
    """
    mx = _materialx()
    root = paths.to_path(directory)
    if not root.is_dir():
        return {
            "directory": root.as_posix(),
            "count": 0,
            "presets": [],
            "hint": (
                f"Directory not found: {root.as_posix()}. "
                f"It is created when you save with save_material."
            ),
        }

    presets = []
    for path in sorted(root.glob(f"*{MTLX_SUFFIX}")):
        entry: dict[str, Any] = {"file": path.as_posix(), "size_bytes": path.stat().st_size}
        try:
            document = mx.createDocument()
            mx.readFromXmlFile(document, str(path))
            valid, message = document.validate()
            graphs = document.getNodeGraphs()
            entry.update(
                {
                    "materialx_valid": bool(valid),
                    "materialx_message": message or "",
                    "nodegraphs": [graph.getName() for graph in graphs],
                    "node_count": sum(len(graph.getNodes()) for graph in graphs),
                }
            )
        except Exception as exc:  # noqa: BLE001 - one broken document must not block the list
            entry["error"] = str(exc)
        presets.append(entry)

    return {"directory": root.as_posix(), "count": len(presets), "presets": presets}


# ---- importing -----------------------------------------------------


def _vop_type_for(category: str) -> str | None:
    """VOP node type name corresponding to a MaterialX category."""
    for candidate in (f"mtlx{category}", category):
        if hou.nodeType(hou.vopNodeTypeCategory(), candidate) is not None:
            return candidate
    return None


def _python_value(value: Any) -> Any:
    """MaterialX value in a form that can be put into a Houdini parameter."""
    if isinstance(value, (str, bool, int, float)):
        return value
    try:
        return tuple(value)
    except TypeError:
        return str(value)


def _parm_names(node: hou.VopNode, name: str) -> list[str]:
    """Parameter names that an input name can correspond to.

    Nodes with a signature get parameter names expanded like default_color3.
    """
    candidates = [name]
    signature = node.parm("signature")
    if signature is not None:
        value = signature.eval()
        if value and value != "default":
            candidates.append(f"{name}_{value}")
    return candidates


def _set_input_value(node: hou.VopNode, name: str, value: Any) -> str | None:
    """Set an input value on a parameter. If it cannot be set, return the reason."""
    converted = _python_value(value)
    for candidate in _parm_names(node, name):
        if isinstance(converted, tuple):
            parm_tuple = node.parmTuple(candidate)
            if parm_tuple is not None and len(parm_tuple) == len(converted):
                parm_tuple.set(converted)
                return None
            continue

        parm = node.parm(candidate)
        if parm is not None:
            parm.set(converted)
            return None
        parm_tuple = node.parmTuple(candidate)
        if parm_tuple is not None and len(parm_tuple) == 1:
            parm_tuple.set((converted,))
            return None
    return f"{node.name()}.{name}: no matching parameter found."


def _connector_for(material: hou.VopNode, output_name: str) -> hou.VopNode | None:
    for child in material.children():
        if child.type().name() != "subnetconnector":
            continue
        parm = child.parm("parmname")
        if parm is not None and parm.eval() == output_name:
            return child
    return None


def _rebuild(material: hou.VopNode, graph) -> dict[str, Any]:
    """Stand up a MaterialX node graph as VOP nodes."""
    warnings: list[str] = []
    created: dict[str, hou.VopNode] = {}

    # 1) Create all nodes first. Connections come after.
    for mx_node in graph.getNodes():
        category = mx_node.getCategory()
        vop_type = _vop_type_for(category)
        if vop_type is None:
            warnings.append(
                f"MaterialX node {mx_node.getName()!r} (category {category!r}) has "
                f"no matching VOP node type and was skipped."
            )
            continue
        node = material.createNode(vop_type, node_name=mx_node.getName())
        created[mx_node.getName()] = node

        # Decide the signature first. The parameter names hang off the signature
        # (like default_color3r), so it must come before the values.
        signature = node.parm("signature")
        if signature is not None:
            mtlx_type = mx_node.getType()
            wanted = SIGNATURE_FOR_MTLX_TYPE.get(mtlx_type, mtlx_type)
            if wanted in signature.menuItems():
                signature.set(wanted)

    # 2) Values and connections.
    for mx_node in graph.getNodes():
        node = created.get(mx_node.getName())
        if node is None:
            continue
        for mx_input in mx_node.getInputs():
            name = mx_input.getName()
            source_name = mx_input.getNodeName()
            if source_name:
                source = created.get(source_name)
                if source is None:
                    warnings.append(
                        f"Input node {source_name!r} of {mx_node.getName()}.{name} was "
                        f"not created, so the connection was skipped."
                    )
                    continue
                output = mx_input.getOutputString() or "out"
                if output not in source.outputNames():
                    output = source.outputNames()[0]
                node.setNamedInput(name, source, output)
                continue

            value = mx_input.getValue()
            if value is None:
                continue
            problem = _set_input_value(node, name, value)
            if problem:
                warnings.append(problem)

    # 3) Connect the graph outputs to the material's output connectors.
    outputs = []
    for mx_output in graph.getOutputs():
        source = created.get(mx_output.getNodeName())
        connector_name = OUTPUT_FOR_TYPE.get(mx_output.getType())
        connector = (
            _connector_for(material, connector_name) if connector_name else None
        )
        if source is None or connector is None:
            warnings.append(
                f"Could not connect output {mx_output.getName()!r} "
                f"(type {mx_output.getType()!r}) to a material output."
            )
            continue
        connector.setInput(0, source)
        outputs.append({"output": connector_name, "shader": source.path()})

    return {"created": created, "warnings": warnings, "outputs": outputs}


@tool()
@undoable("Load material preset")
def load_material(
    file: str, parent: str, name: str, comment: str, nodegraph: str = ""
) -> dict[str, Any]:
    """Read a MaterialX document and build it as a material. The inverse of save_material.

    Houdini has no built-in way to turn a MaterialX document back into a VOP graph
    (vop2mtlx only exports; mtlx2hda makes node definitions into an HDA), so this
    builds the document's nodes as the matching mtlx VOP nodes and restores values
    and connections.

    Nodes with no matching VOP node type are skipped and listed in warnings, never
    dropped silently. Verify the result afterwards with validate_material.

    Args:
        file: MaterialX document to read, e.g. $HIP/materials/wall_stone.mtlx.
        parent: Network to create the material in, e.g. /mat.
        name: Name for the new material, in English and showing its role.
        comment: What this material is. Required, in English.
        nodegraph: Nodegraph name to pick when the document has several.
            Empty means the first.
    """
    mx = _materialx()
    comment = require_comment(comment, "this material")

    path = paths.to_path(file)
    if not path.is_file():
        raise ValueError(
            f"MaterialX document not found: {path}. "
            f"Call list_material_presets first to see the presets in the directory."
        )

    document = mx.createDocument()
    mx.readFromXmlFile(document, str(path))
    valid, message = document.validate()

    graphs = document.getNodeGraphs()
    if not graphs:
        raise ValueError(
            f"{path} has no nodegraph. It must be a document saved with "
            f"save_material or a MaterialX document that contains a nodegraph."
        )
    if nodegraph:
        selected = [graph for graph in graphs if graph.getName() == nodegraph]
        if not selected:
            raise ValueError(
                f"No nodegraph named {nodegraph!r}. "
                f"Available: {', '.join(graph.getName() for graph in graphs)}"
            )
        graph = selected[0]
    else:
        graph = graphs[0]

    # Stand up the MaterialX builder, clear the default shader, then fill it with the document content.
    container = vop_container(parent)
    material = build_material(container, name, KIND_MATERIALX)
    set_comment(material, comment)
    for child in material.children():
        if child.type().name().startswith("mtlx"):
            child.destroy()

    built = _rebuild(material, graph)
    material.layoutChildren()
    material.moveToGoodPosition()

    return {
        "path": material.path(),
        "name": material.name(),
        "kind": material_kind(material),
        "comment": material.comment(),
        "file": path.as_posix(),
        "nodegraph": graph.getName(),
        "source_materialx_valid": bool(valid),
        "source_materialx_message": message or "",
        "nodes_created": len(built["created"]),
        "nodes_in_document": len(graph.getNodes()),
        "outputs": built["outputs"],
        "warnings": built["warnings"],
        "next": "Verify the restored result with validate_material.",
    }
