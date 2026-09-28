"""HDA 인스턴스의 잠금을 풀어 내용물을 고치고, 다시 정의에 굽는 편집 루프.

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
    """여러 노드를 서브넷 하나로 묶는다. HDA 를 굽기 전 준비 단계.

    같은 부모 네트워크 안의 노드들이어야 한다. 묶인 뒤 서브넷 경계 안팎의
    연결은 자동으로 이어진다. 묶은 뒤 `create_hda` 로 이 서브넷을 굽는다.

    이름은 역할이 드러나게 짓는다. `subnet1` 이 아니라 `wall_builder` 처럼.

    Args:
        paths: 묶을 노드들의 경로. 같은 부모 네트워크 안이어야 한다.
        name: 새 서브넷 노드 이름. 역할이 드러나게.
        comment: 이 서브넷이 무엇을 묶는지. 영어로.
    """
    require_comment(comment)
    if not paths:
        raise ValueError("paths 가 비어 있습니다. 묶을 노드 경로를 하나 이상 주세요.")

    nodes = [require_node(p) for p in paths]
    parent = nodes[0].parent()
    mismatched = [n.path() for n in nodes if n.parent() != parent]
    if mismatched:
        raise ValueError(
            f"paths 가 같은 부모 네트워크 안에 있지 않습니다: {', '.join(mismatched)}. "
            f"{parent.path()} 안의 노드만 주세요."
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
            f"{parent.path()} 안에 이미 {name!r} 노드가 있습니다({taken.type().name()}). "
            f"다른 이름을 주세요. 예: {name}_subnet"
        )

    try:
        subnet = parent.collapseIntoSubnet(nodes, subnet_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(f"{name!r} 으로 묶지 못했습니다: {exc}") from exc

    set_comment(subnet, comment)
    result: dict[str, Any] = {}
    if subnet.name() != name:
        result["renamed_from"] = name
    return result | {
        "path": subnet.path(),
        "comment": subnet.comment(),
        "collapsed": collapsed_paths,
        "children": sorted(child.name() for child in subnet.children()),
        "next": "create_hda 로 이 서브넷을 디지털 에셋으로 구우세요.",
    }


@tool()
@undoable("Set HDA instance editable")
def set_hda_editable(path: str, editable: bool) -> dict[str, Any]:
    """HDA 인스턴스의 내용물 잠금을 풀거나 되돌린다.

    새로 놓은 인스턴스나 hip 에서 읽은 인스턴스는 잠겨 있다 - 안의 노드를
    `create_node` 로 고치려 하면 실패한다. `editable=True` 로 풀고 안을 고친 뒤
    `save_hda_contents` 로 정의에 저장한다(그 툴이 기본으로 다시 잠근다).

    `editable=False` 를 직접 주면 저장하지 않고 정의의 마지막 내용으로
    되돌리며 잠근다 - 저장 안 한 편집은 버려진다. 편집을 저장하려면 이걸
    부르지 말고 `save_hda_contents` 를 바로 부르세요(relock 인자가 이 일을
    함께 한다).

    Args:
        path: HDA 인스턴스의 노드 경로.
        editable: True 면 편집을 허용한다(잠금 해제). False 면 정의에 맞춰
            되돌리고 잠근다(저장 안 한 편집은 사라진다).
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
    """잠금을 푼 인스턴스의 내용물을 정의에 굽고 .hda 파일에 저장한다.

    Houdini UI 의 "Save Operator Type" 메뉴와 같은 일이다(`updateFromNode`).
    `set_hda_editable(editable=True)` 로 먼저 풀고 안의 노드를 고친 다음
    이걸 불러야, 다른 인스턴스와 `reload_hda` 이후에도 그 변경이 남는다.
    부르지 않으면 세션이 끝나거나 `reload_hda` 를 부르는 순간 고친 내용이
    사라진다.

    인터페이스(파라미터)는 건드리지 않는다 - 그건 `add_hda_parm` /
    `edit_hda_parm` / `promote_parm` 의 몫이다. 이 툴은 **내부 노드 그래프**만
    정의로 옮긴다. **정의 코멘트("이 에셋이 무엇을 하는지")도 건드리지 않는다**
    - `create_hda` 때 단 코멘트가 그대로 남는다. `note` 는 이번에 무엇을
    고쳤는지 남기는 기록일 뿐이고, 이 결과의 `note` 필드에만 담긴다(정의에
    저장되지 않는다). 예전 버전은 이 인자 이름이 `comment` 였고 정의 코멘트를
    덮어써서 에셋의 존재 이유가 지워졌다 - 그래서 이름과 동작을 바꿨다.

    Args:
        path: 편집을 푼 HDA 인스턴스의 노드 경로.
        note: 이번에 무엇을 왜 고쳤는지. 영어로. 정의 코멘트는 그대로 두고
            결과에만 담긴다.
        relock: True 면 저장한 뒤 인스턴스를 다시 잠근다. False 면 계속
            편집할 수 있게 풀어 둔다.
    """
    if not note or not note.strip():
        raise ValueError(
            "note 가 비어 있습니다. 이번에 무엇을 왜 고쳤는지 영어로 적어 주세요. "
            "정의 코멘트(에셋 설명)는 건드리지 않으니 그건 다시 적을 필요 없습니다."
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
        "next": "validate_hda 로 실제 인스턴스를 놓아 확인하세요.",
    }
