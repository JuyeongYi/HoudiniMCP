"""Diagnose OpenCL SOP kernels: compile errors and binding problems.

groom 팩의 설계(무거운 계산은 VEX/OpenCL 로)가 이 팩에 두라고 한 자리다. VEX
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
groom 팩 설계(groom.md)가 실측한 것과 같다.

`#bind` 가 가리키는 어트리뷰트가 입력에 없으면 읽기(`name`)는 조용히 0 을
주지만(경고 `No output attribute/volume/vdb specified.` 만 남는다), 쓰기
(`&name`)는 쿡 에러 `Invalid attribute '<name>'` 로 막힌다(실측) - OpenCL SOP
는 쓰기 바인딩도 이미 있는 어트리뷰트에만 쓸 수 있고, `input=` 을 음수로
줘도 새 어트리뷰트를 만들어 주지 않는다.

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
    r"<kernel>:(?P<line>\d+):(?P<column>\d+):\s*(?P<severity>error|warning|note):\s*(?P<message>[^\n]*)"
)
"""OpenCL 컴파일러(clang) 진단(실측). vcc 와 형식이 달라 별도 정규식을 쓴다.

실측: `node.errors()` 가 주는 줄은 `OpenCL Exception: <kernel>:2714:1: error:
...` 처럼 `<kernel>:` 앞에 접두사가 붙는다 - `^` 로 줄 시작에 앵커하면 걸리지
않는다. 그리고 `line`(2714)은 OpenCL SOP 가 헤더를 잔뜩 붙인 뒤의 생성된
프로그램 줄 번호라서 사용자 kernelcode 의 줄 번호와 다르다(실측: 수천 줄
차이). 대신 진단 바로 다음 줄에 clang 이 문제가 된 소스 줄을 그대로
에코한다 - `_parse_kernel_diagnostics`/`_attach_source` 가 그 텍스트를 원본
kernelcode 에서 찾아 진짜 줄 번호로 되짚는다."""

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
        raise ValueError(f"No such node: {path}")
    if node.type().name() != NODE_TYPE:
        raise ValueError(
            f"{path} is not an OpenCL SOP (type {node.type().name()}). "
            f"diagnose_opencl only accepts opencl nodes."
        )
    return node


def _parse_kernel_diagnostics(text: str) -> list[dict[str, Any]]:
    """`node.errors()`/`node.warnings()` 텍스트에서 `<kernel>:` 진단을 뽑는다.

    `generated_line` 은 OpenCL SOP 가 헤더를 붙인 뒤의 줄 번호라 그대로는
    쓸모가 없다 - 진단 바로 다음 줄에 clang 이 에코하는 소스 텍스트를
    `_echoed_source` 에 남겨 `_attach_source` 가 사용자 kernelcode 에서 되짚게
    한다.
    """
    lines = text.splitlines()
    diagnostics = []
    for m in _KERNEL_DIAGNOSTIC.finditer(text):
        line_index = text.count("\n", 0, m.start())
        echoed = lines[line_index + 1] if line_index + 1 < len(lines) else ""
        diagnostics.append(
            {
                "severity": m.group("severity"),
                "generated_line": int(m.group("line")),
                "column": int(m.group("column")),
                "message": m.group("message").strip(),
                "_echoed_source": echoed,
            }
        )
    return diagnostics


def _attach_source(diagnostics: list[dict[str, Any]], code: str) -> None:
    """`_echoed_source` 를 사용자 kernelcode 에서 찾아 진짜 줄 번호를 붙인다.

    한 줄이 코드 안에서 유일하게 걸릴 때 `line` 을 확정한다. 같은 줄이 여러
    번 나와 어느 쪽인지 모르는 진단은, 확정한 진단들이 가리키는 생성 줄
    차이(헤더 길이)가 하나로 모이면 그 차이로 되짚는다. 그것도 안 되면 에코된
    텍스트만 `source` 로 남기고 `line` 은 비워 둔다(`generated_line` 은 항상
    남아 있다).
    """
    lines = code.splitlines()
    # @-바인딩 모드에서 clang 은 매크로로 바뀐 줄을 에코한다(`@P.set(q)` ->
    # `AT_P_set(q)`, GUI 실측). 사용자 줄도 같은 모양으로 바꿔 대조한다.
    expanded = [_expand_at_syntax(line).strip() for line in lines]
    offsets: set[int] = set()
    unresolved: list[dict[str, Any]] = []
    for diagnostic in diagnostics:
        echoed = diagnostic.pop("_echoed_source", "")
        stripped = echoed.strip()
        if not stripped:
            unresolved.append(diagnostic)
            continue
        matches = [
            i for i, line in enumerate(lines)
            if line.strip() == stripped or expanded[i] == stripped
        ]
        if len(matches) == 1:
            diagnostic["line"] = matches[0] + 1
            diagnostic["source"] = lines[matches[0]]
            offsets.add(diagnostic["generated_line"] - diagnostic["line"])
        else:
            diagnostic["source"] = stripped
            unresolved.append(diagnostic)
    # 헤더는 사용자 코드 앞에 통째로 붙으므로 한 번의 쿡 안에서 줄 차이가
    # 일정하다. 확정한 진단들이 같은 차이를 가리키면 나머지에도 적용한다.
    if len(offsets) == 1:
        offset = offsets.pop()
        for diagnostic in unresolved:
            line = diagnostic["generated_line"] - offset
            if 1 <= line <= len(lines):
                diagnostic["line"] = line
                diagnostic["source"] = lines[line - 1]


_AT_METHOD = re.compile(r"@(\w+)\.(\w+)")
_AT_NAME = re.compile(r"@(\w+)")


def _expand_at_syntax(line: str) -> str:
    """OpenCL SOP 의 @-바인딩 문법을 컴파일러가 보는 매크로 이름으로 바꾼다."""
    return _AT_NAME.sub(r"AT_\1", _AT_METHOD.sub(r"AT_\1_\2", line))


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
    """Cook an OpenCL SOP and report kernel compile errors and binding problems.

    Cooks the node for real (unlike VEX, OpenCL has no standalone compiler, so
    there is no scene-free check). Flags two common blockers first even when the
    code is correct: the default empty entry in the Bindings multiparm
    (`Binding named '' has invalid name.`) and a `kernelname` parm that differs
    from the kernel function name (`CL_INVALID_KERNEL_NAME`).

    Also lists the `#bind` pragmas (@-binding snippet mode). With input_path,
    checks that point/prim/vertex/detail bound attributes exist on that node.

    Args:
        path: OpenCL SOP node path.
        input_path: Input node path to check bound attributes against, usually
            the node feeding the kernel's `input=` index. Omit to list pragmas
            without checking.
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
            "Kernel code is empty. Check kernelcode if usecode is on, "
            "kernelfile if it is off."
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
            raise ValueError(f"No such node: {input_path}")
        attribs = geometry_attribs(upstream)
        report["input"] = {"path": upstream.path(), "comment": upstream.comment()}
        if attribs:
            unresolved = []
            for bind in binds:
                if bind["class"] == "parm" or bind["input"] != 0:
                    continue
                # attribs 는 validate.ELEMENT_CLASSES 키("point"/"prim"/"vertex"/
                # "detail")를 쓴다. #bind pragma 는 "primitive" 도 받아 주므로
                # (실측) 조회용으로만 "prim" 에 맞춘다 - 보고용 class 라벨은
                # pragma 가 실제로 쓴 이름을 그대로 남긴다.
                lookup_cls = "prim" if bind["class"] == "primitive" else bind["class"]
                attrib_name = bind["attribute"] or bind["name"]
                found = attrib_name in attribs.get(lookup_cls, {})
                if not found:
                    unresolved.append(
                        {
                            "bind": bind["name"],
                            "attribute": attrib_name,
                            "class": bind["class"],
                            "write": bind["write"],
                        }
                    )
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
            f"Cause: empty entry(ies) in the Bindings multiparm (#{indices}). "
            f"Set the bindings parm to 0 or fill in the entry names."
        )
    if any("invalid_kernel_name" in e.lower().replace(" ", "_") for e in errors) or any(
        "clCreateKernel" in e for e in errors
    ):
        found = f"kernel void {kernel_name}" in code or f"kernel {kernel_name}" in code
        if use_code and at_binding and not found:
            return (
                f"The kernelname parm ({kernel_name!r}) differs from the function name in the kernel code. "
                f"Name the function `kernel void {kernel_name}(...)` or set "
                f"kernelname to the function name in the code."
            )
        return "OpenCL could not find the kernel (CL_INVALID_KERNEL_NAME). Make kernelname match the kernel function name."
    # "Invalid attribute" 에러(실측: bindings=0 인데 #bind 가 입력에 없는
    # 어트리뷰트를 가리킬 때)는 unresolved_binds 가 이미 어떤 바인딩·
    # 어트리뷰트인지 정확히 짚고 있으므로, 아래 일반 에러 폴백보다 먼저 이
    # 설명을 준다.
    if report.get("unresolved_binds") and any("invalid attribute" in e.lower() for e in errors):
        names = ", ".join(b["attribute"] for b in report["unresolved_binds"])
        return (
            f"Bound attributes missing from the input: {names}. OpenCL cannot bind "
            f"attributes that do not exist - create them with an upstream wrangle."
        )
    # 컴파일 에러는 node.errors() 한 항목에 여러 개가 뭉쳐 온다 - 개수는
    # 파싱한 진단으로 세고, 첫 에러는 kernelcode 줄 번호로 짚는다.
    compile_errors = [
        d for d in report.get("kernel_diagnostics") or [] if d["severity"] == "error"
    ]
    if compile_errors:
        first = compile_errors[0]
        where = f"line {first['line']}" if "line" in first else f"generated code line {first['generated_line']}"
        return (
            f"{len(compile_errors)} compile error(s). First: {report.get('source', 'kernelcode')} {where}"
            f" (column {first['column']}): {first['message']}"
        )
    if errors:
        return f"{len(errors)} error(s). First: {errors[0]}"
    if report.get("unresolved_binds"):
        names = ", ".join(b["attribute"] for b in report["unresolved_binds"])
        return (
            f"Bound attributes missing from the input: {names}. OpenCL cannot bind "
            f"attributes that do not exist - create them with an upstream wrangle."
        )
    if report.get("warnings"):
        return f"{len(report['warnings'])} warning(s): {report['warnings'][0]}"
    return "No cook errors."
