"""HDA 라이브러리를 세션에 설치·해제·리로드하고 무엇이 들어 있는지 읽는다.

기존 구현들은 `installFile` 을 부르고 끝냈다. 여기서는 **설치하기 전에 파일 안을
읽어**, 어떤 타입이 들어오는지와 이미 있는 타입을 덮어쓰는지를 함께 돌려준다.
해제할 때는 살아 있는 인스턴스를 먼저 센다 — 쓰고 있는 에셋을 해제하면 그
노드들이 정의 없는 껍데기가 되기 때문이다(실측으로 확인했다).

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/hda.html
"""

from __future__ import annotations

import fnmatch
import re
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._common import (
    definition_summary,
    instance_paths,
    interface_parm_count,
    persist,
    require_definition,
    require_hda_file,
    type_components,
)

# category -> Tab 메뉴 <contextNetType> 토큰. 실측(설치된 HDA 라이브러리의 실제
# Tools.shelf 내용, Houdini 22.0.368) 으로 확인한 값이다.
TAB_MENU_CONTEXT: dict[str, str] = {
    "Sop": "SOP",
    "Object": "OBJ",
    "Dop": "DOP",
    "Cop": "COP",
    "Cop2": "COP2",
    "Lop": "LOP",
    "Vop": "VOP",
    "Chop": "CHOP",
    "Driver": "ROP",
    "Shop": "SHOP",
    "Top": "TOP",
}

# category -> Tab 메뉴 클릭 시 노드를 만드는 표준 툴 모듈. 번들 HDA(agentarcingcliplayer
# 등 Dop, adjacency_attribsample 등 Cop)의 실제 Tools.shelf 를 hython 으로 읽어
# doptoolutils/coptoolutils 도 있는 것을 확인했다 - 이전에는 이 둘이 없다고 보고
# hou.pwd().createNode 로 대신했는데, 그건 틀린 가정이었다.
TAB_MENU_TOOLUTILS: dict[str, str] = {
    "Sop": "soptoolutils",
    "Object": "objecttoolutils",
    "Dop": "doptoolutils",
    "Cop": "coptoolutils",
    "Cop2": "cop2toolutils",
    "Lop": "loptoolutils",
    "Vop": "voptoolutils",
    "Chop": "choptoolutils",
    "Driver": "drivertoolutils",
    "Shop": "shoptoolutils",
    "Top": "toptoolutils",
}

# category -> viewer 쪽 <toolMenuContext name="..."> 값. 대부분 "viewer" 지만
# Cop2 번들 HDA(anaglyph 등)는 실측 결과 "cop_viewer" 를 쓴다. 표에 없는 카테고리는
# "viewer" 를 쓴다.
VIEWER_CONTEXT_NAME: dict[str, str] = {
    "Cop2": "cop_viewer",
}


def _file_definitions(path: Path) -> list[hou.HDADefinition]:
    try:
        return list(hou.hda.definitionsInFile(str(path)))
    except hou.OperationFailed as exc:
        raise ValueError(
            f"{path} 를 HDA 라이브러리로 읽지 못했습니다: {exc} "
            f"올바른 .hda/.otl 파일인지 확인하세요."
        ) from exc


def _brief(definition: hou.HDADefinition) -> dict[str, Any]:
    return {
        "type_name": definition.nodeTypeName(),
        "category": definition.nodeTypeCategory().name(),
        "components": type_components(definition),
        "description": definition.description(),
        "comment": definition.comment(),
        "installed": definition.isInstalled(),
        "preferred": definition.isPreferred(),
    }


def _existing_type(definition: hou.HDADefinition) -> str | None:
    """같은 타입 이름이 이미 다른 파일에서 오고 있으면 그 파일 경로."""
    category = definition.nodeTypeCategory()
    node_type = category.nodeTypes().get(definition.nodeTypeName())
    if node_type is None:
        return None
    current = node_type.definition()
    if current is None:
        return None
    return current.libraryFilePath()


@tool()
@undoable("Install HDA library")
def install_hda(file_path: str) -> dict[str, Any]:
    """.hda 라이브러리를 이 세션에 설치한다. 무엇이 들어오는지 함께 돌려준다.

    설치 전에 파일 안의 정의를 읽어, 같은 타입 이름이 이미 다른 파일에서 오고
    있으면 `replaces` 로 알려 준다. 모르고 남의 에셋을 덮는 일을 막기 위해서다.

    이 설치는 세션에만 남는다. Houdini 를 다시 띄우면 사라지므로, 계속 쓰려면
    패키지 JSON 이나 `$HOUDINI_OTLSCAN_PATH` 로 붙인다.

    Args:
        file_path: .hda 또는 .otl 파일 경로.
    """
    path = require_hda_file(file_path)
    definitions = _file_definitions(path)
    if not definitions:
        raise ValueError(
            f"{path} 안에 디지털 에셋 정의가 없습니다. 빈 라이브러리입니다."
        )

    replaces = [
        {"type_name": d.nodeTypeName(), "was_from": source}
        for d in definitions
        if (source := _existing_type(d)) and Path(source) != path
    ]

    try:
        hou.hda.installFile(str(path))
    except hou.OperationFailed as exc:
        raise ValueError(f"{path} 를 설치하지 못했습니다: {exc}") from exc

    return {
        "file": path.as_posix(),
        "count": len(definitions),
        "definitions": [_brief(d) for d in _file_definitions(path)],
        "replaces": replaces,
        "loaded_files": len(hou.hda.loadedFiles()),
    }


@tool()
@undoable("Uninstall HDA library")
def uninstall_hda(file_path: str, force: bool = False) -> dict[str, Any]:
    """.hda 라이브러리를 이 세션에서 뺀다. 파일은 그대로 둔다.

    씬에 그 에셋 인스턴스가 남아 있으면 정의 없는 껍데기가 된다. 그래서 기본적
    으로는 인스턴스가 있으면 거부하고 어느 노드가 걸리는지 알려 준다. 그래도
    빼야 하면 `force=True` 를 준다.

    hip 파일 안에 박힌 정의를 빼려면 file_path 에 "Embedded" 를 준다.

    Args:
        file_path: .hda 파일 경로. 또는 "Embedded".
        force: True 면 인스턴스가 있어도 해제한다.
    """
    embedded = file_path.strip() == "Embedded"
    path = Path("Embedded") if embedded else require_hda_file(file_path)

    definitions = _file_definitions(path) if not embedded else []
    blocking: list[dict[str, Any]] = []
    for definition in definitions:
        if not definition.isInstalled():
            continue
        instances = instance_paths(definition)
        if instances["count"]:
            blocking.append({"type_name": definition.nodeTypeName(), **instances})

    if blocking and not force:
        where = "; ".join(
            f"{item['type_name']}: {', '.join(item['paths'][:5])}" for item in blocking
        )
        raise ValueError(
            f"{path} 를 해제하면 씬에 있는 인스턴스가 깨집니다. {where}. "
            f"그 노드들을 먼저 지우거나 force=True 로 다시 부르세요."
        )

    try:
        hou.hda.uninstallFile(str(path))
    except hou.OperationFailed as exc:
        raise ValueError(f"{path} 를 해제하지 못했습니다: {exc}") from exc

    return {
        "file": path.as_posix(),
        "uninstalled": [d.nodeTypeName() for d in definitions],
        "broken_instances": blocking,
        "forced": bool(blocking and force),
        "loaded_files": len(hou.hda.loadedFiles()),
    }


@tool()
@undoable("Reload HDA library")
def reload_hda(file_path: str) -> dict[str, Any]:
    """.hda 파일을 디스크에서 다시 읽는다. 씬의 인스턴스가 새 정의로 갱신된다.

    이 세션 밖에서 파일이 바뀌었을 때 쓴다 — 다른 사람이 고쳤거나,
    `collapse_hda` 로 디렉토리에서 다시 접었을 때다. 이 세션 안에서 툴로 고친
    것은 이미 반영돼 있으므로 부를 필요가 없다.

    Args:
        file_path: .hda 파일 경로.
    """
    path = require_hda_file(file_path)
    try:
        hou.hda.reloadFile(str(path))
    except hou.OperationFailed as exc:
        raise ValueError(f"{path} 를 리로드하지 못했습니다: {exc}") from exc

    definitions = _file_definitions(path)
    return {
        "file": path.as_posix(),
        "count": len(definitions),
        "definitions": [
            {**_brief(d), **{"instances": instance_paths(d)["count"]}}
            for d in definitions
        ],
    }


@tool()
def list_installed_hdas(
    pattern: str | None = None, category: str | None = None, limit: int = 60
) -> dict[str, Any]:
    """이 세션에 설치된 HDA 라이브러리와 그 안의 에셋들을 나열한다.

    번들 에셋까지 수백 개가 나올 수 있으므로 pattern 으로 좁힌다. 패턴은 타입
    이름과 파일 경로 양쪽에 글롭으로 맞춰 본다.

    Args:
        pattern: 글롭 패턴. 예: "*brick*", "*/castle/*"
        category: 노드 카테고리로 거른다. 예: Sop, Object, Lop
        limit: 돌려줄 라이브러리 최대 개수.
    """
    matched: list[dict[str, Any]] = []
    total_files = 0
    total_defs = 0

    for file_path in sorted(hou.hda.loadedFiles()):
        total_files += 1
        try:
            definitions = list(hou.hda.definitionsInFile(file_path))
        except hou.OperationFailed:
            # 읽을 수 없는 라이브러리가 목록 전체를 막지 않게 한다.
            continue

        entries = []
        for definition in definitions:
            total_defs += 1
            if category and definition.nodeTypeCategory().name() != category:
                continue
            if pattern and not (
                fnmatch.fnmatch(definition.nodeTypeName(), pattern)
                or fnmatch.fnmatch(file_path.replace("\\", "/"), pattern)
            ):
                continue
            entries.append(_brief(definition))

        if entries:
            matched.append({"file": file_path, "count": len(entries), "definitions": entries})

    return {
        "loaded_files": total_files,
        "total_definitions": total_defs,
        "matched_files": len(matched),
        "libraries": matched[:limit],
        "truncated": len(matched) > limit,
        "filter": {"pattern": pattern, "category": category},
    }


@tool()
def hda_info(target: str) -> dict[str, Any]:
    """HDA 정의 하나를 자세히 읽는다 — 메타데이터·옵션·섹션·인스턴스까지.

    `node_info` 는 인스턴스 노드를 설명하고, 이것은 그 노드가 어느 **정의**에서
    왔는지를 설명한다. 고치기 전에 여기서 라이브러리 경로와 버전을 확인한다.

    타입 이름의 버전(`::1.0`)과 정의 메타데이터의 `version` 은 별개다. 둘 다
    돌려주므로 어긋나 있으면 바로 보인다.

    Args:
        target: HDA 인스턴스의 노드 경로거나 노드 타입 이름
            (Sop/ns::brick_maker::1.0).
    """
    definition = require_definition(target)
    options = definition.options()
    group = definition.parmTemplateGroup()

    return {
        "definition": definition_summary(definition),
        "version": definition.version(),
        "icon": definition.icon(),
        "preferred": definition.isPreferred(),
        "modified": definition.modificationTime(),
        "inputs": {
            "min": definition.minNumInputs(),
            "max": definition.maxNumInputs(),
        },
        "max_outputs": definition.maxNumOutputs(),
        "interface_parm_count": interface_parm_count(group),
        "top_level": [template.name() for template in group.parmTemplates()],
        "sections": sorted(definition.sections()),
        "options": {
            "compress_contents": options.compressContents(),
            "lock_contents": options.lockContents(),
            "unlock_new_instances": options.unlockNewInstances(),
            "save_cached_code": options.saveCachedCode(),
            "save_spare_parms": options.saveSpareParms(),
            "forbid_outside_parms": options.forbidOutsideParms(),
            "check_for_external_links": options.checkForExternalLinks(),
        },
        "instances": instance_paths(definition),
    }


def _xml_escape(text: str) -> str:
    return text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _xml_unescape(text: str) -> str:
    return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")


def _current_tab_menu(definition: hou.HDADefinition) -> tuple[bool, list[str]]:
    """지금 Tools.shelf 에서 (숨김 여부, 하위 메뉴 경로) 를 읽는다.

    Tools.shelf 가 없으면 보임/최상위로 본다 - `create_hda` 가 처음 구울 때
    아직 만들지 않는 상태다. `<contextNetType>` 이 하나도 없으면 어느
    패인/네트워크에도 나타나지 않는다(실측) - 이걸로 hidden 을 판단한다.
    """
    sections = definition.sections()
    if "Tools.shelf" not in sections:
        return False, []
    try:
        text = sections["Tools.shelf"].contents()
    except (UnicodeDecodeError, hou.OperationFailed):
        return False, []
    contexts = re.findall(r"<contextNetType>(.*?)</contextNetType>", text)
    submenu_match = re.search(r"<toolSubmenu>(.*?)</toolSubmenu>", text, re.S)
    submenu = _xml_unescape(submenu_match.group(1)).split("/") if submenu_match else []
    return not contexts, submenu


def _build_tools_shelf(category: str, submenu: list[str], hidden: bool) -> str:
    """정의의 기본 Tab 메뉴 항목을 표준 Tools.shelf XML 로 다시 짠다.

    이 스키마는 손으로 지어낸 것이 아니다 - 이 기계에 설치된 Houdini 22.0.368
    번들 HDA 의 실제 Tools.shelf 내용을 hython 으로 읽어 확인했다
    (Dop agentarcingcliplayer, Cop adjacency_attribsample, Cop2 anaglyph,
    Chop constraintbegin 등). `hou.shelves.newTool(hda_definition=...)` 는
    겉보기와 달리 정의 파일에 실제로 저장되지 않아(실측) 쓰지 않는다 - 섹션
    텍스트를 직접 쓴다.

    실측으로 확인한 것 두 가지가 이전 버전과 다르다:

    1. `<contextNetType>` 은 `viewer` 쪽 toolMenuContext 에만 있다. `network`
       쪽은 `<contextOpType>$HDA_TABLE_AND_NAME</contextOpType>` 만 갖고
       `<contextNetType>` 이 없다(hidden 인 Chop/constraintbegin 도 마찬가지
       - `<contextNetType>` 이 그대로 있는데 nt.hidden() 은 True 였다. 즉
       Tools.shelf 의 `<contextNetType>` 유무와 `hou.NodeType.hidden()` 은
       서로 다른 메커니즘이다).
    2. 그래서 `hidden=True` 일 때는 `<contextNetType>` 만 비우는 게 아니라
       `network` toolMenuContext 블록 자체를 통째로 뺀다 - 안 그러면
       `<contextOpType>` 때문에 네트워크 뷰 Tab 메뉴에는 여전히 뜰 수 있다.
    3. Cop2 는 viewer 쪽 이름이 "viewer" 가 아니라 "cop_viewer" 다
       (`VIEWER_CONTEXT_NAME`).

    `hidden` 은 이 섹션(디스크에 저장, 설치·리로드 후에도 남는다)과 별개로
    `set_hda_options` 가 `hou.NodeType.setHidden()` 도 함께 불러 이번 세션에
    바로 반영한다(그쪽은 세션에만 남는다 - `decisions_notes` 참고).

    한 번 부르면 Tools.shelf 전체를 이 템플릿으로 **덮어쓴다**. 손으로 더
    복잡한 툴을 넣어 뒀다면 `set_hda_section` 으로 직접 관리하세요.
    """
    net_type = TAB_MENU_CONTEXT.get(category)
    if net_type is None:
        raise ValueError(
            f"{category} 카테고리는 Tab 메뉴 위치를 알 수 없습니다. "
            f"쓸 수 있는 것: {', '.join(sorted(TAB_MENU_CONTEXT))}"
        )
    viewer_name = VIEWER_CONTEXT_NAME.get(category, "viewer")
    submenu_tag = (
        f"<toolSubmenu>{_xml_escape('/'.join(submenu))}</toolSubmenu>" if submenu else ""
    )
    module = TAB_MENU_TOOLUTILS.get(category)
    script = (
        f"import {module}\n{module}.genericTool(kwargs, '$HDA_NAME')"
        if module
        else 'hou.pwd().createNode("$HDA_NAME")'
    )
    if hidden:
        viewer_block = f'<toolMenuContext name="{viewer_name}">\n    </toolMenuContext>'
        network_block = ""
    else:
        viewer_block = (
            f'<toolMenuContext name="{viewer_name}">\n'
            f"      <contextNetType>{net_type}</contextNetType>\n"
            f"    </toolMenuContext>"
        )
        network_block = (
            '<toolMenuContext name="network">\n'
            "      <contextOpType>$HDA_TABLE_AND_NAME</contextOpType>\n"
            "    </toolMenuContext>"
        )
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<shelfDocument>
  <tool name="$HDA_DEFAULT_TOOL" label="$HDA_LABEL" icon="$HDA_ICON">
    {viewer_block}
    {network_block}
    {submenu_tag}
    <script scriptType="python"><![CDATA[{script}]]></script>
  </tool>
</shelfDocument>
"""


@tool()
@undoable("Set HDA options")
def set_hda_options(
    target: str,
    preferred: bool | None = None,
    hidden: bool | None = None,
    tab_submenu: list[str] | None = None,
    min_inputs: int | None = None,
    max_inputs: int | None = None,
    label: str | None = None,
    icon: str | None = None,
) -> dict[str, Any]:
    """이미 있는 HDA 정의의 메타데이터를 고친다. `create_hda` 는 구울 때만 이걸 정했다.

    `min_inputs`/`max_inputs` 를 잘못 잡아도 지금까지는 다시 굽는 것 말고
    길이 없었다(`setMinNumInputs`/`setMaxNumInputs` 가 있는데도).

    `hidden`/`tab_submenu` 는 정의 안의 `Tools.shelf` 섹션을 표준 템플릿으로
    다시 써서 반영한다 - 손으로 커스터마이즈한 Tools.shelf 가 있으면 그 내용은
    사라진다. 그럴 때는 `hda_sections`/`get_hda_section` 으로 먼저 백업하고
    `set_hda_section` 으로 직접 관리하세요.

    `hidden` 은 두 가지를 같이 한다: Tools.shelf 를 다시 써서 **다음** 설치/
    리로드에도 남게 하고, `hou.NodeType.setHidden()` 도 함께 불러 **이번
    세션**에 바로 반영한다(HOM 에 `NodeType.hidden()`/`setHidden()` 이 있다 -
    실측으로 확인했다. 단 `ophide` 와 같은 성격이라 세션에만 남고 Tools.shelf
    처럼 파일에 저장되지 않는다). 결과의 `session_hidden` 이 이 세션에서
    `nt.hidden()` 이 지금 뭘 돌려주는지다. Tab 메뉴에 실제로 반영됐는지는 GUI
    에서 확인하세요.

    Args:
        target: HDA 인스턴스의 노드 경로거나 노드 타입 이름.
        preferred: True 면 같은 이름의 여러 버전 중 이 정의를 기본으로 쓴다.
        hidden: True 면 Tab 메뉴에서 숨긴다. False 면 보이게 한다.
        tab_submenu: Tab 메뉴 하위 경로. 예: ["Krafton", "Walls"]. 빈 목록을
            주면 최상위에 둔다.
        min_inputs: 최소 입력 개수.
        max_inputs: 최대 입력 개수.
        label: Tab 메뉴/노드 헤더에 뜨는 이름. 영어로. `create_hda` 의 label 과
            같은 자리(`setDescription`)다.
        icon: 아이콘 이름. 예: SOP_box
    """
    definition = require_definition(target)
    changed: dict[str, Any] = {}

    if preferred is not None:
        definition.setIsPreferred(preferred)
        changed["preferred"] = preferred
    if min_inputs is not None:
        definition.setMinNumInputs(min_inputs)
        changed["min_inputs"] = min_inputs
    if max_inputs is not None:
        definition.setMaxNumInputs(max_inputs)
        changed["max_inputs"] = max_inputs
    if label is not None:
        definition.setDescription(label)
        changed["label"] = label
    if icon is not None:
        definition.setIcon(icon)
        changed["icon"] = icon
    session_hidden: bool | None = None
    if hidden is not None or tab_submenu is not None:
        was_hidden, was_submenu = _current_tab_menu(definition)
        new_hidden = was_hidden if hidden is None else hidden
        new_submenu = was_submenu if tab_submenu is None else list(tab_submenu)
        definition.addSection(
            "Tools.shelf",
            _build_tools_shelf(
                definition.nodeTypeCategory().name(), new_submenu, new_hidden
            ),
        )
        changed["hidden"] = new_hidden
        changed["tab_submenu"] = new_submenu
        node_type = definition.nodeType()
        if node_type is not None:
            node_type.setHidden(new_hidden)
            session_hidden = node_type.hidden()

    if not changed:
        raise ValueError(
            "바꿀 값을 하나도 주지 않았습니다. preferred/hidden/tab_submenu/"
            "min_inputs/max_inputs/label/icon 중 하나 이상을 주세요."
        )

    saved = persist(definition)
    result: dict[str, Any] = {
        "definition": definition_summary(definition),
        "changed": changed,
        "saved_to": saved,
    }
    if session_hidden is not None:
        result["session_hidden"] = session_hidden
    return result
