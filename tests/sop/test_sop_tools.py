"""houdini_mcp_sop 회귀 테스트.

hython 을 서브프로세스로 띄워 scenario.py 를 돌리고, 쿡한 결과가 기대한 값인지
검사한다. tests/package_order 와 같은 방식이다 — 시스템 python 으로도 돌아간다.

여기서 못 박는 것:

  - 조작 툴이 전후 통계를 돌려주는 것 (제2원칙)
  - numpy 벌크 경로가 실제 값을 낸다는 것 (제3원칙)
  - create_attributes 가 원소마다 class·type·typeinfo(선택)를 받아 detail wrangle 하나에
    어트리뷰트마다 {} 블록을 쓰고, 행렬·int type info·배열·문자열(따옴표·$·백틱·역슬래시)까지
    그대로 만든다는 것, 생략한 typeinfo 는 Houdini 기본(표준 이름만 자동, 나머지 none)을 따르고
    맞지 않는 조합은 고칠 방법과 함께 거절한다는 것
  - set_attrib_typeinfo 가 VEX 로 만든 어트리뷰트의 뜻을 고쳐 Transform 결과가 바뀌고,
    아래 노드(닷 포함)를 새 노드로 옮겨 잇고, Undo 한 번으로 되돌아가고, 실패하면
    노드와 연결을 호출 전으로 되돌린다는 것
  - 실패 메시지가 다음에 무엇을 할지 알려 준다는 것
  - 실패한 호출이 만든 노드를 지우고 디스플레이 플래그를 되돌린다는 것
  - 루프 블록 배선(blockpath)이 실제로 쿡된다는 것
  - mesh_report 가 열린 에지·뒤집힌 면·겹친 점을 잡는다는 것
  - 노드 하나짜리 래퍼 툴이 돌아오지 않는다는 것(create_node + set_parms 로 한다)
  - base 없이 등록된다는 것(팩 독립)

실행:
    python -m pytest tests/sop -q
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import subprocess
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "package_order"))

from harness import HoudiniNotFound, find_hfs, hython_path, python_tag  # noqa: E402


def _load_scenario():
    """scenario.py 를 이 테스트 전용 이름으로 읽는다.

    팩마다 tests/<팩>/scenario.py 를 두므로 `from scenario import ...` 로 읽으면
    먼저 읽힌 쪽이 sys.modules["scenario"] 를 차지하고, 나중에 읽는 쪽이 남의
    MARKER 를 쓰게 된다. 이 파일이 두 번 당했다 - 한 번은 rig
    테스트가, 한 번은 paths 테스트가 먼저 수집되며 17개가 통째로 깨졌다.
    """
    path = Path(__file__).with_name("scenario.py")
    spec = importlib.util.spec_from_file_location("houdini_mcp_sop_scenario", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


MARKER = _load_scenario().MARKER

REPO = Path(__file__).resolve().parents[2]

PACKAGES = ("houdini_mcp", "houdini_mcp_sop")
"""PYTHONPATH 에 올릴 패키지들. 팩은 서로 독립이라 서버 레지스트리만 있으면 돈다."""

PACK_SOURCE = REPO / "houdini_mcp_sop"
"""팩 독립 검사에 쓸 소스 위치."""

TIMEOUT = 600


def _run_scenario() -> dict:
    hfs = find_hfs()
    tag = python_tag(hfs)

    env = dict(os.environ)
    # Git Bash 의 HOME 이 남아 있으면 pref 디렉토리가 빗나간다(harness 주석 참고).
    env.pop("HOME", None)
    lib_dirs = [str(REPO / name / f"python{tag}libs") for name in PACKAGES]
    existing = env.get("PYTHONPATH")
    if existing:
        lib_dirs.append(existing)
    env["PYTHONPATH"] = os.pathsep.join(lib_dirs)

    proc = subprocess.run(
        [str(hython_path(hfs)), str(Path(__file__).with_name("scenario.py"))],
        env=env,
        capture_output=True,
        text=True,
        # 시나리오가 한국어 에러 메시지를 찍는다. 로케일 기본 코덱(Windows 한국어
        # 환경은 cp949)으로 읽으면 디코딩에서 깨진다.
        encoding="utf-8",
        errors="replace",
        timeout=TIMEOUT,
    )
    for line in proc.stdout.splitlines():
        if line.startswith(MARKER):
            return json.loads(line[len(MARKER):])
    raise AssertionError(
        f"시나리오가 결과를 내지 않았습니다 (exit {proc.returncode}).\n"
        f"--- stdout ---\n{proc.stdout[-4000:]}\n--- stderr ---\n{proc.stderr[-4000:]}"
    )


class SopToolsTest(unittest.TestCase):
    result: dict

    @classmethod
    def setUpClass(cls) -> None:
        try:
            find_hfs()
        except HoudiniNotFound as exc:
            raise unittest.SkipTest(str(exc)) from exc
        cls.result = _run_scenario()

    def test_no_step_failed(self) -> None:
        self.assertEqual(self.result["errors"], {})

    def test_every_module_registers(self) -> None:
        names = set(self.result["registered"])
        # 모듈 하나가 깨지면 register_pack 이 그 모듈만 건너뛰므로, 모듈별로
        # 대표 툴이 하나씩 들어 있는지 본다.
        for expected in (
            "merge_sops",           # create
            "set_attrib_typeinfo",  # attribs
            "uv_report",            # uv
            "create_loop_block",    # loops
            "mesh_report",          # check
            "nearest_point",        # query
        ):
            self.assertIn(expected, names)

    def test_pack_does_not_import_other_packs(self) -> None:
        """팩은 서로 독립이다. houdini_mcp(코어) 말고 다른 팩을 import 하지 않는다.

        hython 안에서 import 가 되는지로는 판정할 수 없다 — 사용자 환경의 Houdini
        패키지가 base 를 이미 올려 두었을 수 있다. 소스를 직접 읽는다.
        """
        pattern = re.compile(r"^\s*(?:from|import)\s+(houdini_mcp_\w+)", re.MULTILINE)
        offenders = {}
        for source in PACK_SOURCE.rglob("*.py"):
            found = {m for m in pattern.findall(source.read_text(encoding="utf-8"))
                     if m != "houdini_mcp_sop"}
            if found:
                offenders[source.name] = sorted(found)
        self.assertEqual(offenders, {})
        package_json = json.loads(
            (REPO / "packages" / "houdini_mcp_sop.json").read_text(encoding="utf-8")
        )
        self.assertEqual(package_json["requires"], ["houdini_mcp"])

    def test_tools_moved_to_base_are_gone(self) -> None:
        """base 로 옮긴 툴과 create_node(report=True) 로 대체된 툴은 남지 않는다."""
        names = set(self.result["registered"])
        for moved in ("attrib_stats", "group_members", "prim_intrinsics",
                      "mirror_geometry", "skin_sections"):
            self.assertNotIn(moved, names)

    def test_single_node_wrappers_are_gone(self) -> None:
        """노드 하나를 놓고 파라미터를 거는 래퍼는 두지 않는다 - create_node + set_parms 로 된다."""
        names = set(self.result["registered"])
        for removed in (
            "create_primitive", "create_curve", "bevel", "extrude_faces", "bridge_edges",
            "revolve_profile", "boolean_op", "convert_geometry", "triangulate",
            "remesh_geometry", "reduce_polygons", "transform_geometry", "delete_geometry",
            "add_normals", "create_group", "uv_project", "auto_uv",
        ):
            self.assertNotIn(removed, names)

    def test_every_registered_tool_was_called(self) -> None:
        """등록만 되고 한 번도 불리지 않은 툴이 없어야 한다.

        툴을 추가하고 시나리오에 넣는 것을 잊으면 그 툴은 미검증인 채로
        배포된다. 정적 분석으로는 잡히지 않는 종류의 구멍이라 여기서 막는다.
        """
        self.assertEqual(
            self.result["uncalled"], [],
            "시나리오에서 한 번도 호출되지 않은 툴이 있습니다. "
            "tests/sop/scenario.py 에 호출을 추가하세요.",
        )
        self.assertEqual(
            sorted(self.result["called"]), sorted(self.result["registered"])
        )

    def test_copy_to_points_reports_both_inputs(self) -> None:
        """copy_to_points 가 report() 를 거쳐 전후와 입력 개수를 함께 준다."""
        copied = self.result["copy_to_points"]
        self.assertIn("source", copied["inputs"])
        self.assertIn("target", copied["inputs"])
        expected = (copied["inputs"]["source"]["prims"]
                    * copied["inputs"]["target"]["points"])
        self.assertEqual(copied["after"]["prims"], expected)

    def test_volume_info_reads_vdb(self) -> None:
        self.assertEqual(self.result["volume"]["count"], 1)
        self.assertTrue(self.result["volume"]["is_sdf"])

    def test_export_attribute_writes_numpy_shape(self) -> None:
        exported = self.result["export_attribute"]
        self.assertEqual(exported["shape"][1], 3)
        self.assertEqual(exported["dtype"], "float32")

    def test_create_attributes_schema(self) -> None:
        """원소마다 name·class·type 이 필수이고 typeinfo 는 12개 값 중 선택이다."""
        schema = self.result["schema"]
        self.assertEqual(schema["create_required"], ["attributes", "comment", "path"])
        self.assertEqual(schema["spec_required"], ["class", "name", "type"])
        self.assertEqual(len(schema["spec_typeinfo_enum"]), 12)
        self.assertIn("matrix3", schema["spec_type_enum"])
        self.assertIn("string[]", schema["spec_type_enum"])

    def test_create_attributes_sets_class_type_and_typeinfo(self) -> None:
        created = self.result["created"]
        expected = {
            "pscale": ("float", 1, "none"),
            "orient": ("vector4", 4, "quaternion"),
            "up": ("vector", 3, "vector"),
            "N": ("vector", 3, "normal"),          # 생략 - 표준 이름이라 Houdini 가 정한다
            "anchor": ("vector", 3, "point"),
            "wind": ("vector", 3, "none"),         # 생략 - 사용자 이름은 none
            "Cd": ("vector4", 4, "color"),
            "homogeneous": ("vector4", 4, "hpoint"),
            "uv": ("vector2", 2, "texturecoord"),
            "xform": ("matrix", 16, "matrix"),
            "rot": ("matrix3", 9, "matrix"),
            "piece": ("int", 1, "integer-blend"),
            "variant": ("string", 1, "none"),
            "label": ("string", 1, "none"),
        }
        for name, (kind, size, typeinfo) in expected.items():
            self.assertEqual(created[name], {"type": kind, "size": size, "typeinfo": typeinfo}, name)
        self.assertEqual(created["ids"]["type"], "int[]")
        self.assertEqual(created["tags"]["type"], "string[]")
        self.assertEqual(self.result["created_on_geometry"], {
            "up": "vector", "N": "normal", "wind": "none", "Cd": "color", "uv": "texturecoord",
            "xform": "matrix", "rot": "matrix",
            "piece": "arithmetic_integer",  # HOM 이 읽는 이름. 툴은 VEX 어휘 integer-blend 로 돌려준다
        })
        self.assertTrue(any("wind" in note for note in self.result["create_notes"]))

    def test_create_attributes_is_one_detail_wrangle_with_blocks(self) -> None:
        self.assertEqual(self.result["create_class"], "detail")
        self.assertEqual(self.result["create_blocks"], 16)  # 어트리뷰트마다 {} 블록 하나

    def test_create_attributes_values(self) -> None:
        values = self.result["created_values"]
        self.assertEqual(values["pscale"], 0.25)
        self.assertEqual(values["homogeneous"], [0.0, 0.0, 0.0, 1.0])  # vector4 기본값
        self.assertEqual(values["xform"], [1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0, 0, 0, 0, 0, 1.0])
        self.assertEqual(values["rot"], [1.0, 0, 0, 0, 2.0, 0, 0, 0, 3.0])
        self.assertTrue(values["variant_ok"])  # 따옴표·$HIP·백틱·역슬래시가 그대로
        self.assertEqual(values["ids"], [1, 2, 3])
        self.assertEqual(values["tags"], ["a", "b"])
        self.assertEqual(values["label"], "castle")

    def test_create_attributes_overwrites_an_existing_attribute(self) -> None:
        """이미 있는 같은 타입의 어트리뷰트는 클래스의 모든 요소가 새 값으로 덮인다."""
        self.assertEqual(self.result["overwrite"], {"first": 1.0, "last": 1.0, "existed": True})

    def test_create_attributes_rejects_bad_entries(self) -> None:
        """맞지 않는 원소는 노드를 만들기 전에 거절하고, 받는 값과 갈 길을 알려 준다."""
        messages = self.result["create_bad_messages"]
        self.assertIn("Values that fit vector", messages["quaternion_on_vector"])
        self.assertIn("needs", messages["normal_on_int"])
        self.assertIn("already exists", messages["existing_type"])
        self.assertIn("not a valid attribute name", messages["bad_name"])
        self.assertIn("given twice", messages["duplicate"])
        self.assertIn("needs 9 numbers", messages["matrix_size"])
        self.assertIn("unknown key(s): group", messages["group_key"])  # 값은 클래스 전체에만 채운다

    def test_nearest_point_uses_acceleration(self) -> None:
        self.assertEqual(self.result["nearest"]["found"], 3)
        self.assertGreater(self.result["nearest"]["first_distance"], 0.0)

    def test_failed_call_rolls_back_nodes_and_display(self) -> None:
        """SV-11: 실패한 호출이 반쯤 만든 노드와 디스플레이 플래그를 남기지 않는다."""
        self.assertEqual(self.result["rollback"],
                         {"children_same": True, "display_same": True})
        # 노드를 만든 뒤 메뉴 토큰에서 실패 - 쓸 수 있는 값을 알려 주고 노드를 지운다.
        self.assertIn("centroid", self.result["bad_pivot_message"])
        self.assertIn("were removed", self.result["bad_pivot_message"])
        # vector4 값 개수는 노드를 만들기 전에 거른다.
        self.assertIn("needs 4 numbers", self.result["bad_vector4_message"])

    def test_uv_report_counts_islands(self) -> None:
        # UVUnwrap 은 육면 투영이라 상자가 면마다 아일랜드가 된다.
        uv = self.result["uv"]
        self.assertEqual(uv["islands"], 6)
        self.assertEqual(uv["owner"], "vertex")
        self.assertEqual(uv["count"], 24)

    def test_missing_input_hints_point_to_create_node(self) -> None:
        """지운 래퍼 대신 create_node 로 만들 노드를 알려 준다."""
        for key in ("uv_missing_message", "volume_missing_message"):
            message = self.result[key]
            self.assertIn("create_node", message)
            for removed in ("uv_project", "auto_uv", "convert_geometry"):
                self.assertNotIn(removed, message)
        self.assertIn("uvunwrap", self.result["uv_missing_message"])
        self.assertIn("vdbfrompolygons", self.result["volume_missing_message"])

    def test_loop_blocks_cook(self) -> None:
        loops = self.result["loops"]
        # 조각별: 상자 면 6개가 하나씩 돌아 그대로 6개로 모인다.
        self.assertEqual(loops["pieces"]["prims"], 6)
        self.assertEqual(loops["pieces"]["iterations"], 6)
        self.assertIsNone(loops["pieces"]["piece"]["attrib"])
        self.assertTrue(loops["pieces"]["end_is_display"])
        # 피드백: 몸통이 비어 있으니 그대로.
        self.assertEqual(loops["feedback"]["prims"], 6)
        self.assertEqual(loops["feedback"]["iterations"], 3)
        # 횟수: 입력 전체를 4번 모은다.
        self.assertEqual(loops["count"]["prims"], 24)
        self.assertEqual(loops["count"]["iterations"], 4)

    def test_loop_rejects_missing_piece_attrib_with_listing(self) -> None:
        message = self.result["loop_bad_attrib"]
        self.assertIn("no_such_attrib", message)
        self.assertIn("connectivity", message)

    def test_mesh_report_on_closed_box(self) -> None:
        closed = self.result["mesh"]["closed"]
        self.assertTrue(closed["clean"])
        self.assertTrue(closed["closed"])
        self.assertEqual(closed["open_edges"]["count"], 0)
        self.assertEqual(closed["non_manifold_edges"]["count"], 0)
        self.assertEqual(closed["degenerate_prims"]["count"], 0)
        self.assertEqual(closed["duplicate_points"], 0)
        self.assertEqual(closed["inconsistent_winding_edges"], 0)
        self.assertFalse(closed["inverted"])

    def test_mesh_report_finds_problems(self) -> None:
        mesh = self.result["mesh"]
        # 바닥 면을 지운 상자: 열린 에지 4개, 샘플은 p<a>-<b> 모양.
        self.assertEqual(mesh["opened"]["open_edges"], 4)
        self.assertFalse(mesh["opened"]["clean"])
        self.assertTrue(mesh["opened"]["samples"][0].startswith("p"))
        # 전부 뒤집은 상자: 부피가 음수.
        self.assertTrue(mesh["inverted"]["inverted"])
        self.assertLess(mesh["inverted"]["signed_volume"], 0.0)
        # 한 면만 뒤집으면 그 면의 에지 4개가 이웃과 같은 방향.
        self.assertEqual(mesh["flipped"], 4)
        # 같은 상자 둘을 merge 하면 점 8개가 겹친다.
        self.assertEqual(mesh["duplicated"], 8)
        # 열린 커브는 에지 검사에서 빠진다.
        self.assertEqual(mesh["curve"]["skipped"], 1)
        self.assertEqual(mesh["curve"]["open_edges"], 0)

    def test_sop_report_diffs_foreign_node(self) -> None:
        report = self.result["sop_report"]
        self.assertTrue(report["cook_ok"])
        self.assertTrue(report["compare_to"].endswith("wall_body"))
        self.assertEqual(report["delta"], {"points": 0, "prims": 0, "vertices": 0})
        self.assertIn("mass", report["changes"]["attributes"]["point"]["added"])
        self.assertIsNone(self.result["sop_report_generator"])
        self.assertEqual(self.result["sop_report_broken"],
                         {"cook_ok": False, "has_notes": True})

    def test_create_tools_keep_display_flag_by_default(self) -> None:
        self.assertTrue(self.result["display_kept_by_default"])

    def test_merge_sops_reports_counts_and_mismatch(self) -> None:
        merge = self.result["merge"]
        self.assertEqual(len(merge["inputs"]), 2)
        self.assertEqual(merge["points"], merge["sum_points"])
        self.assertTrue(merge["is_display"])
        # Cd 는 구에만 있다 - 상자 쪽이 기본값으로 채워진다는 것을 짚어야 한다.
        names = {(klass, name) for klass, name, _ in merge["mismatch"]}
        self.assertIn(("point", "Cd"), names)
        self.assertIn("/obj", self.result["merge_cross_network_message"])

    def test_volume_info_checks_range(self) -> None:
        message = self.result["volume_range_message"]
        self.assertIn("out of range", message)
        self.assertIn("prim_number", message)

    # --- set_attrib_typeinfo -------------------------------------------------

    def test_vex_leaves_rest_without_type_info(self) -> None:
        """실측 고정: VEX 가 만든 rest·임의 벡터에는 타입 정보가 없고, int 는 integer 다."""
        self.assertEqual(self.result["vex_made_typeinfo"],
                         {"rest": "none", "aim": "none", "piece": "nonarithmetic_integer"})

    def test_set_attrib_typeinfo_reads_back_before_and_after(self) -> None:
        typed = self.result["set_typeinfo"]
        self.assertEqual(typed["attributes"], {
            "point:aim": ["none", "vector"],
            "point:rest": ["none", "point"],
            "point:piece": ["integer", "integer-blend"],
            "prim:facing": ["none", "normal"],
        })
        self.assertEqual(typed["delta"], {"points": 0, "prims": 0, "vertices": 0})

    def test_set_attrib_typeinfo_builds_one_detail_wrangle(self) -> None:
        typed = self.result["set_typeinfo"]
        self.assertTrue(typed["path"].endswith("/prim_facing_typeinfo"))
        self.assertEqual(typed["class"], "detail")
        self.assertEqual(typed["comment"], "Mark VEX-made attributes so Transform treats them right")
        code = [line for line in typed["snippet"].splitlines()
                if line.strip() and not line.lstrip().startswith("//")]
        self.assertEqual(code, [
            'setattribtypeinfo(0, "point", "aim", "vector");',
            'setattribtypeinfo(0, "point", "rest", "point");',
            'setattribtypeinfo(0, "point", "piece", "integer-blend");',
            'setattribtypeinfo(0, "prim", "facing", "normal");',
        ])
        # display=False 기본값은 표시 플래그를 옮기지 않는다.
        self.assertFalse(typed["is_display"])

    def test_set_attrib_typeinfo_changes_what_transform_does(self) -> None:
        """ry=90, tx=10 Transform: 타입 정보 전에는 rest·aim 이 그대로, 뒤에는 rest 가 P 와
        함께 움직이고(point) aim 은 돌기만 한다(vector)."""
        before = self.result["transform_before_typeinfo"]
        after = self.result["transform_after_typeinfo"]
        self.assertNotEqual(before["rest"], before["P"])
        self.assertEqual(before["aim"], [1.0, 0.0, 0.0])
        self.assertEqual(after["rest"], after["P"])
        self.assertEqual(after["aim"], [0.0, 0.0, -1.0])

    def test_set_attrib_typeinfo_insert_rewires_downstream(self) -> None:
        typed = self.result["set_typeinfo"]
        parent = self.result["faced_path"].rsplit("/", 1)[0]
        self.assertEqual(typed["rewired"],
                         [[f"{parent}/__dot1", 0], [f"{parent}/spin_and_shift", 0]])
        self.assertEqual(typed["spin_input"], typed["path"])
        self.assertEqual(typed["dot_input"], typed["path"])
        self.assertEqual(typed["after_dot_input"], typed["path"])

    def test_set_attrib_typeinfo_is_one_undo_step(self) -> None:
        self.assertEqual(self.result["set_typeinfo_undo"],
                         {"top": "MCP: Set attribute type info", "one_step": True})
        faced = self.result["faced_path"]
        self.assertEqual(self.result["set_typeinfo_undone"],
                         {"node_gone": True, "spin_input": faced, "dot_input": faced})

    def test_set_attrib_typeinfo_schema_lists_all_values(self) -> None:
        schema = self.result["schema"]
        self.assertIn("typeinfo", schema["typeinfo_required"])
        self.assertIn("comment", schema["typeinfo_required"])
        self.assertEqual(schema["typeinfo_values"], [
            "none", "point", "hpoint", "vector", "normal", "color", "matrix",
            "quaternion", "indexpair", "integer", "integer-blend", "texturecoord",
        ])

    def test_set_attrib_typeinfo_rejects_bad_requests(self) -> None:
        messages = self.result["typeinfo_bad_messages"]
        # 3 float 에 quaternion: 무엇이 필요한지와 맞는 값을 함께 준다.
        self.assertIn("4 floats", messages["quaternion_on_vector"])
        self.assertIn("Values that fit it: none, point, vector, normal, color, texturecoord",
                      messages["quaternion_on_vector"])
        # 두 클래스에 있는 이름은 "class:name" 으로 고르라고 한다.
        self.assertIn("class:name", messages["ambiguous"])
        self.assertIn("point, prim", messages["ambiguous"])
        # 없는 이름은 있는 어트리뷰트를 클래스별로 보여 준다.
        self.assertIn("point: aim", messages["unknown"])
        self.assertIn("prim: facing", messages["unknown"])
        # 문자열에는 none 만 맞는다(VEX 는 조용히 걸어 버리므로 여기서 막는다).
        self.assertIn("Values that fit it: none.", messages["string"])

    def test_set_attrib_typeinfo_fails_atomically(self) -> None:
        """노드를 만든 뒤 실패하면 노드를 지우고 아래 노드의 연결을 되돌린다."""
        self.assertIn("did not take", self.result["typeinfo_atomic_message"])
        self.assertIn("were removed", self.result["typeinfo_atomic_message"])
        faced = self.result["faced_path"]
        self.assertEqual(self.result["typeinfo_atomic"],
                         {"node_gone": True, "spin_input": faced, "dot_input": faced})


if __name__ == "__main__":
    unittest.main()
