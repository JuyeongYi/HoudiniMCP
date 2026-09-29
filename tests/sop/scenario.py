"""houdini_mcp_sop 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/package_order 가 쓰는 방식과 같다.

여기서 확인하는 것은 "노드를 만들었다"가 아니라 **쿡한 결과가 기대한 값인가**다.
Houdini 버전이 올라가면서 노드 타입이나 파라미터 이름이 바뀌면 여기서 깨진다.

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다. 툴을 추가하고 시나리오에 넣는 것을 잊으면, 그 툴은
미검증인 채로 조용히 배포된다 — 그것을 막으려는 것이다.

팩 독립(base 를 import 하지 않는다)은 test_sop_tools.py 가 소스를 읽어 확인한다.
사용자 환경의 Houdini 패키지가 base 를 이미 올려 두었을 수 있어서, 여기서
import 가 되는지로는 판정할 수 없다.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "SOPTEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""


def _message(fn, **kwargs) -> str:
    """실패해야 하는 호출의 에러 메시지. 실패하지 않으면 빈 문자열."""
    try:
        fn(**kwargs)
    except Exception as exc:  # 메시지 내용을 검사하려는 것이다.
        return str(exc)
    return ""


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_sop", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        """툴 하나를 부르고 호출 여부를 기록한다.

        툴들이 스스로 `name` 인자를 쓰므로 여기 파라미터는 tool_name 이어야 한다.
        """
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    out: dict[str, object] = {"registered": sorted(registered)}
    parent = hou.node("/obj").createNode("geo", node_name="regression").path()
    network = hou.node(parent)
    tmp = Path(tempfile.mkdtemp())

    # --- 생성 -------------------------------------------------------------
    box = run("create_primitive", parent=parent, shape="box",
              comment="Wall body for regression", name="wall_body",
              size=[2, 2, 2], center=[0, 1, 0])
    sphere = run("create_primitive", parent=parent, shape="sphere",
                 comment="Window cutter", name="window_cutter",
                 prim_type="poly", size=[0.6, 0.6, 0.6], center=[0, 1, 0])
    grid = run("create_primitive", parent=parent, shape="grid",
               comment="Ground plane", name="ground", size=[6, 6], divisions=[4, 4])
    curve = run("create_curve", parent=parent, points=[[0, 0, 0], [0.5, 1, 0], [0, 2, 0]],
                comment="Tower roof profile", name="tower_profile")
    out["box"] = box["result"]
    out["curve"] = curve["result"]

    # --- 폴리곤 편집 ------------------------------------------------------
    bevel = run("bevel", path=box["path"], comment="Soften wall edges",
                offset=0.1, group_type="edge", name="bevel_wall_edges")
    out["bevel"] = {"before": bevel["before"], "after": bevel["after"],
                    "type": bevel["type"]}

    run("extrude_faces", path=bevel["path"], comment="Raise merlons",
        distance=0.3, inset=0.05, name="extrude_merlons")
    run("bridge_edges", path=grid["path"], comment="Bridge grid boundary",
        source_group="0", destination_group="1", name="bridge_grid")
    revolve = run("revolve_profile", path=curve["path"], comment="Revolve tower roof",
                  divisions=12, name="tower_roof")
    out["revolve"] = revolve["after"]

    boolean = run("boolean_op", path_a=bevel["path"], path_b=sphere["path"],
                  comment="Cut window opening", operation="subtract",
                  name="cut_window")
    out["boolean_open_edges"] = {key: value["open_edges"]
                                 for key, value in boolean["inputs"].items()}

    # --- 토폴로지 ---------------------------------------------------------
    run("convert_geometry", path=box["path"], comment="Convert wall to NURBS",
        to_type="nurbSurf", name="convert_wall")
    triangulate = run("triangulate", path=box["path"], comment="Triangulate wall",
                      name="tri_wall")
    out["triangulate"] = triangulate["after"]["prims"]

    run("remesh_geometry", path=sphere["path"], comment="Even triangles",
        target_size=0.2, name="remesh_sphere")
    run("reduce_polygons", path=sphere["path"], comment="Sphere LOD1",
        target=50, mode="poly_percent", name="reduce_sphere")
    run("transform_geometry", path=box["path"], comment="Place wall north",
        translate=[0, 0, -5], group_type="point", group="0-3", name="place_wall_north")
    dropped = run("delete_geometry", path=box["path"], comment="Drop bottom face",
                  group="0", group_type="prim", name="drop_bottom")
    out["delete"] = dropped["after"]["prims"]

    # --- 어트리뷰트 -------------------------------------------------------
    normals = run("add_normals", path=bevel["path"], comment="Point normals for placement",
                  name="wall_normals")
    scaled = run("create_attribute", path=normals["path"], comment="Uniform copy scale",
                 attrib_name="pscale", owner="point", attrib_type="float",
                 value=0.25, name="set_pscale")
    oriented = run("create_attribute", path=scaled["path"],
                   comment="Identity orient for copies", attrib_name="orient",
                   owner="point", attrib_type="vector4", name="set_orient")
    out["orient"] = oriented["attribute"]
    exported = run("export_attribute", path=bevel["path"], name="P",
                   file_path=str(tmp / "P"))
    out["export_attribute"] = {"shape": exported["shape"], "dtype": exported["dtype"]}

    # --- 그룹 -------------------------------------------------------------
    group = run("create_group", path=bevel["path"], comment="Top faces of wall",
                group_name="wall_top_faces", group_type="prim",
                normal_direction=[0, 1, 0], normal_angle=30, name="group_wall_top")
    out["group"] = group["group"]

    # --- 복사 -------------------------------------------------------------
    display_before_copy = network.displayNode().path()
    copied = run("copy_to_points", source=sphere["path"], target=oriented["path"],
                 comment="Scatter cutters on wall points", name="copy_cutters")
    out["copy_to_points"] = {"inputs": copied["inputs"], "after": copied["after"]}
    # 기본값(display=False)은 사용자가 보던 노드를 그대로 둔다.
    out["display_kept_by_default"] = network.displayNode().path() == display_before_copy

    # --- 합치기 -------------------------------------------------------------
    colored = network.createNode("color", "cd_only_on_sphere")
    colored.setFirstInput(hou.node(sphere["path"]))
    merged = run("merge_sops", inputs=[colored.path(), box["path"]],
                 comment="Merge sphere and box", name="merge_parts", display=True)
    out["merge"] = {
        "inputs": [i["path"] for i in merged["inputs"]],
        "points": merged["after"]["points"],
        "sum_points": merged["before"]["points"],
        "mismatch": [(m["class"], m["name"], m["missing_in"]) for m in merged["attribute_mismatch"]],
        "is_display": hou.node(merged["path"]).isDisplayFlagSet(),
    }
    out["merge_cross_network_message"] = _message(
        call["merge_sops"], inputs=[box["path"], "/obj"], comment="bad merge",
    )

    # --- UV ---------------------------------------------------------------
    projected = run("uv_project", path=bevel["path"], comment="Project wall UVs",
                    name="uv_wall")
    out["uv"] = projected["uv"]
    run("uv_report", path=projected["path"])
    run("auto_uv", path=sphere["path"], comment="Auto UV sphere", method="flatten",
        name="uv_sphere")
    unwrapped = run("auto_uv", path=box["path"], comment="Auto UV box", method="unwrap",
                    name="uv_box")
    out["uv_islands"] = unwrapped["uv"]["islands"]

    # --- 루프 블록 ----------------------------------------------------------
    pieces = run("create_loop_block", path=box["path"], comment="Per face loop",
                 kind="pieces", name="face_loop", display=True)
    pieces_end_is_display = hou.node(pieces["loop"]["end"]).isDisplayFlagSet()
    feedback = run("create_loop_block", path=box["path"], comment="Repeat three times",
                   kind="feedback", iterations=3, name="grow_loop")
    count = run("create_loop_block", path=box["path"], comment="Four copies",
                kind="count", iterations=4, name="copies_loop")
    out["loops"] = {
        "pieces": {"prims": pieces["after"]["prims"],
                   "iterations": pieces["loop"]["iterations"],
                   "piece": pieces["loop"]["piece"],
                   "end_is_display": pieces_end_is_display},
        "feedback": {"prims": feedback["after"]["prims"],
                     "iterations": feedback["loop"]["iterations"]},
        "count": {"prims": count["after"]["prims"],
                  "iterations": count["loop"]["iterations"]},
    }
    out["loop_bad_attrib"] = _message(
        call["create_loop_block"], path=box["path"], comment="bad attrib", kind="pieces",
        piece_attrib="no_such_attrib", name="bad_loop",
    )

    # --- 검사 -------------------------------------------------------------
    closed = run("mesh_report", path=box["path"])
    opened = run("mesh_report", path=dropped["path"])
    inside_out = network.createNode("reverse", node_name="inside_out_wall")
    inside_out.setFirstInput(hou.node(box["path"]))
    inverted = run("mesh_report", path=inside_out.path())
    # 한 면만 뒤집으면 그 면의 네 에지가 이웃과 같은 방향이 된다.
    one_face = network.createNode("reverse", node_name="one_face_flipped")
    one_face.setFirstInput(hou.node(box["path"]))
    one_face.parm("group").set("0")
    flipped = run("mesh_report", path=one_face.path())
    doubled = network.createNode("merge", node_name="doubled_wall")
    doubled.setInput(0, hou.node(box["path"]))
    doubled.setInput(1, hou.node(box["path"]))
    duplicated = run("mesh_report", path=doubled.path())
    curve_report = run("mesh_report", path=curve["path"])
    out["mesh"] = {
        "closed": {key: closed[key] for key in (
            "clean", "closed", "open_edges", "inverted", "inconsistent_winding_edges",
            "non_manifold_edges", "degenerate_prims", "duplicate_points")},
        "opened": {"open_edges": opened["open_edges"]["count"], "clean": opened["clean"],
                   "samples": opened["open_edges"]["samples"]},
        "inverted": {"inverted": inverted["inverted"],
                     "signed_volume": inverted["signed_volume"]},
        "flipped": flipped["inconsistent_winding_edges"],
        "duplicated": duplicated["duplicate_points"],
        "curve": {"skipped": curve_report["skipped_prims"],
                  "open_edges": curve_report["open_edges"]["count"]},
    }

    # 사람이(또는 base create_node 로) 만든 노드도 sop_report 로 전후를 본다.
    manual = network.createNode("attribcreate::2.0", node_name="manual_mass")
    manual.setFirstInput(hou.node(box["path"]))
    manual.parm("name1").set("mass")
    report = run("sop_report", path=manual.path())
    out["sop_report"] = {"delta": report["delta"], "changes": report["changes"],
                         "compare_to": report["compare_to"], "cook_ok": report["cook_ok"]}
    standalone = run("sop_report", path=box["path"])
    out["sop_report_generator"] = standalone["before"]
    # 에지 베벨에 프림 번호 범위를 주면 쿡이 실패한다(bevel 툴의 힌트가 다루는 경우).
    broken = network.createNode("polybevel", node_name="broken_bevel")
    broken.setFirstInput(hou.node(box["path"]))
    broken.parm("grouptype").set("edges")
    broken.parm("group").set("0-11")
    broken_report = call["sop_report"](path=broken.path())
    out["sop_report_broken"] = {"cook_ok": broken_report["cook_ok"],
                                "has_notes": bool(broken_report.get("notes"))}

    # --- 질의 -------------------------------------------------------------
    nearest = run("nearest_point", path=bevel["path"], position=[0, 3, 0], count=3)
    out["nearest"] = {"found": nearest["found"],
                      "first_distance": nearest["points"][0]["distance"]}
    run("nearest_prim", path=bevel["path"], position=[0, 3, 0])
    run("ray_intersect", path=bevel["path"], origin=[0, 10, 0], direction=[0, -1, 0])

    vdb = network.createNode("vdbfrompolygons", node_name="sphere_vdb")
    vdb.setFirstInput(hou.node(sphere["path"]))
    volume = run("volume_info", path=vdb.path())
    out["volume"] = {"count": volume["count"],
                     "is_sdf": volume["volumes"][0]["is_sdf"]}
    out["volume_range_message"] = _message(call["volume_info"], path=vdb.path(),
                                           prim_number=99)

    # --- 실패 메시지와 되돌리기 ---------------------------------------------
    display_before = network.displayNode().path()
    children_before = sorted(child.name() for child in network.children())
    out["edge_group_message"] = _message(
        call["bevel"], path=box["path"], comment="bad group", group="0-11",
        name="bevel_bad",
    )
    out["bad_shape_message"] = _message(
        call["bevel"], path=box["path"], comment="bad shape", shape="wobbly",
        name="bevel_bad_shape",
    )
    out["bad_vector4_message"] = _message(
        call["create_attribute"], path=box["path"], comment="bad orient",
        attrib_name="orient", attrib_type="vector4", value=[0, 0, 1],
        name="bad_orient",
    )
    out["rollback"] = {
        "children_same": sorted(c.name() for c in network.children()) == children_before,
        "display_same": network.displayNode().path() == display_before,
    }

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
