"""Edit loop: unlock an HDA instance, edit its contents and bake them back into the definition.

`create_hda` 로 구운 그 노드는 풀린 채 남지만(createDigitalAsset 이 그렇게
둔다, 실측), 새로 놓은 인스턴스나 hip 에서 다시 읽은 인스턴스는 잠겨 있다.
잠긴 채로는 안의 노드를 `create_node` 등으로 고칠 수 없고, `promote_parm`(내부적으로 잠금을 풀고 정의를 다시 굽는다) 말고는
그 루프를 도는 툴이 없었다 — 잠금만 풀고 저장하지 않은 채 `reload_hda` 를
부르면 고친 내용이 조용히 사라졌다. 이 모듈이 그 왕복을 메운다.

    collapse_to_subnet   HDA 를 굽기 전 단계 - 흩어진 노드를 서브넷으로 묶는다
    set_hda_editable     인스턴스의 내용물 잠금을 풀거나 되돌린다
    save_hda_contents    푼 인스턴스의 내용을 정의에 굽고 .hda 파일에 저장한다
                          (정의 코멘트는 건드리지 않는다 - `note` 는 기록용)

전형적인 흐름: `create_hda` 로 굽는다 → 필요하면 `collapse_to_subnet` 으로
먼저 노드를 묶는다 → `set_hda_editable(editable=True)` → 안의 노드를
`create_node`/`connect` 등으로 고친다 → `save_hda_contents(path, note=...)` →
`validate_hda` 로 확인한다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/OpNode.html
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
    # collapseIntoSubnet 은 원래 노드를 그 자리에서 옮기는 게 아니라 지우고 서브넷
    # 안에 새로 만든다(실측) - 그 뒤로는 nodes 안의 hou.Node 참조가 죽는다. 경로는
    # 옮기기 전에 미리 뽑아 둔다.
    collapsed_paths = [n.path() for n in nodes]

    # 이름이 이미 있으면 collapseIntoSubnet 이 조용히 grp1 처럼 바꿔 만든다(실측).
    # 모델이 요청한 이름으로 계속 부르면 엉뚱한 노드를 건드리므로 미리 막는다.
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
