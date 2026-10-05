"""Set the type info (meaning) of attributes that already exist, with one detail wrangle.

원칙은 어트리뷰트를 만드는 쪽이 type info 도 정한다는 것이다 - create_attributes 는 데이터로, vex 팩의
create_wrangle 은 자기 코드의 setattribtypeinfo 로(위치·방향류 새 어트리뷰트에 그것이 빠지면 거절한다).
여기는 그 밖의 노드가 이미 만든 어트리뷰트의 뜻을 고친다 - VEX 로 만든 `rest` 는 type info 가 없어
Transform 이 위치처럼 옮기지 않는다(실측). 공용 어휘와 판독은 _attribtypes 에 있다.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import tool, undoable

from ._attribtypes import _CLASS_ALIASES, _FITS, TYPE_INFOS, TypeInfo, _fits, _needs, _shape, type_info_of
from ._common import (
    OWNERS,
    attrib_names,
    build,
    find_attrib,
    geometry_at,
    lookup_attrib,
    report,
    require_comment,
    rollback_on_error,
    set_menu,
    snapshot,
)


@tool()
@undoable("Set attribute type info")
@rollback_on_error("path")
def set_attrib_typeinfo(
    path: str,
    typeinfo: dict[str, TypeInfo],
    comment: str,
    name: str | None = None,
    insert: bool = True,
    display: bool = False,
) -> dict[str, Any]:
    """Set the type info (meaning) of existing attributes with one detail wrangle wired after the SOP.

    Use it to fix the meaning of attributes that other nodes made. Type info
    decides how the Transform SOP and other nodes that move geometry treat the
    values, and which primvar role USD export writes. VEX leaves new attributes
    without type info except well-known names such as P, N, v, up, Cd, orient and
    uv, so a `rest` made in VEX has none and a Transform SOP leaves it behind instead of
    moving it like a position; mark it "point" if it must follow. VEX gives new int
    attributes "integer". Whoever creates an attribute sets its type info:
    create_attributes takes it as data, and a wrangle (vex package) sets it in its own
    code with setattribtypeinfo(). Use this tool for attributes made by other nodes.

    Values and the attributes they fit:

    - none (any attribute): don't transform.
    - point (3 floats): apply scale, rotation and translation.
    - hpoint (4 floats): apply scale, rotation and translation to a homogeneous position.
    - vector (3 floats): apply scale and rotation, no translation.
    - normal (3 floats): apply rotation; scale by the inverse transpose.
    - color (3 or 4 floats): don't transform.
    - matrix (9 or 16 floats): apply scale, rotation and translation to the matrix.
    - quaternion (4 floats, x y z w): apply rotations.
    - indexpair (int): don't transform; index pairs.
    - integer (int): do not blend when points are averaged (ids, classes).
    - integer-blend (int): integers that blend when points are averaged.
    - texturecoord (2 or 3 floats): don't transform, keep seams, show in the UV viewport menu.

    The new attribwrangle runs over detail and only calls setattribtypeinfo. With
    insert=True the nodes that read the output of `path` are rewired to read the
    new node, so the chain continues through it (`rewired` lists them). The result
    gives each attribute's type info before and after, read back from the cooked
    node. If anything fails, the node is deleted and the wiring is restored.

    Args:
        path: SOP whose output attributes get the type info; the new node is wired after it.
        typeinfo: {attribute: value}, e.g. {"rest": "point", "aim": "vector"}. Keys are
            attribute names on the output of path; the class (point/prim/vertex/detail)
            is looked up. When a name exists on several classes, write the key as
            "class:name", e.g. {"prim:N": "normal"}.
        comment: Required. Why the type info is set, in English, e.g. "Mark rest as a
            position so the Transform moves it".
        name: Node name that shows its role. Defaults to <source name>_typeinfo.
        insert: If True, move the downstream connections of path (nodes reading its
            output 0) onto the new node. If False, the new node is a side branch.
        display: If True, move the display/render flags to the new node. Default False
            leaves the currently displayed node alone.
    """
    require_comment(comment)
    if not typeinfo:
        raise ValueError(
            'typeinfo is empty. Pass {attribute: value}, e.g. {"rest": "point"}. '
            f"Values: {', '.join(TYPE_INFOS)}."
        )
    source, geo = geometry_at(path)
    targets = _typeinfo_targets(path, geo, typeinfo)
    before = snapshot(geo)
    # 새 노드를 만들기 전에 읽는다. 만든 뒤에는 새 노드도 path 의 출력을 받는다.
    downstream = _consumers(source)
    moved = downstream if insert else []

    node = build(
        source,
        "attribwrangle",
        comment,
        name or f"{source.name()}_typeinfo",
        display=display,
    )
    try:
        set_menu(node, "class", "detail")
        node.parm("snippet").set(_typeinfo_snippet(targets))
        _connect(moved, node)
        result = report(node, before)
        entries = _read_back(node, targets)
    except Exception:
        # 노드 삭제와 플래그 복구는 rollback_on_error 가 한다. 연결은 여기서 되돌린다 -
        # 새 노드를 지우면 아래 노드들의 입력이 끊긴 채로 남는다.
        _connect(moved, source, quiet=True)
        raise

    result["attributes"] = entries
    result["rewired"] = [_connection_entry(item, index) for item, index in moved]
    if not insert and downstream:
        result["notes"] = [
            f"insert=False: {', '.join(_connection_entry(i, n)['path'] for i, n in downstream)} "
            f"still read {source.path()}, without the new type info. Wire them to "
            f"{node.path()} with connect_nodes if they need it."
        ]
    return result


def _typeinfo_targets(
    path: str, geo: hou.Geometry, typeinfo: dict[str, str]
) -> list[dict[str, str]]:
    """키를 (class, name) 으로 풀고 값이 어트리뷰트에 맞는지 본다. 문제는 한꺼번에 알린다."""
    problems: list[str] = []
    targets: list[dict[str, str]] = []
    seen: dict[tuple[str, str], str] = {}
    for key, value in typeinfo.items():
        if value not in _FITS:
            problems.append(
                f"{key!r}: unknown type info {value!r}. Valid values: {', '.join(TYPE_INFOS)}."
            )
            continue
        try:
            klass, attrib = _resolve_key(path, geo, key)
        except ValueError as exc:
            problems.append(str(exc))
            continue
        where = (klass, attrib.name())
        if where in seen:
            problems.append(
                f"{klass} attribute {attrib.name()!r} is given twice (as {seen[where]!r} and "
                f"{key!r}). Pass it once."
            )
            continue
        seen[where] = key
        if not _fits(value, attrib):
            fitting = [v for v in TYPE_INFOS if _fits(v, attrib)]
            problems.append(
                f"{klass} attribute {attrib.name()!r} is {_shape(attrib)}; {value!r} needs "
                f"{_needs(value)}. Values that fit it: {', '.join(fitting)}."
            )
            continue
        targets.append(
            {"class": klass, "name": attrib.name(), "value": value, "before": type_info_of(attrib)}
        )
    if problems:
        raise ValueError(" ".join(problems))
    return targets


def _resolve_key(path: str, geo: hou.Geometry, key: str) -> tuple[str, hou.Attrib]:
    """typeinfo 키 하나를 (class, 어트리뷰트) 로. "class:name" 이 아니면 클래스를 찾아본다."""
    if ":" in key:
        raw_class, attrib_name = (part.strip() for part in key.split(":", 1))
        klass = _CLASS_ALIASES.get(raw_class.lower())
        if klass is None:
            raise ValueError(
                f"{key!r}: unknown attribute class {raw_class!r}. Write the key as "
                f'"point:name", "prim:name", "vertex:name" or "detail:name".'
            )
        return klass, find_attrib(geo, klass, attrib_name)

    found = [
        (klass, attrib)
        for klass in OWNERS
        if (attrib := lookup_attrib(geo, klass, key)) is not None
    ]
    if not found:
        listing = "; ".join(
            f"{klass}: {', '.join(attrib_names(geo, klass)) or '(none)'}" for klass in OWNERS
        )
        raise ValueError(
            f"No attribute {key!r} on the output of {path}. Attributes there - {listing}. "
            f"Check the name, or set the type info after the node that creates it."
        )
    if len(found) > 1:
        classes = [klass for klass, _ in found]
        raise ValueError(
            f"{key!r} exists on several classes of {path}: {', '.join(classes)}. Write the key "
            f'as "class:name" to pick one, e.g. "{classes[0]}:{key}".'
        )
    return found[0]


def _typeinfo_snippet(targets: list[dict[str, str]]) -> str:
    """detail 로 한 번 도는 VEX. 이름은 지오메트리에서 읽은 것이라 따옴표가 섞이지 않는다."""
    lines = ["// Set attribute type info (how Transform and other nodes treat these values)."]
    lines += [
        f'setattribtypeinfo(0, "{t["class"]}", "{t["name"]}", "{t["value"]}");'
        for t in targets
    ]
    return "\n".join(lines) + "\n"


def _read_back(node: hou.SopNode, targets: list[dict[str, str]]) -> list[dict[str, str]]:
    """쿡한 결과에서 타입 정보를 다시 읽는다. 요청과 다르면 실패시킨다(되돌리기는 호출자)."""
    geo = node.geometry()
    entries: list[dict[str, str]] = []
    wrong: list[str] = []
    for target in targets:
        attrib = find_attrib(geo, target["class"], target["name"])
        after = type_info_of(attrib)
        if after != target["value"]:
            wrong.append(f"{target['class']}:{target['name']} is {after!r}, not {target['value']!r}")
        entries.append(
            {
                "class": target["class"],
                "name": target["name"],
                "before": target["before"],
                "after": after,
            }
        )
    if wrong:
        raise ValueError(
            f"The type info did not take on {node.path()}: {'; '.join(wrong)}. Check the "
            f"node's errors with sop_report, or set the type info where the attributes are "
            f"created (create_attributes' typeinfo, or setattribtypeinfo in the wrangle)."
        )
    return entries


def _consumers(source: hou.SopNode) -> list[tuple[Any, int]]:
    """source 의 출력 0 을 받는 것들: (노드, 입력 번호) 또는 (네트워크 닷, 0).

    새 노드를 만들기 **전에** 읽는다 - 만든 뒤에는 새 노드도 source 를 받는다.
    `outputs()` 는 닷을 건너뛰어 그 뒤 노드를 준다(22.0 실측). 연결을 옮기려면 닷
    자체를 다시 이어야 하므로 outputConnections 로 읽는다.
    """
    return [
        (connection.outputItem(), connection.inputIndex())
        for connection in source.outputConnections()
        if connection.outputIndex() == 0
    ]


def _connect(
    targets: list[tuple[Any, int]], upstream: hou.SopNode, quiet: bool = False
) -> None:
    """targets 의 입력을 upstream 의 출력 0 으로 잇는다.

    quiet=True 는 되돌릴 때 쓴다. 하나가 실패해도 나머지를 잇고, 원래 예외를 가리지 않는다.
    """
    for item, index in targets:
        try:
            if isinstance(item, hou.NetworkDot):
                item.setInput(upstream, 0)
            else:
                item.setInput(index, upstream, 0)
        except (hou.Error, hou.ObjectWasDeleted):
            if not quiet:
                raise


def _connection_entry(item: Any, index: int) -> dict[str, Any]:
    return {"path": item.path(), "input": index}
