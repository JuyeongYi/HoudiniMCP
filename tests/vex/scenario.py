"""houdini_mcp_vex 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/package_order, tests/sop 가 쓰는 방식과 같다.

여기서 못 박는 것:

  - VEXpression 을 순수 VEX 로 옮겨 vcc 로 컴파일한다는 것(줄·열 번호 보존)
  - 컴파일이 실패하면 노드를 만들지도, 기존 코드를 덮지도 않는다는 것
  - opinputN 바인딩이 두 번째 이후 입력과 대조된다는 것
  - ch() 계열 호출이 스페어 파라미터로 자동 생성된다는 것(create_channel_parms)
  - 설치본 도움말(vex.zip/expressions.zip)에서 요약·인자 이름을 뽑는다는 것
  - OpenCL SOP 의 두 함정(빈 Bindings 항목, kernelname 불일치)을 정확히
    진단한다는 것

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다.
"""

from __future__ import annotations

import json
import sys
import traceback

MARKER = "VEXTEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""

WORKING_KERNEL = """#bind point P float3
kernel void k(int nelem, __global float3* P)
{
    int idx = get_global_id(0);
    if (idx >= nelem) return;
    P[idx] = P[idx] + (float3)(0, 1, 0);
}
"""


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_vex"))
    call = {spec.name: spec.fn for spec in get_registry().all() if spec.package == "houdini_mcp_vex"}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}
    parent = hou.node("/obj").createNode("geo", node_name="vex_regression").path()

    box = hou.node(parent).createNode("box", node_name="wall_body")
    sphere = hou.node(parent).createNode("sphere", node_name="reference_sphere")

    # --- reference ----------------------------------------------------
    out["contexts"] = run("list_vex_contexts")
    out["contexts_sop"] = run("list_vex_contexts", context="sop")
    out["noise_info"] = run("vex_function_info", name="noise", context="sop")
    out["noise_fuzzy"] = run("vex_function_info", name="nois", context="sop")
    out["search_noise"] = run("search_vex_functions", query="curl noise", context="sop")
    out["expr_ch"] = run("expression_function_info", name="ch")
    out["expr_search"] = run("expression_function_info", query="clamp value")

    # --- validate (컴파일만, 씬을 안 건드린다) -------------------------
    out["validate_ok"] = run(
        "validate_vex", code="@P.y += 1;", mode="snippet", context="cvex"
    )
    out["validate_cross_check"] = run(
        "validate_vex", code="@P.y += @nosuch;", input_path=box.path()
    )
    broken = call["validate_vex"](code="@P.y +=;;; garbage", mode="snippet")
    out["validate_broken_ok"] = broken["ok"]
    out["validate_broken_error_line"] = broken["errors"][0]["line"] if broken["errors"] else None
    called.add("validate_vex")

    # --- create_wrangle: 다중 입력, 채널 파라미터 자동 생성 ------------
    wrangle = run(
        "create_wrangle",
        parent=parent,
        code=(
            '@P.y += chf("height") * fit01(rand(@ptnum), 0, 1);\n'
            "@Cd = v@opinput1_P * 0 + 1;"
        ),
        comment="Push wall points up and tint from reference sphere (regression)",
        name="push_and_tint",
        run_over="point",
        input_paths=[box.path(), sphere.path()],
    )
    out["wrangle_created"] = {
        "path": wrangle["path"],
        "channels": wrangle["channels"],
        "channel_parms": wrangle["channel_parms"],
        "cross_check": wrangle["cross_check"],
        "cook_points": wrangle["cook"]["points"],
        "attrib_summary_keys": sorted(wrangle["cook"].get("attrib_summary", {})),
    }

    # --- update_wrangle -------------------------------------------------
    updated = run(
        "update_wrangle",
        path=wrangle["path"],
        code='@P.y += chf("height");\n@Cd = {1, 0, 0};',
        comment="Push wall points up (regression, updated)",
    )
    out["wrangle_updated"] = {
        "channel_parms": updated["channel_parms"],
        "previous_line_count": updated["previous_line_count"],
    }

    # --- list_wrangles / diagnose_wrangle -------------------------------
    listed = run("list_wrangles", root=parent)
    out["list_wrangles_count"] = listed["count"]

    diag = run("diagnose_wrangle", path=wrangle["path"], cook=True)
    out["diagnose_summary"] = diag["summary"]

    # 컴파일이 실패해도 노드를 만들지 않는다는 것 + 깨진 코드가 다음에
    # 무엇을 할지 알려 준다는 것.
    try:
        call["create_wrangle"](
            parent=parent, code="@P.y +=;;; garbage",
            comment="should not be created", name="broken_wrangle",
        )
        out["reject_message"] = ""
    except Exception as exc:
        out["reject_message"] = str(exc)
    out["broken_wrangle_absent"] = hou.node(parent + "/broken_wrangle") is None

    # comment 필수라는 것
    try:
        call["create_wrangle"](parent=parent, code="@P.y += 1;", comment="   ", name="no_comment")
        out["comment_required_message"] = ""
    except Exception as exc:
        out["comment_required_message"] = str(exc)

    # --- diagnose_opencl --------------------------------------------------
    ocl_empty_bindings = hou.node(parent).createNode("opencl", node_name="ocl_empty_bindings")
    ocl_empty_bindings.setInput(0, box)
    ocl_empty_bindings.parm("usecode").set(1)
    ocl_empty_bindings.parm("atbinding").set(1)
    ocl_empty_bindings.parm("kernelname").set("k")
    ocl_empty_bindings.parm("kernelcode").set(WORKING_KERNEL)
    out["opencl_empty_bindings"] = run("diagnose_opencl", path=ocl_empty_bindings.path())

    ocl_working = hou.node(parent).createNode("opencl", node_name="ocl_working")
    ocl_working.setInput(0, box)
    ocl_working.parm("usecode").set(1)
    ocl_working.parm("atbinding").set(1)
    ocl_working.parm("bindings").set(0)
    ocl_working.parm("kernelname").set("k")
    ocl_working.parm("kernelcode").set(WORKING_KERNEL)
    working_diag = call["diagnose_opencl"](path=ocl_working.path(), input_path=box.path())
    called.add("diagnose_opencl")
    out["opencl_working"] = working_diag

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False, default=str))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
