"""Edit loop: unlock an HDA instance, edit its contents and bake them back into the definition.

The node baked with `create_hda` stays unlocked (createDigitalAsset leaves it that way,
measured), but a newly placed instance or one re-read from the hip is locked.
While locked, the nodes inside cannot be fixed with `create_node` and the like, and apart from `promote_parm` (which internally unlocks and re-bakes the definition)
there was no tool to go around that loop — if you only unlocked it, did not save, and then called `reload_hda`,
the changes quietly disappeared. This module fills in that round trip.

    collapse_to_subnet   the step before baking an HDA - wrap scattered nodes into a subnet
    set_hda_editable     unlock the contents of an instance or restore the lock
    save_hda_contents    bake the contents of an unlocked instance into the definition and save to the .hda file
                          (the definition comment is not touched - `note` is for the record)

Typical flow: bake with `create_hda` → if needed first wrap nodes with
`collapse_to_subnet` → `set_hda_editable(editable=True)` → fix the nodes inside with
`create_node`/`connect` etc. → `save_hda_contents(path, note=...)` →
check with `validate_hda`.

hou API reference: https://www.sidefx.com/docs/houdini/hom/hou/OpNode.html
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import (
    definition_summary,
    describe_group,
    interface_parm_count,
    persist,
    require_comment,
    require_hda_instance,
    require_node,
    set_comment,
)


@tool()
@undoable("Collapse nodes into subnet")
def collapse_to_subnet(paths: list[str], name: str, comment: str) -> dict[str, Any]:
    """Collapse several nodes into one subnet, as preparation for baking an HDA.

    The nodes must share one parent network. Connections crossing the subnet
    boundary are rewired automatically. Bake the result with `create_hda`.
    Name it for its role (`wall_builder`, not `subnet1`).

    Args:
        paths: Paths of the nodes to collapse, all in the same parent network.
        name: Name of the new subnet node, showing its role.
        comment: What this subnet groups, in English.

    Returns:
        Subnet path, collapsed paths, children and next step.
    """
    require_comment(comment)
    if not paths:
        raise ValueError("paths is empty. Pass at least one node path to collapse.")

    nodes = [require_node(p) for p in paths]
    parent = nodes[0].parent()
    mismatched = [n.path() for n in nodes if n.parent() != parent]
    if mismatched:
        raise ValueError(
            f"paths are not all in the same parent network: {', '.join(mismatched)}. "
            f"Pass only nodes inside {parent.path()}."
        )
    # collapseIntoSubnet does not move the original node in place; it deletes it and creates a new one
    # inside the subnet (measured) - after that the hou.Node references in nodes are dead. The paths
    # are extracted beforehand, before moving.
    collapsed_paths = [n.path() for n in nodes]

    # If the name already exists, collapseIntoSubnet quietly makes it with a changed name like grp1 (measured).
    # If the model kept calling with the requested name it would touch the wrong node, so this is blocked beforehand.
    taken = parent.node(name)
    if taken is not None and taken.path() not in collapsed_paths:
        raise ValueError(
            f"{parent.path()} already has a node named {name!r} ({taken.type().name()}). "
            f"Pass another name, e.g. {name}_subnet"
        )

    try:
        subnet = parent.collapseIntoSubnet(nodes, subnet_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(f"Could not collapse into {name!r}: {exc}") from exc

    set_comment(subnet, comment)
    result: dict[str, Any] = {}
    if subnet.name() != name:
        result["renamed_from"] = name
    return result | {
        "path": subnet.path(),
        "comment": subnet.comment(),
        "collapsed": collapsed_paths,
        "children": sorted(child.name() for child in subnet.children()),
        "next": "Bake this subnet into a digital asset with create_hda.",
    }


@tool()
@undoable("Set HDA instance editable")
def set_hda_editable(path: str, editable: bool) -> dict[str, Any]:
    """Unlock or relock the contents of an HDA instance.

    Freshly placed or reloaded instances are locked, so editing their inner
    nodes (e.g. with `create_node`) fails. Unlock with `editable=True`, edit,
    then store the result with `save_hda_contents` (which relocks by default).

    `editable=False` discards unsaved edits: it resets the contents to the
    definition and locks. To keep edits, call `save_hda_contents` directly
    instead (its `relock` argument does the relocking).

    Args:
        path: HDA instance node path.
        editable: True unlocks for editing. False resets to the definition and
            locks (unsaved edits are lost).

    Returns:
        Instance path, definition summary and the editable state.
    """
    node, definition = require_hda_instance(path)
    if editable:
        node.allowEditingOfContents()
    else:
        node.matchCurrentDefinition()

    return {
        "path": node.path(),
        "definition": definition_summary(definition),
        "editable": editable,
    }


@tool()
@undoable("Save HDA contents from instance")
def save_hda_contents(path: str, note: str, relock: bool = True) -> dict[str, Any]:
    """Bake an unlocked instance's contents into the definition and save the .hda file.

    Same as the Houdini UI "Save Operator Type" (`updateFromNode`). Unlock with
    `set_hda_editable(editable=True)`, edit the inner nodes, then call this;
    otherwise the edits vanish when the session ends or on `reload_hda`, and
    other instances do not see them.

    Only the **inner node graph** is saved. The interface is untouched (use
    `add_hda_parm` / `edit_hda_parm` / `promote_parm`), and so is the
    **definition comment** set at `create_hda`. `note` is just a record of what
    changed, returned in the result and not stored in the definition.

    Args:
        path: Node path of the unlocked HDA instance.
        note: What was changed and why, in English. Result only.
        relock: If True, relock the instance after saving; if False, leave it
            unlocked for further edits.

    Returns:
        Instance path, definition summary, interface, note, saved file and next step.
    """
    if not note or not note.strip():
        raise ValueError(
            "note is empty. Say in English what was changed and why. "
            "The definition comment is not touched, so do not repeat it here."
        )
    node, definition = require_hda_instance(path)

    definition.updateFromNode(node)
    saved = persist(definition)
    if relock:
        node.matchCurrentDefinition()

    group = definition.parmTemplateGroup()
    return {
        "path": node.path(),
        "definition": definition_summary(definition),
        "interface": describe_group(group),
        "interface_parm_count": interface_parm_count(group),
        "note": note.strip(),
        "relocked": relock,
        "saved_to": saved,
        "next": "Place a real instance with validate_hda to check it.",
    }
