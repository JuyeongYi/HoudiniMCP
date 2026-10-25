"""Helpers shared inside the pack. No tools.

Finding material nodes, walking shader graphs and expanding paths are gathered here,
so that each module does not rewrite the same things.
"""

from __future__ import annotations

from typing import Any

import hou

MTLX_RENDER_MASK = "mtlx"
"""renderMask of MaterialX VOP nodes. With this value it can be exported as a MaterialX document."""

SURFACE = "surface"
DISPLACEMENT = "displacement"

SUBNET_PLUMBING = frozenset(("subinput", "suboutput", "subnetconnector", "parameter"))
"""Node types that exist for subnet wiring, not shading. Excluded when counting the graph."""

KIND_MATERIALX = "materialx"
KIND_KARMA = "karma"
KIND_USD_PREVIEW = "usdpreview"
KIND_PRINCIPLED = "principled"


# ---- getting nodes -------------------------------------------------------


def require_node(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"No such node: {path}")
    return node


def require_vop(path: str) -> hou.VopNode:
    """Get a VOP node. Otherwise tell what to pass."""
    node = require_node(path)
    if not isinstance(node, hou.VopNode):
        raise ValueError(
            f"{path} is not a VOP (shader) node; it is a "
            f"{node.type().category().name()} node. "
            f"Pass a material or shader node path, e.g. /mat/wood_mtlx"
        )
    return node


def require_material(path: str) -> hou.VopNode:
    """Get a material node. If a single shader node was given, say so."""
    node = require_vop(path)
    if not node.isMaterialFlagSet():
        parent = node.parent()
        hint = (
            f" The material containing this node appears to be {parent.path()}."
            if isinstance(parent, hou.VopNode) and parent.isMaterialFlagSet()
            else " Call list_materials first to see the materials in the scene."
        )
        raise ValueError(f"{path} has no material flag.{hint}")
    return node


def vop_container(path: str) -> hou.Node:
    """Check that this is a network in which VOP nodes can be created, and return it."""
    node = require_node(path)
    if node.childTypeCategory() != hou.vopNodeTypeCategory():
        raise ValueError(
            f"Cannot create shader nodes inside {path}; this network holds "
            f"{node.childTypeCategory().name()} nodes. "
            f"Pass /mat, a matnet, or a materiallibrary LOP."
        )
    return node


# ---- identifying materials ---------------------------------------------------


def material_kind(node: hou.VopNode) -> str:
    """Which family a material belongs to. Export and renderer choice depend on it."""
    type_name = node.type().name()
    if type_name.startswith("principledshader"):
        return KIND_PRINCIPLED
    if node.isSubNetwork():
        children = {child.type().name() for child in node.children()}
        if "kma_material_properties" in children:
            return KIND_KARMA
        if any(name.startswith("mtlx") for name in children):
            return KIND_MATERIALX
        if "usdpreviewsurface" in children:
            return KIND_USD_PREVIEW
    return type_name


def shader_children(material: hou.VopNode) -> list[hou.VopNode]:
    """The actual shader nodes inside a material. Subnet wiring nodes are left out."""
    if not material.isSubNetwork():
        return []
    return [
        child
        for child in material.children()
        if child.type().name() not in SUBNET_PLUMBING
    ]


def terminal_shader(material: hou.VopNode, output: str = SURFACE) -> hou.VopNode | None:
    """The shader node actually plugged into the material's output (surface/displacement).

    The MaterialX builder emits outputs with subnetconnector, and the Karma builder and USD Preview builder with
    suboutput. Both are handled the same way.
    """
    if not material.isSubNetwork():
        return material

    try:
        connector, _ = material.subnetTerminalChild(output)
    except (hou.OperationFailed, TypeError):
        return None
    if connector is None:
        return None

    if connector.type().name() == "subnetconnector":
        return connector.input(0)

    names = list(material.outputNames())
    index = names.index(output) if output in names else 0
    return connector.input(index)


# ---- graph ----------------------------------------------------------


def node_summary(node: hou.VopNode) -> dict[str, Any]:
    """Summarize one shader node. Always includes the comment."""
    entry: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "render_mask": node.renderMask(),
    }
    if node.errors():
        entry["errors"] = list(node.errors())
    if node.warnings():
        entry["warnings"] = list(node.warnings())
    return entry


def input_connections(node: hou.VopNode) -> list[dict[str, Any]]:
    """Connections coming into this node.

    The names in HOM are confusing, so this uses what was pinned down by measurement.
    connection.inputNode() is the side that emits the value, and inputName() is the name of that side's
    output connector ("out"). outputName() is the name of this node's input connector.
    """
    result = []
    for connection in node.inputConnections():
        result.append(
            {
                "from": connection.inputNode().path(),
                "from_output": connection.inputName(),
                "to": node.path(),
                "to_input": connection.outputName(),
            }
        )
    return result


def set_comment(node: hou.Node, comment: str) -> None:
    """Set a comment and show it in the network view."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def insert_after(
    target: hou.Node, type_name: str, name: str, comment: str
) -> tuple[hou.Node, list[str]]:
    """Splice a node in right after `target`. The created node and the downstream that was reconnected.

    This is a copy of `usdcommon.insert_lop` from houdini_mcp_lop made usable for SOPs as well
    (packs do not import each other). If only a branch were made, the edit would not reach the render
    chain that was already behind target. The connections that went from the original target's first output are reconnected
    behind the new node, and the display/render flags are taken over too.

    Args:
        target: SOP or LOP node that will be the input of the edit.
        type_name: Node type to create.
        name: New node name. Name it so that its role shows.
        comment: Node comment. In English since it stays in Houdini.
    """
    parent = target.parent()
    # Move only the connections going out of the first output (0). The new node has one output.
    downstream = [
        connection
        for connection in target.outputConnections()
        if connection.outputIndex() == 0
    ]

    node = parent.createNode(type_name, node_name=name)
    node.setInput(0, target)
    set_comment(node, comment)

    rewired = []
    for connection in downstream:
        consumer = connection.outputNode()
        consumer.setInput(connection.inputIndex(), node, 0)
        rewired.append(consumer.path())

    if target.isGenericFlagSet(hou.nodeFlag.Display):
        node.setDisplayFlag(True)
    if isinstance(target, hou.SopNode) and target.isGenericFlagSet(hou.nodeFlag.Render):
        node.setRenderFlag(True)
    node.moveToGoodPosition()
    return node, rewired


def effective_node(node: hou.Node) -> hou.Node:
    """Node to check the edit result on. The node the network actually shows (the display node).

    If the new node is upstream of the display node, check on the display node so that cases where downstream
    overwrites or deletes the value are also caught. If it is on another branch, check on the new node
    itself.
    """
    parent = node.parent()
    display = parent.displayNode() if hasattr(parent, "displayNode") else None
    if display is None or display == node:
        return node
    if node in display.inputAncestors():
        return display
    return node


def require_comment(comment: str, subject: str) -> str:
    if not comment or not comment.strip():
        raise ValueError(
            f"comment is empty. State what {subject} is for. "
            f"It is stored in the scene file, so write it in English."
        )
    return comment.strip()


# ---- assembling materials ---------------------------------------------------


def _voptoolutils():
    """SideFX's own helper. Uses the same assembly logic the shelf tools use, as is."""
    try:
        import voptoolutils
    except Exception as exc:  # noqa: BLE001 - when the Houdini installation is odd
        raise RuntimeError(
            f"Could not import voptoolutils. Check that the Houdini installation is intact. ({exc})"
        ) from exc
    return voptoolutils


def build_material(container: hou.Node, name: str, kind: str) -> hou.VopNode:
    """Assemble the material container that fits the family.

    Does not hand back an empty subnet. Calls the assembly logic the Houdini shelf uses as is
    and returns it complete with shaders and output wiring.
    """
    utils = _voptoolutils()

    if kind == KIND_PRINCIPLED:
        return container.createNode("principledshader::2.0", node_name=name)

    if kind == KIND_USD_PREVIEW:
        setup = getattr(utils, "_setupUsdPreviewBuilderSubnet", None)
        if setup is None:
            raise RuntimeError(
                "voptoolutils has no USD Preview builder function. "
                "Use kind='materialx'."
            )
        return setup(destination_node=container, name=name)

    setup = getattr(utils, "_setupMtlXBuilderSubnet", None)
    if setup is None:
        raise RuntimeError(
            "voptoolutils has no MaterialX builder function. "
            "Check that Houdini is version 22.0."
        )
    if kind == KIND_KARMA:
        return setup(
            destination_node=container,
            name=name,
            mask=utils.KARMAMTLX_TAB_MASK,
            folder_label="Karma Material Builder",
            render_context="kma",
        )
    return setup(destination_node=container, name=name)


# ---- LOP / USD -------------------------------------------------------


def lop_stage(path: str):
    """Get the fully composed stage of a LOP node.

    This is the entrance for reading material bindings directly from the stage instead of guessing them from
    parameters. Stage queries in general are handled by houdini_mcp_lop.
    """
    node = require_node(path)
    if not isinstance(node, hou.LopNode):
        raise ValueError(
            f"{path} is not a LOP node ({node.type().category().name()}). "
            f"Pass a node path under /stage."
        )
    stage = node.stage()
    if stage is None:
        raise ValueError(
            f"Could not read the stage of {path}; the node may not have cooked. "
            f"Turn on its display flag and retry."
        )
    return stage
