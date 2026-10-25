"""Helpers shared across the whole pack; no tools here.

Four things are collected here.

1. **Definition resolution** — takes a node path or a node type name and finds the `hou.HDADefinition`.
   This is so that every tool does not repeat the same branching.
2. **Saving** — after fixing a definition, write it back to the original .hda file. Without it
   the change is lost when the session ends.
3. **Interface summary** — expands a `hou.ParmTemplateGroup` recursively, down through folders.
   The summary of a single template is done by the `parmtemplate` module inside this pack (it does not
   reference base - pack independence).
4. **Temporary container for validation** — makes a network where an instance can be placed for each
   category. Used by the `check` module.

Measurement notes (Houdini 22.0.368):

- `createDigitalAsset` is on `hou.OpNode`, not `hou.Node`.
- `definition.version()` is separate metadata **different** from the `::1.0` in the type name.
  The version component of the type name is extracted with `hou.hda.componentsFromFullNodeTypeName`.
- Calling `save()` on a definition that is not installed (`isInstalled() == False`) **removes** sections
  such as CreateScript/InternalFileOptions. So the installed state is checked before saving.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/HDADefinition.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import hou

from . import paths
from .parmtemplate import (
    component_names,
    describe_parm_template,
    folder_children,
    is_multiparm,
)

EMBEDDED = "Embedded"
"""Library path of a definition embedded in the hip file. It is not a file on disk."""

TEMP_PREFIX = "hdamcp_tmp"
"""Name prefix of temporary nodes for validation. It shows in the Houdini UI, so it stays in English."""


# --------------------------------------------------------------------------
# Definition resolution
# --------------------------------------------------------------------------


def require_definition(target: str) -> hou.HDADefinition:
    """Find an HDA definition by node path or node type name.

    If it starts with `/` it is treated as a node path, otherwise as a node type name.
    A type name may be prefixed with a category like `Sop/ns::name::1.0`, or given as the
    name alone, in which case all categories are searched.
    """
    if not target or not target.strip():
        raise ValueError(
            "target is empty. Pass an HDA instance node path (/obj/geo1/brick_maker) "
            "or a node type name (Sop/ns::brick_maker::1.0)."
        )
    target = target.strip()

    if target.startswith("/"):
        node = hou.node(target)
        if node is None:
            raise ValueError(
                f"No such node: {target}. "
                f"Check the parent network with list_children first."
            )
        definition = node.type().definition()
        if definition is None:
            raise ValueError(
                f"{target} is a {node.type().name()} node, not an HDA. "
                f"Pass the path of a digital asset instance, or bake one first with create_hda."
            )
        return definition

    node_type = resolve_node_type(target)
    definition = node_type.definition()
    if definition is None:
        raise ValueError(
            f"{node_type.name()} is a built-in node type, not an HDA. "
            f"List installed assets with list_installed_hdas."
        )
    return definition


def resolve_node_type(name: str) -> hou.NodeType:
    """`Sop/ns::name::1.0` or `ns::name::1.0` as a `hou.NodeType`.

    If the category is omitted, all categories are searched. If the same name exists in
    several places, it asks you to choose which one.
    """
    categories = hou.nodeTypeCategories()
    head, sep, tail = name.partition("/")
    if sep and head in categories:
        types = categories[head].nodeTypes()
        if tail not in types:
            raise ValueError(
                f"No node type {tail!r} in category {head}. "
                f"Check installed asset names with list_installed_hdas."
            )
        return types[tail]

    found = [
        types[name]
        for category in categories.values()
        for types in (category.nodeTypes(),)
        if name in types
    ]
    if not found:
        raise ValueError(
            f"No such node type: {name!r}. "
            f"Try prefixing the category (Sop/{name}). List installed assets "
            f"with list_installed_hdas."
        )
    if len(found) > 1:
        where = ", ".join(f"{t.category().name()}/{t.name()}" for t in found)
        raise ValueError(
            f"{name!r} exists in several categories. Prefix the category: {where}"
        )
    return found[0]


def require_node(path: str) -> hou.Node:
    """Find a hou.Node by node path. Used where an HDA instance is required."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check the parent network with list_children first."
        )
    return node


def require_hda_instance(path: str) -> tuple[hou.Node, hou.HDADefinition]:
    """Find an HDA instance node and its definition together. Shared by the edit loop tools."""
    node = require_node(path)
    definition = node.type().definition()
    if definition is None:
        raise ValueError(
            f"{path} is a {node.type().name()} node, not an HDA. "
            f"Pass the path of a digital asset instance, or bake one first with create_hda."
        )
    return node, definition


def type_components(definition: hou.HDADefinition) -> dict[str, str]:
    """Split a type name into components. Do not cut the string on `::`."""
    scope, namespace, core, version = hou.hda.componentsFromFullNodeTypeName(
        definition.nodeTypeName()
    )
    return {"scope": scope, "namespace": namespace, "name": core, "version": version}


def compose_type_name(
    name: str, namespace: str | None = None, version: str | None = None
) -> str:
    """Build a full type name from components. Do not concatenate strings."""
    if not name or not name.strip():
        raise ValueError(
            "name is empty. Give a name that shows what the asset does, "
            "like brick_maker or merlon_array."
        )
    if "::" in name:
        raise ValueError(
            f"Do not put `::` in name: {name!r}. "
            f"Pass namespace and version separately; they are assembled for you."
        )
    return hou.hda.fullNodeTypeNameFromComponents(
        "", (namespace or "").strip(), name.strip(), (version or "").strip()
    )


# --------------------------------------------------------------------------
# Saving
# --------------------------------------------------------------------------


def persist(definition: hou.HDADefinition, template_node: hou.Node | None = None) -> str:
    """Write the fixed definition back to the original library file.

    `setParmTemplateGroup` or `addSection` only changes the definition in memory.
    If it is not saved, it disappears when Houdini closes.

    If template_node is given, the **contents** (internal nodes) of that instance are baked in too.
    If only the interface was fixed, do not give it — the contents of an unrelated instance would overwrite the definition.
    """
    path = definition.libraryFilePath()
    if not definition.isInstalled():
        raise ValueError(
            f"Definition {definition.nodeTypeName()} is not installed; saving would "
            f"drop its sections. Install {path} first with install_hda."
        )
    try:
        definition.save(path, template_node=template_node, create_backup=False)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not save the definition to {path}: {exc} "
            f"Check that the file is not read-only and the directory exists."
        ) from exc
    return path


def require_hda_file(file_path: str, must_exist: bool = True) -> Path:
    """The .hda file path as a Path. Do not assemble strings by hand."""
    if not file_path or not file_path.strip():
        raise ValueError("file_path is empty. Pass an .hda file path.")
    if not must_exist:
        # This is a place to write. If there is a variable that does not resolve, the asset is baked in the wrong place.
        paths.require_resolved(file_path)
    path = paths.to_path(file_path)
    if must_exist and not path.is_file():
        raise ValueError(
            f"No such file: {path}. "
            f"Check the path, or bake the asset first with create_hda."
        )
    return path


def require_directory(directory: str, must_exist: bool = True) -> Path:
    """The directory path as a Path."""
    if not directory or not directory.strip():
        raise ValueError("directory is empty. Pass a directory path.")
    path = paths.to_path(directory)
    if must_exist and not path.is_dir():
        raise ValueError(
            f"No such directory: {path}. "
            f"Check that you expanded it first with expand_hda."
        )
    return path


# --------------------------------------------------------------------------
# Interface summary
# --------------------------------------------------------------------------


def describe_group(group: hou.ParmTemplateGroup) -> list[dict[str, Any]]:
    """Expand a parameter group recursively, down through folders."""
    return [describe_entry(template) for template in group.parmTemplates()]


def describe_entry(template: hou.ParmTemplate) -> dict[str, Any]:
    """Summarize one template. If it is a folder, descends into the children.

    A ramp is a leaf, not a folder (see `folder_children`). A multiparm block is
    `kind="multiparm"`, where `name` is the name of the count parameter that appears on the instance, and
    children containing `#` are templates that get a number per instance.
    """
    if is_multiparm(template):
        return {
            "kind": "multiparm",
            "name": template.name(),
            "label": template.label(),
            "folder_type": str(template.folderType()).rsplit(".", 1)[-1],
            "component_names": [template.name()],
            "instance_templates": [describe_entry(c) for c in template.parmTemplates()],
        }
    children = folder_children(template)
    if children is not None:
        return {
            "kind": "folder",
            "name": template.name(),
            "label": template.label(),
            "folder_type": str(template.folderType()).rsplit(".", 1)[-1],
            "children": [describe_entry(child) for child in children],
        }

    entry = describe_parm_template(template)
    entry["component_names"] = component_names(template)
    return entry


def top_level_names(group: hou.ParmTemplateGroup) -> list[str]:
    return [template.name() for template in group.parmTemplates()]


def interface_parm_count(group: hou.ParmTemplateGroup) -> int:
    """The real parameter count excluding folders. A ramp or multiparm block counts as one."""
    return sum(1 for _ in walk_leaves(group.parmTemplates()))


def walk_leaves(templates):
    """Expand only plain folders and yield leaf templates. A ramp or multiparm block is a single leaf."""
    for template in templates:
        children = folder_children(template)
        if children is not None:
            yield from walk_leaves(children)
        else:
            yield template


# --------------------------------------------------------------------------
# Definition summary
# --------------------------------------------------------------------------


def definition_summary(definition: hou.HDADefinition) -> dict[str, Any]:
    """The identity of a definition. Every tool attaches this to its result to say what it touched."""
    return {
        "type_name": definition.nodeTypeName(),
        "components": type_components(definition),
        "category": definition.nodeTypeCategory().name(),
        "library_file": definition.libraryFilePath(),
        "installed": definition.isInstalled(),
        "comment": definition.comment(),
        "description": definition.description(),
    }


def instance_paths(definition: hou.HDADefinition, limit: int = 50) -> dict[str, Any]:
    """Nodes that use this definition. Must be checked before deleting or uninstalling."""
    node_type = definition.nodeType()
    if node_type is None:
        return {"count": 0, "paths": []}
    nodes = node_type.instances()
    return {
        "count": len(nodes),
        "paths": [node.path() for node in nodes[:limit]],
        "truncated": len(nodes) > limit,
    }


# --------------------------------------------------------------------------
# Temporary container for validation
# --------------------------------------------------------------------------

# Category -> (the parent to make the temporary container under, the container node type).
# If the container type is None, the instance is placed directly under that parent.
CONTAINERS: dict[str, tuple[str, str | None]] = {
    "Sop": ("/obj", "geo"),
    "Dop": ("/obj", "dopnet"),
    "Cop": ("/obj", "copnet"),
    "Cop2": ("/obj", "cop2net"),
    "Vop": ("/obj", "matnet"),
    "Top": ("/obj", "topnet"),
    "Chop": ("/obj", "chopnet"),
    "Lop": ("/obj", "lopnet"),
    "Shop": ("/obj", "shopnet"),
    "Object": ("/obj", None),
    "Driver": ("/out", None),
}


def make_container(category: str) -> tuple[hou.Node, hou.Node | None]:
    """Make a place to put the instance. Gives (parent, temporary node to clean up).

    If the temporary node is None the parent is a pre-existing one and must not be deleted — in that case
    the caller deletes only the instance.
    """
    if category not in CONTAINERS:
        raise ValueError(
            f"Assets in category {category} cannot be validated by instantiation. "
            f"Supported categories: {', '.join(sorted(CONTAINERS))}"
        )
    root_path, container_type = CONTAINERS[category]
    root = hou.node(root_path)
    if root is None:
        raise ValueError(f"Network {root_path} not found.")
    if container_type is None:
        return root, None
    container = root.createNode(container_type, node_name=f"{TEMP_PREFIX}_{category.lower()}")
    return container, container


def set_comment(node: hou.Node, comment: str) -> None:
    """Attach a comment and make it visible in the network view."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Say what this asset does, in English and specifically "
            "(e.g. 'Builds one crenellated wall segment')."
        )
