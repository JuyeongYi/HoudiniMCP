"""Helpers shared by the whole pack. No tools here.

네 가지를 모아 뒀다.

1. **노드 해석과 스냅샷** — SOP 경로를 받아 지오메트리를 꺼내고, 포인트·프림 수와
   바운딩 박스를 찍는다.
2. **조립과 리포트** — 입력 SOP 옆에 노드를 만들어 잇고, 쿡해서 전후를 비교한
   결과를 만든다. 이 팩의 조작 툴은 전부 이 경로를 탄다.
3. **실패 되돌리기** — `rollback_on_error` 가 툴이 실패하면 그 호출이 만든 노드를
   지우고 디스플레이/렌더 플래그를 원래 노드로 돌려놓는다. 반쯤 만든 노드가
   남으면 모델이 고쳐서 다시 부를 때마다 중복 노드가 쌓인다.
4. **벌크 어트리뷰트 읽기** — `*AsString` 접근자로 바이트를 받아 numpy 로 꽂는다.
   파이썬 점 루프를 돌지 않는다.

파라미터 헬퍼(set_parms/set_menu)는 base 의 것과 비슷하지만 복사해서 둔다.
팩은 서로 import 하지 않는다(코드 중복 허용).

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import functools
import inspect
from typing import Any, Callable, Iterable, Literal, Sequence, TypeVar

import hou
import numpy

Vec3 = Sequence[float]

F = TypeVar("F", bound=Callable[..., Any])

GroupKind = Literal["guess", "point", "prim", "edge", "vertex", "breakpoint"]
"""팩 전체에서 쓰는 그룹 타입 이름. 단수형으로 통일한다.

노드마다 메뉴 토큰이 다르다(polybevel 은 edges/points/prims, blast 는
breakpoints 까지, groupcreate 는 primitive/point/edge/vertex). 툴 인자는 이
단수형으로 받고 `set_group_type` 이 노드 토큰으로 바꾼다."""

_GROUP_ALIASES = {
    "points": "point",
    "prims": "prim",
    "primitive": "prim",
    "primitives": "prim",
    "edges": "edge",
    "vertices": "vertex",
    "breakpoints": "breakpoint",
}

# 벌크 접근자 이름표. owner 이름 -> (원소 수 메서드, float 바이트, int 바이트,
# 문자열 튜플, 어트리뷰트 검색)
_BULK = {
    "point": (
        "pointCount",
        "pointFloatAttribValuesAsString",
        "pointIntAttribValuesAsString",
        "pointStringAttribValues",
        "findPointAttrib",
    ),
    "prim": (
        "primCount",
        "primFloatAttribValuesAsString",
        "primIntAttribValuesAsString",
        "primStringAttribValues",
        "findPrimAttrib",
    ),
    "vertex": (
        "vertexCount",
        "vertexFloatAttribValuesAsString",
        "vertexIntAttribValuesAsString",
        "vertexStringAttribValues",
        "findVertexAttrib",
    ),
}

OWNERS = tuple(_BULK) + ("detail",)


# --------------------------------------------------------------------------
# 노드 해석과 스냅샷
# --------------------------------------------------------------------------


def require_sop(path: str) -> hou.SopNode:
    """SOP 노드를 얻는다. 아니면 무엇을 주면 되는지 알려 주고 실패한다."""
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Check the parent network first with list_children."
        )
    if not isinstance(node, hou.SopNode):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node, not a SOP. "
            f"Pass a SOP path, e.g. /obj/castle/wall_body"
        )
    return node


def geometry_of(node: hou.SopNode) -> hou.Geometry:
    """SOP 을 쿡해서 지오메트리를 꺼낸다. 쿡 실패는 노드 에러를 그대로 전한다."""
    try:
        node.cook()
    except hou.Error as exc:
        raise ValueError(_cook_failure(node, exc)) from exc

    geo = node.geometry()
    if geo is None:
        raise ValueError(
            f"Could not read geometry from {node.path()}. "
            f"{_errors_text(node) or 'Check that its inputs are connected.'}"
        )
    return geo


def geometry_at(path: str) -> tuple[hou.SopNode, hou.Geometry]:
    """경로 하나로 노드와 지오메트리를 함께 얻는다."""
    node = require_sop(path)
    return node, geometry_of(node)


def _cook_failure(node: hou.SopNode, exc: Exception) -> str:
    detail = _errors_text(node) or str(exc)
    return (
        f"{node.path()} ({node.type().name()}) failed to cook: {detail} "
        f"Fix its parameters and input connections, then call again."
    )


def _errors_text(node: hou.SopNode) -> str:
    try:
        return " ".join(node.errors())
    except hou.Error:
        return ""


def bbox_dict(bbox: hou.BoundingBox) -> dict[str, list[float]]:
    """바운딩 박스를 JSON 으로 낼 수 있는 모양으로."""
    if bbox.isValid():
        minvec, maxvec = bbox.minvec(), bbox.maxvec()
        size, center = bbox.sizevec(), bbox.center()
        return {
            "min": [minvec[0], minvec[1], minvec[2]],
            "max": [maxvec[0], maxvec[1], maxvec[2]],
            "size": [size[0], size[1], size[2]],
            "center": [center[0], center[1], center[2]],
        }
    return {"min": [], "max": [], "size": [], "center": []}


def snapshot(geo: hou.Geometry) -> dict[str, Any]:
    """전후 비교에 쓸 요약. 개수는 벌크 카운터로 얻어 점 루프를 피한다."""
    return {
        "points": geo.pointCount(),
        "prims": geo.primCount(),
        "vertices": geo.vertexCount(),
        "prim_types": prim_type_counts(geo),
        "bbox": bbox_dict(geo.boundingBox()),
    }


def prim_type_counts(geo: hou.Geometry) -> dict[str, int]:
    """프림 종류별 개수. hou.primType 을 훑어 countPrimType 으로 센다.

    `for prim in geo.prims()` 로 세면 프림 10만 개에 파이썬 루프가 돈다.
    countPrimType 은 C++ 쪽에서 센다.
    """
    counts: dict[str, int] = {}
    for name in dir(hou.primType):
        if name.startswith("_") or name == "thisown":
            continue
        value = getattr(hou.primType, name)
        try:
            n = geo.countPrimType(value)
        except (hou.Error, TypeError):
            continue
        if n:
            counts[name] = n
    return counts


# --------------------------------------------------------------------------
# 조립과 리포트
# --------------------------------------------------------------------------


def build(
    source: hou.SopNode,
    node_type: str,
    comment: str,
    name: str | None = None,
    parms: dict[str, Any] | None = None,
    extra_inputs: Sequence[hou.SopNode] = (),
    display: bool = False,
) -> hou.SopNode:
    """입력 SOP 옆에 노드를 만들어 잇는다.

    코멘트를 달고 네트워크 뷰에 보이게 한다. 디스플레이/렌더 플래그는 display=True
    일 때만 새 노드로 옮긴다 - 기본은 지금 보이는 노드를 그대로 둔다(사용자가 merge
    끝에 걸어 둔 플래그를 툴 호출마다 빼앗지 않게).
    """
    require_comment(comment)

    parent = source.parent()
    try:
        node = parent.createNode(node_type, node_name=name)
    except hou.OperationFailed as exc:
        raise ValueError(
            f"Could not create a {node_type!r} node in {parent.path()}. "
            f"Check with node_type_info that the type exists in that network. ({exc})"
        ) from exc

    node.setFirstInput(source)
    for index, extra in enumerate(extra_inputs, start=1):
        node.setInput(index, extra)

    set_comment(node, comment)
    if parms:
        set_parms(node, parms)

    try:
        node.moveToGoodPosition()
    except hou.Error:
        # 배치는 결과에 영향이 없다. 실패해도 툴을 실패시키지 않는다.
        pass
    if display:
        node.setDisplayFlag(True)
        node.setRenderFlag(True)
    return node


def require_comment(comment: str) -> None:
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. State in English what this node is for, "
            'concretely, e.g. "Bevel wall top edges, 0.05 offset".'
        )


def set_comment(node: hou.Node, comment: str) -> None:
    """코멘트를 달고 네트워크 뷰에 보이게 한다."""
    node.setComment(comment.strip())
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)


def set_parms(node: hou.Node, parms: dict[str, Any]) -> None:
    """값이 None 인 것은 건너뛴다. 벡터는 parmTuple 로 건다.

    벡터 파라미터에 스칼라를 주거나 개수가 틀리면 성분 이름을 알려 준다.
    """
    for name, value in parms.items():
        if value is None:
            continue
        parm = node.parm(name)
        if parm is not None:
            parm.set(value)
            continue
        tuple_parm = node.parmTuple(name)
        if tuple_parm is None:
            raise ValueError(
                f"{node.type().name()} has no parameter {name!r}. "
                f"List its parameter names with list_parms."
            )
        components = [p.name() for p in tuple_parm]
        if not isinstance(value, (list, tuple)) or len(value) != len(components):
            raise ValueError(
                f"{name!r} is a vector parameter with {len(components)} values. "
                f"Pass a list, or set its components instead: {', '.join(components)}"
            )
        tuple_parm.set(tuple(value))


def set_menu(node: hou.Node, parm_name: str, token: str) -> None:
    """메뉴 파라미터를 토큰으로 건다. 잘못된 값이면 쓸 수 있는 값을 알려 준다.

    메뉴를 가진 파라미터가 전부 토큰을 받는 것은 아니다. `hou.MenuParmTemplate`
    은 받지만 메뉴가 달린 `hou.IntParmTemplate`(Normal SOP 의 method 가 그렇다)은
    숫자만 받는다. 그래서 실패하면 메뉴 인덱스로 다시 건다.
    """
    parm = node.parm(parm_name)
    if parm is None:
        raise ValueError(f"{node.type().name()} has no parameter {parm_name!r}.")
    items = parm.parmTemplate().menuItems()
    usable = [item for item in items if item != "_separator_"]
    if token not in usable:
        raise ValueError(
            f"{token!r} is not valid for {parm_name}. "
            f"Valid values: {', '.join(usable)}"
        )
    try:
        parm.set(token)
    except TypeError:
        parm.set(items.index(token))


def set_group_type(node: hou.Node, parm_name: str, kind: str) -> None:
    """단수형 그룹 타입(point/prim/edge/...)을 이 노드의 메뉴 토큰으로 건다.

    복수형(points, edges)도 별칭으로 받는다. 이 노드가 모르는 종류면 이 노드가
    받는 단수형 목록을 알려 준다.
    """
    parm = node.parm(parm_name)
    if parm is None:
        raise ValueError(f"{node.type().name()} has no parameter {parm_name!r}.")
    wanted = _GROUP_ALIASES.get(kind, kind)
    items = [item for item in parm.parmTemplate().menuItems() if item != "_separator_"]
    for item in items:
        if _GROUP_ALIASES.get(item, item) == wanted:
            set_menu(node, parm_name, item)
            return
    usable = [_GROUP_ALIASES.get(item, item) for item in items]
    raise ValueError(
        f"{kind!r} is not a valid group type for {node.type().name()}. "
        f"Valid values: {', '.join(usable)}"
    )


def same_network(first: hou.Node, second: hou.Node) -> bool:
    """두 노드가 같은 네트워크에 있는지. 경로로 비교한다.

    HOM 은 같은 노드에도 매번 새 래퍼 객체를 준다. `is` 나 `==` 로 부모를
    비교하면 항상 다르다고 나온다.
    """
    return first.parent().path() == second.parent().path()


def report(
    node: hou.SopNode, before: dict[str, Any], extra: dict[str, Any] | None = None
) -> dict[str, Any]:
    """만든 노드를 쿡해서 전후를 비교한 결과를 만든다.

    조작 툴이 `{"ok": true}` 대신 돌려주는 것이 이것이다. 모델이 결과를 보고
    다음을 정할 수 있어야 한다.
    """
    geo = geometry_of(node)
    after = snapshot(geo)
    result: dict[str, Any] = {
        "path": node.path(),
        "name": node.name(),
        "type": node.type().name(),
        "comment": node.comment(),
        "before": before,
        "after": after,
        "delta": {
            key: after[key] - before[key] for key in ("points", "prims", "vertices")
        },
        "warnings": list(node.warnings()),
    }
    if extra:
        result.update(extra)
    return result


# --------------------------------------------------------------------------
# 실패 되돌리기
# --------------------------------------------------------------------------


def rollback_on_error(arg: str) -> Callable[[F], F]:
    """툴이 실패하면 그 호출이 만든 노드를 지우고 플래그를 되돌린다.

    `@undoable` 은 예외가 나도 되돌리지 않는다. 그래서 bevel 에 틀린 토큰을
    주면 디스플레이 플래그를 가져간 노드가 남고, 모델이 고쳐 다시 부르면 중복
    노드가 쌓인다. 여기서 막는다.

        @tool()
        @undoable("Bevel")
        @rollback_on_error("path")
        def bevel(path: str, ...):

    Args:
        arg: 네트워크를 알아낼 인자 이름. SOP 경로면 그 부모, SOP 을 담는
            네트워크 경로면 그 자신을 본다.
    """

    def decorate(fn: F) -> F:
        signature = inspect.signature(fn)

        @functools.wraps(fn)
        def wrapper(*args: Any, **kwargs: Any) -> Any:
            try:
                bound = signature.bind_partial(*args, **kwargs)
            except TypeError:
                return fn(*args, **kwargs)
            network = _network_of(bound.arguments.get(arg))
            if network is None:
                return fn(*args, **kwargs)

            existing = {child.name() for child in network.children()}
            display = _flag_node(network, "displayNode")
            render = _flag_node(network, "renderNode")
            try:
                return fn(*args, **kwargs)
            except Exception as exc:
                removed = _discard_new_children(network, existing)
                _restore_flag(display, "setDisplayFlag")
                _restore_flag(render, "setRenderFlag")
                if removed and isinstance(exc, ValueError):
                    raise ValueError(
                        f"{exc} (Nodes created by this call were removed: "
                        f"{', '.join(removed)}; the display flag was restored. "
                        f"Fix the arguments and call the same tool again.)"
                    ) from exc
                raise

        return wrapper  # type: ignore[return-value]

    return decorate


def _network_of(path: Any) -> hou.Node | None:
    if isinstance(path, (list, tuple)):
        # merge_sops 처럼 경로 목록을 받는 툴은 첫 경로의 네트워크를 본다.
        path = path[0] if path else None
    if not isinstance(path, str) or not path:
        return None
    node = hou.node(path)
    if node is None:
        return None
    if isinstance(node, hou.SopNode):
        return node.parent()
    try:
        if node.childTypeCategory() == hou.sopNodeTypeCategory():
            return node
    except hou.Error:
        pass
    return None


def _flag_node(network: hou.Node, getter: str) -> hou.Node | None:
    try:
        return getattr(network, getter)()
    except (AttributeError, hou.Error):
        return None


def _restore_flag(node: hou.Node | None, setter: str) -> None:
    if node is None:
        return
    try:
        getattr(node, setter)(True)
    except (AttributeError, hou.Error, hou.ObjectWasDeleted):
        pass


def _discard_new_children(network: hou.Node, existing: set[str]) -> list[str]:
    created = [child for child in network.children() if child.name() not in existing]
    removed: list[str] = []
    for child in reversed(created):
        name = child.name()
        try:
            child.destroy()
        except hou.Error:
            continue
        removed.append(name)
    return list(reversed(removed))


# --------------------------------------------------------------------------
# 벌크 어트리뷰트 읽기
# --------------------------------------------------------------------------


def find_attrib(geo: hou.Geometry, owner: str, name: str) -> hou.Attrib:
    """어트리뷰트를 찾는다. 없으면 그 owner 에 무엇이 있는지 알려 준다."""
    if owner == "detail":
        attrib = geo.findGlobalAttrib(name)
        existing = [a.name() for a in geo.globalAttribs()]
    else:
        if owner not in _BULK:
            raise ValueError(
                f"owner must be one of {', '.join(OWNERS)}: got {owner!r}"
            )
        attrib = getattr(geo, _BULK[owner][4])(name)
        existing = [a.name() for a in _owner_attribs(geo, owner)]
    if attrib is None:
        raise ValueError(
            f"No {owner} attribute {name!r}. "
            f"{owner} attributes on this geometry: {', '.join(existing) or '(none)'}"
        )
    return attrib


def _owner_attribs(geo: hou.Geometry, owner: str) -> Iterable[hou.Attrib]:
    return {
        "point": geo.pointAttribs,
        "prim": geo.primAttribs,
        "vertex": geo.vertexAttribs,
    }[owner]()


def attrib_array(geo: hou.Geometry, owner: str, name: str) -> numpy.ndarray:
    """수치 어트리뷰트를 numpy 배열로. 문자열 어트리뷰트는 여기로 오지 않는다.

    `*AsString` 으로 바이트를 통째로 받아 `numpy.frombuffer` 로 꽂는다.
    `pointFloatAttribValues` 보다 빠르고, 파이썬 튜플을 거치지 않는다.
    """
    attrib = find_attrib(geo, owner, name)
    data_type = attrib.dataType()
    float_getter = getattr(geo, _BULK[owner][1])
    int_getter = getattr(geo, _BULK[owner][2])

    if data_type == hou.attribData.Float:
        raw = float_getter(name, hou.numericData.Float32)
        array = numpy.frombuffer(raw, dtype=numpy.float32)
    elif data_type == hou.attribData.Int:
        raw = int_getter(name, hou.numericData.Int32)
        array = numpy.frombuffer(raw, dtype=numpy.int32)
    else:
        raise ValueError(
            f"{name!r} is a {str(data_type).rsplit('.', 1)[-1]} attribute; statistics "
            f"need a numeric (Float/Int) attribute."
        )

    size = attrib.size()
    return array.reshape(-1, size) if size > 1 else array.reshape(-1, 1)


def vec3(value: Vec3 | None, default: tuple[float, float, float]) -> tuple[float, ...]:
    """길이 3 시퀀스를 확인한다. 길이가 틀리면 무엇을 줘야 하는지 알려 준다."""
    if value is None:
        return default
    if len(value) != 3:
        raise ValueError(
            f"Expected 3 values (x, y, z); got {list(value)} ({len(value)} values)"
        )
    return tuple(float(v) for v in value)
