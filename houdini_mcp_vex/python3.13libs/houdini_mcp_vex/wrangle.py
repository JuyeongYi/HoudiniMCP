"""Create, update, list and diagnose wrangle nodes (VEX is compile-checked before it enters the scene).

create_wrangle 과 update_wrangle 은 **코드를 씬에 넣기 전에 먼저 컴파일한다.**
컴파일이 실패하면 노드를 만들지도, 기존 코드를 덮지도 않는다. 모델이 깨진 VEX 를
씬에 남기지 않게 하기 위해서다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any, Iterator

import hou

from houdini_mcp import tool, undoable

from . import channels
from . import snippet
from .validate import (
    DEFAULT_CONTEXT,
    ElementClass,
    VexType,
    check,
    cross_check,
    format_errors,
    geometry_attribs,
)

SNIPPET_PARMS = ("snippet", "vexsnippet")
"""VEX 스니펫이 들어가는 문자열 파라미터 이름. 노드 타입마다 다르다(실측)."""

VOP_CODE_TYPES = frozenset({"snippet", "inline"})
"""VOP 카테고리에서 `code` 파라미터에 VEX 를 담는 타입."""

RUN_OVER_INDEX = {"detail": 0, "prim": 1, "primitive": 1, "point": 2, "vertex": 3}
"""attribwrangle 의 class 파라미터 메뉴 순서."""

MAX_NODES = 500
MAX_PREVIEW = 240
MAX_INPUTS = 4
"""SOP 계열 wrangle 이 받는 입력 상한(실측: attribwrangle.maxNumInputs() == 4)."""

def _require(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. Check the path with list_children or find_nodes."
        )
    return node


def _walk(root: hou.Node, depth: int) -> Iterator[hou.Node]:
    stack: list[tuple[hou.Node, int]] = [(c, 1) for c in root.children()]
    seen = 0
    while stack:
        node, level = stack.pop(0)
        yield node
        seen += 1
        if seen >= MAX_NODES:
            return
        if level < depth:
            stack.extend((c, level + 1) for c in node.children())


def snippet_parm(node: hou.Node) -> hou.Parm | None:
    """노드에서 VEX 스니펫 파라미터를 찾는다. wrangle 이 아니면 None."""
    names: list[str] = list(SNIPPET_PARMS)
    category = node.type().category().name()
    if category == "Vop" and node.type().name() in VOP_CODE_TYPES:
        names.append("code")
    for name in names:
        parm = node.parm(name)
        if parm is None:
            continue
        if parm.parmTemplate().type() == hou.parmTemplateType.String:
            return parm
    return None


def _require_snippet_parm(node: hou.Node) -> hou.Parm:
    parm = snippet_parm(node)
    if parm is None:
        raise ValueError(
            f"{node.path()} is not a wrangle (type {node.type().name()}). "
            f"It has no VEX snippet parameter ({', '.join(SNIPPET_PARMS)}). "
            f"Use list_wrangles to find the wrangles in the scene first."
        )
    return parm


def _run_over_of(node: hou.Node, fallback: str = "point") -> str:
    """노드의 class 파라미터에서 도는 요소를 읽는다. 없으면 fallback."""
    parm = node.parm("class")
    if parm is None:
        return fallback
    index = parm.eval()
    for name, value in RUN_OVER_INDEX.items():
        if value == index and name != "primitive":
            return name
    return fallback


# ---- 입력 어트리뷰트 ----------------------------------------------------


def _connected_input_attribs(node: hou.Node) -> dict[int, dict[str, dict[str, str]]]:
    """연결된 입력마다 geometry_attribs. 비지 않은 것만 담는다.

    인덱스가 그대로 `@opinput{N}_attr` 의 N 이다(0 번은 `@attr` 로 그냥 쓴다).
    """
    result: dict[int, dict[str, dict[str, str]]] = {}
    for index, upstream in enumerate(node.inputs()):
        if upstream is None:
            continue
        attribs = geometry_attribs(upstream)
        if attribs:
            result[index] = attribs
    return result


# ---- 쿡 ------------------------------------------------------------------


def _cook_report(node: hou.Node, *, run_over: str = "point", write_names: tuple[str, ...] = ()) -> dict[str, Any]:
    """쿡해 보고 결과를 요약한다. 만들어 놓고 되는지 모르는 일이 없게.

    pointCount()/primCount() 를 쓴다 - len(geo.points()) 는 점 배열 전체를
    파이썬 리스트로 끌어올린 뒤 길이를 재므로 큰 지오에서 느리다(실측 차이는
    지오 크기에 비례한다).
    """
    report: dict[str, Any] = {}
    try:
        node.cook(force=True)
    except hou.OperationFailed as exc:
        report["cook_failed"] = str(exc).splitlines()[0]

    for kind in ("errors", "warnings"):
        method = getattr(node, kind, None)
        if method is None:
            continue
        try:
            items = [t.strip() for t in method() if t and t.strip()]
        except hou.OperationFailed:
            items = []
        if items:
            report[kind] = [t[:600] for t in items[:5]]

    getter = getattr(node, "geometry", None)
    if getter is None:
        return report
    try:
        geo = getter()
    except hou.OperationFailed:
        geo = None
    if geo is None:
        return report

    report["points"] = geo.pointCount()
    report["prims"] = geo.primCount()

    if write_names:
        summaries: dict[str, Any] = {}
        for name in write_names:
            summary = channels.summarize_attrib(geo, run_over, name)
            if summary is not None:
                summaries[name] = summary
        if summaries:
            report["attrib_summary"] = summaries
    return report


def _reject_on_error(result: dict[str, Any], what: str) -> None:
    if result["ok"]:
        return
    raise ValueError(
        f"The VEX does not compile, so {what}. Fix the errors below and call again.\n"
        f"{format_errors(result)}"
    )


def _missing_channels(node: hou.Node, ch_calls: list[dict[str, Any]]) -> list[dict]:
    """ch() 가 가리키는데 이 노드에 없는 **로컬** 스페어 파라미터.

    다른 노드를 가리키는 경로(`ch("../ctrl/amp")`)는 여기서 뺀다 -
    create_channel_parms 로 이 노드에 만들어 봐야 그 참조가 풀리지 않는다.
    그런 것은 _unresolved_external_refs 가 따로 본다.
    """
    missing = []
    for channel in ch_calls:
        name = channel["name"]
        if not channels.is_local_name(name):
            continue
        if node.parm(name) is None and node.parmTuple(name) is None:
            missing.append(channel)
    return missing


def _unresolved_external_refs(node: hou.Node, ch_calls: list[dict[str, Any]]) -> list[dict]:
    """ch() 가 가리키는 것 중 이 노드의 스페어 파라미터가 될 수 없는 것
    (다른 노드 경로, 또는 유효하지 않은 이름)이면서 실제로도 찾을 수 없는 것.
    """
    unresolved = []
    for channel in ch_calls:
        name = channel["name"]
        if channels.is_local_name(name):
            continue
        if "/" not in name:
            unresolved.append({**channel, "resolved": False})
            continue
        ref = channels.resolve_external_ref(node, name)
        if not ref["resolved"]:
            unresolved.append({**channel, "resolved": False})
    return unresolved


# ---- 툴 ---------------------------------------------------------------


@tool()
@undoable("Create wrangle")
def create_wrangle(
    parent: str,
    code: str,
    comment: str,
    node_type: str = "attribwrangle",
    name: str | None = None,
    run_over: ElementClass = "point",
    group: str | None = None,
    input_paths: list[str] | None = None,
    attrib_types: dict[str, VexType] | None = None,
    create_channel_parms: bool = True,
    channel_values: dict[str, Any] | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Create a wrangle node with VEX code, compile-checking the code first.

    If compilation fails, no node is created and the errors come back with line
    and column numbers, so broken code never enters the scene.

    After creation the node is cooked and the result is returned (point/prim
    counts, node errors, min/max/mean of written attributes). With inputs
    connected, it also checks that the attributes the code reads exist. The
    node is placed at a good spot in the network. The display flag moves to this
    node only with display=True (SOP only); by default the currently displayed
    node is left alone.

    Give name a role-revealing value; defaults like attribwrangle1 make the
    graph unreadable later. Good: scatter_noise, orient_to_normal.

    Args:
        parent: Parent network path, e.g. /obj/geo1.
        code: Wrangle snippet, using `@` syntax as is: `@P.y += 1;`.
        comment: What this wrangle does. Required. Stored in the scene, so write
            it in English, e.g. "Push points up by noise".
        node_type: Node type to create: attribwrangle, pointwrangle,
            volumewrangle, deformationwrangle, popwrangle, geometrywrangle,
            channelwrangle, etc.
        name: Node name, in English, revealing the role. Houdini picks one if omitted.
        run_over: Element class it runs over: "point", "prim", "vertex" or
            "detail". Applies only to nodes with a class parameter.
        group: Group to process. Omit for all.
        input_paths: Node paths to connect as inputs 0, 1, 2, 3 in order (max 4;
            connecting fails if the node type accepts fewer). Read inputs after
            the first in code as `@opinput1_P`.
        attrib_types: Types for attributes written without a prefix,
            e.g. {"myvec": "vector"}.
        create_channel_parms: Create a spare parameter of the matching type for
            each `ch()`/`chf()`/`chv()`/`chi()`/`chs()`/`chramp()` call. Default
            True; without it ch() silently reads 0 until the parameter exists.
            Paths to other nodes like `ch("../other/amp")` are not created;
            they are reported in channel_parms.external_refs. A name read by
            functions of different shapes (chf("k") and chv("k")) is not
            created and is reported in channel_parms.conflicts.
        channel_values: Initial values for the created (or existing) channel
            parameters, e.g. {"scale": 0.5}. Unknown names go to
            skipped_values; wrongly typed values (e.g. a string for a vector
            parm) go to invalid_values without raising.
        display: True moves the display and render flags to this node (SOP
            only). Default False leaves the currently displayed node alone.
    """
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Describe what this wrangle does."
        )
    if run_over not in RUN_OVER_INDEX:
        raise ValueError(
            f"run_over must be one of {', '.join(sorted(RUN_OVER_INDEX))}: "
            f"{run_over!r}"
        )
    if input_paths and len(input_paths) > MAX_INPUTS:
        raise ValueError(
            f"At most {MAX_INPUTS} inputs are allowed: got {len(input_paths)}."
        )

    parent_node = _require(parent)
    # 입력 경로는 노드를 만들기 전에 모두 푼다 - 잘못된 경로 때문에 반쯤 만든
    # 노드가 씬에 남지 않게.
    input_nodes = [_require(ref) for ref in (input_paths or [])]
    result = check(code, context=DEFAULT_CONTEXT, attrib_types=attrib_types)
    _reject_on_error(result, "no node was created")

    try:
        node = parent_node.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} node in {parent}. Check that the type "
            f"is usable in that network: attribwrangle for SOP, geometrywrangle "
            f"for DOP. ({exc})"
        ) from exc

    parm = snippet_parm(node)
    if parm is None:
        node.destroy()
        raise ValueError(
            f"{node_type!r} has no VEX snippet parameter. Pick a wrangle node "
            f"type: attribwrangle, pointwrangle, volumewrangle, "
            f"deformationwrangle, popwrangle, geometrywrangle, channelwrangle."
        )

    # 여기서부터 실패하면 노드를 지운다. @undoable 은 Undo 그룹을 닫을 뿐
    # 되돌리지 않으므로, 코멘트 없는 반쪽 노드가 씬에 남는다.
    try:
        parm.set(code)
        class_parm = node.parm("class")
        if class_parm is not None:
            class_parm.set(RUN_OVER_INDEX[run_over])
        if group:
            group_parm = node.parm("group")
            if group_parm is None:
                raise ValueError(
                    f"{node_type!r} has no group parameter. Call again without group."
                )
            group_parm.set(group)

        for index, (ref, upstream) in enumerate(zip(input_paths or [], input_nodes)):
            try:
                node.setInput(index, upstream)
            except hou.OperationFailed as exc:
                raise ValueError(
                    f"Could not connect {ref} to input {index}. "
                    f"Check that {node_type!r} accepts at least {index + 1} inputs. "
                    f"({exc})"
                ) from exc

        node.setComment(comment.strip())
        node.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    except Exception:
        node.destroy()
        raise

    if display and node.type().category().name() == "Sop":
        node.setDisplayFlag(True)
        node.setRenderFlag(True)
    node.moveToGoodPosition()

    channel_report = None
    if create_channel_parms and result["channels"]:
        channel_report = channels.add_channel_parms(node, result["channels"], channel_values)
    elif channel_values:
        skipped, invalid = channels.apply_channel_values(node, channel_values)
        channel_report = {
            "created": [],
            "conflicts": [],
            "external_refs": [],
            "skipped_values": skipped,
            "invalid_values": invalid,
        }

    report = _report(node, parm, result, run_over=_run_over_of(node, run_over))
    if channel_report is not None:
        report["channel_parms"] = channel_report
    return report


@tool()
@undoable("Update wrangle code")
def update_wrangle(
    path: str,
    code: str,
    comment: str | None = None,
    attrib_types: dict[str, VexType] | None = None,
    create_channel_parms: bool = True,
    channel_values: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Replace the VEX code of a wrangle, compile-checking the new code first.

    If compilation fails, the existing code is kept and only the errors are
    returned, so a failed edit never makes things worse.

    Args:
        path: Wrangle node path.
        code: New snippet.
        comment: Also replace the comment; update it when what the node does
            has changed. Stored in the scene, so write it in English.
        attrib_types: Types for attributes written without a prefix.
        create_channel_parms: Create spare parameters for each ch()-family call
            in the new code. Default True. Same as in create_wrangle.
        channel_values: Values to set on channel parameters, e.g. {"scale": 0.5}.
            Wrongly typed values go to invalid_values without raising.
    """
    node = _require(path)
    parm = _require_snippet_parm(node)
    # 코드를 바꾸기 전에 검사한다 - 바꾼 뒤 실패하면 씬만 바뀐 채 에러가 난다.
    if comment is not None and not comment.strip():
        raise ValueError(
            "comment is empty. Omit comment to keep the current one, or describe "
            "what this wrangle does (in English) to replace it."
        )

    result = check(code, context=DEFAULT_CONTEXT, attrib_types=attrib_types)
    _reject_on_error(result, "the code was not changed")

    previous = parm.evalAsString()
    parm.set(code)
    if comment is not None:
        node.setComment(comment.strip())
        node.setGenericFlag(hou.nodeFlag.DisplayComment, True)

    channel_report = None
    if create_channel_parms and result["channels"]:
        channel_report = channels.add_channel_parms(node, result["channels"], channel_values)
    elif channel_values:
        skipped, invalid = channels.apply_channel_values(node, channel_values)
        channel_report = {
            "created": [],
            "conflicts": [],
            "external_refs": [],
            "skipped_values": skipped,
            "invalid_values": invalid,
        }

    report = _report(node, parm, result, run_over=_run_over_of(node))
    report["previous_line_count"] = len(previous.splitlines())
    if channel_report is not None:
        report["channel_parms"] = channel_report
    return report


def _report(
    node: hou.Node,
    parm: hou.Parm,
    result: dict[str, Any],
    *,
    run_over: str,
) -> dict[str, Any]:
    """만들거나 고친 뒤의 상태를 한 덩어리로. 모델이 다음을 정할 수 있게."""
    report: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "snippet_parm": parm.name(),
        "line_count": result["line_count"],
        "bindings": result["bindings"],
        "run_over": run_over,
    }
    if result["warnings"]:
        report["warnings"] = result["warnings"]
    for key in ("assumed_float", "type_conflicts"):
        if result.get(key):
            report[key] = result[key]

    ch_calls = result["channels"]
    if ch_calls:
        report["channels"] = ch_calls
        missing = _missing_channels(node, ch_calls)
        if missing:
            report["missing_channel_parms"] = missing
            report["channel_hint"] = (
                "A parameter referenced by ch() does not exist on the node. It reads "
                "as 0, so there is no error. Call again with create_channel_parms=True "
                "(if it was not created because of a conflict, see channel_parms.conflicts), "
                "or write the value in the code."
            )
        external = _unresolved_external_refs(node, ch_calls)
        if external:
            report["unresolved_channel_refs"] = external
            report["external_ref_hint"] = (
                "ch() points to another node's parameter that cannot be found, or "
                "the name is invalid. create_channel_parms cannot fix this: a "
                "parameter created on this node does not resolve a reference to "
                "another node. Check the path and parameter name."
            )

    code = parm.evalAsString()
    _body, bindings, _conflicts = snippet.translate(code)
    write_names = tuple(sorted({b.name for b in bindings if b.write}))
    report["cook"] = _cook_report(node, run_over=run_over, write_names=write_names)

    inputs = node.inputs()
    if inputs and inputs[0] is not None:
        report["input"] = {"path": inputs[0].path(), "comment": inputs[0].comment()}
    input_attribs = _connected_input_attribs(node)
    if 0 in input_attribs:
        report["cross_check"] = cross_check(
            bindings, input_attribs[0], run_over=run_over, input_attribs=input_attribs
        )
    return report


@tool()
def list_wrangles(root: str = "/obj", depth: int = 3, contains: str | None = None) -> dict[str, Any]:
    """Scan wrangles under a root and preview their code.

    Use it to see where and how much VEX the scene holds. Only the start of
    each code is shown; use diagnose_wrangle for the full code of one node.

    Args:
        root: Path to start scanning from.
        depth: How many levels of subnetworks to descend into.
        contains: Keep only wrangles whose code contains this string, e.g. "@Cd".
    """
    scope = _require(root)
    found: list[dict[str, Any]] = []
    scanned = 0
    for node in _walk(scope, depth):
        scanned += 1
        # wrangle 은 안에 attribvop 같은 내부 노드를 품고 있다. 잠긴 HDA 안쪽은
        # 사용자가 고칠 수 있는 것이 아니므로 목록에서 뺀다.
        if getattr(node, "isInsideLockedHDA", lambda: False)():
            continue
        parm = snippet_parm(node)
        if parm is None:
            continue
        code = parm.evalAsString()
        if contains and contains not in code:
            continue
        stripped = code.strip()
        found.append(
            {
                "path": node.path(),
                "type": node.type().name(),
                "comment": node.comment(),
                "snippet_parm": parm.name(),
                "line_count": len(code.splitlines()),
                "empty": not stripped,
                "preview": stripped[:MAX_PREVIEW],
                "truncated": len(stripped) > MAX_PREVIEW,
                "has_errors": bool(node.errors()),
            }
        )
    return {
        "root": scope.path(),
        "scanned": scanned,
        "count": len(found),
        "wrangles": found,
        "truncated": scanned >= MAX_NODES,
    }


@tool()
def diagnose_wrangle(path: str, cook: bool = True) -> dict[str, Any]:
    """Diagnose one wrangle from three angles: compile errors, cook errors and attributes.

    Seeing all three at once is the point. A wrangle that compiles but produces
    nothing usually reads a missing attribute or a ch() parameter that does not
    exist. Neither is an error; the node silently reads 0.

    Args:
        path: Wrangle node path.
        cook: Also cook the node to see real errors and statistics of written
            attributes. Set False if cooking is heavy.
    """
    node = _require(path)
    parm = _require_snippet_parm(node)
    code = parm.evalAsString()

    run_over = _run_over_of(node)
    result = check(code, context=DEFAULT_CONTEXT)

    report: dict[str, Any] = {
        "path": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "snippet_parm": parm.name(),
        "run_over": run_over,
        "code": code,
        "compile": {
            "ok": result["ok"],
            "errors": result["errors"],
            "warnings": result["warnings"],
            "summary": result["summary"],
        },
        "bindings": result["bindings"],
    }
    for key in ("assumed_float", "type_conflicts"):
        if result.get(key):
            report[key] = result[key]

    ch_calls = result["channels"]
    if ch_calls:
        report["channels"] = ch_calls
        missing = _missing_channels(node, ch_calls)
        if missing:
            report["missing_channel_parms"] = missing
        external = _unresolved_external_refs(node, ch_calls)
        if external:
            report["unresolved_channel_refs"] = external

    _body, bindings, _conflicts = snippet.translate(code)

    inputs = node.inputs()
    if not inputs or inputs[0] is None:
        report["input"] = None
    else:
        report["input"] = {"path": inputs[0].path(), "comment": inputs[0].comment()}
        input_attribs = _connected_input_attribs(node)
        if 0 in input_attribs:
            report["cross_check"] = cross_check(
                bindings, input_attribs[0], run_over=run_over, input_attribs=input_attribs
            )

    if cook:
        write_names = tuple(sorted({b.name for b in bindings if b.write}))
        report["cook"] = _cook_report(node, run_over=run_over, write_names=write_names)

    report["summary"] = _diagnosis(report)
    return report


def _diagnosis(report: dict[str, Any]) -> str:
    """무엇부터 고쳐야 하는지 한 줄로."""
    compile_result = report["compile"]
    if not compile_result["ok"]:
        return compile_result["summary"]
    cooked = report.get("cook", {})
    if cooked.get("errors"):
        return f"It compiles but the cook fails: {cooked['errors'][0]}"
    missing = report.get("cross_check", {}).get("missing") or []
    if missing:
        names = ", ".join(entry["name"] for entry in missing)
        return (
            f"Reads attributes missing from the input: {names}. They read as 0, so there is no "
            f"error, but the result may look empty."
        )
    if report.get("missing_channel_parms"):
        names = ", ".join(entry["name"] for entry in report["missing_channel_parms"])
        return (
            f"Parameters referenced by ch() do not exist on the node: {names}. They read "
            f"as 0. Call create_wrangle/update_wrangle again with create_channel_parms=True."
        )
    if report.get("unresolved_channel_refs"):
        names = ", ".join(entry["name"] for entry in report["unresolved_channel_refs"])
        return (
            f"Parameters on other nodes referenced by ch() cannot be found: {names}. "
            f"They read as 0. create_channel_parms cannot fix this (it cannot create "
            f"parameters on other nodes); check the path and parameter name."
        )
    mismatched = report.get("cross_check", {}).get("type_mismatch") or []
    if mismatched:
        first = mismatched[0]
        return (
            f"Type mismatch: {first['name']} is {first['geometry_type']} on the input "
            f"but the code reads it as {first['snippet_type']}. Fix the prefix."
        )
    return "No problems in compile, cook or attributes."
