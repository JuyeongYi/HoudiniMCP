"""houdini_mcp_hda 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/sop, tests/package_order 가 쓰는 방식과 같다.

hda 팩은 base 를 import 하지 않는다(팩 독립). PYTHONPATH 에도 houdini_mcp 와
houdini_mcp_hda 만 올린다 - base 를 더 이상 참조하지 않는다는 것 자체가 회귀
검사다(import 하면 여기서 ImportError 로 바로 드러난다).

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "HDATEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_hda", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        """툴 하나를 부르고 호출 여부를 기록한다."""
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}
    tmp = Path(tempfile.mkdtemp())

    # --- 굽기 전 준비: 서브넷으로 묶을 SOP 두 개 --------------------------
    geo = hou.node("/obj").createNode("geo", node_name="hda_regression")
    box = geo.createNode("box", node_name="wall_box")
    box.setDisplayFlag(True)
    box.setRenderFlag(True)
    sphere = geo.createNode("sphere", node_name="spare_sphere")

    collapsed = run(
        "collapse_to_subnet",
        paths=[box.path(), sphere.path()],
        name="wall_builder",
        comment="Builds a wall box with a spare sphere alongside",
    )
    out["collapsed_children"] = collapsed["children"]

    # 이미 있는 이름으로 묶으면 조용히 wall_builder1 로 바꾸지 말고 거절해야 한다.
    stray = geo.createNode("null", node_name="stray_null")
    try:
        call["collapse_to_subnet"](
            paths=[stray.path()], name="wall_builder", comment="Name clash probe"
        )
        out["collapse_clash_message"] = ""
    except Exception as exc:
        out["collapse_clash_message"] = str(exc)

    # --- 굽기 -------------------------------------------------------------
    baked = run(
        "create_hda",
        path=collapsed["path"],
        name="wall_builder",
        hda_file=str(tmp / "wall_builder.hda"),
        comment="Regression test asset: emits a wall box",
        namespace="hdatest",
        version="1.0",
        label="Wall Builder",
        icon="SOP_box",
        min_inputs=0,
        max_inputs=0,
    )
    asset_path = baked["path"]
    out["baked_type"] = baked["definition"]["type_name"]
    out["baked_inputs"] = baked["inputs"]

    # --- 인터페이스: 추가 -> 수정 -> 승격 -> 재배치 -> 삭제 -----------------
    added = run(
        "add_hda_parm",
        target=asset_path,
        kind="float",
        name="wall_height",
        label="Wall Height",
        default=2.0,
        min_value=0.1,
        max_value=10.0,
        disable_when="{ locked == 1 }",
        hide_when="{ mode != 0 }",
        help_text="Height of the wall in meters",
    )
    out["added_component_names"] = added["component_names"]

    edited = run(
        "edit_hda_parm",
        target=asset_path,
        name="wall_height",
        label="Wall Height (m)",
        default=3.0,
        min_value=0.0,
        max_value=20.0,
        help_text="Height of the wall, meters",
        script_callback=None,
    )
    out["edited_label"] = edited["edited"]["label"]

    promoted = run(
        "promote_parm",
        path=asset_path,
        inner="wall_box",
        parm="size",
        name="box_size",
        label="Box Size",
    )
    out["promoted_component_names"] = promoted["component_names"]
    out["promoted_links"] = len(promoted["links"])
    # 잠겨 있던 인스턴스는 승격 뒤 다시 잠겨야 정의 갱신을 계속 따라간다.
    out["promote_relocked"] = promoted["relocked"]
    out["promote_instance_editable"] = hou.node(asset_path).isEditable()
    out["promote_instance_matches"] = hou.node(asset_path).matchesCurrentDefinition()

    reordered = run(
        "reorder_hda_parms", target=asset_path, order=["box_size", "wall_height"]
    )
    out["reorder_now"] = reordered["now"]

    removed_parm = run("remove_hda_parm", target=asset_path, name="wall_height")
    out["removed_parm"] = removed_parm["removed"]["name"]

    # int 범위에 float 를 줘도 SWIG TypeError 로 죽지 않고 정수로 맞춘다.
    run("add_hda_parm", target=asset_path, kind="int", name="brick_count",
        label="Brick Count", default=4, min_value=0, max_value=10)
    int_edit = run("edit_hda_parm", target=asset_path, name="brick_count",
                   min_value=1.5, max_value=20.5)
    out["int_range_after_edit"] = [int_edit["edited"]["min"], int_edit["edited"]["max"]]

    # menu 기본값은 토큰 문자열과 인덱스를 모두 받는다.
    menu_added = run("add_hda_parm", target=asset_path, kind="menu", name="wall_style",
                     label="Wall Style", menu_items=["plain", "brick", "stone"],
                     default="brick")
    out["menu_default_after_add"] = menu_added["added"]["default"]
    menu_edit = run("edit_hda_parm", target=asset_path, name="wall_style", default="stone")
    out["menu_default_after_edit"] = menu_edit["edited"]["default"]
    menu_edit_index = run("edit_hda_parm", target=asset_path, name="wall_style", default=0)
    out["menu_default_after_index_edit"] = menu_edit_index["edited"]["default"]
    try:
        call["edit_hda_parm"](target=asset_path, name="wall_style", default="marble")
        out["menu_bad_token_message"] = ""
    except Exception as exc:
        out["menu_bad_token_message"] = str(exc)

    # 램프는 폴더가 아니라 잎 하나다(H22 RampParmTemplate 에 parmTemplates 가 있다).
    run("add_hda_parm", target=asset_path, kind="ramp_float", name="profile",
        label="Profile")
    ramp_edit = run("edit_hda_parm", target=asset_path, name="profile",
                    label="Wall Profile")
    out["ramp_kind"] = ramp_edit["edited"]["kind"]
    out["ramp_label"] = ramp_edit["edited"]["label"]

    interface = run("hda_interface", target=asset_path)
    out["top_level_after_edits"] = interface["top_level"]

    # --- 편집 루프: 잠금 해제 -> 내부 수정 -> 정의에 굽기 -------------------
    editable = run("set_hda_editable", path=asset_path, editable=True)
    out["editable"] = editable["editable"]

    instance_node = hou.node(asset_path)
    instance_node.createNode("sphere", node_name="extra_detail")

    comment_before_save = run("hda_info", target=asset_path)["definition"]["comment"]

    saved_contents = run(
        "save_hda_contents",
        path=asset_path,
        note="Add extra detail sphere for variation",
        relock=True,
    )
    out["contents_children_after_save"] = saved_contents["interface_parm_count"]
    out["contents_saved_to"] = bool(saved_contents["saved_to"])
    out["contents_save_note"] = saved_contents["note"]

    # save_hda_contents 가 정의 코멘트(에셋 설명)를 건드리지 않는지 - note 를
    # 정의 코멘트 자리에 덮어쓰던 회귀를 잡는다.
    comment_after_save = run("hda_info", target=asset_path)["definition"]["comment"]
    out["comment_before_save"] = comment_before_save
    out["comment_after_save"] = comment_after_save

    # save_hda_contents 가 실제로 내부 노드를 정의에 굽는지 - 새 인스턴스를
    # 하나 더 놓아 그 안에 extra_detail 이 있는지로 확인한다(updateFromNode 가
    # 그 인스턴스만이 아니라 정의 자체를 바꿨는지 보는 것).
    other_instance = geo.createNode(instance_node.type().name(), node_name="wall_builder_check")
    # 갓 만든 잠긴 인스턴스는 matchCurrentDefinition 을 부르기 전까지 내용물이
    # 비어 보인다(실측) - 이건 검증 도구의 사정일 뿐, save_hda_contents 가
    # 굽는 대상은 이 인스턴스가 아니라 정의라서 상관없다.
    other_instance.matchCurrentDefinition()
    out["new_instance_children"] = sorted(child.name() for child in other_instance.children())

    # --- Tab 메뉴/입력 개수 옵션 --------------------------------------------
    options_hidden = run(
        "set_hda_options",
        target=asset_path,
        preferred=True,
        hidden=True,
        tab_submenu=["Krafton", "Regression"],
    )
    out["options_hidden_changed"] = options_hidden["changed"]
    out["options_hidden_session_hidden"] = options_hidden["session_hidden"]

    options_inputs = run(
        "set_hda_options",
        target=asset_path,
        hidden=False,
        min_inputs=1,
        max_inputs=1,
        label="Wall Builder (Regression)",
        icon="SOP_subnet",
    )
    out["options_inputs_changed"] = options_inputs["changed"]

    # --- 검증: 입력 없음(note) / test_input / inputs(object_merge) --------
    validate_no_input = run("validate_hda", target=asset_path)
    out["validate_no_input_note"] = validate_no_input.get("input_note", "")

    validate_test_input = run(
        "validate_hda", target=asset_path, test_input="box", parms={"box_size": [1, 2, 3]}
    )
    out["validate_test_input_wired"] = validate_test_input["wired_inputs"]
    out["validate_test_input_cooked"] = validate_test_input["cooked"]
    out["validate_test_input_ok"] = validate_test_input["ok"]
    out["validate_test_input_missing"] = validate_test_input["missing_parms"]
    out["validate_expected_parms"] = validate_test_input["expected_parms"]

    other_geo = hou.node("/obj").createNode("geo", node_name="other_source")
    other_box = other_geo.createNode("box", node_name="external_box")
    validate_cross_input = run(
        "validate_hda", target=asset_path, inputs=[other_box.path()]
    )
    out["validate_cross_input_wired"] = validate_cross_input["wired_inputs"]

    info = run("hda_info", target=asset_path)
    out["hda_info_inputs"] = info["inputs"]
    out["hda_info_preferred"] = info["preferred"]
    out["hda_info_icon"] = info["icon"]

    # --- 섹션 ---------------------------------------------------------------
    run(
        "set_hda_section",
        target=asset_path,
        name="PythonModule",
        contents="def greet():\n    return 'hi from wall_builder'\n",
        language="python",
    )
    got_section = run("get_hda_section", target=asset_path, name="PythonModule")
    out["python_module_contents"] = got_section["contents"]

    typo_section = run(
        "set_hda_section",
        target=asset_path,
        name="OnCreate",
        contents="# typo for OnCreated\n",
        language="python",
    )
    out["typo_section_warning"] = typo_section.get("warning", "")

    # language 를 생략한 Help 는 text 다 - IsPython 플래그를 찍지 않는다.
    help_section = run("set_hda_section", target=asset_path, name="Help",
                       contents="= Wall Builder =" + chr(10) + "Builds a wall." + chr(10))
    out["help_language"] = help_section["language"]
    out["help_is_python_flag"] = run(
        "get_hda_section", target=asset_path, name="Help"
    )["language"]

    removed_section = run("remove_hda_section", target=asset_path, name="OnCreate")
    out["removed_section"] = removed_section["removed"]

    listed_sections = run("hda_sections", target=asset_path)
    out["known_event_sections"] = sorted(listed_sections["known_event_sections"])

    # --- 관리: 버전 복사 -> 해제 -> 재설치 -> 리로드 -> 목록 ----------------
    copied = run(
        "save_as_hda",
        target=asset_path,
        hda_file=str(tmp / "wall_builder_v2.hda"),
        version="2.0",
        install=True,
    )
    out["copied_new_type"] = copied["new_type_name"]

    uninstalled = run(
        "uninstall_hda", file_path=str(tmp / "wall_builder_v2.hda"), force=False
    )
    out["uninstalled_types"] = uninstalled["uninstalled"]

    installed = run("install_hda", file_path=str(tmp / "wall_builder_v2.hda"))
    out["installed_count"] = installed["count"]

    reloaded = run("reload_hda", file_path=str(tmp / "wall_builder.hda"))
    out["reloaded_count"] = reloaded["count"]

    listed = run("list_installed_hdas", pattern="*wall_builder*")
    out["listed_matched_files"] = listed["matched_files"]

    # --- Git 친화 디렉토리 왕복 ---------------------------------------------
    expanded = run(
        "expand_hda",
        file_path=str(tmp / "wall_builder.hda"),
        directory=str(tmp / "wall_builder_expanded"),
        uncompress_contents=True,
    )
    out["expanded_opaque"] = expanded["opaque"]

    collapsed_back = run(
        "collapse_hda",
        directory=str(tmp / "wall_builder_expanded"),
        file_path=str(tmp / "wall_builder_roundtrip.hda"),
        install=True,
    )
    out["roundtrip_type_names"] = [
        d["type_name"] for d in collapsed_back["definitions"]
    ]

    # --- 실패 메시지가 다음에 무엇을 할지 알려 주는지 ----------------------
    try:
        call["edit_hda_parm"](target=asset_path, name="no_such_parm")
        out["edit_missing_message"] = ""
    except Exception as exc:
        out["edit_missing_message"] = str(exc)

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    print(MARKER + json.dumps(out, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
