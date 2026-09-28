"""노드 타입을 만들기 전에 알아보는 툴들.

노드를 만들어 봐야만 파라미터 이름을 알 수 있으면 작업이 느려진다. 실제로 성을
만들 때 `tube` 의 `rad1` 이 위쪽인지 아래쪽인지 몰라 원뿔을 거꾸로 붙였고,
Houdini 문서에는 `rad1`/`rad2` 가 아예 없다 - 라벨 "Radius" 하나뿐이다.

여기 있는 툴은 노드를 만들지 않고 타입 정의에서 직접 읽는다. 씬을 건드리지
않으므로 마음껏 조회해도 된다.

노드가 무엇을 하는지는 설치본의 도움말(`$HFS/houdini/help/nodes.zip`)에서 읽는다
(helpdocs 모듈). 컴파일된 빌트인은 embeddedHelp() 가 비어 있기 때문이다.
"하려는 일 -> 노드 타입" 은 `list_node_types(query=...)` 가 도움말 요약·태그·Tab
메뉴 위치까지 뒤져 찾는다 - 외부 서비스 없이 설치본 안에서 끝난다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import fnmatch
from pathlib import Path
from typing import Any, Literal

import hou

from houdini_mcp import tool

from . import _ports, helpdocs, paths
from ._common import require, suggest

MAX_TYPES = 200
"""한 번에 돌려줄 노드 타입 수 상한. Sop 만 1,690개라 전부 주면 읽히지 않는다."""

MAX_MENU = 40

MAX_PARMS = 250
"""node_type_info 가 한 번에 줄 파라미터 수. pyrosolver 처럼 수백 개인 타입이 있다."""

# 벡터 파라미터의 성분 접미사. 템플릿은 튜플 이름(`rad`)만 주므로 실제 이름
# (`rad1`, `rad2`)을 이 규칙으로 편다. Sop 1,690개 전수로 검증했다.
SUFFIX = {
    "Base1": lambda i: str(i + 1),
    "XYZW": lambda i: "xyzw"[i],
    "XYWH": lambda i: "xywh"[i],
    "UVW": lambda i: "uvw"[i],
    "RGBA": lambda i: "rgba"[i],
    "MinMax": lambda i: ("min", "max")[i],
    "MaxMin": lambda i: ("max", "min")[i],
    "StartEnd": lambda i: ("start", "end")[i],
    "BeginEnd": lambda i: ("begin", "end")[i],
}

UI_ONLY = ("Separator", "Label", "FolderSet")
MULTIPARM_FOLDERS = ("MultiparmBlock", "ScrollingMultiparmBlock", "TabbedMultiparmBlock")


def _category(name: str) -> Any:
    cats = hou.nodeTypeCategories()
    if name not in cats:
        close = suggest(name, cats)
        raise ValueError(
            f"그런 카테고리가 없습니다: {name}."
            + (f" 혹시: {', '.join(close)}." if close else "")
            + f" 쓸 수 있는 것: {', '.join(sorted(cats))}"
        )
    return cats[name]


def _find_type(category: str, type_name: str) -> Any:
    """타입을 찾는다. 버전 없이 준 이름은 Houdini 가 고르는 기본 버전으로 푼다."""
    cat = _category(category)
    types = cat.nodeTypes()
    if type_name in types:
        return types[type_name]
    # 버전이 붙은 것만 있으면(voronoifracture::3.0) Houdini 의 선호 순서로 고른다.
    versioned = [t for n, t in types.items() if n.split("::")[0] == type_name]
    if versioned:
        order = versioned[0].namespaceOrder()
        for name in order:
            if name in types:
                return types[name]
        return sorted(versioned, key=lambda t: t.name())[-1]
    close = suggest(type_name, types)
    by_label = {t.description().lower(): n for n, t in types.items()}
    close += [by_label[label] for label in suggest(type_name.lower(), by_label)]
    close = list(dict.fromkeys(close))[:5]
    raise ValueError(
        f"{category}/{type_name} 노드 타입이 없습니다."
        + (f" 비슷한 것: {', '.join(close)}." if close else "")
        + f" list_node_types(category={category!r}, query='<하려는 일>') 로 찾아보세요."
    )


def _expand(template: Any) -> tuple[list[str], str | None]:
    count = template.numComponents()
    if count <= 1:
        return [template.name()], None
    getter = getattr(template, "namingScheme", None)
    if getter is None:
        return [template.name()], None
    scheme = str(getter()).rsplit(".", 1)[-1]
    maker = SUFFIX.get(scheme)
    return ([template.name() + maker(i) for i in range(count)], scheme) if maker else (
        [template.name()], scheme
    )


def _is_multiparm(entry: Any) -> bool:
    getter = getattr(entry, "folderType", None)
    if getter is None:
        return False
    try:
        return str(getter()).rsplit(".", 1)[-1] in MULTIPARM_FOLDERS
    except hou.OperationFailed:
        return False


def _walk(entries: Any, folder: tuple[str, ...] = (), multi: bool = False):
    for entry in entries:
        if entry.type() == hou.parmTemplateType.Folder:
            if _is_multiparm(entry):
                yield "/".join(folder), entry, False
            yield from _walk(entry.parmTemplates(), folder + (entry.label(),),
                             multi or _is_multiparm(entry))
        else:
            yield "/".join(folder), entry, multi


def _describe(template: Any, folder: str, multi: bool, detailed: bool) -> list[dict[str, Any]]:
    default_getter = getattr(template, "defaultValue", None)
    default = default_getter() if default_getter else None

    menu = None
    menu_extra: dict[str, Any] = {}
    if detailed and hasattr(template, "menuItems"):
        try:
            items = list(template.menuItems() or [])
        except hou.OperationFailed:
            items = []
        if items:
            labels = list(template.menuLabels() or [])
            menu = [{"value": v, "label": labels[i] if i < len(labels) else v}
                    for i, v in enumerate(items[:MAX_MENU])]
            if len(items) > MAX_MENU:
                menu_extra["menu_truncated"] = len(items)
        elif getattr(template, "itemGeneratorScript", lambda: "")():
            # 스크립트로 채우는 메뉴는 인스턴스가 있어야 채워진다.
            menu_extra["dynamic_menu"] = "노드를 만든 뒤 parm_info 로 보세요."
    help_text = ""
    if detailed:
        try:
            help_text = template.help() or ""
        except (hou.OperationFailed, AttributeError):
            help_text = ""

    conditionals = None
    if detailed:
        getter = getattr(template, "conditionals", None)
        if getter:
            try:
                raw = getter()
            except hou.OperationFailed:
                raw = None
            if raw:
                conditionals = {str(k).rsplit(".", 1)[-1]: v for k, v in raw.items()}

    names, scheme = _expand(template)
    out = []
    for index, name in enumerate(names):
        record: dict[str, Any] = {
            "name": name,
            "label": template.label(),
            "type": type(template).__name__.replace("ParmTemplate", "").lower(),
        }
        if isinstance(default, (tuple, list)):
            record["default"] = default[index] if index < len(default) else None
        elif default is not None:
            record["default"] = default
        if len(names) > 1:
            record["tuple"] = template.name()
            record["component"] = index
            record["naming_scheme"] = scheme
        if folder:
            record["folder"] = folder
        if multi:
            record["multiparm"] = True
        if menu:
            record["menu"] = menu
        record.update(menu_extra)
        if help_text:
            record["tooltip"] = help_text
        if detailed:
            for key, getter in (("min", "minValue"), ("max", "maxValue")):
                method = getattr(template, getter, None)
                if method is not None:
                    try:
                        record[key] = method()
                    except hou.OperationFailed:
                        pass
        if conditionals:
            record["conditionals"] = conditionals
        out.append(record)
    return out


_LABEL_HOSTS = {
    "Sop": ("/obj", "geo"),
    "Object": ("/obj", None),
    "Dop": ("/obj", "dopnet"),
    "Chop": ("/obj", "chopnet"),
    "Top": ("/obj", "topnet"),
    "Lop": ("/stage", None),
    "Driver": ("/out", None),
    "Cop": ("/obj", "copnet"),
    "Cop2": ("/obj", "cop2net"),
    "Vop": ("/mat", None),
}
"""컴파일 노드의 라벨을 읽으려고 임시 인스턴스를 놓을 자리. 카테고리 -> (부모, 감쌀 네트워크)."""


def _port_labels(node_type: Any) -> dict[str, Any]:
    """입출력 포트 라벨.

    노드 타입에는 라벨을 주는 API 가 없다(실측 - inputLabels 는 노드 인스턴스에만
    있다). HDA 는 DialogScript 의 inputlabel/outputlabel 줄에서 읽고, 컴파일 노드는
    Undo 를 끈 채 임시 노드를 놓아 읽은 뒤 지운다. DialogScript 에는 쓰이지 않는
    "Sub-Network Input #4" 같은 줄도 있어 최대 포트 수로 자른다.
    """
    definition = node_type.definition()
    if definition is not None:
        section = definition.sections().get("DialogScript")
        text = section.contents() if section is not None else ""
        inputs = _dialog_labels(text, "inputlabel", node_type.maxNumInputs())
        outputs = _dialog_labels(text, "outputlabel", node_type.maxNumOutputs())
        # 한쪽만 적힌 HDA 가 흔하다(connectadjacentpieces 는 inputlabel 만 있다).
        # 빈 쪽을 []로 두면 출력이 없는 노드로 읽히므로 임시 노드로 채운다.
        missing_in = not inputs and node_type.maxNumInputs() > 0
        missing_out = not outputs and node_type.maxNumOutputs() > 0
        if not missing_in and not missing_out:
            return {"input_labels": inputs, "output_labels": outputs}
        if inputs or outputs:
            placed = _placed_labels(node_type)
            return {
                "input_labels": inputs if not missing_in else placed["input_labels"],
                "output_labels": outputs if not missing_out else placed["output_labels"],
            }

    return _placed_labels(node_type)


def _with_placed(node_type: Any, read: Any) -> Any:
    """Undo 를 끈 채 임시 노드를 놓아 read(node) 를 부르고 지운다. 놓을 수 없으면 None."""
    host = _LABEL_HOSTS.get(node_type.category().name())
    if host is None:
        return None
    root_path, wrapper = host
    root = hou.node(root_path)
    if root is None:
        return None
    container = None
    node = None
    try:
        with hou.undos.disabler():
            if wrapper is not None:
                container = root.createNode(wrapper, "hmcp_labels_tmp")
                parent = container
            else:
                parent = root
            node = parent.createNode(node_type.name(), "hmcp_labels_tmp_node")
            return read(node)
    except hou.Error:
        return None
    finally:
        with hou.undos.disabler():
            if container is not None:
                container.destroy()
            elif node is not None:
                try:
                    node.destroy()
                except hou.Error:
                    pass


def _placed_labels(node_type: Any) -> dict[str, Any]:
    """Undo 를 끈 채 임시 노드를 놓아 라벨을 읽고 지운다."""
    labels = _with_placed(node_type, lambda node: {
        "input_labels": list(node.inputLabels())[: max(node_type.maxNumInputs(), 0)][:16],
        "output_labels": list(node.outputLabels())[:16],
    })
    return labels or {"input_labels": None, "output_labels": None}


TYPED_PORT_CATEGORIES = ("Vop", "Cop")
"""포트에 데이터 타입이 있는 카테고리. 이 둘만 node_type_info 가 ports 를 준다."""


def _typed_ports(node_type: Any) -> dict[str, Any]:
    """VOP·COP 타입의 입출력 포트 이름과 데이터 타입. 임시 노드를 놓아 읽는다.

    타입 정의에는 포트 데이터 타입을 주는 API 가 없다. 쿡하지 않아도 이름·타입은
    읽힌다(file COP 처럼 경로 없이는 쿡이 실패하는 것도 있다).
    """
    placed = _with_placed(node_type, lambda node: _ports.ports(node, connections=False))
    if placed is None:
        return {"ports": None, "ports_note": (
            f"{node_type.category().name()}/{node_type.name()} 를 임시로 놓지 못해 포트를 읽지 "
            f"못했습니다(특정 네트워크 안에서만 만들어지는 타입). 실제 네트워크에 만든 뒤 "
            f"node_info 의 ports 로 보세요."
        )}
    return {"ports": placed}


def _dialog_labels(text: str, keyword: str, count: int) -> list[str]:
    import re

    labels: dict[int, str] = {}
    for match in re.finditer(rf"^\s*{keyword}\s+(\d+)\s+(.+?)\s*$", text, re.M):
        index = int(match.group(1)) - 1
        if 0 <= index < count:
            labels[index] = match.group(2).strip().strip('"')
    if not labels:
        return []
    return [labels.get(i, "") for i in range(min(count, max(labels) + 1))]


def _origin(node_type: Any) -> dict[str, Any]:
    """배포 출처. definition() 이 None 이면 빌트인이라는 단순 분류로는 안 된다.

    SideFX 공식 노드 상당수가 $HFS 안의 HDA 로 배포되므로, 외부 패키지와
    구분하려면 라이브러리 경로를 봐야 한다.
    """
    definition = node_type.definition()
    if definition is None:
        return {"source": "builtin_compiled"}
    library = Path(definition.libraryFilePath())
    if any("sidefx_packages" in part for part in library.parts):
        source = "package_hda"
    elif paths.is_inside(library, paths.to_path("$HFS")):
        source = "builtin_hda"
    else:
        source = "user_hda"
    return {"source": source, "library": library.name}


def _search_text(category: str, name: str, node_type: Any) -> tuple[str, dict[str, Any]]:
    """의도 검색에 쓸 글과, 결과에 붙일 설명(도움말 첫 줄·태그·Tab 메뉴)."""
    summary, tags = helpdocs.summary_line(node_type)
    menu = helpdocs.tab_menu(category, name)
    extra: dict[str, Any] = {}
    if summary:
        extra["summary"] = summary
    if tags:
        extra["tags"] = tags
    if menu:
        extra["tab_menu"] = list(menu)
    text = " ".join([summary, " ".join(tags), " ".join(menu)])
    return text.lower(), extra


QueryMode = Literal["any", "all"]


@tool()
def list_node_types(
    category: str = "Sop",
    pattern: str = "*",
    query: str | None = None,
    offset: int = 0,
    limit: int = MAX_TYPES,
    parent: str | None = None,
    include_hidden: bool = False,
    match: QueryMode = "any",
) -> dict[str, Any]:
    """카테고리에서 쓸 수 있는 노드 타입을 찾는다. 무슨 노드를 써야 할지 모를 때 먼저 부른다.

    두 가지로 찾는다.

    - `pattern`: 이름이나 라벨에 대한 와일드카드. 예: "copy*", "*scatter*"
    - `query`: 하려는 일을 키워드로. 설치본 도움말의 요약·태그와 Tab 메뉴 위치
      (예: "Geometry/Copying")까지 뒤진다. 예: "fracture", "hair guide", "loop retime"

    결과마다 도움말 첫 줄(summary)과 Tab 메뉴 위치를 붙이므로 이름을 몰라도 고를 수
    있다. 고른 뒤에는 `node_type_info` 로 파라미터와 입출력을 본다.

    `parent` 에 네트워크 경로를 주면 그 안에 만들 수 있는 카테고리를 알아서 고른다.

    Args:
        category: Sop / Object / Dop / Cop / Top / Chop / Driver / Lop / Vop 등.
            틀리면 쓸 수 있는 목록을 알려 준다. parent 를 주면 무시한다.
        pattern: 이름이나 라벨에 대한 와일드카드. 대소문자를 가리지 않는다.
        query: 하려는 일의 키워드. 공백으로 여러 개를 준다.
        offset: 몇 번째 결과부터 줄지. truncated 이면 offset 을 늘려 다음을 본다.
        limit: 한 번에 줄 개수. 최대 200.
        parent: 노드를 만들 네트워크 경로. 예: /obj/geo1 -> Sop
        include_hidden: 숨김·폐기 노드까지 포함한다.
        match: query 의 키워드를 하나라도(any) 또는 전부(all) 포함해야 하는지.
    """
    if parent:
        network = require(parent)
        child_category = network.childTypeCategory()
        if child_category is None:
            raise ValueError(f"{parent} 는 안에 노드를 둘 수 있는 네트워크가 아닙니다.")
        category = child_category.name()
    if not 1 <= limit <= MAX_TYPES:
        raise ValueError(f"limit 은 1 이상 {MAX_TYPES} 이하여야 합니다: {limit}")
    if offset < 0:
        raise ValueError(f"offset 은 0 이상이어야 합니다: {offset}")

    words = [w.lower() for w in (query or "").split() if w]
    lowered = pattern.lower()
    types = _category(category).nodeTypes()
    matched = []
    for name, node_type in sorted(types.items()):
        if not include_hidden and (node_type.hidden() or node_type.deprecated()):
            continue
        label = node_type.description()
        if not (fnmatch.fnmatchcase(name.lower(), lowered) or fnmatch.fnmatchcase(label.lower(), lowered)):
            continue
        if "/" in name:
            # 다른 HDA 안에서만 쓰는 내부 타입(Sop/rbdmaterialfracture::2.0::...)은 만들 수 없다.
            continue
        entry: dict[str, Any] = {"name": name, "label": label}
        if words:
            text, extra = _search_text(category, name, node_type)
            title = f"{name} {label}".lower()
            hits = [w for w in words if w in title or w in text]
            if not hits or (match == "all" and len(hits) < len(words)):
                continue
            # 이름·라벨에 걸린 말은 도움말에만 걸린 말보다 무겁게 친다.
            entry["score"] = sum(2 if w in title else 1 for w in hits)
            entry.update(extra)
        if node_type.deprecated():
            entry["deprecated"] = True
        if node_type.hidden():
            entry["hidden"] = True
        matched.append(entry)

    if words:
        matched.sort(key=lambda e: (-e["score"], e["name"]))
    page = matched[offset: offset + limit]
    if not words:
        # 검색 없이 훑을 때도 무엇을 하는 노드인지 알 수 있게 한 줄씩 붙인다.
        for entry in page:
            summary, _tags = helpdocs.summary_line(types[entry["name"]])
            if summary:
                entry["summary"] = summary
    for entry in page:
        entry["origin"] = _origin(types[entry["name"]])["source"]

    total = len(matched)
    result: dict[str, Any] = {
        "category": category,
        "pattern": pattern,
        "query": query,
        "total": total,
        "offset": offset,
        "types": page,
        "truncated": offset + len(page) < total,
    }
    if result["truncated"]:
        result["next_offset"] = offset + len(page)
    if not total:
        result["hint"] = (
            "맞는 타입이 없습니다. query 를 더 일반적인 말로 바꾸거나(예: 'break', 'copy'), "
            "pattern 을 '*' 로 두거나, 다른 category 를 보세요."
        )
        result["categories"] = sorted(hou.nodeTypeCategories())
    return result


HelpPart = Literal["none", "summary", "parms", "inputs", "all"]


@tool()
def node_type_info(
    category: str,
    type_name: str,
    parm_pattern: str = "*",
    detailed: bool = False,
    include_help: HelpPart = "summary",
    search: str | None = None,
) -> dict[str, Any]:
    """노드를 만들기 전에 그 타입의 파라미터·입출력·도움말을 본다.

    노드를 만들지 않으므로 씬을 건드리지 않는다. 벡터 파라미터는 성분 이름으로
    펼쳐서 준다 - `rad` 가 아니라 `rad1`/`rad2` 로 나오므로 set_parms 에 그대로
    쓸 수 있다. 버전 없이 준 이름(`copytopoints`)은 Houdini 가 고르는 기본 버전으로 푼다.

    입출력 포트 라벨도 준다. RBD Bullet Solver 처럼 입력이 여럿인 노드는 몇 번이
    제약이고 몇 번이 충돌체인지 모르고 이으면 조용히 틀린다.

    셰이더(Vop)와 Copernicus(Cop) 타입은 `ports` 로 입출력 포트의 이름과 데이터 타입
    (Mono/RGB/UV/ID, float/color/surface ...)까지 준다. 이름만으로는 몇 번 출력이
    무엇인지 알 수 없고(worleynoise 의 출력은 dist1/dist2/border(Mono), center(UV),
    id(ID)), 타입이 안 맞으면 connect_nodes 가 거절한다. 임시 노드를 Undo 없이 놓아
    읽고 바로 지운다. Cop 카테고리의 ROP(rop_image)은 타입이 없어 `ports.note` 로 알린다.

    도움말은 설치본의 nodes.zip 에서 읽는다(빌트인은 내장 도움말이 비어 있다).
    `include_help="parms"` 면 파라미터마다 설명(`help`)을 붙인다.

    Args:
        category: Sop / Object / Dop / Vop / Cop 등.
        type_name: 노드 타입 이름. 예: tube, copytopoints::2.0, mtlxstandard_surface, worleynoise
        parm_pattern: 파라미터 이름 와일드카드. 공백으로 여러 개를 줄 수 있다.
            예: "rad* height cols". 기본은 전부.
        detailed: True 면 메뉴 항목·범위·툴팁·조건부 활성식(DisableWhen)까지 준다.
        include_help: none / summary(요약·태그) / parms(파라미터 설명) /
            inputs(입출력 설명) / all.
        search: 파라미터 이름·라벨·폴더·도움말에서 찾을 말. 공백으로 여러 개(OR).
            예: "velocity", "substep"
    """
    patterns = [p.lower() for p in parm_pattern.split()] or ["*"]
    words = [w.lower() for w in (search or "").split() if w]
    node_type = _find_type(category, type_name)

    doc = helpdocs.node_help(node_type) if include_help != "none" or words else None
    parm_help = helpdocs.parm_help_map(node_type, doc) if doc else {}

    parms: list[dict[str, Any]] = []
    for folder, template, multi in _walk(node_type.parmTemplateGroup().entries()):
        if type(template).__name__.replace("ParmTemplate", "") in UI_ONLY:
            continue
        for record in _describe(template, folder, multi, detailed):
            if not any(fnmatch.fnmatchcase(record["name"].lower(), p) for p in patterns):
                continue
            text = parm_help.get(record.get("tuple") or record["name"]) or parm_help.get(record["name"], "")
            if words:
                haystack = " ".join([
                    record["name"], record["label"], record.get("folder", ""),
                    record.get("tooltip", ""), text,
                ]).lower()
                if not any(w in haystack for w in words):
                    continue
            if text and include_help in ("parms", "all"):
                record["help"] = text
            parms.append(record)

    shown = parms[:MAX_PARMS]
    info: dict[str, Any] = {
        "node_type": f"{category}/{node_type.name()}",
        "label": node_type.description(),
        "inputs": {"min": node_type.minNumInputs(), "max": node_type.maxNumInputs()},
        "outputs": node_type.maxNumOutputs(),
        **_port_labels(node_type),
        **(_typed_ports(node_type) if node_type.category().name() in TYPED_PORT_CATEGORIES else {}),
        "deprecated": bool(node_type.deprecated()),
        "hidden": bool(node_type.hidden()),
        "parm_count": len(parms),
        "parms": shown,
    }
    if node_type.name() != type_name:
        info["resolved_from"] = type_name
    if len(parms) > MAX_PARMS:
        info["truncated"] = (
            f"파라미터 {len(parms)}개 중 {MAX_PARMS}개만 보입니다. parm_pattern 이나 search 로 좁히세요."
        )
    info.update(_origin(node_type))
    menu = helpdocs.tab_menu(node_type.category().name(), node_type.name())
    if menu:
        info["tab_menu"] = list(menu)
    if include_help != "none":
        info["help"] = _help_block(node_type, doc, include_help)
    if node_type.deprecated():
        try:
            info["deprecation"] = node_type.deprecationInfo()
        except hou.OperationFailed:
            pass
    return info


def _help_block(node_type: Any, doc: dict[str, Any] | None, part: str) -> dict[str, Any]:
    if doc is None:
        out: dict[str, Any] = {"available": False}
        try:
            url = node_type.defaultHelpUrl() or ""
        except hou.OperationFailed:
            url = ""
        if url:
            out["help_url"] = url
        return out
    block: dict[str, Any] = {
        "source": doc["source"],
        "summary": doc["summary"],
        "tags": doc["tags"],
    }
    if part in ("inputs", "all"):
        block["inputs"] = [{"label": i["label"], "help": i["help"]} for i in doc["inputs"]]
        block["outputs"] = [{"label": i["label"], "help": i["help"]} for i in doc["outputs"]]
    if part == "all":
        block["parameters"] = doc["parameters"][:MAX_PARMS]
    return block
