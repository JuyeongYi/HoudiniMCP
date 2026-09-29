"""Verify that a built HDA actually works by instantiating and cooking it.

기존 구현 다섯 중 이걸 하는 것이 하나도 없다. 굽고 끝내면 정의가 깨져 있어도
누군가 그 노드를 놓아 볼 때까지 모른다.

`validate_hda` 가 하는 일:

1. 임시 컨테이너를 만든다 (SOP 이면 `/obj` 밑의 geo, LOP 이면 lopnet ...)
2. 그 안에 에셋 인스턴스를 하나 놓는다
3. 파라미터를 걸고 **쿡한다**
4. 에러·경고·지오메트리 통계를 읽고, 인터페이스가 인스턴스에 다 나타났는지 본다
5. **임시 노드를 지운다** — 성공했든 실패했든 씬을 더럽히지 않는다

ROP(Driver) 카테고리는 쿡이 곧 렌더라 쿡하지 않는다. 인스턴스화와 파라미터만
확인한다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/Node.html
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from ._common import (
    TEMP_PREFIX,
    definition_summary,
    interface_parm_count,
    make_container,
    require_definition,
    walk_leaves,
)
from .parmtemplate import component_names

NO_COOK = frozenset({"Driver"})
"""쿡이 곧 렌더/실행인 카테고리. 검증하느라 렌더를 돌리지 않는다."""


def _expected_parm_names(definition: hou.HDADefinition) -> list[str]:
    """정의가 내놓기로 한 실제 파라미터 이름들. 폴더는 빼고 성분까지 편다.

    램프와 멀티파름 블록은 개수 파라미터 이름 하나만 기대한다. 그 안의
    `rp#pos` 같은 `#` 템플릿은 인스턴스가 생길 때 번호가 붙는 틀이라, 그 이름
    그대로의 파라미터는 없다(실측).
    """
    names: list[str] = []
    for template in walk_leaves(definition.parmTemplateGroup().parmTemplates()):
        names.extend(n for n in component_names(template) if "#" not in n)
    return names


TEST_INPUT_SHAPES = {"box": "box", "grid": "grid"}
"""test_input 이 받는 이름 -> 만들 SOP 노드 타입. Sop 카테고리에서만 쓴다."""


def _wire_inputs(
    instance: hou.Node,
    category: str,
    inputs: list[str] | None,
    test_input: str | None,
) -> list[dict[str, Any]]:
    """검증용 인스턴스에 입력을 건다. 건 자리들의 기록을 돌려준다.

    Sop 카테고리에서 인스턴스와 다른 네트워크에 있는 입력은 임시
    `object_merge` 로 끌어온다(실측: Sop 은 같은 부모 안의 노드만 바로
    setInput 할 수 있다). 다른 카테고리는 경로를 바로 잇는다 — Lop/Vop 등은
    보통 같은 네트워크 안에서 검증하기 때문이다.
    """
    wired: list[dict[str, Any]] = []
    if test_input:
        if category != "Sop":
            raise ValueError(
                f"test_input only works for the Sop category (this is {category}). "
                f"Pass real node paths in inputs instead."
            )
        shape = TEST_INPUT_SHAPES.get(test_input)
        if shape is None:
            raise ValueError(
                f"test_input must be one of {', '.join(TEST_INPUT_SHAPES)}: "
                f"{test_input!r}"
            )
        probe_input = instance.parent().createNode(
            shape, node_name=f"{TEMP_PREFIX}_test_input"
        )
        instance.setInput(0, probe_input)
        wired.append({"index": 0, "source": probe_input.path(), "kind": "test_input"})
        return wired

    for index, source in enumerate(inputs or []):
        source_node = hou.node(source)
        if source_node is None:
            raise ValueError(
                f"inputs[{index}]: no such node: {source}."
            )
        if category == "Sop" and source_node.parent() != instance.parent():
            merge = instance.parent().createNode(
                "object_merge", node_name=f"{TEMP_PREFIX}_input{index}"
            )
            merge.parm("objpath1").set(source_node.path())
            instance.setInput(index, merge)
            wired.append(
                {
                    "index": index,
                    "source": source_node.path(),
                    "kind": "object_merge",
                    "via": merge.path(),
                }
            )
        else:
            try:
                instance.setInput(index, source_node)
            except hou.OperationFailed as exc:
                raise ValueError(
                    f"Could not connect {source_node.path()} to input {index}: {exc} "
                    f"Most categories ({category}) only accept nodes from the same "
                    f"network as inputs - move the source next to the instance. "
                    f"Sop assets pull in nodes from other networks automatically "
                    f"through object_merge."
                ) from exc
            wired.append({"index": index, "source": source_node.path(), "kind": "direct"})
    return wired


def _geometry_stats(node: hou.Node) -> dict[str, Any] | None:
    """SOP 이면 만들어진 지오메트리 통계. 빈 결과도 정보다."""
    getter = getattr(node, "geometry", None)
    if getter is None:
        return None
    geo = getter()
    if geo is None:
        return None
    bbox = geo.boundingBox()
    stats: dict[str, Any] = {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "vertices": geo.vertexCount(),
    }
    if bbox.isValid():
        size = bbox.sizevec()
        stats["bbox_size"] = [size[0], size[1], size[2]]
    return stats


@tool()
@undoable("Validate digital asset")
def validate_hda(
    target: str,
    parms: dict[str, Any] | None = None,
    frame: float | None = None,
    inputs: list[str] | None = None,
    test_input: Literal["box", "grid"] | None = None,
) -> dict[str, Any]:
    """Instantiate and cook an HDA to check that it works; temporary nodes are deleted.

    Call it right after baking, after editing the interface, and after a
    `collapse_hda` round trip: "it was created" is not "it works". The scene is
    left untouched (everything runs in a temporary container that is removed
    even on failure), so no comment argument is needed.

    An asset that needs inputs (`min_inputs>0`) fails with "Not enough sources"
    unless you pass `inputs` or `test_input`; that is expected, not a bug.
    `inputs` connects real scene nodes (Sop pulls in other networks through a
    temporary object_merge); `test_input` feeds instant test geometry.

    `ok` is True when the asset is usable: it cooked (Driver/ROP categories skip
    the cook) and both `errors` and `missing_parms` are empty. A non-empty
    `missing_parms` means the definition's interface did not fully appear on
    the instance.

    Args:
        target: HDA instance node path or node type name
            (Sop/ns::brick_maker::1.0).
        parms: Parameters to set before cooking. E.g. {"size": 2.0}
        frame: Frame to validate at; the current frame if omitted.
        inputs: Node paths to connect to the instance inputs, in index order.
        test_input: Instant test geometry, "box" or "grid". Sop category only;
            do not combine with inputs.

    Returns:
        ok flag, cook result, errors/warnings, missing_parms, applied_parms,
        wired_inputs and geometry stats.
    """
    if inputs and test_input:
        raise ValueError(
            "inputs and test_input cannot be combined. Use inputs for real nodes "
            "or test_input for instant test geometry, not both."
        )

    definition = require_definition(target)
    node_type = definition.nodeType()
    if node_type is None:
        raise ValueError(
            f"Definition {definition.nodeTypeName()} is not installed, so no instance can "
            f"be created. Install {definition.libraryFilePath()} first with install_hda."
        )

    category = definition.nodeTypeCategory().name()
    parent, temporary = make_container(category)
    instance: hou.Node | None = None
    restore_frame = hou.frame() if frame is not None else None

    try:
        try:
            instance = parent.createNode(
                node_type.name(), node_name=f"{TEMP_PREFIX}_probe"
            )
        except hou.OperationFailed as exc:
            raise ValueError(
                f"Could not create a {node_type.name()!r} instance in {parent.path()}: "
                f"{exc} Check with hda_info that the definition fits its "
                f"category ({category})."
            ) from exc

        wired_inputs = _wire_inputs(instance, category, inputs, test_input)
        input_note: str | None = None
        min_required = definition.minNumInputs()
        if min_required > 0 and len(wired_inputs) < min_required:
            if not wired_inputs:
                input_note = (
                    f"{node_type.name()} needs at least {min_required} input(s). Without "
                    f"inputs or test_input it may fail with 'Not enough sources' - "
                    f"the asset is not broken, the validation call just lacks inputs."
                )
            else:
                input_note = (
                    f"{node_type.name()} needs at least {min_required} input(s) but only "
                    f"{len(wired_inputs)} were connected. test_input only feeds input 0 - "
                    f"pass real node paths in inputs for the rest."
                )

        expected = _expected_parm_names(definition)
        actual = {parm.name() for parm in instance.parms()}
        missing = [name for name in expected if name not in actual]

        applied: dict[str, Any] = {}
        unknown: list[str] = []
        for name, value in (parms or {}).items():
            parm = instance.parm(name)
            if parm is not None:
                parm.set(value)
                applied[name] = parm.eval()
                continue
            parm_tuple = instance.parmTuple(name)
            if parm_tuple is None:
                unknown.append(name)
                continue
            parm_tuple.set(tuple(value) if isinstance(value, (list, tuple)) else value)
            applied[name] = list(parm_tuple.eval())

        if unknown:
            raise ValueError(
                f"{node_type.name()} has no such parameter: {', '.join(unknown)}. "
                f"Check names with hda_interface. "
                f"Available: {', '.join(sorted(actual)) or '(none)'}"
            )

        if frame is not None:
            hou.setFrame(frame)

        cooked = False
        cook_error: str | None = None
        if category not in NO_COOK:
            try:
                instance.cook(force=True)
                cooked = True
            except hou.Error as exc:
                cook_error = str(exc).strip()

        result: dict[str, Any] = {
            "definition": definition_summary(definition),
            "instantiated": True,
            "probe_path": instance.path(),
            "category": category,
            "cooked": cooked,
            "cook_skipped": category in NO_COOK,
            "errors": list(instance.errors()),
            "warnings": list(instance.warnings()),
            "interface_parm_count": interface_parm_count(
                definition.parmTemplateGroup()
            ),
            "expected_parms": expected,
            "missing_parms": missing,
            "applied_parms": applied,
            "frame": hou.frame(),
            "wired_inputs": wired_inputs,
        }
        if input_note:
            result["input_note"] = input_note
        if cook_error:
            result["cook_error"] = cook_error
        if category in NO_COOK:
            result["cook_skipped_why"] = (
                f"Cooking a {category} node runs it, so validation does not cook it."
            )

        stats = _geometry_stats(instance) if cooked else None
        if stats is not None:
            result["geometry"] = stats

        # Driver 는 쿡을 일부러 건너뛰므로 cooked 가 늘 False 다 - 그걸로 떨어뜨리지 않는다.
        result["ok"] = (
            (cooked or category in NO_COOK) and not result["errors"] and not missing
        )
        return result
    finally:
        # 성공하든 실패하든 씬을 원래대로 둔다.
        if restore_frame is not None:
            hou.setFrame(restore_frame)
        if temporary is not None:
            temporary.destroy()
        elif instance is not None:
            instance.destroy()
