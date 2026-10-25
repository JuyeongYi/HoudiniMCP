"""Bake subnets into digital assets and copy definitions to other files.

Existing implementations called `createDigitalAsset` and returned only `{"path": ...}`.
Here the result is returned **after checking what was baked** — under what type name it was
registered, whether the definition was installed, what appeared in the interface, and how many inputs it has.
After baking, `validate_hda` can be used to place a real instance.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/OpNode.html
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import (
    EMBEDDED,
    compose_type_name,
    definition_summary,
    describe_group,
    interface_parm_count,
    persist,
    require_comment,
    require_definition,
    require_hda_file,
    set_comment,
    type_components,
)


@tool()
@undoable("Create digital asset")
def create_hda(
    path: str,
    name: str,
    hda_file: str,
    comment: str,
    namespace: str | None = None,
    version: str | None = None,
    label: str | None = None,
    icon: str | None = None,
    min_inputs: int = 0,
    max_inputs: int = 0,
) -> dict[str, Any]:
    """Bake a subnet into a digital asset (HDA).

    The nodes inside the subnet become the asset contents and the subnet node
    itself becomes an instance of the new type (same path). The .hda file is
    created and installed in this session.

    Tidy the subnet first: for SOPs end with an `output` node; promote outward
    parameters after baking with `promote_parm`. Name the asset for its role
    (`brick_maker`, `merlon_array`, not `subnet1`); a namespace avoids clashes
    with same-named assets from other studios.

    Args:
        path: Subnet node to bake. E.g. /obj/castle/wall_builder
        name: Core type name, without `::`. E.g. brick_maker
        hda_file: .hda file to write; created if missing.
        comment: What the asset does, in English. Set on both node and definition.
        namespace: Type name namespace. E.g. krafton
        version: Type name version. E.g. "1.0"
        label: Tab menu label, in English. Houdini picks one if omitted.
        icon: Icon name. E.g. SOP_box
        min_inputs: Minimum number of inputs.
        max_inputs: Maximum number of inputs; 0 means no inputs.

    Returns:
        The baked node path, definition summary, inputs, interface and next step.
    """
    require_comment(comment)
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check the parent network with list_children first."
        )
    if not node.canCreateDigitalAsset():
        raise ValueError(
            f"{path} ({node.type().name()}) cannot be baked into a digital asset. "
            f"Pass a subnet: create one with create_node, put the nodes inside, "
            f"then call again."
        )

    type_name = compose_type_name(name, namespace, version)
    target = require_hda_file(hda_file, must_exist=False)
    target.parent.mkdir(parents=True, exist_ok=True)

    try:
        asset = node.createDigitalAsset(
            name=type_name,
            hda_file_name=str(target),
            description=label,
            min_num_inputs=min_inputs,
            max_num_inputs=max_inputs,
            comment=comment.strip(),
            create_backup=False,
        )
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not bake {path} as {type_name!r}: {exc} "
            f"If a type with that name already exists, raise version or pass a namespace."
        ) from exc

    definition = asset.type().definition()
    if icon:
        definition.setIcon(icon)
    if version:
        # The version component of the type name and the version of the definition metadata are separate. If the two
        # drift apart, whoever reads hda_info gets confused, so they are set together.
        definition.setVersion(version)
    if icon or version:
        persist(definition)

    set_comment(asset, comment)
    group = definition.parmTemplateGroup()
    return {
        "path": asset.path(),
        "comment": asset.comment(),
        "definition": definition_summary(definition),
        "version": definition.version(),
        "icon": definition.icon(),
        "inputs": {
            "min": definition.minNumInputs(),
            "max": definition.maxNumInputs(),
        },
        "interface": describe_group(group),
        "interface_parm_count": interface_parm_count(group),
        "next": (
            "Promote inner parameters with promote_parm, then place an instance "
            "with validate_hda to check it."
        ),
    }


@tool()
@undoable("Copy digital asset definition")
def save_as_hda(
    target: str,
    hda_file: str,
    name: str | None = None,
    namespace: str | None = None,
    version: str | None = None,
    label: str | None = None,
    install: bool = True,
) -> dict[str, Any]:
    """Copy an existing HDA definition to another .hda file, optionally renaming it.

    Use it to bump a version: copying with `version="2.0"` creates 2.0 and leaves
    1.0 instances alone. Also collects several assets into one distributable
    file (repeat calls with the same hda_file). The source file is untouched.

    Args:
        target: Source: an HDA instance node path or a node type name
            (Sop/ns::brick_maker::1.0).
        hda_file: .hda file to copy into; created if missing.
        name: New core name; keeps the source name if omitted.
        namespace: New namespace; keeps the source one if omitted.
        version: New version; keeps the source one if omitted.
        label: Tab menu label, in English.
        install: If True, install the copied file into this session.

    Returns:
        Source summary, destination file, new type name and the definitions now in the file.
    """
    definition = require_definition(target)
    source_file = definition.libraryFilePath()
    dest = require_hda_file(hda_file, must_exist=False)
    dest.parent.mkdir(parents=True, exist_ok=True)

    parts = type_components(definition)
    renaming = any(value is not None for value in (name, namespace, version))
    if renaming:
        new_name = compose_type_name(
            name or parts["name"],
            namespace if namespace is not None else parts["namespace"],
            version if version is not None else parts["version"],
        )
    else:
        new_name = definition.nodeTypeName()

    # Compare after resolving with Path, not by string comparison (backslash replacement). Embedded is not a file.
    same_file = (
        source_file != EMBEDDED and Path(source_file).resolve() == dest.resolve()
    )
    if new_name == definition.nodeTypeName() and same_file:
        raise ValueError(
            f"Copying onto the same name in the source file: {dest}. "
            f"Change name / namespace / version, or pass a different file."
        )

    try:
        definition.copyToHDAFile(
            str(dest),
            new_name=new_name if renaming else None,
            new_menu_name=label,
        )
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not copy to {dest}: {exc} "
            f"Check that the directory is writable."
        ) from exc

    if install:
        hou.hda.installFile(str(dest))

    copied = [
        {
            "type_name": entry.nodeTypeName(),
            "category": entry.nodeTypeCategory().name(),
            "installed": entry.isInstalled(),
        }
        for entry in hou.hda.definitionsInFile(str(dest))
    ]
    return {
        "source": definition_summary(definition),
        "hda_file": dest.as_posix(),
        "new_type_name": new_name,
        "renamed": renaming,
        "installed": install,
        "definitions_in_file": copied,
    }
