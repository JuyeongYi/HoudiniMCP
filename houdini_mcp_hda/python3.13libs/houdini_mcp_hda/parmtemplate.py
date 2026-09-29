"""Shared helpers to build and read `hou.ParmTemplate`; not a tool module.

`houdini_mcp_base.parmtemplate` 를 이 팩 안으로 복사한 것이다. 팩은 서로 완전히
독립이어야 하므로 base 를 참조하지 않는다. 이 팩만의 필요(HDA 정의 파라미터의
disable_when/hide_when/script_callback)를 반영해 base 원본보다 인자가 더
많다 - 다시 합치지 않는다.

**문자열 조립을 하지 않는다.** 기존 구현들은 파라미터를 붙일 때 `.ds` 파일
문법이나 HScript `opparm` 문자열을 짜 맞춘다. 그러면 이스케이프가 새고, 타입이
틀려도 실행하기 전까지 모른다. 여기서는 서브클래스 생성자와 `setConditional`
같은 메서드만 쓴다.

TOOL_MODULES 에 넣지 않는다. 여기에는 툴이 없다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/ParmTemplate.html
"""

from __future__ import annotations

from typing import Any

import hou

# 툴에서 받는 종류 이름 -> 설명. 에러 메시지에 그대로 쓴다.
KINDS: dict[str, str] = {
    "float": "float; size makes it a vector (size 3 gives components like tx/ty/tz)",
    "int": "integer",
    "string": "string; string_type makes it a file or node path",
    "toggle": "checkbox; default is True/False",
    "menu": "fixed menu; requires menu_items",
    "button": "button that runs script_callback when pressed; pass script_callback too",
    "ramp_float": "float ramp",
    "ramp_color": "color ramp",
    "separator": "divider line; has no value",
}

STRING_TYPES = {
    "regular": hou.stringParmType.Regular,
    "file": hou.stringParmType.FileReference,
    "node": hou.stringParmType.NodeReference,
    "node_list": hou.stringParmType.NodeReferenceList,
}

CALLBACK_LANGUAGES = {
    "python": hou.scriptLanguage.Python,
    "hscript": hou.scriptLanguage.Hscript,
}


MULTIPARM_FOLDER_TYPES = frozenset(
    {
        hou.folderType.MultiparmBlock,
        hou.folderType.ScrollingMultiparmBlock,
        hou.folderType.TabbedMultiparmBlock,
    }
)
"""멀티파름 블록 폴더. 인스턴스에는 폴더 이름의 개수 파라미터 하나만 생긴다."""


def is_ramp(template: hou.ParmTemplate) -> bool:
    return isinstance(template, hou.RampParmTemplate)


def is_multiparm(template: hou.ParmTemplate) -> bool:
    return (
        isinstance(template, hou.FolderParmTemplate)
        and template.folderType() in MULTIPARM_FOLDER_TYPES
    )


def folder_children(template: hou.ParmTemplate) -> tuple | None:
    """**일반 폴더**면 자식 템플릿들, 아니면 None.

    H22 의 `hou.RampParmTemplate` 도 `parmTemplates` 를 가진다(실측: rp#pos,
    rp#value, rp#interp). `parmTemplates` 유무로 폴더를 가리면 램프가 폴더로
    잡혀 `rp#pos` 같은 인스턴스 템플릿 이름이 실제 파라미터로 오인된다. 그래서
    램프와 멀티파름 블록은 폴더가 아니라 **잎 하나**(개수 파라미터)로 본다.
    """
    if is_ramp(template) or is_multiparm(template):
        return None
    if isinstance(template, hou.FolderParmTemplate):
        return template.parmTemplates()
    return None


def menu_index(items: list[str] | tuple[str, ...], value: Any) -> int:
    """메뉴 기본값을 인덱스로. 토큰 문자열("b")과 인덱스(1)를 모두 받는다.

    `hou.MenuParmTemplate.setDefaultValue` 는 튜플이 아니라 맨 int 를 받는다(실측).
    """
    items = list(items)
    if isinstance(value, (list, tuple)):
        if len(value) != 1:
            raise ValueError(
                f"A menu default is a single value: {value!r}. "
                f"Pass one token or one index. Choices: {', '.join(items)}"
            )
        value = value[0]
    if isinstance(value, str):
        if value in items:
            return items.index(value)
        if not value.strip().lstrip("-").isdigit():
            raise ValueError(
                f"Menu has no token {value!r}. Choices: "
                f"{', '.join(items) or '(none)'} (pass a token or a 0-based index)"
            )
        value = int(value)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(
            f"A menu default must be a token string or an index: {value!r}. "
            f"Choices: {', '.join(items)}"
        )
    index = int(value)
    if items and not 0 <= index < len(items):
        raise ValueError(
            f"Menu index {index} is out of range (0-{len(items) - 1}). "
            f"Choices: {', '.join(f'{i}={t}' for i, t in enumerate(items))}"
        )
    return index


def _kind_error(kind: str) -> ValueError:
    lines = [f"  {name:<12} {desc}" for name, desc in KINDS.items()]
    return ValueError(
        f"Unsupported parameter kind: {kind!r}\n"
        + "Supported kinds:\n"
        + "\n".join(lines)
    )


def _callback_language_error(language: str) -> ValueError:
    return ValueError(
        f"script_callback_language must be one of {', '.join(CALLBACK_LANGUAGES)}: "
        f"{language!r}"
    )


def _as_tuple(default: Any, size: int, cast) -> tuple:
    """default 를 성분 수에 맞춘 튜플로 편다.

    하나만 주면 모든 성분에 같은 값이 들어간다. 벡터 파라미터에 값을 하나만
    주는 일이 흔해서 그쪽을 편하게 한다.
    """
    if default is None:
        return ()
    if isinstance(default, (list, tuple)):
        values = list(default)
        if len(values) != size:
            raise ValueError(
                f"default has {len(values)} values but size is {size}. "
                f"Match the component count, or pass a single value (it fills every component)."
            )
        return tuple(cast(v) for v in values)
    return tuple(cast(default) for _ in range(size))


def build_parm_template(
    kind: str,
    name: str,
    label: str,
    size: int = 1,
    default: Any = None,
    min_value: float | None = None,
    max_value: float | None = None,
    menu_items: list[str] | None = None,
    menu_labels: list[str] | None = None,
    string_type: str = "regular",
    help_text: str | None = None,
    disable_when: str | None = None,
    hide_when: str | None = None,
    script_callback: str | None = None,
    script_callback_language: str = "python",
) -> hou.ParmTemplate:
    """종류 이름으로 `hou.ParmTemplate` 을 만든다.

    Args:
        kind: KINDS 의 키. float / int / string / toggle / menu / button /
            ramp_float / ramp_color / separator.
        name: 파라미터 내부 이름. 식과 set_parms 가 이걸 쓴다.
        label: UI 에 뜨는 이름. Houdini UI 에 그대로 나오므로 영어로 쓴다.
        size: 성분 수. float/int/string 에만 의미가 있다.
        default: 기본값. 벡터면 목록으로 주거나 값 하나로 전부 채운다.
        min_value: 슬라이더 최솟값 (float/int).
        max_value: 슬라이더 최댓값 (float/int).
        menu_items: menu 종류일 때 고를 값들.
        menu_labels: 그 값들의 표시 이름. 생략하면 값을 그대로 쓴다.
        string_type: string 종류일 때 regular / file / node / node_list.
        help_text: 파라미터 툴팁.
        disable_when: 비활성 조건식. 예: `{ usefile == 0 }`
        hide_when: 숨김 조건식. 예: `{ mode != 1 }`
        script_callback: 값이 바뀌거나(대부분 종류) 눌렸을 때(button) 돌릴
            스크립트. button 종류는 사실상 필수다 - 없으면 눌러도 아무 일도
            없다.
        script_callback_language: script_callback 의 언어. python / hscript.
            script_callback 을 안 주면 무시된다.

    Returns:
        hou.ParmTemplate 서브클래스 인스턴스.
    """
    if kind not in KINDS:
        raise _kind_error(kind)
    if not name or not name.strip():
        raise ValueError("name is empty. Give the internal name used in expressions.")
    if size < 1:
        raise ValueError(f"size must be at least 1: {size}")

    # 모든 서브클래스가 공통으로 받는 것만 여기 모은다.
    common: dict[str, Any] = {}
    if help_text:
        common["help"] = help_text
    if disable_when:
        common["disable_when"] = disable_when
    if script_callback:
        if script_callback_language not in CALLBACK_LANGUAGES:
            raise _callback_language_error(script_callback_language)
        common["script_callback"] = script_callback
        common["script_callback_language"] = CALLBACK_LANGUAGES[script_callback_language]

    if kind == "separator":
        template: hou.ParmTemplate = hou.SeparatorParmTemplate(name, **common)
    elif kind == "toggle":
        template = hou.ToggleParmTemplate(
            name, label, default_value=bool(default), **common
        )
    elif kind == "button":
        template = hou.ButtonParmTemplate(name, label, **common)
    elif kind in ("ramp_float", "ramp_color"):
        ramp_type = (
            hou.rampParmType.Float if kind == "ramp_float" else hou.rampParmType.Color
        )
        template = hou.RampParmTemplate(name, label, ramp_type, **common)
    elif kind == "menu":
        if not menu_items:
            raise ValueError(
                "The menu kind requires menu_items. Pass the choices as a list."
            )
        template = hou.MenuParmTemplate(
            name,
            label,
            tuple(menu_items),
            menu_labels=tuple(menu_labels or menu_items),
            default_value=menu_index(menu_items, default) if default is not None else 0,
            **common,
        )
    elif kind == "string":
        if string_type not in STRING_TYPES:
            raise ValueError(
                f"string_type must be one of {', '.join(STRING_TYPES)}: "
                f"{string_type!r}"
            )
        template = hou.StringParmTemplate(
            name,
            label,
            size,
            default_value=_as_tuple(default, size, str) or ("",) * size,
            string_type=STRING_TYPES[string_type],
            menu_items=tuple(menu_items or ()),
            menu_labels=tuple(menu_labels or menu_items or ()),
            **common,
        )
    else:
        # float / int - 범위는 주지 않으면 생성자 기본값을 그대로 둔다.
        cast = float if kind == "float" else int
        numeric: dict[str, Any] = dict(common)
        if min_value is not None:
            numeric["min"] = cast(min_value)
        if max_value is not None:
            numeric["max"] = cast(max_value)
        cls = hou.FloatParmTemplate if kind == "float" else hou.IntParmTemplate
        template = cls(
            name,
            label,
            size,
            default_value=_as_tuple(default, size, cast),
            **numeric,
        )

    if hide_when:
        # 생성자에 없다 - disable_when 과 달리 setConditional 로만 걸 수 있다(실측).
        template.setConditional(hou.parmCondType.HideWhen, hide_when)
    return template


def describe_parm_template(template: hou.ParmTemplate) -> dict[str, Any]:
    """템플릿을 사람이 읽을 수 있는 요약으로. 붙인 뒤 확인용으로 돌려준다."""
    entry: dict[str, Any] = {
        "name": template.name(),
        "label": template.label(),
        "kind": type(template).__name__.replace("ParmTemplate", "").lower(),
    }
    if is_ramp(template):
        # 램프의 defaultValue 는 기본 점 개수다. 값 기본값으로 오해하지 않게 따로 둔다.
        entry["ramp_type"] = str(template.parmType()).rsplit(".", 1)[-1]
        entry["default_points"] = template.defaultValue()
        return _describe_common(template, entry)
    for key, getter in (
        ("size", "numComponents"),
        ("default", "defaultValue"),
        ("min", "minValue"),
        ("max", "maxValue"),
    ):
        method = getattr(template, getter, None)
        if method is None:
            continue
        try:
            value = method()
        except hou.OperationFailed:
            continue
        entry[key] = list(value) if isinstance(value, tuple) else value

    items = getattr(template, "menuItems", None)
    if items is not None:
        try:
            values = list(items())
        except hou.OperationFailed:
            values = []
        if values:
            entry["menu"] = values
    return _describe_common(template, entry)


def _describe_common(template: hou.ParmTemplate, entry: dict[str, Any]) -> dict[str, Any]:
    disable_when = template.disableWhen()
    if disable_when:
        entry["disable_when"] = disable_when
    callback = template.scriptCallback()
    if callback:
        entry["script_callback"] = callback
    return entry


def component_names(template: hou.ParmTemplate) -> list[str]:
    """템플릿이 만들 실제 파라미터 이름들.

    성분이 여럿이면 `size1`/`size2` 처럼 이름이 갈라진다. set_parms 에 어떤
    이름을 줘야 하는지 알려 주려면 이게 필요하다. nodetypes 모듈이 같은 일을
    하지만 그쪽은 노드 타입에서, 여기는 템플릿에서 뽑는다.
    """
    getter = getattr(template, "numComponents", None)
    count = getter() if getter else 1
    if count <= 1:
        return [template.name()]
    scheme = str(template.namingScheme()).rsplit(".", 1)[-1]
    suffix = {
        "Base1": lambda i: str(i + 1),
        "XYZW": lambda i: "xyzw"[i],
        "XYWH": lambda i: "xywh"[i],
        "UVW": lambda i: "uvw"[i],
        "RGBA": lambda i: "rgba"[i],
        "MinMax": lambda i: ("min", "max")[i],
        "MaxMin": lambda i: ("max", "min")[i],
        "StartEnd": lambda i: ("start", "end")[i],
        "BeginEnd": lambda i: ("begin", "end")[i],
    }.get(scheme)
    if suffix is None:
        return [template.name()]
    return [template.name() + suffix(i) for i in range(count)]
