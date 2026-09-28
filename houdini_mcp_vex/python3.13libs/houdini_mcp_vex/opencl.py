"""OpenCL SOP 커널의 컴파일·바인딩 문제를 읽는다.

hair 팩의 설계(무거운 계산은 VEX/OpenCL 로)가 이 팩에 두라고 한 자리다. VEX
컴파일러(vcc)와 달리 OpenCL 커널은 노드를 쿡해야만 컴파일된다 - 별도 실행
파일이 없다(실측: `$HFS/bin` 에 OpenCL 전용 컴파일러가 없다). 그래서
validate.py 처럼 씬 밖에서 검증할 수 없고, 이 모듈은 노드를 쿡해서 진단한다.

Houdini 22.0.368 실측:

    kernel void k(int nelem, __global float3* P) { ... }   커널 함수
    #bind point P float3                                    @-바인딩 pragma
    #bind point &err float                                  & 는 쓰기(export)
    #bind detail cluster_start int[] input=1                input= 은 입력 인덱스(기본 0)
    #bind point Ps float3 name=P input=1                     name= 은 실제 어트리뷰트 이름 override
    #bind parm ns int val=32                                 상수 파라미터

`usecode`(코드 스니펫 씀) 와 `atbinding`(@-바인딩 pragma 씀)를 켜고 커널을
쓸 때, 커널 함수 이름은 **`kernelname` 파라미터 값과 정확히 같아야** 컴파일된다
(실측: 다르면 `clCreateKernel (-46: CL_INVALID_KERNEL_NAME)`). 그리고 Bindings
멀티파라미터는 기본값이 빈 항목 1개다(실측: `bindings=1`, `bindings1_name=""`)
- @-바인딩 pragma 만 쓸 때 이걸 지우지 않으면(`bindings=0`) 코드가 완전히
맞아도 `Binding named '' has invalid name.` 로 쿡이 막힌다. 이 두 함정이
hair.md 가 실측한 것과 같다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

import re
from typing import Any

import hou

from houdini_mcp import tool

from . import _common
from .validate import geometry_attribs

NODE_TYPE = "opencl"

_KERNEL_DIAGNOSTIC = re.compile(
    r"^<kernel>:(?P<line>\d+):(?P<column>\d+):\s*(?P<severity>error|warning|note):\s*(?P<message>.*)$",
    re.M,
)
"""OpenCL 컴파일러(clang) 진단 한 줄(실측). vcc 와 형식이 달라 별도 정규식을 쓴다."""

_BIND = re.compile(
    r"^\s*#\s*bind\s+(?P<cls>point|prim|primitive|vertex|detail|parm)\s+"
    r"(?P<write>&)?(?P<name>[A-Za-z_]\w*)\s+(?P<type>[A-Za-z_]\w*(?:\[\])?)"
    r"(?P<rest>[^\n]*)$",
    re.M,
)
_BIND_KV = re.compile(r"(?P<key>\w+)\s*=\s*(?P<value>\S+)")

ATTRIB_CLASSES = ("detail", "primitive", "point", "vertex")
"""bindings#_attribclass 메뉴 순서(실측). validate.ELEMENT_CLASSES 는 prim 을
쓰지만 여기 메뉴 라벨은 primitive 다."""

MAX_ENTRIES = 32
"""Bindings 멀티파라미터를 읽는 상한. 비정상적으로 많으면 여기서 멈춘다."""


def _require_opencl(path: str) -> hou.Node:
    node = hou.node(path)
    if node is None:
        raise ValueError(f"그런 노드가 없습니다: {path}")
    if node.type().name() != NODE_TYPE:
        raise ValueError(
            f"{path} 는 OpenCL SOP 가 아닙니다(타입 {node.type().name()}). "
            f"diagnose_opencl 은 opencl 노드만 봅니다."
        )
    return node


def _parse_kernel_diagnostics(text: str) -> list[dict[str, Any]]:
    return [
        {
            "severity": m.group("severity"),
            "line": int(m.group("line")),
            "column": int(m.group("column")),
            "message": m.group("message"),
        }
        for m in _KERNEL_DIAGNOSTIC.finditer(text)
    ]


def _attach_source(diagnostics: list[dict[str, Any]], code: str) -> None:
    lines = code.splitlines()
    for diagnostic in diagnostics:
        index = diagnostic["line"] - 1
        if 0 <= index < len(lines):
            diagnostic["source"] = lines[index]


def _parse_binds(code: str) -> list[dict[str, Any]]:
    """커널 코드의 `#bind` pragma 를 읽는다. 실제로 컴파일러에 넘어가는 것과
    별개로, 무엇을 바인딩하려 했는지 사람이 보기 좋게 요약한다."""
    entries = []
    for m in _BIND.finditer(code):
        rest = dict(_BIND_KV.findall(m.group("rest") or ""))
        entries.append(
            {
                "class": m.group("cls"),
                "name": m.group("name"),
                "type": m.group("type"),
                "write": bool(m.group("write")),
                "input": int(rest["input"]) if "input" in rest else 0,
                "attribute": rest.get("name"),  # name= 은 실제 어트리뷰트 이름 override
            }
        )
    return entries


def _binding_multiparm(node: hou.Node) -> list[dict[str, Any]]:
    """Bindings 멀티파라미터(UI 로 만든 바인딩)를 읽는다. #bind pragma 와 별개 경로다."""
    count = node.parm("bindings").eval()
    entries: list[dict[str, Any]] = []
    if count <= 0:
        return entries
    class_template = node.parm("bindings1_attribclass").parmTemplate()
    class_labels = class_template.menuItems()
    for i in range(1, min(count, MAX_ENTRIES) + 1):
        name = node.parm(f"bindings{i}_name").eval()
        class_index = node.parm(f"bindings{i}_attribclass").eval()
        entries.append(
            {
                "index": i,
                "name": name,
                "attribclass": class_labels[class_index] if 0 <= class_index < len(class_labels) else class_index,
                "empty_name": not name.strip(),
            }
        )
    return entries


@tool()
def diagnose_opencl(path: str, input_path: str | None = None) -> dict[str, Any]:
    """OpenCL SOP 커널을 쿡해서 컴파일 에러·바인딩 문제를 읽는다.

    노드를 실제로 쿡해야 한다 - VEX 의 vcc 와 달리 OpenCL 은 씬 밖에서 검증할
    독립 실행 파일이 없다. 코드 자체가 맞아도 흔히 막히는 두 가지를 먼저
    짚는다: Bindings 멀티파라미터의 기본 빈 항목(지우지 않으면
    `Binding named '' has invalid name.`), 그리고 `kernelname` 파라미터가
    커널 함수 이름과 다른 경우(`CL_INVALID_KERNEL_NAME`).

    `#bind` pragma(@-바인딩 스니펫 모드)를 읽어 무엇을 바인딩하려 했는지도
    보여준다. input_path 를 주면 point/prim/vertex/detail 바인딩의 어트리뷰트
    이름이 그 노드에 실제로 있는지 대조한다.

    Args:
        path: OpenCL SOP 노드 경로.
        input_path: 바인딩 어트리뷰트를 대조할 입력 노드 경로. 보통 그 커널의
            해당 `input=` 인덱스 노드다. 생략하면 대조 없이 pragma 목록만 준다.
    """
    node = _require_opencl(path)

    use_code = bool(node.parm("usecode").eval())
    at_binding = bool(node.parm("atbinding").eval())
    kernel_name = node.parm("kernelname").eval()

    report: dict[str, Any] = {
        "path": node.path(),
        "comment": node.comment(),
        "use_code": use_code,
        "at_binding": at_binding,
        "kernel_name": kernel_name,
    }

    if use_code:
        code = node.parm("kernelcode").eval()
        report["source"] = "kernelcode"
    else:
        raw = node.parm("kernelfile").eval()
        report["source"] = "kernelfile"
        report["kernel_file"] = raw
        if raw:
            resolved = _common.to_path(raw)
            report["kernel_file_exists"] = resolved.is_file()
            code = resolved.read_text(encoding="utf-8", errors="replace") if resolved.is_file() else ""
        else:
            code = ""
            report["kernel_file_exists"] = False

    if not code.strip():
        report["warning"] = (
            "커널 코드가 비어 있습니다. usecode 가 켜져 있으면 kernelcode 를, "
            "꺼져 있으면 kernelfile 을 확인하세요."
        )

    binds = _parse_binds(code) if at_binding else []
    if at_binding:
        report["binds"] = binds
    multiparm = _binding_multiparm(node)
    report["bindings_multiparm"] = multiparm
    empty_bindings = [e for e in multiparm if e["empty_name"]]

    if input_path:
        upstream = hou.node(input_path)
        if upstream is None:
            raise ValueError(f"그런 노드가 없습니다: {input_path}")
        attribs = geometry_attribs(upstream)
        report["input"] = {"path": upstream.path(), "comment": upstream.comment()}
        if attribs:
            unresolved = []
            for bind in binds:
                if bind["class"] == "parm" or bind["input"] != 0:
                    continue
                cls = "primitive" if bind["class"] == "prim" else bind["class"]
                attrib_name = bind["attribute"] or bind["name"]
                found = any(attrib_name in attribs.get(c, {}) for c in attribs)
                if not found:
                    unresolved.append({"bind": bind["name"], "attribute": attrib_name, "class": cls})
            if unresolved:
                report["unresolved_binds"] = unresolved

    try:
        node.cook(force=True)
        cook_failed = None
    except hou.OperationFailed as exc:
        cook_failed = str(exc).splitlines()[0]

    errors = [t.strip() for t in node.errors() if t and t.strip()]
    warnings = [t.strip() for t in node.warnings() if t and t.strip()]
    report["errors"] = errors[:5]
    report["warnings"] = warnings[:5]
    if cook_failed:
        report["cook_failed"] = cook_failed

    kernel_diagnostics = _parse_kernel_diagnostics("\n".join(errors + warnings))
    if kernel_diagnostics:
        _attach_source(kernel_diagnostics, code)
        report["kernel_diagnostics"] = kernel_diagnostics

    report["summary"] = _diagnosis(report, empty_bindings, use_code, at_binding, kernel_name, code)
    return report


def _diagnosis(
    report: dict[str, Any],
    empty_bindings: list[dict[str, Any]],
    use_code: bool,
    at_binding: bool,
    kernel_name: str,
    code: str,
) -> str:
    """무엇부터 고쳐야 하는지 한 줄로."""
    errors = report.get("errors") or []
    if any("invalid name" in e.lower() for e in errors) and empty_bindings:
        indices = ", ".join(str(e["index"]) for e in empty_bindings)
        return (
            f"Bindings 멀티파라미터의 빈 항목({indices}번)이 원인입니다. "
            f"bindings 파라미터를 0 으로 줄이거나 그 항목의 이름을 채우세요."
        )
    if any("invalid_kernel_name" in e.lower().replace(" ", "_") for e in errors) or any(
        "clCreateKernel" in e for e in errors
    ):
        found = f"kernel void {kernel_name}" in code or f"kernel {kernel_name}" in code
        if use_code and at_binding and not found:
            return (
                f"kernelname 파라미터({kernel_name!r})가 커널 코드 안의 함수 이름과 "
                f"다릅니다. 커널 함수를 `kernel void {kernel_name}(...)` 로 짓거나 "
                f"kernelname 을 코드의 함수 이름으로 맞추세요."
            )
        return "OpenCL 이 커널을 찾지 못했습니다(CL_INVALID_KERNEL_NAME). kernelname 과 커널 함수 이름을 맞추세요."
    if errors:
        return f"에러 {len(errors)}개. 첫 에러: {errors[0]}"
    if report.get("unresolved_binds"):
        names = ", ".join(b["attribute"] for b in report["unresolved_binds"])
        return (
            f"바인딩한 어트리뷰트가 입력에 없습니다: {names}. OpenCL 은 없는 "
            f"어트리뷰트를 바인딩하지 못합니다 - 앞 wrangle 로 만들어 두세요."
        )
    if report.get("warnings"):
        return f"경고 {len(report['warnings'])}개: {report['warnings'][0]}"
    return "쿡 에러 없습니다."
