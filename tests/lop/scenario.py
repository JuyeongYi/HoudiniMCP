"""houdini_mcp_lop 회귀 시나리오. hython 안에서 돈다.

시스템 python 에서 직접 import 할 수 없으므로(`hou` 가 없다) 테스트는 이 파일을
hython 서브프로세스로 띄우고, 마지막에 찍는 JSON 한 줄을 읽어 검사한다.
tests/package_order 가 쓰는 방식과 같다.

PYTHONPATH 에는 houdini_mcp(코어)와 houdini_mcp_lop 만 올린다. base 없이
돌아야 팩 독립이 지켜진 것이다.

**등록된 툴을 하나도 빠짐없이 호출한다.** 호출되지 않은 툴은 `uncalled` 로
보고되고 테스트가 실패한다.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "LOPTEST_JSON:"
"""이 접두사가 붙은 줄 하나만 테스트가 읽는다. Houdini 자체 출력과 섞이기 때문."""


def _write_asset(path: Path) -> None:
    """레퍼런스·서브레이어용 USD 파일. 테스트 픽스처라 pxr 로 직접 쓴다.

    /prop 에 size 배리언트(small: radius 1, big: radius 10)가 있다.
    """
    from pxr import Usd, UsdGeom

    stage = Usd.Stage.CreateNew(str(path))
    prop = UsdGeom.Xform.Define(stage, "/prop")
    stage.SetDefaultPrim(prop.GetPrim())
    vset = prop.GetPrim().GetVariantSets().AddVariantSet("size")
    for name, radius in (("small", 1.0), ("big", 10.0)):
        vset.AddVariant(name)
        vset.SetVariantSelection(name)
        with vset.GetVariantEditContext():
            UsdGeom.Sphere.Define(stage, "/prop/body").GetRadiusAttr().Set(radius)
    vset.SetVariantSelection("small")
    stage.GetRootLayer().Save()


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_lop", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}
    messages: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # 어느 툴이 왜 깨졌는지 테스트가 알아야 한다.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def expect_error(key: str, tool_name: str, **kwargs) -> None:
        """실패해야 하는 호출. 메시지를 모아 테스트가 내용까지 본다."""
        try:
            call[tool_name](**kwargs)
        except Exception as exc:
            messages[key] = str(exc)
        else:
            messages[key] = "(no error)"

    out: dict[str, object] = {"registered": sorted(registered)}
    tmp = Path(tempfile.mkdtemp())
    asset = tmp / "hmcp_lop_asset.usda"
    _write_asset(asset)

    # --- 빈 /stage 에 SOP 들여오기 ----------------------------------------
    geo = hou.node("/obj").createNode("geo", "crate_src")
    box = geo.createNode("box", "crate_box")
    box.setDisplayFlag(True)
    imported = run("import_sop", lop="/stage", sop_path=geo.path(),
                   primpath="/world/crate", comment="Crate geometry from SOPs")
    out["import_sop"] = {
        "resolved": imported["resolved"],
        "children": imported["children"],
        "stats": imported["stats"],
        "rewired": imported["rewired"],
        "source": imported["source"],
    }

    # 스테이지에 구를 하나 더 둔다(픽스처 - 툴이 아닌 LOP 노드).
    ball = hou.node("/stage").createNode("sphere", "ball_sphere")
    ball.setInput(0, hou.node(imported["node"]))
    ball.parm("primpath").set("/world/ball")
    ball.parm("tx").set(1.0)
    ball.setDisplayFlag(True)

    # --- 조회 --------------------------------------------------------------
    info = run("stage_info", lop="/stage")
    out["stage_info"] = {"up_axis": info["up_axis"], "prim_counts": info["prim_counts"]}
    listed = run("list_prims", lop="/stage", depth=3)
    out["list_prims"] = [p["path"] for p in listed["prims"]]
    found = run("find_prims", lop="/stage", pattern="%type:Sphere", traversal="all")
    out["find_prims"] = [p["path"] for p in found["prims"]]
    prim = run("prim_info", lop="/stage", primpath="/world/ball")
    out["prim_info"] = {"type": prim["type"], "bbox": prim["world_bbox"],
                        "has_light": "light" in prim}
    stats = run("prim_stats", lop="/stage", primpath="/world")
    out["prim_stats_keys"] = sorted(stats["stats"])[:5]

    # --- 스키마 ------------------------------------------------------------
    listing = run("usd_schema_info", query="Light", kind="typed")
    out["schema_list"] = [s["name"] for s in listing["schemas"]]
    sphere_light = run("usd_schema_info", name="UsdLuxSphereLight", property_query="intensity")
    out["schema_sphere_light"] = {
        "name": sphere_light["name"],
        "pattern": sphere_light["prim_pattern"],
        "properties": sphere_light["properties"],
    }
    shaping = run("usd_schema_info", name="ShapingAPI")
    out["schema_shaping"] = [p["name"] for p in shaping["properties"]]
    abstract = run("usd_schema_info", name="Gprim")
    out["schema_abstract"] = abstract.get("concrete_derived", [])
    expect_error("schema_unknown", "usd_schema_info", name="SpherLight")

    # --- 어트리뷰트 --------------------------------------------------------
    run("list_usd_attributes", lop="/stage", primpath="/world/ball")
    radius = run("get_usd_attribute", lop="/stage", primpath="/world/ball", name="radius")
    out["radius_before"] = radius["value"]
    edited = run("set_usd_attribute", lop="/stage", primpath="/world/ball", name="radius",
                 value=2.0, comment="Bigger ball")
    out["radius_after"] = {"set": edited["set"], "types": edited["types"],
                           "node": edited["node"], "applied": edited["applied_api_schemas"]}
    expect_error("attr_missing", "set_usd_attribute", lop="/stage", primpath="/world/ball",
                 name="radiuss", value=1.0, comment="Typo")
    expect_error("attr_bad_type", "set_usd_attribute", lop="/stage", primpath="/world/ball",
                 name="my:value", value=1.0, comment="Bad type", type_name="flaot3")

    # --- 레이아웃 ----------------------------------------------------------
    moved = run("set_prim_transform", lop="/stage", primpath="/world/ball",
                translate=[0.0, 3.0, 0.0], comment="Lift the ball")
    out["transform_local"] = {"before": moved["before"], "after": moved["after"],
                              "world": moved["world_translate"]}
    placed = run("set_prim_transform", lop="/stage", primpath="/world/crate",
                 translate=[4.0, 0.0, 0.0], rotate=[0.0, 45.0, 0.0], space="world",
                 comment="Place crate in world space")
    out["transform_world"] = {"world": placed["world_translate"], "after": placed["after"]}
    expect_error("transform_empty", "set_prim_transform", lop="/stage",
                 primpath="/world/ball", comment="Nothing")

    off = run("set_prim_active", lop="/stage", primpath="/world/crate", active=False,
              comment="Hide crate from the shot")
    out["deactivate"] = off["prims"]
    on = run("set_prim_active", lop="/stage", primpath="/world/crate", active=True,
             comment="Bring crate back")
    out["reactivate"] = on["prims"]

    # --- 컴포지션 ----------------------------------------------------------
    ref = run("add_reference", lop="/stage", primpath="/world/prop",
              file_path=asset.as_posix(), comment="Prop asset reference")
    out["reference"] = {"resolved": ref["resolved"], "children": ref["children"]}
    arcs = run("composition_arcs", lop="/stage", primpath="/world/prop/body",
               arc_types=["reference", "variant"])
    out["arcs"] = arcs["by_type"]
    picked = run("set_variant", lop="/stage", primpath="/world/prop", variant_set="size",
                 variant="big", comment="Use the big prop")
    out["variant"] = picked["selection"]
    big = run("get_usd_attribute", lop="/stage", primpath="/world/prop/body", name="radius")
    out["variant_radius"] = big["value"]
    run("add_sublayer", lop="/stage", file_path=asset.as_posix(), comment="Asset as sublayer")
    run("layer_stack", lop="/stage")
    run("layer_contents", lop="/stage")
    origin = run("prim_origin", lop="/stage", primpath="/world/prop/body", attribute="radius")
    out["origin_count"] = origin["opinion_count"]

    # --- 카메라 ------------------------------------------------------------
    cam = run("create_camera", lop="/stage", primpath="/cameras/shot_cam",
              comment="Framing camera for the ball", frame_prims="/world/ball",
              resolution=[1920, 1080], direction=[0.0, 0.0, 1.0], focal=35.0)
    out["camera"] = {
        "world": cam["world_translate"],
        "framing": cam["framing"],
        "h_ap": cam["usd_horizontal_aperture"],
        "v_ap": cam["usd_vertical_aperture"],
        "focal": cam["focal_length_mm"],
        "vfov": cam["vertical_fov"],
        "clip": cam["clipping_range"],
    }
    expect_error("camera_direction_alone", "create_camera", lop="/stage",
                 primpath="/cameras/bad", comment="Bad", direction=[1, 0, 0])

    # --- 라이트 ------------------------------------------------------------
    # 셰이핑은 light LOP 의 Spotlight 토글이 꺼져 있으면 스테이지에 안 쓰인다(실측).
    # create_light 는 그것을 경고로 알려야 한다.
    light = run("create_light", lop="/stage", light_type="sphere",
                primpath="/lights/practical", comment="Practical lamp",
                intensity=5.0, properties={"inputs:shadow:color": [0.1, 0.1, 0.3],
                                           "inputs:radius": 0.2,
                                           "inputs:shaping:cone:angle": 40.0})
    out["create_light"] = {"parms": light["parms"], "warnings": light["warnings"]}
    rig = run("create_light_rig", lop="/stage", comment="Verification lighting",
              target="/world/ball", camera="/cameras/shot_cam")
    out["rig"] = {
        "reference": rig["reference"],
        "placements": rig["placements"],
        "count": len(rig["lights"]),
    }
    lights = run("list_lights", lop="/stage")
    out["light_count"] = lights["count"]

    # 여러 속성을 노드 하나(Undo 하나)로. 셰이핑 속성은 정의한 API 스키마를 찾아 적용한다.
    network = hou.node("/stage")
    children_before = len(network.children())
    labels_before = hou.undos.undoLabels()
    tuned = run("set_usd_attribute", lop="/stage", primpath="/lights/practical",
                comment="Shape the practical lamp",
                values={"inputs:intensity": 8.0, "inputs:diffuse": 0.8,
                        "inputs:shaping:cone:angle": 40.0, "inputs:shadow:enable": False})
    labels_after = hou.undos.undoLabels()
    out["values_set"] = {
        "set": tuned["set"],
        "types": tuned["types"],
        "applied": tuned["applied_api_schemas"],
        "warnings": tuned["warnings"],
        "new_nodes": len(network.children()) - children_before,
        "undo_top": labels_after[0] if labels_after else None,
        "undo_second": labels_after[1] if len(labels_after) > 1 else None,
        "undo_top_before": labels_before[0] if labels_before else None,
    }
    # Undo 한 번에 노드와 값이 함께 사라져야 한다. 뒤 단계를 위해 다시 Redo 한다.
    hou.undos.performUndo()
    undone = network.displayNode().stage().GetPrimAtPath("/lights/practical")
    out["values_undo"] = {
        "node_gone": hou.node(tuned["node"]) is None,
        "intensity": undone.GetAttribute("inputs:intensity").Get(),
        "shaping_applied": undone.HasAPI("ShapingAPI"),
    }
    hou.undos.performRedo()
    out["values_redo"] = hou.node(tuned["node"]) is not None

    # prim_info 의 light 섹션. 키가 USD 이름이라 고친 값을 그대로 돌려보낼 수 있다.
    detail = run("prim_info", lop="/stage", primpath="/lights/practical")
    section = detail["light"]
    out["light_section"] = section
    echo = dict(section["attributes"])
    echo.update(section["shaping"]["attributes"])
    echo.update(section["shadow"]["attributes"])
    echo["inputs:intensity"] = 6.0
    trip = run("set_usd_attribute", lop="/stage", primpath="/lights/practical",
               comment="Write prim_info light values back", values=echo)
    out["round_trip"] = {
        "sent": sorted(echo),
        "set": sorted(trip["set"]),
        "intensity": trip["set"]["inputs:intensity"],
        "applied": trip["applied_api_schemas"],
        "warnings": trip["warnings"],
    }

    # 실패하는 호출은 노드를 하나도 만들지 않아야 한다. 다른 라이트 타입의 모양
    # 속성(디스턴트에 inputs:radius)도 렌더러가 무시하므로 쓰지 않고 실패한다.
    children_before = len(network.children())
    expect_error("attr_other_light_type", "set_usd_attribute", lop="/stage",
                 primpath="/lights/key_light", comment="Bad",
                 values={"inputs:radius": 0.5, "inputs:angle": 2.0})
    expect_error("attr_both_forms", "set_usd_attribute", lop="/stage",
                 primpath="/lights/practical", comment="Bad", name="inputs:intensity",
                 value=1.0, values={"inputs:exposure": 1.0})
    expect_error("attr_no_form", "set_usd_attribute", lop="/stage",
                 primpath="/lights/practical", comment="Bad")
    expect_error("attr_values_type_name", "set_usd_attribute", lop="/stage",
                 primpath="/lights/practical", comment="Bad", values={"my:gain": 1.0},
                 type_name="float")
    expect_error("attr_values_unknown", "set_usd_attribute", lop="/stage",
                 primpath="/lights/practical", comment="Bad",
                 values={"inputs:intensity": 1.0, "inputs:brightness": 2.0})
    # 지오메트리에 inputs:intensity: LightAPI·MeshLightAPI·VolumeLightAPI 중 무엇을 적용할지 모른다.
    expect_error("attr_ambiguous_api", "set_usd_attribute", lop="/stage",
                 primpath="/world/ball", comment="Bad", name="inputs:intensity", value=1.0)
    expect_error("attr_relationship", "set_usd_attribute", lop="/stage",
                 primpath="/lights/practical", comment="Bad", name="light:filters",
                 value="/lights/blocker")
    out["rejected_new_nodes"] = len(network.children()) - children_before

    shaping_attr = run("set_usd_attribute", lop="/stage", primpath="/lights/env_dome",
                       name="inputs:shaping:focus", value=0.5, comment="Schema-typed attr")
    out["schema_typed_attr"] = {"types": shaping_attr["types"],
                                "applied": shaping_attr["applied_api_schemas"],
                                "set": shaping_attr["set"]}
    linked = run("set_light_link", lop="/stage", light="/lights/key_light",
                 exclude=["/world/crate"], comment="Key skips the crate")
    out["light_link"] = {"collection": linked["collection"],
                         "linked": linked["linked"], "unlinked": linked["unlinked"]}

    # --- 검증 --------------------------------------------------------------
    check = run("validate_stage", lop="/stage")
    out["validate"] = {
        "kinds": [i["kind"] for i in check["issues"]],
        "camera_count": check["camera_count"],
        "light_count": check["light_count"],
    }

    out["called"] = sorted(called)
    out["uncalled"] = sorted(registered - called)
    out["errors"] = errors
    out["messages"] = messages
    print(MARKER + json.dumps(out, default=str))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        traceback.print_exc()
        sys.exit(1)
