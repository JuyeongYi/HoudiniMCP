"""houdini_mcp_vex 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/package_order, tests/sop 가 쓰는 방식과 같다.

여기서 못 박는 것:

  - VEXpression 을 순수 VEX 로 옮겨 vcc 로 컴파일한다는 것(줄·열 번호 보존)
  - 컴파일이 실패하면 노드를 만들지도, 기존 코드를 덮지도 않는다는 것
  - opinputN 바인딩이 두 번째 이후 입력과 대조된다는 것
  - ch() 계열 호출이 스페어 파라미터로 자동 생성된다는 것(create_channel_parms). Houdini 버튼과
    같은 폴더(스니펫 바로 앞)에 만들고, 만든 뒤 스니펫을 다시 넣어 값이 결과에 실제로 반영된다는 것
    (코드를 넣은 뒤 만든 파라미터는 다시 넣기 전까지 0 을 읽는다 - Houdini bug #123616)
  - 다른 노드를 가리키는 ch() 경로(`ch("../ctrl/amp")`)나 유효하지 않은
    이름은 스페어 파라미터로 만들지 않고 external_refs/unresolved_channel_refs
    로 따로 알린다는 것(2026-09 리뷰 major #1, #6)
  - channel_values 의 타입이 안 맞아도 예외 없이 invalid_values 로 알리고
    노드는 그대로 남는다는 것(2026-09 리뷰 major #2)
  - 설치본 도움말(vex.zip/expressions.zip)에서 요약·인자 이름을 뽑는다는 것
  - OpenCL SOP 의 두 함정(빈 Bindings 항목, kernelname 불일치)을 정확히
    진단한다는 것
  - OpenCL 컴파일러 진단(`<kernel>:line:col: error: ...`)이 실제 에러
    텍스트와 매칭되고, 생성된 프로그램의 줄 번호가 아니라 사용자 kernelcode
    의 줄 번호로 되짚힌다는 것(2026-09 리뷰 minor #3)
  - unresolved_binds 가 바인딩의 클래스 안에서만 어트리뷰트를 찾고,
    'Invalid attribute' 에러가 나면 요약이 그 힌트를 우선한다는 것
    (2026-09 리뷰 minor #4)
  - wrangle 은 어트리뷰트를 자유롭게 만들되, 이름이 위치·방향·법선·회전·변환을 뜻하는
    새 float 벡터·행렬에 type info 가 없으면 노드를 남기지 않고(create) 이전 코드를
    지키며(update) 거절한다는 것. 만드는 쪽이 정한다 - 거절 메시지가 코드에 넣을
    setattribtypeinfo 줄을 주고, 코드의 리터럴 호출은 "none" 과 점 0 개까지 선언으로
    친다. 앞에서 만들어 둔 것(create_attributes 가 만드는 모양)에 쓰면 type info 가
    그대로라는 것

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

SYNTAX_ERROR_KERNEL = """#bind point P float3
kernel void k(int nelem, __global float3* P)
{
    int idx = get_global_id(0);
    if (idx >= nelem) return;
    P[idx].x = P[idx].x +
}
"""
"""6번째 줄이 연산자만 있고 피연산자가 없다(실측: clang 이 다음 줄의 `}` 에서
'expected expression' 을 낸다 - 그래서 못 박는 줄 번호는 7이다)."""

AT_SYNTAX_ERROR_KERNEL = """#bind point &P float3

@KERNEL
{
    float3 p = zz;
    p.x += ww;
    p.x += ww;
    @P.set(qq);
}
"""
"""@-바인딩 모드 커널. 5번째 줄은 유일, 6·7번째 줄은 같은 텍스트, 8번째 줄은
clang 이 `AT_P_set(qq);` 로 에코한다(GUI 실측) - 셋 다 kernelcode 줄로 되짚혀야
한다."""

WRITE_MISSING_ATTRIB_KERNEL = """#bind point &missing float3
kernel void k(int nelem, __global float3* missing)
{
    int idx = get_global_id(0);
    if (idx >= nelem) return;
    missing[idx].x = missing[idx].x + 1.0f;
}
"""
"""`missing` 은 입력에 없는 점 어트리뷰트다. 쓰기(&) 바인딩이라 실측대로
`Invalid attribute 'missing'` 쿡 에러가 난다(읽기였다면 경고만 남고 에러는
안 난다)."""

CLASS_MISMATCH_KERNEL = """#bind prim P float3
kernel void k(int nelem, __global float3* P)
{
    int idx = get_global_id(0);
    if (idx >= nelem) return;
}
"""
"""`P` 는 점 어트리뷰트지 프리미티브 어트리뷰트가 아니다 - class 를 무시하고
아무 클래스에서나 찾으면 이 바인딩이 (잘못) 풀린 것으로 나온다."""


_FINDERS = {
    "point": "findPointAttrib",
    "prim": "findPrimAttrib",
    "vertex": "findVertexAttrib",
    "detail": "findGlobalAttrib",
}


DECLARE_SNIPPET = (
    '{ vector value = {0, 0, 0}; addattrib(0, "point", "dir", value); '
    'setattribtypeinfo(0, "point", "dir", "vector"); }\n'
    '{ vector value = {0, 0, 0}; addattrib(0, "point", "rest", value); '
    'setattribtypeinfo(0, "point", "rest", "point"); }'
)
"""create_attributes(sop 팩)가 만드는 선언 노드의 모양. vex 팩은 sop 팩을 모르므로 hou 로 흉내 낸다."""


def _typeinfo_steps(hou, call, run, parent: str, box) -> dict[str, object]:
    """type info 규칙 시나리오. 거절은 노드·코드를 남기지 않는지까지 본다."""
    out: dict[str, object] = {}

    def attempt(tool: str, **kwargs) -> str:
        try:
            call[tool](**kwargs)
        except Exception as exc:  # 거절 메시지가 다음에 무엇을 할지 알려 주는지 본다.
            return str(exc)
        return ""

    def hom_type(path: str, cls: str, name: str) -> str | None:
        attrib = getattr(hou.node(path).geometry(), _FINDERS[cls])(name)
        return None if attrib is None else attrib.options().get("type", "")

    def code_of(path: str) -> str:
        return hou.node(path).parm("snippet").unexpandedString()

    def created(report: dict) -> dict[str, str]:
        return {f"{a['class']}:{a['name']}": a["typeinfo"] for a in report["attributes_created"]}

    inputs = [box.path()]

    # 방향·위치로 보이는데 type info 가 없는 dir, rest 는 거절하고 노드를 남기지 않는다.
    out["typeinfo_rejected_message"] = attempt(
        "create_wrangle", parent=parent, code="v@dir = {0, 1, 0};\nv@rest = @P;",
        comment="Undeclared direction and position must be rejected (regression)",
        name="dir_undeclared", input_paths=inputs,
    )
    out["typeinfo_rejected_absent"] = hou.node(parent + "/dir_undeclared") is None

    # 앞에서 선언된 것에 쓰면 통과하고 type info 가 그대로다.
    declared = hou.node(parent).createNode("attribwrangle", node_name="declare_dir_rest")
    declared.setInput(0, box)
    declared.parm("class").set(0)
    declared.parm("snippet").set(DECLARE_SNIPPET)
    fill = run(
        "create_wrangle", parent=parent, code="v@dir = {0, 1, 0};\nv@rest = @P;",
        comment="Fill the declared direction and rest position (regression)",
        name="fill_declared", input_paths=[declared.path()],
    )
    out["typeinfo_declared"] = {
        "dir": hom_type(fill["path"], "point", "dir"),
        "rest": hom_type(fill["path"], "point", "rest"),
        "attributes_created": fill["attributes_created"],
        "code": code_of(fill["path"]),
    }

    # 그 밖의 새 어트리뷰트는 막지 않는다: 스칼라, int, 문자열, 배열, 뜻을 모르는 벡터, 색, UV,
    # 표준 이름(자동으로 type info 를 받는다).
    free = run(
        "create_wrangle", parent=parent,
        code=(
            'f@mask = 1;\ni@count = 3;\ns@label = "a";\nf[]@weights = array(1.0, 2.0);\n'
            "v@noise3 = {1, 2, 3};\nv@tint = {1, 0, 0};\nu@uv2 = {0, 0};\n"
            "v@N = {0, 1, 0};\nv@Cd = {1, 0, 0};"
        ),
        comment="Attributes that need no declaration (regression)", name="free_attribs",
        input_paths=inputs,
    )
    out["typeinfo_free"] = created(free)

    # 행렬은 변환으로 본다. 이름에 local 이 들면 부모 기준이라 보지 않는다.
    out["typeinfo_matrix_message"] = attempt(
        "create_wrangle", parent=parent, code="4@xform = ident();",
        comment="Undeclared transform matrix must be rejected (regression)",
        name="xform_undeclared", input_paths=inputs,
    )
    local = run(
        "create_wrangle", parent=parent, code="4@localxform = ident();",
        comment="Local matrices do not follow the geometry (regression)", name="local_xform",
        input_paths=inputs,
    )
    out["typeinfo_local_matrix"] = created(local)

    # 만드는 코드가 setattribtypeinfo 로 정하면 통과한다. "none" 은 결과에서 안 정한 것과 같아 보이고,
    # 점이 없으면 호출이 돌지 않으므로 코드의 리터럴 호출을 읽어 선언으로 친다.
    in_code = run(
        "create_wrangle", parent=parent,
        code='v@aim = {1, 0, 0};\nsetattribtypeinfo(0, "point", "aim", "vector");',
        comment="Type info set in the code itself (regression)", name="typeinfo_in_code",
        input_paths=inputs,
    )
    out["typeinfo_in_code"] = created(in_code)
    plain = run(
        "create_wrangle", parent=parent,
        code='v@dir = {0, 1, 0};\nsetattribtypeinfo(0, "point", "dir", "none");',
        comment="Direction-like name declared as plain data (regression)", name="dir_plain_data",
        input_paths=inputs,
    )
    out["typeinfo_none_in_code"] = created(plain)
    no_points = run(
        "create_wrangle", parent=parent,
        code='v@rest = @P;\nsetattribtypeinfo(0, "point", "rest", "point");',
        comment="Declared in code with no points to run over (regression)", name="rest_no_points",
    )
    out["typeinfo_no_points"] = created(no_points)

    # update 가 방향류를 새로 만들면 거절하고 이전 코드를 그대로 둔다.
    before = code_of(free["path"])
    message = attempt("update_wrangle", path=free["path"], code=before + "\nv@offset = {0, 1, 0};")
    out["typeinfo_update_reject"] = {
        "message": message,
        "code_kept": code_of(free["path"]) == before,
        "offset_absent": hom_type(free["path"], "point", "offset") is None,
        "box": box.path(),
    }

    # 입력이 없는 생성기: 늘 있는 P 는 새로 만든 것으로 세지 않는다. 위치를 만들면 빈 Add SOP 를 안내한다.
    gen = run(
        "create_wrangle", parent=parent, code="addpoint(0, {0, 0, 0});",
        comment="Generator that only makes points (regression)", name="gen_points",
        run_over="detail",
    )
    out["typeinfo_generator"] = gen["attributes_created"]
    out["typeinfo_generator_message"] = attempt(
        "create_wrangle", parent=parent,
        code='int p = addpoint(0, {0, 0, 0});\nsetpointattrib(0, "center", p, {0, 0, 0});',
        comment="Generator making an undeclared position must be rejected (regression)",
        name="gen_center", run_over="detail",
    )

    # 볼륨 wrangle 은 보지 않는다.
    volume = run(
        "create_wrangle", parent=parent, code="@density = 1;",
        comment="Volume wrangles are not checked (regression)", name="volume_density",
        node_type="volumewrangle",
    )
    out["typeinfo_volume"] = {
        key: volume.get(key) for key in ("attributes_created", "typeinfo_check")
    }

    # 쿡이 실패하면 보지 않고 그렇다고 알린다(노드는 남는다).
    broken = hou.node(parent).createNode("attribwrangle", node_name="broken_upstream")
    broken.setInput(0, box)
    broken.parm("snippet").set("@P.y += ;")
    downstream = run(
        "create_wrangle", parent=parent, code="v@dir = {0, 1, 0};",
        comment="Downstream of a broken node (regression)", name="after_broken",
        input_paths=[broken.path()],
    )
    out["typeinfo_unchecked"] = downstream.get("typeinfo_check")

    # 툴을 거치지 않고 만든 wrangle 은 diagnose_wrangle 이 짚는다.
    raw = hou.node(parent).createNode("attribwrangle", node_name="raw_untyped_dir")
    raw.setInput(0, box)
    raw.parm("snippet").set("v@dir = {0, 1, 0};")
    raw_diag = run("diagnose_wrangle", path=raw.path())
    out["typeinfo_diagnose"] = {
        "missing": raw_diag.get("typeinfo_missing"),
        "hint": raw_diag.get("typeinfo_hint"),
        "summary": raw_diag["summary"],
    }
    return out


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_vex", load=True))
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
    out["search_noise"] = run("vex_function_info", query="curl noise", context="sop")
    out["search_random_point"] = run("vex_function_info", query="random point")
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

    # --- create_wrangle: ch() 가 다른 노드를 가리키는 경로/유효하지 않은
    # 이름이면 스페어 파라미터를 만들지 않고 external_refs 로 알린다는 것
    # (2026-09 리뷰 major #1, #6) -------------------------------------------
    ctrl = hou.node(parent).createNode("null", node_name="ctrl_amp")
    ctrl.addSpareParmTuple(hou.FloatParmTemplate("amp", "Amp", 1))
    ctrl.addSpareParmTuple(hou.FloatParmTemplate("offset", "Offset", 3))  # ParmTuple 로 풀리는 경로
    ext_wrangle = run(
        "create_wrangle",
        parent=parent,
        code=(
            '@P.y += ch("../ctrl_amp/amp") + ch("/obj/nothere/amp") '
            '+ ch("my amp");\n'
            'vector offset = chv("../ctrl_amp/offset");\n'
            '@P += offset;'
        ),
        comment="External ch() references, resolved and unresolved (regression)",
        name="external_channel_refs",
    )
    out["wrangle_external_refs"] = {
        "channel_parms": ext_wrangle["channel_parms"],
        "unresolved_channel_refs": ext_wrangle.get("unresolved_channel_refs"),
    }

    # --- create_wrangle: channel_values 타입이 안 맞아도 노드가 깨진 채로
    # 남지 않는다는 것(2026-09 리뷰 major #2) --------------------------------
    bad_values_wrangle = run(
        "create_wrangle",
        parent=parent,
        code='@Cd = chv("tint");',
        comment="channel_values type mismatch must not leave a broken node (regression)",
        name="bad_channel_values",
        channel_values={"tint": "not-a-vector"},
    )
    out["wrangle_bad_channel_values"] = {
        "path": bad_values_wrangle["path"],
        "channel_parms": bad_values_wrangle["channel_parms"],
        "node_present": hou.node(bad_values_wrangle["path"]) is not None,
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

    # 잘못된 입력 경로 / 없는 group 파라미터: 노드를 만든 뒤 실패해도 반쪽
    # 노드가 씬에 남지 않는다(2026-09 재리뷰 major).
    try:
        call["create_wrangle"](
            parent=parent, code="@P.y += 1;", comment="bad input path must not leave a node",
            name="bad_input", input_paths=["/obj/nope_not_here"],
        )
        out["bad_input_message"] = ""
    except Exception as exc:
        out["bad_input_message"] = str(exc)
    out["bad_input_absent"] = hou.node(parent + "/bad_input") is None
    try:
        call["create_wrangle"](
            parent=parent, code="@P.y += 1;", comment="setInput failure must not leave a node",
            name="bad_input_index", input_paths=[box.path()] * 4, node_type="attribwrangle",
        )
        out["bad_input_index_raised"] = False
    except Exception:
        out["bad_input_index_raised"] = True
    out["bad_input_index_absent_or_ok"] = (
        not out["bad_input_index_raised"] or hou.node(parent + "/bad_input_index") is None
    )

    # update_wrangle 의 빈 comment 는 코드를 바꾸기 전에 거부한다(재리뷰 minor).
    target = run(
        "create_wrangle", parent=parent, code="@P.y += 1;",
        comment="target for empty comment update", name="empty_comment_target",
    )
    try:
        call["update_wrangle"](path=target["path"], code="@P.y += 2;", comment="  ")
        out["update_empty_comment_message"] = ""
    except Exception as exc:
        out["update_empty_comment_message"] = str(exc)
    out["update_empty_comment_code"] = hou.node(target["path"]).parm("snippet").eval()

    # 같은 이름을 다른 모양의 ch 함수로 읽으면 만들지 않고 conflicts 로 알린다.
    mixed = run(
        "create_wrangle", parent=parent,
        code='@P.y += chf("k"); @Cd = chv("k");',
        comment="mixed ch functions on the same name", name="mixed_ch",
    )
    out["mixed_ch_parms"] = mixed["channel_parms"]

    # 만든 ch() 파라미터가 결과를 실제로 바꾼다(박스 위쪽 0.5 + lift). 폴더는 Houdini 버튼과 같다.
    lift_code = '@P.y += chf("lift");\nv@Cd = vector(chramp("palette", @P.y));'
    lifted = run(
        "create_wrangle", parent=parent, code=lift_code,
        comment="Lift points by a channel and tint by a color ramp (regression)", name="lift_by_channel",
        input_paths=[box.path()], channel_values={"lift": 2.0},
    )
    lifted_node = hou.node(lifted["path"])

    def top() -> float:
        return round(max(p.position()[1] for p in lifted_node.geometry().points()), 4)

    ptg = lifted_node.parmTemplateGroup()
    folder = ptg.find("folder_generatedparms_snippet")
    out["channel_rebind"] = {
        "top_after_create": top(),
        "folder_parms": [t.name() for t in folder.parmTemplates()] if folder else None,
        "folder_label": folder.label() if folder else None,
        "folder_index": list(ptg.findIndices(folder)) if folder else None,
        "snippet_index": list(ptg.findIndices("snippet")),
        "palette_ramp": lifted_node.parm("palette").parmTemplate().parmType().name(),
    }
    run(
        "update_wrangle", path=lifted["path"],
        code='@P.y += chf("lift") + chf("extra");\nv@Cd = vector(chramp("palette", @P.y));',
        channel_values={"extra": 1.0},
    )
    out["channel_rebind"]["top_after_update"] = top()

    # --- 새 어트리뷰트의 type info ------------------------------------------
    out.update(_typeinfo_steps(hou, call, run, parent, box))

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

    # 실제 컴파일 에러 텍스트가 kernel_diagnostics 로 파싱되고, 생성된 프로그램
    # 줄 번호(수천 줄)가 아니라 사용자 kernelcode 의 줄 번호로 되짚힌다는 것
    # (2026-09 리뷰 minor #3).
    ocl_syntax_error = hou.node(parent).createNode("opencl", node_name="ocl_syntax_error")
    ocl_syntax_error.setInput(0, box)
    ocl_syntax_error.parm("usecode").set(1)
    ocl_syntax_error.parm("atbinding").set(1)
    ocl_syntax_error.parm("bindings").set(0)
    ocl_syntax_error.parm("kernelname").set("k")
    ocl_syntax_error.parm("kernelcode").set(SYNTAX_ERROR_KERNEL)
    out["opencl_syntax_error"] = call["diagnose_opencl"](path=ocl_syntax_error.path())

    ocl_at_error = hou.node(parent).createNode("opencl", node_name="ocl_at_error")
    ocl_at_error.setInput(0, box)
    ocl_at_error.parm("usecode").set(1)
    ocl_at_error.parm("atbinding").set(1)
    ocl_at_error.parm("bindings").set(0)
    ocl_at_error.parm("kernelcode").set(AT_SYNTAX_ERROR_KERNEL)
    out["opencl_at_error"] = call["diagnose_opencl"](path=ocl_at_error.path())

    # unresolved_binds 가 'Invalid attribute' 쿡 에러보다 먼저 요약에 뜬다는 것
    # (2026-09 리뷰 minor #4).
    ocl_invalid_attr = hou.node(parent).createNode("opencl", node_name="ocl_invalid_attr")
    ocl_invalid_attr.setInput(0, box)
    ocl_invalid_attr.parm("usecode").set(1)
    ocl_invalid_attr.parm("atbinding").set(1)
    ocl_invalid_attr.parm("bindings").set(0)
    ocl_invalid_attr.parm("kernelname").set("k")
    ocl_invalid_attr.parm("kernelcode").set(WRITE_MISSING_ATTRIB_KERNEL)
    out["opencl_invalid_attribute"] = call["diagnose_opencl"](
        path=ocl_invalid_attr.path(), input_path=box.path()
    )

    # unresolved_binds 가 바인딩의 클래스 안에서만 어트리뷰트를 찾는다는 것
    # (2026-09 리뷰 minor #4).
    ocl_class_mismatch = hou.node(parent).createNode("opencl", node_name="ocl_class_mismatch")
    ocl_class_mismatch.setInput(0, box)
    ocl_class_mismatch.parm("usecode").set(1)
    ocl_class_mismatch.parm("atbinding").set(1)
    ocl_class_mismatch.parm("bindings").set(0)
    ocl_class_mismatch.parm("kernelname").set("k")
    ocl_class_mismatch.parm("kernelcode").set(CLASS_MISMATCH_KERNEL)
    out["opencl_class_mismatch"] = call["diagnose_opencl"](
        path=ocl_class_mismatch.path(), input_path=box.path()
    )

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
