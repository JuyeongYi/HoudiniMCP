"""houdini_mcp_lop regression scenario. Runs inside hython.

It cannot be imported directly from the system python (there is no `hou`), so the test launches this file as a
hython subprocess and reads the last line of JSON it prints to check it.
It is the same approach tests/package_order uses.

Only houdini_mcp (the core) and houdini_mcp_lop are put on PYTHONPATH. Running
without base is what shows pack independence was kept.

**Every registered tool is called, without exception.** A tool that was not called is reported as
`uncalled` and the test fails.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "LOPTEST_JSON:"
"""The test reads only the one line that carries this prefix, because it is mixed with Houdini's own output."""


def _write_asset(path: Path) -> None:
    """USD files for references and sublayers. They are test fixtures, so written directly with pxr.

    /prop has a size variant (small: radius 1, big: radius 10).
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
        except Exception as exc:  # The test has to know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            return None
        called.add(tool_name)
        return result

    def expect_error(key: str, tool_name: str, **kwargs) -> None:
        """A call that must fail. Collect the messages so the test checks the content too."""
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

    # --- Bringing a SOP into an empty /stage ------------------------------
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

    # Put one more sphere on the stage (a fixture - a LOP node, not a tool).
    ball = hou.node("/stage").createNode("sphere", "ball_sphere")
    ball.setInput(0, hou.node(imported["node"]))
    ball.parm("primpath").set("/world/ball")
    ball.parm("tx").set(1.0)
    ball.setDisplayFlag(True)

    # --- Queries -----------------------------------------------------------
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

    # --- Schema ------------------------------------------------------------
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

    # --- Attributes --------------------------------------------------------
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

    # --- Layout ------------------------------------------------------------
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

    # --- Composition -------------------------------------------------------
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

    # --- Camera ------------------------------------------------------------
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

    # --- Lights ------------------------------------------------------------
    # Shaping is not written to the stage if the light LOP's Spotlight toggle is off (measured).
    # create_light must report that as a warning.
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

    # Several attributes with one node (one Undo). Shaping attributes find and apply the API schema that defines them.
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
    # With one Undo the node and the values must disappear together. Redo again for the later steps.
    hou.undos.performUndo()
    undone = network.displayNode().stage().GetPrimAtPath("/lights/practical")
    out["values_undo"] = {
        "node_gone": hou.node(tuned["node"]) is None,
        "intensity": undone.GetAttribute("inputs:intensity").Get(),
        "shaping_applied": undone.HasAPI("ShapingAPI"),
    }
    hou.undos.performRedo()
    out["values_redo"] = hou.node(tuned["node"]) is not None

    # The light section of prim_info. The keys are USD names, so the edited values can be fed straight back.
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

    # A failing call must not create any node. Shape attributes of another light type
    # (inputs:radius on a distant light) are also ignored by the renderer, so they are not written and the call fails.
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
    # inputs:intensity on geometry: it is not known which of LightAPI, MeshLightAPI and VolumeLightAPI to apply.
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

    # --- Validation --------------------------------------------------------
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
