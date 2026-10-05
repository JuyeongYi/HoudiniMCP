"""Attribute type info vocabulary and read-back helpers shared by attribs and typeinfo (no tools).

타입 정보는 값의 **뜻**이다. Transform SOP 같은 노드는 이것을 보고 어트리뷰트를 돌리고 늘인다
(22.0 실측: ry=90, tx=10, sx=2 의 Transform 에서 point 는 전부, vector 는 회전·스케일만, normal 은
회전만 먹고, 타입 정보가 없는 rest 는 그대로. Copy to Points 도 orient 로 vector 는 돌리고 none·color
는 그대로 둔다). USD 로 내보낼 때 primvar 역할(normal3f, color3f, point3f, texCoord2f)도 이것으로
정해진다.

모델에게 보이는 이름은 VEX `setattribtypeinfo` 의 어휘 하나로 통일한다. HOM 은 같은 것을 다른
이름으로 읽는다(`attrib.options()["type"]`: integer -> nonarithmetic_integer, integer-blend ->
arithmetic_integer, none -> 키 없음). 읽을 때 VEX 어휘로 바꾼다. 설정은 노드(wrangle 의
addattrib + setattribtypeinfo)로 하고, 읽기만 HOM 으로 한다.
"""

from __future__ import annotations

from typing import Literal, get_args

import hou


TypeInfo = Literal[
    "none", "point", "hpoint", "vector", "normal", "color", "matrix",
    "quaternion", "indexpair", "integer", "integer-blend", "texturecoord",
]
"""VEX setattribtypeinfo 의 타입 정보 어휘 12개. 모델이 보는 이름은 전부 이것이다."""


TYPE_INFOS: tuple[str, ...] = get_args(TypeInfo)
"""검증과 안내 문구에 쓰는 12개 값(TypeInfo 와 같은 순서)."""


_HOM_TO_VEX = {"nonarithmetic_integer": "integer", "arithmetic_integer": "integer-blend"}
"""HOM 이 읽는 이름 -> VEX 어휘. 나머지(point, hpoint, vector, ...)는 이름이 같다."""


# 값 -> (받는 데이터 종류, 받는 성분 수). 종류 None 은 무엇이든, 성분 수 () 는 아무 크기.
# VEX setattribtypeinfo 는 맞지 않는 어트리뷰트(문자열에 vector 등)에도 조용히 걸어
# 버리고, 없는 어트리뷰트나 틀린 값에도 에러를 내지 않는다(22.0 실측). 그래서 노드를
# 만들기 전에 여기서 거른다.
_FITS: dict[str, tuple[str | None, tuple[int, ...]]] = {
    "none": (None, ()),
    "point": ("float", (3,)),
    "hpoint": ("float", (4,)),
    "vector": ("float", (3,)),
    "normal": ("float", (3,)),
    "color": ("float", (3, 4)),
    "matrix": ("float", (9, 16)),
    "quaternion": ("float", (4,)),
    "indexpair": ("int", ()),
    "integer": ("int", ()),
    "integer-blend": ("int", ()),
    "texturecoord": ("float", (2, 3)),
}


_CLASS_ALIASES = {
    "point": "point",
    "points": "point",
    "prim": "prim",
    "prims": "prim",
    "primitive": "prim",
    "primitives": "prim",
    "vertex": "vertex",
    "vertices": "vertex",
    "detail": "detail",
    "global": "detail",
}
"""typeinfo 키 "class:name" 의 class 로 받는 이름. VEX 도 prim/primitive, detail/global 을
둘 다 받는다(실측). 스니펫에는 정규형(point/prim/vertex/detail)을 쓴다."""


def type_info_of(attrib: hou.Attrib) -> str:
    """어트리뷰트의 타입 정보를 VEX 어휘로. 걸려 있지 않으면 none."""
    raw = attrib.options().get("type") or "none"
    return _HOM_TO_VEX.get(raw, raw)


def _kind(attrib: hou.Attrib) -> str:
    """데이터 종류 이름(float/int/string/dict) - attribData 이름을 소문자로."""
    return str(attrib.dataType()).rsplit(".", 1)[-1].lower()


def _shape(attrib: hou.Attrib) -> str:
    """안내 문구에 쓰는 모양. 'float x3', 'int x1', 'string', 'float x3 array'."""
    kind = _kind(attrib)
    text = f"{kind} x{attrib.size()}" if kind in ("float", "int") else kind
    return f"{text} array" if attrib.isArrayType() else text


def _fits(value: str, attrib: hou.Attrib) -> bool:
    kind, sizes = _FITS[value]
    if kind is None:
        return True
    if _kind(attrib) != kind:
        return False
    return not sizes or attrib.size() in sizes


def _needs(value: str) -> str:
    kind, sizes = _FITS[value]
    if kind is None:
        return "any attribute"
    if not sizes:
        return f"an {kind} attribute"
    return f"{' or '.join(str(size) for size in sizes)} {kind}s"
