"""wrangle 이 새로 만든 어트리뷰트 중 type info 가 꼭 필요한데 비어 있는 것을 잡는다. 툴은 없다 -
`wrangle` 모듈의 create_wrangle / update_wrangle / diagnose_wrangle 이 쓴다.

원칙: **어트리뷰트를 만드는 쪽이 type info 도 정한다** - create_attributes(sop 팩)는 데이터로,
wrangle 은 자기 코드의 setattribtypeinfo 로(사용자 결정, 2026-10-06). 고치는 일이 wrangle 안에서
끝나야 한다 - 앞에 노드를 끼우고 연결을 옮기게 하면 같은 입력을 읽던 다른 가지까지 바뀐다.

wrangle 은 어트리뷰트를 자유롭게 만들어도 된다. 막는 것은 하나뿐이다: 이름이 위치·방향·법선·
방향(회전)·변환 행렬을 뜻하는 새 float 어트리뷰트(rest, restP, center, dir, aim, offset, tangentu,
restN, orientation, xform ...)에 type info 가 없는 것. type info 가 없으면 Transform SOP 처럼
지오메트리를 움직이는 노드가 그 값을 그대로 두므로 에러 없이 조용히 틀린다. 거절 메시지는 코드에
넣을 setattribtypeinfo 줄을 그대로 준다. 색·UV(변환과 무관), 스칼라, int, 문자열, 배열, 뜻을 짐작할
수 없는 이름은 막지 않는다. 모든 새 어트리뷰트를 막으면 모델이 돌아가다 더 많이 틀린다(2026-10-05).

판단: 출력에는 있고 입력 0 에는 없는 어트리뷰트 중 type info 가 비었고, 이름으로 짐작한 값
(`suggest`)이 변환이 바꾸는 것(TRANSFORMED)이며, 코드에 그 이름의 setattribtypeinfo 호출도 없으면
거절한다. 코드의 호출을 읽는 까닭은 둘이다 - 'none' 은 HOM 에서 안 정한 것과 똑같이 보이고, 도는
요소가 없으면(점 0 개) 호출이 실행되지 않아 결과에 나타나지 않는다.

Houdini 22.0.368 실측(attribwrangle):

- 표준 이름(P, N, Cd, v, up, trans, orient, uv, w, 모든 int)만 자동으로 type info 를 받는다.
  v@dir, v@rest, v@restP, 3@m3, 4@xform 처럼 지어 만든 이름은 비어 있다.
- HOM 은 `attrib.options()["type"]` 로 읽는다. VEX 'integer' 는 'nonarithmetic_integer',
  'integer-blend' 는 'arithmetic_integer' 로 보인다. 'none' 은 키가 없다(안 정한 것과 같다).
- 이미 있는 어트리뷰트에 쓰면 새로 생기지 않고 type info 도 그대로다.
- 바인딩은 도는 요소가 없어도 어트리뷰트를 만든다(점 0 개에서도 v@dir 이 생긴다).
- 입력이 없는 wrangle 은 빈 지오에서 시작하고 출력에는 P 가 늘 있다.
- 쿡 에러가 나면 geometry() 가 None 이다 - 그때는 검사하지 않는다(`Verdict.checked`).
- 스니펫 문자열 파라미터의 evalAsString() 은 `$HIP` 같은 변수를 풀어 버린다. 코드를 되돌릴 때는
  unexpandedString() 을 쓴다(`raw_code`).

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/Attrib.html
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

import hou

from . import snippet
from .validate import ELEMENT_CLASSES, vex_type

TRANSFORMED = ("point", "vector", "normal", "quaternion", "matrix")
"""변환이 값을 바꾸는 type info. 이름이 이 뜻인데 비어 있으면 거절한다. hpoint 는 이름으로 짐작하지
않고, color / texturecoord 는 변환과 무관하므로 막지 않는다."""

LOOKS_LIKE: dict[str, str] = {
    "point": "a position (moved, rotated and scaled with the geometry)",
    "vector": "a direction (rotated and scaled, not moved)",
    "normal": "a normal (rotated, scaled with the inverse transpose)",
    "quaternion": "an orientation (rotated)",
    "matrix": "a transform (moved, rotated and scaled)",
}
"""모델에게 주는 한 줄 뜻."""

HOM_TO_VEX = {"nonarithmetic_integer": "integer", "arithmetic_integer": "integer-blend"}
"""HOM options()['type'] 가 VEX 와 다르게 부르는 두 값(실측). 나머지는 이름이 같다."""

VOLUME_PREFIX = "volume"
"""SOP 이면서 스니펫이 어트리뷰트가 아니라 볼륨을 쓰는 타입(실측: volumewrangle,
volumevop, volumewranglecore). 이 접두사로 거른다."""

ALWAYS_PRESENT = ("point", "P")
"""입력이 없어도 출력에 늘 있는 것(실측). 새로 만든 것으로 세지 않는다."""

CLASS_ALIASES = {"primitive": "prim", "global": "detail"}
"""setattribtypeinfo 가 받는 클래스 별칭(도움말 `_common#attribclass`)."""

_CODE_CALL = re.compile(
    r"\bsetattribtypeinfo\s*\(\s*[^,;]*?,\s*(?P<cls>[^,;]*?)\s*,\s*"
    r"(?P<quote>[\"'])(?P<name>[^\"']*)(?P=quote)"
)
"""코드 안의 setattribtypeinfo 호출. 이름이 문자열 리터럴일 때만 알 수 있다."""

UNCHECKED_REASON = (
    "The node has cook errors, so the attributes it creates could not be read. Fix the errors "
    "with update_wrangle; the type info of new attributes is checked then."
)

MAX_LISTED = 20
"""에러에 늘어놓을 어트리뷰트 수."""


# ---- 어트리뷰트 읽기 -------------------------------------------------------


@dataclass(frozen=True)
class AttribInfo:
    """지오메트리 어트리뷰트 하나와 그 타입 정보."""

    cls: str
    name: str
    data: str
    """float | int | string | dict"""
    size: int
    array: bool
    vex_type: str
    typeinfo: str
    """VEX 어휘. 빈 문자열이면 none(안 정한 것과 같다)."""

    def to_dict(self) -> dict[str, Any]:
        return {
            "class": self.cls,
            "name": self.name,
            "type": self.vex_type,
            "size": self.size,
            "typeinfo": self.typeinfo or "none",
        }


_DATA_NAMES = {
    hou.attribData.Float: "float",
    hou.attribData.Int: "int",
    hou.attribData.String: "string",
    hou.attribData.Dict: "dict",
}


def _hom_typeinfo(attrib: hou.Attrib) -> str:
    try:
        raw = attrib.options().get("type", "")
    except hou.OperationFailed:
        return ""
    raw = str(raw or "")
    return HOM_TO_VEX.get(raw, raw)


def read_attribs(geo: hou.Geometry) -> dict[tuple[str, str], AttribInfo]:
    """클래스별 어트리뷰트를 (클래스, 이름) -> AttribInfo 로."""
    sources = (
        ("point", geo.pointAttribs),
        ("prim", geo.primAttribs),
        ("vertex", geo.vertexAttribs),
        ("detail", geo.globalAttribs),
    )
    out: dict[tuple[str, str], AttribInfo] = {}
    for cls, source in sources:
        try:
            attribs = source()
        except hou.OperationFailed:
            continue
        for attrib in attribs:
            out[(cls, attrib.name())] = AttribInfo(
                cls=cls,
                name=attrib.name(),
                data=_DATA_NAMES.get(attrib.dataType(), "float"),
                size=attrib.size(),
                array=attrib.isArrayType(),
                vex_type=vex_type(attrib),
                typeinfo=_hom_typeinfo(attrib),
            )
    return out


def _geometry(node: hou.Node) -> hou.Geometry | None:
    getter = getattr(node, "geometry", None)
    if getter is None:
        return None
    try:
        return getter()
    except hou.OperationFailed:
        return None


def _messages(node: hou.Node, kind: str) -> list[str]:
    """node.errors()/warnings() 중 비지 않은 것. 읽다가 실패하면 없는 것으로 본다."""
    try:
        items = getattr(node, kind)() or ()
    except hou.OperationFailed:
        return []
    return [text.strip() for text in items if text and text.strip()]


def _input_keys(node: hou.Node) -> frozenset[tuple[str, str]]:
    """입력 0 의 (클래스, 이름). 연결이 없으면 비어 있다 - 출력의 모든 것이 새로 만든 것이다.

    `inputs()[0].geometry()` 가 아니라 inputGeometry 를 쓴다 - 여러 출력을 가진 노드의
    두 번째 출력에 물려 있어도 실제로 들어오는 지오메트리를 준다(미연결이면 None, 실측).
    """
    getter = getattr(node, "inputGeometry", None)
    if getter is None:
        return frozenset()
    try:
        geo = getter(0)
    except hou.OperationFailed:
        return frozenset()
    if geo is None:
        return frozenset()
    return frozenset(read_attribs(geo))


def _input_node(node: hou.Node) -> hou.Node | None:
    inputs = node.inputs()
    return inputs[0] if inputs else None


def _created(node: hou.Node, geo: hou.Geometry) -> list[AttribInfo]:
    """출력에는 있고 입력 0 에는 없는 어트리뷰트, 클래스·이름 순."""
    keys = _input_keys(node)
    created = [
        attrib
        for key, attrib in read_attribs(geo).items()
        if key not in keys and key != ALWAYS_PRESENT
    ]
    return sorted(created, key=lambda a: (ELEMENT_CLASSES.index(a.cls), a.name))


def applies_to(node: hou.Node) -> bool:
    """SOP 의 지오메트리 wrangle 인지. 볼륨 wrangle, DOP/POP/CHOP wrangle, VOP 은 아니다."""
    node_type = node.type()
    if node_type.category().name() != "Sop":
        return False
    return not node_type.nameComponents()[2].startswith(VOLUME_PREFIX)


def raw_code(parm: hou.Parm) -> str:
    """변수를 풀지 않은 스니펫 원문. 키프레임·식이 걸려 있으면 평가한 값으로 물러선다."""
    try:
        return parm.unexpandedString()
    except hou.OperationFailed:
        return parm.evalAsString()


# ---- 이름으로 짐작하기 ------------------------------------------------------

_TOKEN = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")
"""이름을 낱말로 가른다: restP -> rest, P / dirToCenter -> dir, To, Center."""

_POSITION_SUFFIX = re.compile(r"[a-z0-9_]P$")
"""restP, worldP, rest_P 처럼 위치를 뜻하는 접미사 P. UP 같은 대문자 낱말은 아니다."""

_DIRECTION = re.compile(r"^dir|dir(s|ection|ections)?$")
"""dir, dirToCenter, direction, aimdir, updir. redirect 같은 낱말 안의 dir 은 아니다."""

_COLOR_WORDS = frozenset({"cd", "col", "clr", "tint", "albedo", "rgb", "rgba"})
_POINT_WORDS = frozenset({"rest", "pos", "position", "positions", "center", "centre", "centroid", "origin"})
_VECTOR_WORDS = frozenset({"up", "vel", "velocity", "force", "accel", "side", "aim", "flow", "wind"})
_VECTOR_PREFIXES = ("tangent", "bitangent", "binormal", "axis", "offset", "disp", "delta", "grad", "forward", "fwd")
# pivot(Copy to Points 의 로컬 피벗), rot(orient 뒤의 로컬 회전), local 이 든 이름(localtransform 처럼
# 부모 기준인 값)은 지오메트리를 따라 움직이면 안 되므로 짐작하지 않는다 - 잘못 짐작하면 거절이 틀린
# type info 를 강요한다.


def suggest(name: str, size: int) -> str:
    """이름과 성분 수로 짐작한 type info. 모르면 "none". 거절은 TRANSFORMED 일 때만 한다."""
    lowered = name.lower()
    if "local" in lowered:
        return "none"
    if size in (9, 16):
        return "matrix"
    tokens = _TOKEN.findall(name)
    low = [token.lower() for token in tokens]
    color = name.startswith("Cd") or any(t in _COLOR_WORDS or t.startswith(("color", "colour")) for t in low)
    uv = any(t == "st" or t.startswith("uv") for t in low)
    if size == 4:
        if any(t.startswith(("orient", "quat")) for t in low):
            return "quaternion"
        return "color" if color else "none"
    if size == 2:
        return "texturecoord" if uv else "none"
    if size != 3:
        return "none"
    if "N" in tokens or "normal" in lowered:
        return "normal"
    if color:
        return "color"
    if uv:
        return "texturecoord"
    if _POSITION_SUFFIX.search(name) or any(t in _POINT_WORDS for t in low):
        return "point"
    if any(_DIRECTION.search(t) or t in _VECTOR_WORDS or t.startswith(_VECTOR_PREFIXES) for t in low):
        return "vector"
    return "none"


def needs_typeinfo(attrib: AttribInfo) -> str | None:
    """type info 가 꼭 필요한데 비었으면 짐작한 값, 아니면 None.

    배열이 아닌 2 성분 이상 float 만 본다. 이미 type info 가 있으면(표준 이름, 코드의
    setattribtypeinfo) 무엇이든 그대로 둔다.
    """
    if attrib.data != "float" or attrib.array or attrib.size < 2 or attrib.typeinfo:
        return None
    value = suggest(attrib.name, attrib.size)
    return value if value in TRANSFORMED else None


def code_declarations(code: str) -> set[tuple[str | None, str]]:
    """코드 안의 setattribtypeinfo 호출이 정하는 (클래스, 이름). 클래스가 변수면 None(어느 클래스든).

    주석은 가리고 문자열은 남긴 사본에서 찾는다 - 이름이 문자열 리터럴이기 때문이다. 값은 보지
    않는다: 'none' 도 선언이다.
    """
    found: set[tuple[str | None, str]] = set()
    for match in _CODE_CALL.finditer(snippet.mask(code, strings=False)):
        raw = match["cls"].strip()
        cls: str | None = None
        if raw[:1] in "\"'" and raw[-1:] == raw[:1] and len(raw) >= 2:
            literal = raw[1:-1].strip().lower()
            cls = CLASS_ALIASES.get(literal, literal)
            if cls not in ELEMENT_CLASSES:
                continue
        found.add((cls, match["name"]))
    return found


def _missing(created: list[AttribInfo], code: str) -> list[tuple[AttribInfo, str]]:
    """type info 가 꼭 필요한데 결과에도 없고 코드에서 정하지도 않은 것과 짐작한 값."""
    declared = code_declarations(code)
    return [
        (attrib, value)
        for attrib in created
        if (value := needs_typeinfo(attrib))
        and (attrib.cls, attrib.name) not in declared
        and (None, attrib.name) not in declared
    ]


# ---- 거절 문구 -------------------------------------------------------------


def _fix(node: hou.Node, missing: list[tuple[AttribInfo, str]], retry: str) -> list[str]:
    """고치는 법: 만드는 코드에 넣을 setattribtypeinfo 줄. 앞에서 만드는 길은 대안으로만 적는다.

    retry 는 줄을 넣어 다시 부를 툴(create_wrangle / update_wrangle). 입력 0 이 있을 때만 대안을
    적는다 - 거기에 create_attributes 노드를 두고 이 wrangle 하나만 그 노드에 잇는다(입력 노드의
    다른 가지는 건드리지 않는다).
    """
    lines = [
        "The code that creates an attribute sets its type info. Add these lines to the code and "
        f"call {retry} again:",
        *(f'setattribtypeinfo(0, "{a.cls}", "{a.name}", "{value}");' for a, value in missing),
    ]
    source = _input_node(node)
    if source is not None:
        if retry == "create_wrangle":
            lines.append(
                f"Or create them first with create_attributes (sop package) on {source.path()}, "
                f"with the type info, and use that node as input_paths[0]."
            )
        else:
            lines.append(
                f"Or create them first with create_attributes (sop package) on {source.path()}, "
                f"with the type info, and connect that node to input 0 of {node.path()} "
                f"(connect_nodes)."
            )
    return lines


GUESS_NOTE = (
    'The value is a guess from the name; check it. Use "none" for plain data that must not change '
    'with the geometry. Writing an attribute that already exists keeps its type info. Other new '
    'attributes (scalars, ints, strings, arrays, colors, UVs) need no type info.'
)


def rejection_message(
    node: hou.Node, missing: list[tuple[AttribInfo, str]], *, what: str, retry: str
) -> str:
    lines = [
        f"The code creates attributes that need type info but have none, {what}.",
        "Type info tells the Transform SOP and anything else that moves geometry how to change an "
        "attribute. Without it the values stay put while the geometry moves, so a custom position "
        "or direction silently goes wrong, and USD export loses the role. Houdini sets it only for "
        "standard names (P, N, v, up, orient, Cd, uv).",
        "Needs type info:",
    ]
    for attrib, value in missing[:MAX_LISTED]:
        lines.append(
            f"  - {attrib.cls} '{attrib.name}' ({attrib.vex_type}): looks like "
            f'{LOOKS_LIKE[value]} -> "{value}"'
        )
    if len(missing) > MAX_LISTED:
        lines.append(f"  (+{len(missing) - MAX_LISTED} more)")
    lines += _fix(node, missing, retry)
    lines.append(GUESS_NOTE)
    return "\n".join(lines)


# ---- 검사 흐름 ---------------------------------------------------------------


@dataclass(frozen=True)
class Verdict:
    """enforce 의 결론. checked=False 면 쿡이 실패해 보지 못했다."""

    checked: bool
    reason: str = ""


def enforce(node: hou.Node, code: str, *, what: str, retry: str) -> Verdict:
    """쿡해 보고, type info 가 꼭 필요한데 빈 새 어트리뷰트가 있으면 ValueError.

    code 는 노드에 넣은 코드다 - 그 안의 setattribtypeinfo 호출도 선언으로 친다.

    거절하면 호출한 쪽이 노드를 지우거나(create) 코드를 되돌린다(update). 쿡이 실패하면 출력을
    읽을 수 없으므로 보지 않는다.
    """
    try:
        node.cook(force=True)
    except hou.OperationFailed:
        pass
    geo = _geometry(node)
    if geo is None or _messages(node, "errors"):
        return Verdict(checked=False, reason=UNCHECKED_REASON)
    missing = _missing(_created(node, geo), code)
    if missing:
        raise ValueError(rejection_message(node, missing, what=what, retry=retry))
    return Verdict(checked=True)


def report_fields(node: hou.Node, verdict: Verdict) -> dict[str, Any]:
    """마지막 쿡 뒤에 읽는다: 새로 만든 어트리뷰트와 그 type info. 보지 못했으면 그 까닭."""
    if not verdict.checked:
        return {"typeinfo_check": {"checked": False, "reason": verdict.reason}}
    geo = _geometry(node)
    if geo is None:
        return {}
    return {"attributes_created": [a.to_dict() for a in _created(node, geo)]}


def diagnose_fields(node: hou.Node, code: str) -> dict[str, Any]:
    """이미 쿡한 노드에서 읽는다(쿡하지 않는다): 새로 만든 어트리뷰트와 type info 가 빠진 것."""
    geo = _geometry(node)
    if geo is None:
        return {}
    created = _created(node, geo)
    fields: dict[str, Any] = {"attributes_created": [a.to_dict() for a in created]}
    missing = _missing(created, code)
    if missing:
        fields["typeinfo_missing"] = [
            {"class": a.cls, "name": a.name, "type": a.vex_type, "suggested": value}
            for a, value in missing
        ]
        fields["typeinfo_hint"] = "\n".join(
            [
                "These look like positions or directions but have no type info, so transforms "
                "leave them behind. create_wrangle/update_wrangle refuse code that creates them "
                "without it.",
                *_fix(node, missing, "update_wrangle"),
                GUESS_NOTE,
            ]
        )
    return fields
