"""wrangle 의 ch() 계열 호출을 스페어 파라미터로 만들고, ch() 참조가 풀리는지 보고,
쓴 어트리뷰트의 간단한 통계를 낸다. 툴은 없다 - `wrangle` 모듈이 create_wrangle/
update_wrangle/diagnose_wrangle 에서 쓴다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import re
from typing import Any

import hou

from .validate import ELEMENT_CLASSES

_VALID_PARM_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
"""스페어 파라미터로 만들 수 있는 이름. Houdini 파라미터 이름 규칙과 같다 -
문자/밑줄로 시작하고 문자·숫자·밑줄만. `/` 가 든 이름(`../ctrl/amp` 같은
다른 노드 파라미터 경로)이나 공백이 든 이름은 여기 걸리지 않는다."""

MAX_SUMMARY_ELEMENTS = 2_000_000
"""어트리뷰트 통계를 낼 때 통째로 파이썬으로 끌어올 값 개수 상한. 넘으면 생략한다."""

GENERATED_FOLDER_PREFIX = "folder_generatedparms_"
GENERATED_LABEL = "Generated Channel Parameters"
"""add_channel_parms 가 만드는 파라미터를 모아 두는 폴더. Houdini 의 "Create spare parameters"
버튼(`vexpressionmenu._addSpareParmsToStandardFolder`, 22.0.368)과 같은 이름·라벨·모양이다 -
`folder_generatedparms_<스니펫 파라미터>`, 머리 없는(blank) Simple 폴더, 스니펫 바로 앞. 그래서
사람이 버튼을 다시 눌러도 같은 폴더를 쓴다. Houdini UI 에 뜨므로 영어로 둔다."""

CHANNEL_PARM_SIZES: dict[str, int] = {"chu": 2, "chv": 3, "chp": 4, "ch2": 4, "ch3": 9, "ch4": 16}
"""ch 계열 함수가 만드는 float 파라미터의 성분 수. 없으면 1(실측, Houdini 의
`vexpressionmenu.ch_size` 와 같다)."""

_ATTRIB_FINDERS = {
    "point": lambda geo, name: geo.findPointAttrib(name),
    "prim": lambda geo, name: geo.findPrimAttrib(name),
    "vertex": lambda geo, name: geo.findVertexAttrib(name),
    "detail": lambda geo, name: geo.findGlobalAttrib(name),
}

_VALUE_GETTERS = {
    ("point", hou.attribData.Float): "pointFloatAttribValues",
    ("point", hou.attribData.Int): "pointIntAttribValues",
    ("prim", hou.attribData.Float): "primFloatAttribValues",
    ("prim", hou.attribData.Int): "primIntAttribValues",
    ("vertex", hou.attribData.Float): "vertexFloatAttribValues",
    ("vertex", hou.attribData.Int): "vertexIntAttribValues",
}
"""클래스별 값 무더기를 통째로 끌어오는 hou.Geometry 메서드 이름. detail 은
값이 하나라 따로 다룬다."""

_COUNTERS = {"point": "pointCount", "prim": "primCount", "vertex": "vertexCount"}


# ---- 어트리뷰트 통계 ------------------------------------------------------


def summarize_attrib(geo: hou.Geometry, run_over: str, name: str) -> dict[str, Any] | None:
    """쓴 어트리뷰트 하나의 min/max/mean. 없으면 None.

    run_over 클래스에서 먼저 찾고 다른 클래스로 떨어진다 - wrangle 은 대개 자기
    run_over 클래스에 쓰지만 꼭 그런 것은 아니다.
    """
    order = [run_over] + [c for c in ELEMENT_CLASSES if c != run_over]
    for cls in order:
        attrib = _ATTRIB_FINDERS[cls](geo, name)
        if attrib is None:
            continue

        if cls == "detail":
            try:
                return {"class": cls, "value": geo.attribValue(name)}
            except hou.OperationFailed:
                return None

        count = getattr(geo, _COUNTERS[cls])()
        if count == 0:
            return {"class": cls, "count": 0}

        getter_name = _VALUE_GETTERS.get((cls, attrib.dataType()))
        if getter_name is None:
            return {"class": cls, "count": count, "note": "String/dict attribute: no statistics computed."}
        if attrib.isArrayType():
            # 배열 어트리뷰트는 *AttribValues 가 OperationFailed("Attribute must support tuple
            # access")를 낸다(22.0 실측). 요약 하나 때문에 툴 전체가 실패하면 안 된다.
            return {"class": cls, "count": count, "note": "Array attribute: no statistics computed."}

        size = attrib.size()
        if count * size > MAX_SUMMARY_ELEMENTS:
            return {"class": cls, "count": count, "note": "Too many values: statistics skipped."}

        try:
            flat = getattr(geo, getter_name)(name)
        except hou.OperationFailed:
            return {"class": cls, "count": count, "note": "Values could not be read: statistics skipped."}
        if not flat:
            return {"class": cls, "count": count}
        columns = [flat[i::size] for i in range(size)] if size > 1 else [flat]
        mins = [min(column) for column in columns]
        maxs = [max(column) for column in columns]
        means = [sum(column) / len(column) for column in columns]
        if size == 1:
            return {"class": cls, "count": count, "min": mins[0], "max": maxs[0], "mean": means[0]}
        return {"class": cls, "count": count, "min": mins, "max": maxs, "mean": means}
    return None


# ---- 스페어 파라미터 자동 생성 --------------------------------------------


def channel_parm_template(entry: dict[str, Any]) -> hou.ParmTemplate:
    """channels() 항목 하나를 스페어 파라미터 템플릿으로.

    Houdini UI 의 "Create Spare Parameters"(`vexpressionmenu.
    createSpareParmsFromChCalls`, 실측)와 같은 타입 규칙을 따른다. 다만 그
    함수는 이름 충돌이 있으면 `hou.ui.displayCustomConfirmation` 으로 확인
    대화상자를 띄운다(실측) - MCP 호출은 사람이 지켜보며 누르고 있지 않으므로
    여기서는 절대 그러지 않는다. 충돌은 만들지 않고 conflicts 로 알린다
    (add_channel_parms 참고).
    """
    name = entry["name"]
    function = entry["function"]
    label = name.replace("_", " ").title()
    if function in ("chramp", "chrampderiv"):
        kind = hou.rampParmType.Color if entry.get("ramp") == "color" else hou.rampParmType.Float
        return hou.RampParmTemplate(name, label, kind)
    if function == "chs":
        return hou.StringParmTemplate(name, label, 1)
    if function == "chsop":
        return hou.StringParmTemplate(
            name, label, 1, string_type=hou.stringParmType.NodeReference
        )
    if function == "chi":
        return hou.IntParmTemplate(name, label, 1)
    if function == "chdict":
        return hou.DataParmTemplate(
            name, label, 1, data_parm_type=hou.dataParmType.KeyValueDictionary
        )
    size = CHANNEL_PARM_SIZES.get(function, 1)
    return hou.FloatParmTemplate(name, label, size, min=0, max=1)


def is_local_name(name: str) -> bool:
    """스페어 파라미터로 만들 수 있는 이름인지. `/` 가 든 경로나 공백 섞인
    이름(`ch("../ctrl/amp")`, `ch("my amp")`)은 이 노드의 파라미터가 될 수
    없으므로 False."""
    return bool(_VALID_PARM_NAME.match(name))


def _target_path(target: hou.Parm | hou.ParmTuple) -> str:
    """파라미터(튜플)의 전체 경로. hou.ParmTuple 에는 path() 가 없다 - `chv("../ctrl/t")` 처럼
    벡터 파라미터를 가리키면 AttributeError 로 툴 전체가 실패했다(툴 로그, 2026-10-06)."""
    if isinstance(target, hou.Parm):
        return target.path()
    return f"{target.node().path()}/{target.name()}"


def resolve_external_ref(node: hou.Node, name: str) -> dict[str, Any]:
    """`/` 가 든 ch() 인자(다른 노드의 파라미터 경로)가 실제로 있는지 본다.

    `node.parm(path)` 는 절대·상대 경로를 모두 이 노드 기준으로 풀어 주지만,
    그 결과를 "노드 본래 파라미터" 충돌로 잘못 보고하면 안 되므로(실제로는
    다른 노드의 파라미터다) 여기서 따로 `hou.parm`(모듈 함수)으로 확인한다.
    절대 경로(`/` 로 시작)는 그대로, 상대 경로는 이 노드 경로에 이어 붙여
    `hou.node().parm()` 과 같은 방식으로 푼다.
    """
    target_path = name if name.startswith("/") else f"{node.path()}/{name}"
    target = hou.parm(target_path) or hou.parmTuple(target_path)
    if target is not None:
        return {"name": name, "resolved": True, "target": _target_path(target)}
    return {
        "name": name,
        "resolved": False,
        "reason": (
            "Looks like a path to another node's parameter, but it was not found. "
            "Check the node path and parameter name. Spare parameters cannot be "
            "created on other nodes for you."
        ),
    }


def apply_channel_values(
    node: hou.Node, values: dict[str, Any]
) -> tuple[list[str], list[dict[str, Any]]]:
    """channel_values 로 받은 초기값을 건다.

    없는 이름은 (skipped, ...) 로, 타입이 안 맞는 값은 (..., invalid) 로 모아
    돌려준다 - 예외를 그대로 던지면 노드는 이미 만들어지고 연결까지 끝난
    뒤라서 깨진 채로 씬에 남는다.
    """
    skipped: list[str] = []
    invalid: list[dict[str, Any]] = []
    for name, value in values.items():
        parm = node.parm(name) or node.parmTuple(name)
        if parm is None:
            skipped.append(name)
            continue
        template = parm.parmTemplate()
        try:
            parm.set(value)
        except (TypeError, hou.Error) as exc:
            invalid.append(
                {
                    "name": name,
                    "value": value,
                    "expected_type": template.type().name(),
                    "expected_size": template.numComponents(),
                    "error": str(exc).splitlines()[0],
                }
            )
    return skipped, invalid


def _generated_folder(ptg: hou.ParmTemplateGroup, snippet_parm: str) -> hou.FolderParmTemplate:
    """새 파라미터를 넣을 폴더. 없으면 Houdini 버튼처럼 스니펫 바로 앞에 만든다."""
    folder = ptg.find(GENERATED_FOLDER_PREFIX + snippet_parm)
    if folder is not None:
        return folder
    folder = hou.FolderParmTemplate(
        GENERATED_FOLDER_PREFIX + snippet_parm, GENERATED_LABEL, folder_type=hou.folderType.Simple
    )
    folder.setTags({"sidefx::look": "blank"})
    if ptg.find(snippet_parm) is not None:
        ptg.insertBefore(snippet_parm, folder)
    else:
        ptg.append(folder)
    return ptg.find(folder.name())


def rebind_snippet(node: hou.Node, snippet_parm: str) -> bool:
    """스니펫을 같은 값으로 다시 넣어 노드가 새 파라미터를 보게 한다. 다시 넣었으면 True.

    wrangle 은 코드를 넣을 때 있던 파라미터만 ch() 에 묶는다. 코드를 넣은 뒤 만든 스페어
    파라미터는 값을 바꿔도 결과가 그대로다(22.0.368 실측: 0.5 -> 0.5, 다시 넣은 뒤 2.5).
    Houdini 버튼도 같은 우회를 한다(vexpressionmenu, bug #123616). 키프레임·식이 걸린
    스니펫은 다시 넣으면 그것을 지우므로 건드리지 않는다.
    """
    parm = node.parm(snippet_parm)
    if parm is None or parm.keyframes():
        return False
    parm.set(parm.unexpandedString())
    return True


def add_channel_parms(
    node: hou.Node,
    channels: list[dict[str, Any]],
    values: dict[str, Any] | None,
    snippet_parm: str,
) -> dict[str, Any]:
    """channels() 가 찾은 ch() 호출마다 스페어 파라미터를 만든다.

    유효한 파라미터 이름(문자/숫자/밑줄, `/` 없음)만 스페어 파라미터로
    만든다. `ch("../ctrl/amp")` 처럼 다른 노드를 가리키는 경로나
    `ch("my amp")` 처럼 이름 자체가 유효하지 않은 것은 만들지 않고
    `external_refs` 로 따로 돌려준다 - 이 노드에 만들 수 있는 파라미터가
    아니기 때문이다.

    노드 본래 파라미터나 타입이 다른 기존 스페어 파라미터, 그리고 코드 안에서
    같은 이름을 모양이 다른 ch 함수로 읽는 것(chf("k") 와 chv("k"))은
    건드리지 않고 conflicts 로 알린다.
    """
    if not channels:
        return {"created": [], "conflicts": [], "external_refs": [], "skipped_values": [], "invalid_values": []}

    created: list[str] = []
    conflicts: list[dict[str, Any]] = []
    external_refs: list[dict[str, Any]] = []
    to_add: list[tuple[str, hou.ParmTemplate]] = []

    for entry in channels:
        name = entry["name"]
        if "/" in name:
            external_refs.append({**resolve_external_ref(node, name), "function": entry["function"]})
            continue
        if not is_local_name(name):
            external_refs.append(
                {
                    "name": name,
                    "resolved": False,
                    "function": entry["function"],
                    "reason": (
                        "Not a valid parameter name (letters, digits and underscores "
                        "only; cannot start with a digit). No spare parameter was created."
                    ),
                }
            )
            continue

        if entry.get("mismatched"):
            conflicts.append(
                {
                    "name": name,
                    "functions": entry["mismatched"],
                    "reason": (
                        f"The same name is read by functions of different shapes ({', '.join(entry['mismatched'])}). "
                        f"One parameter cannot satisfy both, so none was created. "
                        f"Split the name in the code or use a single function."
                    ),
                }
            )
            continue

        template = channel_parm_template(entry)
        existing = node.parm(name) or node.parmTuple(name)
        if existing is None:
            to_add.append((name, template))
            continue
        if not existing.isSpare():
            conflicts.append({"name": name, "reason": "Built-in node parameter; left untouched."})
            continue
        existing_template = existing.parmTemplate()
        if (existing_template.type(), existing_template.numComponents()) != (
            template.type(),
            template.numComponents(),
        ):
            conflicts.append(
                {
                    "name": name,
                    "reason": (
                        f"A spare parameter of a different type already exists "
                        f"({existing_template.type().name()}). Delete it with remove_spare_parm "
                        f"and call again."
                    ),
                }
            )
        # 타입이 같으면 이미 만들어져 있는 것이니 손대지 않는다.

    if to_add:
        ptg = node.parmTemplateGroup()
        folder = _generated_folder(ptg, snippet_parm)
        indices = ptg.findIndices(folder)
        for name, template in to_add:
            ptg.appendToFolder(indices, template)
            created.append(name)
        node.setParmTemplateGroup(ptg)

    skipped_values, invalid_values = apply_channel_values(node, values) if values else ([], [])
    if created:
        rebind_snippet(node, snippet_parm)
    return {
        "created": created,
        "conflicts": conflicts,
        "external_refs": external_refs,
        "skipped_values": skipped_values,
        "invalid_values": invalid_values,
    }


def channel_report(
    node: hou.Node,
    ch_calls: list[dict[str, Any]],
    create: bool,
    values: dict[str, Any] | None,
    snippet_parm: str,
) -> dict[str, Any] | None:
    """create_wrangle/update_wrangle 의 channel_parms 결과. 할 일이 없으면 None.

    create 면 ch() 호출마다 스페어 파라미터를 만들고(add_channel_parms - 만들었으면 스니펫을
    다시 넣는다), 아니면 values 만 기존 파라미터에 건다.
    """
    if create and ch_calls:
        return add_channel_parms(node, ch_calls, values, snippet_parm)
    if not values:
        return None
    skipped, invalid = apply_channel_values(node, values)
    return {
        "created": [],
        "conflicts": [],
        "external_refs": [],
        "skipped_values": skipped,
        "invalid_values": invalid,
    }


# ---- ch() 참조 확인 --------------------------------------------------------


def missing_local(node: hou.Node, ch_calls: list[dict[str, Any]]) -> list[dict]:
    """ch() 가 가리키는데 이 노드에 없는 **로컬** 스페어 파라미터.

    다른 노드를 가리키는 경로(`ch("../ctrl/amp")`)는 여기서 뺀다 -
    create_channel_parms 로 이 노드에 만들어 봐야 그 참조가 풀리지 않는다.
    그런 것은 unresolved_external 이 따로 본다.
    """
    missing = []
    for channel in ch_calls:
        name = channel["name"]
        if not is_local_name(name):
            continue
        if node.parm(name) is None and node.parmTuple(name) is None:
            missing.append(channel)
    return missing


def unresolved_external(node: hou.Node, ch_calls: list[dict[str, Any]]) -> list[dict]:
    """ch() 가 가리키는 것 중 이 노드의 스페어 파라미터가 될 수 없는 것
    (다른 노드 경로, 또는 유효하지 않은 이름)이면서 실제로도 찾을 수 없는 것.
    """
    unresolved = []
    for channel in ch_calls:
        name = channel["name"]
        if is_local_name(name):
            continue
        if "/" not in name:
            unresolved.append({**channel, "resolved": False})
            continue
        ref = resolve_external_ref(node, name)
        if not ref["resolved"]:
            unresolved.append({**channel, "resolved": False})
    return unresolved
