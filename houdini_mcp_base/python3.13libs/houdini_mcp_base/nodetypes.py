"""Look up node types before creating them: catalog, parameters, ports and help.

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
            f"No such category: {name}."
            + (f" Did you mean: {', '.join(close)}." if close else "")
            + f" Available: {', '.join(sorted(cats))}"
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
        f"No node type {category}/{type_name}."
        + (f" Similar: {', '.join(close)}." if close else "")
        + f" Search with list_node_types(category={category!r}, query='<what you want to do>')."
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
            menu_extra["dynamic_menu"] = "Create the node, then look with parm_info."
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
            f"Could not place {node_type.category().name()}/{node_type.name()} temporarily, so its ports "
            f"were not read (a type that can only be created in a specific network). Create it in a real "
            f"network, then look at `ports` in node_info."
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
    """Find node types available in a category. Call it first when you do not know which node to use.

    Two ways to search:

    - `pattern`: wildcard on name or label, e.g. "copy*", "*scatter*".
    - `query`: keywords for what you want to do. Searches the installed help summary, tags
      and Tab-menu location (e.g. "Geometry/Copying"), e.g. "fracture", "hair guide",
      "loop retime".

    Each result carries the help's first line (summary) and Tab-menu location, so you can
    choose without knowing names. After choosing, use `node_type_info` for parameters and
    inputs/outputs.

    If `parent` is a network path, the category that can be created inside it is chosen
    automatically.

    Args:
        category: Sop / Object / Dop / Cop / Top / Chop / Driver / Lop / Vop etc.
            A wrong value returns the valid list. Ignored if parent is given.
        pattern: Wildcard on name or label, case-insensitive.
        query: Keywords for what you want to do, separated by spaces.
        offset: Result to start from. If truncated, increase offset to see the next page.
        limit: Results per call. Max 200.
        parent: Network path where the node will be created, e.g. /obj/geo1 -> Sop.
        include_hidden: Include hidden and deprecated types.
        match: Whether a result must contain any (any) or all (all) query keywords.
    """
    if parent:
        network = require(parent)
        child_category = network.childTypeCategory()
        if child_category is None:
            raise ValueError(f"{parent} is not a network that can contain nodes.")
        category = child_category.name()
    if not 1 <= limit <= MAX_TYPES:
        raise ValueError(f"limit must be between 1 and {MAX_TYPES}: {limit}")
    if offset < 0:
        raise ValueError(f"offset must be 0 or greater: {offset}")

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
            "No matching types. Try a more general query (e.g. 'break', 'copy'), "
            "leave pattern as '*', or look in another category."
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
    """Parameters, inputs/outputs and help of a node type, before creating any node.

    Creates no node, so the scene is untouched. Vector parameters are expanded to component
    names - `rad1`/`rad2` rather than `rad` - so they can go straight into set_parms. A name
    given without a version (`copytopoints`) resolves to the default version Houdini picks.

    Input/output port labels are included. On nodes with several inputs, such as RBD Bullet
    Solver, wiring without knowing which input is constraints and which is colliders fails
    silently.

    For shader (Vop) and Copernicus (Cop) types, `ports` also gives each port's name and
    data type (Mono/RGB/UV/ID, float/color/surface ...). Names alone do not say what each
    output is (worleynoise outputs dist1/dist2/border (Mono), center (UV), id (ID)), and
    connect_nodes refuses mismatched types. A temporary node is placed without undo, read
    and deleted immediately. A ROP in the Cop category (rop_image) has no types, reported in
    `ports.note`.

    Help is read from the installed nodes.zip (built-in nodes have empty embedded help).
    With `include_help="parms"` each parameter gets a description (`help`).

    Args:
        category: Sop / Object / Dop / Vop / Cop etc.
        type_name: Node type name, e.g. tube, copytopoints::2.0, mtlxstandard_surface, worleynoise.
        parm_pattern: Parameter name wildcard; several may be separated by spaces,
            e.g. "rad* height cols". Default: all.
        detailed: If True, also return menu items, ranges, tooltips and conditional
            disable expressions (DisableWhen).
        include_help: none / summary (summary and tags) / parms (parameter descriptions) /
            inputs (input/output descriptions) / all.
        search: Words to find in parameter name, label, folder and help; several separated
            by spaces (OR), e.g. "velocity", "substep".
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
            f"Showing {MAX_PARMS} of {len(parms)} parameters. Narrow with parm_pattern or search."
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
