"""houdini_mcp_rig regression scenario. Runs inside hython.

It cannot be imported directly from the system python (there is no `hou`), so the test
launches this file in a hython subprocess and reads and checks the single JSON line
printed at the end. Same approach as tests/sop.

What is checked here is not "a node was created" but **whether the cooked result is the
expected value**, and **whether validate_rig really catches a deliberately broken
rig**. A validation tool that cannot catch anything is worse than none.

**Every registered tool is called, none left out.** A tool that is not called is
reported as `uncalled` and the test fails.
"""

from __future__ import annotations

import json
import sys
import tempfile
import traceback
from pathlib import Path

MARKER = "RIGTEST_JSON:"
"""The test reads only the one line with this prefix, because Houdini's own output is mixed in."""

# Python SOP code that deliberately breaks the skin weights. boneCapture is interleaved as
# [joint, weight, joint, weight, ...], so only the odd positions are touched.
BREAK_WEIGHTS = '''\
import hou

geo = hou.pwd().geometry()
attrib = geo.findPointAttrib("boneCapture")
size = attrib.size()
values = list(geo.pointFloatAttribValues("boneCapture"))

# Halve the weights of the first 20 points -> the sum is no longer 1.
for point in range(20):
    for slot in range(1, size, 2):
        values[point * size + slot] *= 0.5

# Make the next 10 points attach to nothing -> the weight sum becomes 0.
for point in range(20, 30):
    for slot in range(size):
        values[point * size + slot] = -1.0 if slot % 2 == 0 else 0.0

geo.setPointFloatAttribValues("boneCapture", values)
'''


# Mapping for the retarget test. The source is the SideFX test mocap (biped_kicks), the target is electra.
KICKS_TO_ELECTRA = {
    "C_pelvis": "Hips",
    "L_thigh": "LeftUpLeg",
    "L_calf": "LeftLeg",
    "L_foot": "LeftFoot",
    "R_thigh": "RightUpLeg",
    "R_calf": "RightLeg",
    "R_foot": "RightFoot",
    "C_spine_01": "Spine",
    "C_head": "Head",
    "L_upperarm": "LeftArm",
    "L_lowerarm": "LeftForeArm",
    "L_hand": "LeftHand",
    "R_upperarm": "RightArm",
    "R_lowerarm": "RightForeArm",
    "R_hand": "RightHand",
}


def find_sample(*parts: str) -> str | None:
    """Find the sample FBX that SideFX installs alongside. None if absent (that step is skipped).

    22.0 puts the sample geometry in the shfs folder next to $HFS (measured).
    """
    import hou

    try:
        return hou.findFile("/".join(parts))
    except hou.OperationFailed:
        pass
    hfs = Path(hou.text.expandString("$HFS"))
    for root in (hfs / "houdini", hfs.parent / "shfs" / "houdini"):
        candidate = root.joinpath(*parts)
        if candidate.is_file():
            return candidate.as_posix()
    return None


def main() -> int:
    import hou

    from houdini_mcp import get_registry
    from houdini_mcp.pack import register_pack

    registered = set(register_pack("houdini_mcp_rig", load=True))
    call = {spec.name: spec.fn for spec in get_registry().all()}

    called: set[str] = set()
    errors: dict[str, str] = {}

    def run(tool_name: str, **kwargs):
        """Call one tool and record that it was called."""
        try:
            result = call[tool_name](**kwargs)
        except Exception as exc:  # the test needs to know which tool broke and why.
            errors[tool_name] = f"{type(exc).__name__}: {exc}"
            traceback.print_exc()
            return None
        called.add(tool_name)
        return result

    def expect_error(tool_name: str, **kwargs) -> str:
        """A call that is right to fail. Returns the error message and counts it as called."""
        try:
            call[tool_name](**kwargs)
        except Exception as exc:
            called.add(tool_name)
            return str(exc)
        called.add(tool_name)
        return ""

    out: dict[str, object] = {"registered": sorted(registered)}
    parent = hou.node("/obj").createNode("geo", node_name="regression").path()

    # --- Skeleton ---------------------------------------------------------
    skeleton = run(
        "create_skeleton",
        parent=parent,
        comment="Three joint test skeleton for regression",
        name="test_spine",
        joints=[
            {"name": "hips", "position": [0, 0, 0]},
            {"name": "spine", "position": [0, 1, 0], "parent": "hips"},
            {"name": "chest", "position": [0, 2, 0], "parent": "spine"},
        ],
    )
    out["skeleton"] = skeleton
    skeleton_path = skeleton["path"]

    info = run("skeleton_info", path=skeleton_path)
    out["skeleton_info"] = {
        "joints": info["joints"],
        "bones": info["bones"],
        "roots": info["roots"],
        "leaves": info["leaves"],
        "max_depth": info["max_depth"],
        "hierarchy_source": info["hierarchy_source"],
        "has_transform": info["has_transform"],
        "bone_length": info["bone_length"],
    }

    joints = run("list_joints", path=skeleton_path)
    out["list_joints"] = {
        "total": joints["total"],
        "joints": joints["joints"],
    }

    spine = run("joint_info", path=skeleton_path, joint="spine")
    out["joint_info"] = {
        "parent": spine["parent"],
        "children": spine["children"],
        "chain_to_root": spine["chain_to_root"],
        "descendants": spine["descendants"],
        "bone_length": spine["bone_length"],
        "determinant": spine.get("determinant"),
    }

    attribs = run("skeleton_info", path=skeleton_path, attributes=True)
    out["joint_attributes"] = {
        "names": [a["name"] for a in attribs["attribute_details"]],
        "roles": {a["name"]: a["role"] for a in attribs["attribute_details"]},
        "sampled": attribs["sampled"],
    }

    # --- Skin -------------------------------------------------------------
    network = hou.node(parent)
    tube = network.createNode("tube", node_name="body_mesh")
    tube.parm("type").set(1)  # polygon
    tube.parm("rows").set(20)
    tube.parm("cols").set(12)
    tube.parm("height").set(2.0)
    tube.parmTuple("t").set((0, 1, 0))
    tube.parm("rad1").set(0.3)
    tube.parm("rad2").set(0.3)

    captured = run(
        "capture_skin",
        mesh=tube.path(),
        skeleton=skeleton_path,
        comment="Capture body mesh to spine joints",
        name="capture_body",
        max_influences=2,
    )
    out["capture_skin"] = {
        "captured_joints": captured["captured_joints"],
        "max_influences": captured["max_influences"],
        "mesh_points": captured["mesh_points"],
        "weights": captured["weights"],
        "unused_joints": captured["unused_joints"],
    }
    capture_path = captured["path"]

    stats = run("weight_stats", path=capture_path)
    out["weight_stats"] = {
        "points": stats["points"],
        "joints": stats["joints"],
        "weights": stats["weights"],
        "top_joints": stats["top_joints"],
    }

    unweighted = run("find_unweighted_points", path=capture_path)
    out["find_unweighted_points"] = {
        "unweighted": unweighted["unweighted"]["count"],
        "sum_off_one": unweighted["sum_off_one"]["count"],
    }

    influence = run("joint_influence", path=capture_path, joint="spine")
    out["joint_influence"] = {
        "points": influence["points"],
        "weight": influence["weight"],
        "bbox": influence["influence_bbox"],
    }

    # --- Pose and deform --------------------------------------------------
    posed = run(
        "pose_joints",
        path=skeleton_path,
        comment="Bend spine 45 degrees around Z",
        name="bend",
        poses=[{"joint": "spine", "rotate": [0, 0, 45]}],
    )
    out["pose_joints"] = {
        "type": posed["type"],
        "applied": posed["applied"],
        "moved_joints": posed["moved_joints"],
        "rotated_joints": posed["rotated_joints"],
        "max_joint_move": posed["max_joint_move"],
        "joints_moved_most": posed["joints_moved_most"],
    }
    posed_path = posed["path"]

    # World-axis pose: rotate spine 45 degrees about world Z, move chest 0.5 along world +X.
    world = run(
        "pose_joints",
        path=skeleton_path,
        comment="World space pose regression",
        name="bend_world",
        space="world",
        poses=[
            {"joint": "spine", "rotate": [0, 0, 45]},
            {"joint": "chest", "translate": [0.5, 0, 0]},
        ],
    )
    world_joints = run("list_joints", path=world["path"])
    out["pose_world"] = {
        j["name"]: j["position"] for j in world_joints["joints"]
    }

    diff = run("compare_poses", path=posed_path, reference=skeleton_path)
    out["compare_poses"] = {
        "shared_joints": diff["shared_joints"],
        "moved_joints": diff["moved_joints"],
        "max_distance": diff["max_distance"],
        "max_rotation_degrees": diff["max_rotation_degrees"],
    }

    deformed = run(
        "deform_skin",
        rest=capture_path,
        capture_pose=skeleton_path,
        animated_pose=posed_path,
        comment="Deform body to bent spine pose",
        name="deform_body",
    )
    out["deform_skin"] = {
        "points": deformed["points"],
        "moved_points": deformed["moved_points"],
        "movement": deformed["movement"],
        "bbox_before": deformed["bbox_before"],
        "bbox_after": deformed["bbox_after"],
    }

    # --- APEX -------------------------------------------------------------
    rig = run(
        "build_fk_rig",
        skeleton=skeleton_path,
        comment="FK rig graph for test spine",
        name="fk_rig",
    )
    out["build_fk_rig"] = rig and {
        "graph_nodes": rig["graph_nodes"],
        "callbacks": rig["callbacks"],
        "stat": rig["stat"],
        "errors": rig["errors"],
    }

    if rig:
        graph_path = rig["path"]
        graph = run("apex_graph_info", path=graph_path)
        out["apex_graph_info"] = {
            "nodes": graph["nodes"],
            "callbacks": graph["callbacks"],
            "errors": graph["errors"],
        }

        nodes = run("apex_graph_info", path=graph_path, nodes=True, pattern="*")
        out["apex_graph_nodes"] = {
            "matched": nodes["matched"],
            "names": [n["name"] for n in nodes["node_list"]],
            "first_parms": nodes["node_list"][0]["parms"] if nodes["node_list"] else None,
        }

        script = run("apex_rig_script", path=graph_path)
        out["apex_rig_script"] = {
            "characters": script["characters"],
            "truncated": script["truncated"],
            "script": script["script"][:1200],
        }

    callbacks = run("apex_callbacks", pattern="*ik*", limit=30)
    out["apex_callbacks"] = {
        "total_registered": callbacks["total_registered"],
        "subgraphs": callbacks["total_subgraphs"],
        "matched": callbacks["matched"],
        "names": [c["name"] for c in callbacks["callbacks"]],
    }

    components = run("apex_callbacks", pattern="component::*", limit=200, kind="subgraph")
    out["apex_subgraphs"] = {
        "matched": components["matched"],
        "names": [c["name"] for c in components["callbacks"]],
    }
    fkik = run("apex_callback_info", name="component::FKIK")
    out["apex_subgraph_info"] = fkik and {
        "kind": fkik["kind"],
        "inputs": len(fkik["inputs"]),
        "outputs": len(fkik["outputs"]),
    }

    # --- Writing APEX script: get the error back, fix it, compile again -----
    broken_script = run(
        "apex_script_apply",
        path=parent,
        code="a = Value_Float(1.0)\nb = a +\n",
        comment="APEX script regression, deliberately broken",
        name="apex_script_test",
    )
    out["apex_script_broken"] = broken_script and {
        "ok": broken_script["ok"],
        "created": broken_script["created"],
        "error_lines": broken_script["error_lines"],
        "has_errors": bool(broken_script["errors"]),
    }
    fixed_script = run(
        "apex_script_apply",
        path=broken_script["path"],
        code="a = Value_Float(1.0)\nb = a + 2.0\n",
        comment="APEX script regression, fixed",
    )
    out["apex_script_fixed"] = fixed_script and {
        "ok": fixed_script["ok"],
        "created": fixed_script["created"],
        "graph": fixed_script.get("graph"),
    }

    callback = run("apex_callback_info", name="fbik::SolveFABRIK")
    out["apex_callback_info"] = {
        "inputs": callback["inputs"],
        "outputs": callback["outputs"],
    }

    # --- Validation: a healthy rig ----------------------------------------
    good = run("validate_rig", skeleton=skeleton_path, skin=capture_path)
    out["validate_good"] = {
        "ok": good["ok"],
        "counts": good["counts"],
        "checks": [i["check"] for i in good["issues"]],
        "issues": good["issues"],
    }

    # --- Validation: deliberately break the hierarchy ---------------------
    detached = run(
        "create_skeleton",
        parent=parent,
        comment="Deliberately broken skeleton, chest detached from spine",
        name="broken_hierarchy",
        joints=[
            {"name": "hips", "position": [0, 0, 0]},
            {"name": "spine", "position": [0, 1, 0], "parent": "hips"},
            {"name": "chest", "position": [0, 2, 0]},
            {"name": "neck", "position": [0, 2, 0], "parent": "chest"},
        ],
    )
    broken_hierarchy = run("validate_rig", skeleton=detached["path"])
    out["validate_broken_hierarchy"] = {
        "ok": broken_hierarchy["ok"],
        "checks": [i["check"] for i in broken_hierarchy["issues"]],
        "issues": broken_hierarchy["issues"],
    }

    # --- Validation: a raw skeleton without transform ---------------------
    raw = run("validate_rig", skeleton=skeleton["definition_path"])
    out["validate_raw"] = raw and {
        "ok": raw["ok"],
        "checks": [i["check"] for i in raw["issues"]],
        "hierarchy_source": raw["skeleton"]["hierarchy_source"],
    }

    # --- Validation: deliberately break the weights -----------------------
    breaker = network.createNode("python", node_name="break_weights")
    breaker.setFirstInput(hou.node(capture_path))
    breaker.parm("python").set(BREAK_WEIGHTS)
    breaker.setComment("Deliberately broken weights for validate_rig regression")

    broken_weights = run(
        "validate_rig", skeleton=skeleton_path, skin=breaker.path(), max_influences=1
    )
    out["validate_broken_weights"] = {
        "ok": broken_weights["ok"],
        "checks": [i["check"] for i in broken_weights["issues"]],
        "issues": broken_weights["issues"],
    }
    broken_stats = call["weight_stats"](path=breaker.path())
    out["broken_weight_stats"] = broken_stats["weights"]

    # --- Fixing weights: revive the broken weights with smoothing and normalization ---
    fixed = run(
        "fix_weights",
        path=breaker.path(),
        comment="Repair broken weights for regression",
        name="repair_weights",
        smooth_iterations=3,
        max_influences=2,
        normalize=True,
    )
    out["fix_weights"] = fixed and {
        "before": fixed["before"],
        "after": fixed["after"],
        "chain": fixed["chain"],
        "captured_joints": fixed["captured_joints"],
    }
    if fixed:
        repaired = run("validate_rig", skeleton=skeleton_path, skin=fixed["path"], max_influences=2)
        out["validate_repaired"] = {
            "checks": [i["check"] for i in repaired["issues"]],
            "counts": repaired["counts"],
        }

    # --- Validation: a skeleton whose bind pose is off --------------------
    drifted = run("validate_rig", skeleton=posed_path, skin=capture_path)
    out["validate_bind_drift"] = {
        "ok": drifted["ok"],
        "checks": [i["check"] for i in drifted["issues"]],
    }

    # --- MotionClip and retarget (synthetic animation) ---------------------
    # An animated skeleton that rotates spine 5 degrees per frame. It is a test input, so it is
    # built directly rather than with a tool.
    anim = network.createNode("kinefx::rigpose", "spine_swing")
    anim.setFirstInput(hou.node(skeleton_path))
    anim.parm("transformations").set(1)
    anim.parm("group0").set("@name=spine")
    anim.parm("r0z").setExpression("($F-1)*5")
    anim.setComment("Animated spine swing for motion regression")

    clip = run(
        "skeleton_to_motionclip",
        path=anim.path(),
        comment="Spine swing clip for regression",
        name="spine_swing_clip",
        frame_range=[1, 10],
    )
    out["skeleton_to_motionclip"] = clip and {
        "samples": clip["samples"],
        "frame_range": clip["frame_range"],
        "moving_joints": clip["moving_joints"],
        "most_moving": clip["most_moving"],
    }
    clip_info = run("motionclip_info", path=clip["path"])
    out["motionclip_info"] = clip_info and {
        "samples": clip_info["samples"],
        "joints": clip_info["joints"],
        "static_joints": clip_info["static_joints"],
    }
    out["no_clip_message"] = expect_error(
        "skeleton_to_motionclip", path=skeleton_path, comment="Should refuse without range"
    )

    retarget = run(
        "retarget_skeleton",
        source=anim.path(),
        target=skeleton_path,
        comment="Retarget spine swing onto same skeleton",
        name="self_retarget",
    )
    out["retarget_skeleton"] = retarget and {
        "mapped_joints": retarget["mapped_joints"],
        "mapping_source": retarget["mapping_source"],
        "chain": retarget["chain"],
    }
    report = run(
        "retarget_report", source=anim.path(), target=retarget["path"], frame_range=[1, 10]
    )
    out["retarget_report"] = report and {
        "mapping_source": report["mapping_source"],
        "mapped_joints": report["mapped_joints"],
        "rotation_error": report["rotation_error_degrees"],
        "root": report["root"],
        "frames": report["frames"],
    }

    # --- FBX character: import -> retarget -> export ----------------------
    electra_file = find_sample("geo", "testgeometry", "electra", "electra.fbx")
    kicks_file = find_sample("geo", "testanimation", "biped_kicks.fbx")
    out["fbx_samples"] = bool(electra_file and kicks_file)
    if electra_file and kicks_file:
        electra = run(
            "import_character",
            fbx_file=electra_file,
            comment="Electra test character",
            name="electra",
        )
        out["import_electra"] = electra and {
            "outputs": electra["outputs"],
            "missing": electra["missing_outputs"],
            "rest_skinned": electra["rest_geometry"]["skinned"],
            "captured_joints": electra["rest_geometry"].get("captured_joints"),
            "capture_joints": electra["capture_pose"]["joints"],
            "issues": electra["issues"],
        }
        container = hou.node(electra["outputs"]["capture_pose"]).parent().path()
        kicks = run(
            "import_character",
            fbx_file=kicks_file,
            comment="Mocap kicks for retarget",
            parent=container,
            name="kicks",
        )
        out["import_kicks"] = kicks and {
            "outputs": kicks["outputs"],
            "missing": kicks["missing_outputs"],
            "clip": kicks["animated_pose"]["clip"],
            "animated_joints": kicks["animated_pose"]["animated_joints"],
        }
        fbx_retarget = run(
            "retarget_skeleton",
            source=kicks["outputs"]["animated_pose"],
            target=electra["outputs"]["capture_pose"],
            comment="Retarget kicks onto electra",
            name="kicks_to_electra",
            mapping=KICKS_TO_ELECTRA,
        )
        out["fbx_retarget"] = fbx_retarget and {
            "mapped_joints": fbx_retarget["mapped_joints"],
            "node_errors": fbx_retarget["node_errors"],
        }
        fbx_report = run(
            "retarget_report",
            source=kicks["outputs"]["animated_pose"],
            target=fbx_retarget["path"],
            frame_range=[1, 60, 2],
        )
        out["fbx_report"] = fbx_report and {
            "mapping_source": fbx_report["mapping_source"],
            "mapped_joints": fbx_report["mapped_joints"],
            "rotation_error": {
                k: v for k, v in fbx_report["rotation_error_degrees"].items() if k != "worst_joints"
            },
            "root": fbx_report["root"],
            "feet": fbx_report["feet"],
            "height": fbx_report["height"],
        }
        export_target = (Path(tempfile.gettempdir()) / "houdini_mcp_rig_test.fbx").as_posix()
        out["export_needs_range"] = expect_error(
            "export_character_fbx",
            path=electra["outputs"]["rest_geometry"],
            capture_pose=electra["outputs"]["capture_pose"],
            animated_pose=fbx_retarget["path"],
            file=export_target,
            comment="Export retargeted kicks",
        )
        out["export_message"] = expect_error(
            "export_character_fbx",
            path=electra["outputs"]["rest_geometry"],
            capture_pose=electra["outputs"]["capture_pose"],
            animated_pose=fbx_retarget["path"],
            file=export_target,
            comment="Export retargeted kicks",
            frame_range=[1, 2],
        )
        out["export_file_exists"] = Path(export_target).is_file()
    else:
        out["import_missing_message"] = expect_error(
            "import_character", fbx_file="$HIP/no_such_character.fbx", comment="Missing"
        )
        out["export_message"] = expect_error(
            "export_character_fbx",
            path=capture_path,
            capture_pose=skeleton_path,
            file=(Path(tempfile.gettempdir()) / "houdini_mcp_rig_test.fbx").as_posix(),
            comment="Static export",
        )

    # --- Do failure messages say what to do next ---------------------------
    try:
        call["joint_info"](path=skeleton_path, joint="elbow")
        out["missing_joint_message"] = ""
    except Exception as exc:
        out["missing_joint_message"] = str(exc)

    try:
        call["weight_stats"](path=skeleton_path)
        out["no_capture_message"] = ""
    except Exception as exc:
        out["no_capture_message"] = str(exc)

    try:
        call["apex_graph_info"](path=skeleton_path)
        out["not_a_graph_message"] = ""
    except Exception as exc:
        out["not_a_graph_message"] = str(exc)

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
