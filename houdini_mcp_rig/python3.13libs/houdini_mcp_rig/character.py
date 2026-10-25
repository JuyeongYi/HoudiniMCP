"""Import FBX characters into KineFX and export them through a ROP.

Most rigging and retargeting work starts from an FBX character and ends in an FBX
character. Reading an .fbx with a File SOP gives only a mesh without the skeleton and capture, so use the KineFX-specific nodes.

Confirmed by measurement (Houdini 22.0.368):

- `kinefx::fbxcharacterimport` has three outputs - 0 Rest Geometry (skin with
  boneCapture), 1 Capture Pose (bind-pose skeleton), 2 Animated Pose.
- For an **animation-only FBX**, outputs 0 and 1 are empty (node error: "No shapes have been
  imported") and only 2 comes out. Instead of ending in an error, say what is empty.
- The Animated Pose carries a `clipinfo` detail dictionary. The range is in seconds.
- These skeletons have no `parent_idx`. The hierarchy is read from the polylines.
- `kinefx::rop_fbxcharacteroutput` (a SOP ROP) has three inputs (skin, capture pose,
  animation pose), and `f1`/`f2` carry `$FSTART`/`$FEND` expressions. The `cliprangemode`
  menu is useattrib / off (current frame) / normal (range) / on (range only, strict).
- An Apprentice license blocks FBX export ("FBX export is not supported in
  Houdini Apprentice"). That error is passed through as is.

Disk output goes only through a ROP (`CLAUDE.md`). The ROP is left in the scene with a name and a comment.
"""

from __future__ import annotations

import re
from typing import Any, Sequence

import hou
import numpy

from houdini_mcp import tool, undoable

from . import _output
from ._common import (
    BONE_CAPTURE,
    bbox_dict,
    build,
    clip_info,
    node_brief,
    orthonormal,
    read_capture,
    read_skeleton,
    require_comment,
    require_sop,
    same_parent_hint,
    set_comment,
    weight_summary,
)

IMPORTER = "kinefx::fbxcharacterimport"
EXPORTER = "kinefx::rop_fbxcharacteroutput"

OUTPUT_ROLES = (
    (0, "rest_geometry", "rest geometry"),
    (1, "capture_pose", "capture pose"),
    (2, "animated_pose", "animated pose"),
)
"""Output indices and roles of fbxcharacterimport. The role name becomes the end of the created null's name."""

MAX_NAMES = 20
MOVE_EPSILON = 1e-4


def _node_name(text: str) -> str:
    """Tidy a file name so it can be used as a node name."""
    cleaned = re.sub(r"[^A-Za-z0-9_]", "_", text).strip("_") or "character"
    return cleaned if not cleaned[0].isdigit() else f"char_{cleaned}"


def _require_file(raw: str, what: str) -> str:
    _output.require_resolved(raw, what)
    path = _output.expand(raw)
    if not path.is_file():
        siblings = []
        if path.parent.is_dir():
            siblings = sorted(p.name for p in path.parent.glob("*.fbx"))[:10]
        hint = f" .fbx files in the same folder: {', '.join(siblings)}" if siblings else ""
        raise ValueError(
            f"{what} file not found: {raw} (resolved to {path.as_posix()}).{hint} "
            f"Check the path and call again."
        )
    return _output.to_parm(raw)


def _sop_container(parent: str, base: str, comment: str) -> hou.Node:
    """Get the network to create the SOP in. If it is an object network such as /obj, create a geo."""
    network = hou.node(parent)
    if network is None:
        raise ValueError(
            f"No such network: {parent}. Pass /obj or a geo node path under /obj."
        )
    category = network.childTypeCategory()
    if category == hou.sopNodeTypeCategory():
        return network
    if category == hou.objNodeTypeCategory():
        container = network.createNode("geo", node_name=base)
        set_comment(container, comment)
        try:
            container.moveToGoodPosition()
        except hou.Error:
            pass
        return container
    raise ValueError(
        f"{parent} is a {category.name() if category else 'childless'} network. "
        f"Pass /obj or a geo node path under /obj."
    )


@tool()
@undoable("Import FBX character")
def import_character(
    fbx_file: str,
    comment: str,
    parent: str = "/obj",
    name: str | None = None,
    animation_file: str | None = None,
    display: bool = False,
) -> dict[str, Any]:
    """Import an FBX character (skin + skeleton + animation) into KineFX and verify its three outputs.

    Places `kinefx::fbxcharacterimport` and hangs a role-named null on each output so
    other tools take a single path:

        <name>_rest_geometry   skin mesh carrying boneCapture
        <name>_capture_pose    bind-pose skeleton
        <name>_animated_pose   animated skeleton (range known via clipinfo)

    Does more than place nodes: returns a skin weight summary, joint counts, whether the
    two skeletons' names match, the animation frame range and how many joints actually
    move. For an animation-only FBX it reports the empty outputs and builds only
    animated_pose.

    Next steps: validate_rig(skeleton=capture_pose, skin=rest_geometry), deform_skin,
    retarget_skeleton, skeleton_to_motionclip.

    Args:
        fbx_file: .fbx to import. Houdini variables such as $HIP are allowed.
        comment: What this character is, in English. E.g. "Hero character from rigging dept".
        parent: Where to build. /obj creates a new geo node; a geo node path builds inside it.
        name: Node name prefix. Defaults to the file name; name it by role.
        animation_file: .fbx to take the animation from, if different. Defaults to the
            animation in fbx_file.
        display: True moves the display/render flags to the rest-output null. Default
            False leaves the currently displayed node alone. When parent is /obj a new
            geo is created with nothing displayed yet, so it is always displayed.

    Returns:
        Importer info, output null paths, missing_outputs, per-output summaries
        (skeleton, rest_geometry weights, animated_pose clip/moving joints) and issues.
    """
    require_comment(comment)
    raw = _require_file(fbx_file, "FBX")
    anim_raw = _require_file(animation_file, "Animation FBX") if animation_file else None
    base = _node_name(name or _output.expand(raw).stem)

    # Given /obj, _sop_container creates a new geo - it has none of the nodes the user was looking at.
    parent_node = hou.node(parent)
    fresh_container = (
        parent_node is not None and parent_node.childTypeCategory() == hou.objNodeTypeCategory()
    )
    network = _sop_container(parent, base, comment)
    importer = network.createNode(IMPORTER, node_name=f"{base}_import")
    set_comment(importer, comment)
    importer.parm("fbxfile").set(raw)
    if anim_raw:
        importer.parm("animfbxfile").set(anim_raw)
    try:
        importer.moveToGoodPosition()
    except hou.Error:
        pass
    try:
        importer.cook(force=True)
    except hou.Error:
        # A file with animation only makes the node error because of outputs 0 and 1. Look per output.
        pass

    present = {
        index: geo
        for index, _, _ in OUTPUT_ROLES
        if (geo := importer.geometry(index)) is not None and geo.pointCount()
    }
    if not present:
        raise ValueError(
            f"Nothing could be read from {raw}: {' '.join(importer.errors()) or '(no errors)'} "
            f"Check that the FBX contains a character (skin, skeleton or animation)."
        )

    display_index = 0 if 0 in present else min(present)
    nulls: dict[str, hou.SopNode] = {}
    for index, role, label in OUTPUT_ROLES:
        if index not in present:
            continue
        nulls[role] = build(
            importer,
            "null",
            f"{comment.strip()} ({label})",
            name=f"{base}_{role}",
            source_output=index,
            display=(display or fresh_container) and index == display_index,
        )

    report: dict[str, Any] = {
        "importer": node_brief(importer),
        "file": raw,
        "outputs": {role: node.path() for role, node in nulls.items()},
        "missing_outputs": [role for i, role, _ in OUTPUT_ROLES if i not in present],
        "importer_errors": list(importer.errors()),
    }
    issues: list[str] = []

    capture_skeleton = None
    if 1 in present:
        capture_skeleton = read_skeleton(present[1], nulls["capture_pose"].path())
        report["capture_pose"] = _skeleton_brief(capture_skeleton)
        if capture_skeleton.transforms is None:
            issues.append("capture_pose has no transform. Initialize it with kinefx::rigdoctor.")

    if 0 in present:
        report["rest_geometry"] = _rest_brief(present[0], nulls["rest_geometry"].path(), issues)

    if 2 in present:
        report["animated_pose"] = _animation_brief(
            nulls["animated_pose"], present[2], capture_skeleton, issues
        )

    if report["missing_outputs"]:
        issues.append(
            f"Empty outputs: {', '.join(report['missing_outputs'])}. Normal for an "
            f"animation-only FBX. If you need the skin, pass the character FBX as "
            f"fbx_file and this file as animation_file."
        )
    report["issues"] = issues
    return report


def _skeleton_brief(skeleton: Any) -> dict[str, Any]:
    return {
        "joints": skeleton.count,
        "roots": [skeleton.names[i] for i in skeleton.roots()][:MAX_NAMES],
        "max_depth": int(skeleton.depths().max()) if skeleton.count else 0,
        "has_transform": skeleton.transforms is not None,
        "hierarchy_source": skeleton.parent_source,
    }


def _rest_brief(geo: hou.Geometry, path: str, issues: list[str]) -> dict[str, Any]:
    brief: dict[str, Any] = {
        "points": int(geo.pointCount()),
        "prims": int(geo.primCount()),
        "bbox": bbox_dict(geo.boundingBox()),
        "skinned": geo.findPointAttrib(BONE_CAPTURE) is not None,
    }
    if brief["skinned"]:
        capture = read_capture(geo, path)
        brief["captured_joints"] = len(capture.joints)
        brief["weights"] = weight_summary(capture)
        if brief["weights"].get("unweighted_points"):
            issues.append(
                f"{brief['weights']['unweighted_points']} points have no weights. "
                f"Fix with fix_weights or inspect with validate_rig."
            )
    else:
        issues.append("rest_geometry has no boneCapture: the mesh is not skinned.")
    return brief


def _animation_brief(
    node: hou.SopNode, geo: hou.Geometry, capture: Any, issues: list[str]
) -> dict[str, Any]:
    skeleton = read_skeleton(geo, node.path())
    info = clip_info(geo)
    brief: dict[str, Any] = {**_skeleton_brief(skeleton), "clip": info}

    if capture is not None:
        mine, theirs = set(skeleton.names), set(capture.names)
        only_capture = sorted(theirs - mine)
        only_anim = sorted(mine - theirs)
        brief["only_in_capture_pose"] = only_capture[:MAX_NAMES]
        brief["only_in_animated_pose"] = only_anim[:MAX_NAMES]
        if only_capture:
            issues.append(
                f"{len(only_capture)} capture_pose joints are missing from animated_pose. "
                f"They stay in the bind pose when deforming."
            )

    frames = info.get("frame_range") if info else None
    if frames and frames[1] > frames[0]:
        brief["animated_joints"] = _moving_joints(node, frames[0], (frames[0] + frames[1]) / 2)
    else:
        brief["animated_joints"] = 0
        issues.append("animated_pose has no animation range (clipinfo) or only one frame.")
    return brief


def _moving_joints(node: hou.SopNode, first: float, second: float) -> int:
    """Number of joints whose position or rotation changed between two frames."""
    one = read_skeleton(node.geometryAtFrame(first), node.path())
    two = read_skeleton(node.geometryAtFrame(second), node.path())
    if one.count != two.count:
        return two.count
    moved = numpy.linalg.norm(two.positions - one.positions, axis=1) > MOVE_EPSILON
    if one.transforms is not None and two.transforms is not None:
        delta = numpy.abs(orthonormal(two.transforms) - orthonormal(one.transforms))
        moved |= delta.reshape(one.count, -1).max(axis=1) > MOVE_EPSILON
    return int(moved.sum())


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------


def _sources(
    path: str, capture_pose: str | None, animated_pose: str | None
) -> tuple[tuple[hou.SopNode, int], tuple[hou.SopNode, int], tuple[hou.SopNode, int], bool]:
    """Decide the skin, capture pose and animation pose inputs. The last value is whether there is animation."""
    node = require_sop(path)
    if capture_pose is None:
        if node.type().maxNumOutputs() >= 3:
            # One node, like fbxcharacterimport or characterio, outputs all three character streams.
            return (node, 0), (node, 1), (node, 2), True
        raise ValueError(
            f"{path} has a single output. Pass the bind-pose skeleton as capture_pose "
            f"(import_character's <name>_capture_pose), and animated_pose if there is animation."
        )
    capture = require_sop(capture_pose)
    same_parent_hint(node, capture)
    if animated_pose is None:
        return (node, 0), (capture, 0), (capture, 0), False
    animated = require_sop(animated_pose)
    same_parent_hint(node, animated)
    return (node, 0), (capture, 0), (animated, 0), True


def _ensure_exporter(parent: hou.Node, name: str, comment: str) -> tuple[hou.SopNode, bool]:
    """Reuse the ROP with the same name if there is one, otherwise create it."""
    existing = parent.node(name)
    if existing is not None:
        if existing.type().name() != EXPORTER:
            raise ValueError(
                f"{existing.path()} is a {existing.type().name()} and cannot be reused. "
                f"Pass a different name."
            )
        set_comment(existing, comment)
        return existing, True
    rop = parent.createNode(EXPORTER, node_name=name)
    set_comment(rop, comment)
    try:
        rop.moveToGoodPosition()
    except hou.Error:
        pass
    return rop, False


@tool()
@undoable("Export FBX character")
def export_character_fbx(
    path: str,
    file: str,
    comment: str,
    frame_range: Sequence[float] | None = None,
    capture_pose: str | None = None,
    animated_pose: str | None = None,
    name: str | None = None,
) -> dict[str, Any]:
    """Export a character (skin + skeleton + animation) to FBX through a ROP FBX Character Output.

    Creates `kinefx::rop_fbxcharacteroutput` next to the character (reusing one of the
    same name), sets the range and runs it. The ROP stays in the scene so the same
    output can be re-run later. Checks the disk to confirm the file was written.

    Pass frame_range when exporting animation. If omitted while the ROP range still holds
    $FSTART/$FEND expressions, it refuses and asks for a range rather than running the
    whole scene in the foreground (a long range freezes Houdini). Try 1-2 frames first.
    Get the range from clip.frame_range of import_character or motionclip_info.

    Args:
        path: Skin mesh SOP (carrying boneCapture), or a three-output character node
            (fbxcharacterimport etc.), in which case the three outputs are wired without
            capture_pose/animated_pose.
        file: .fbx path to write, e.g. $HIP/export/hero.fbx.
        comment: What this export is, in English. E.g. "Export retargeted walk for game".
        frame_range: [start, end] or [start, end, step]. Omit for a static character.
        capture_pose: Bind-pose skeleton SOP. Required when path has a single output.
        animated_pose: Animated skeleton SOP. If omitted, a single bind-pose frame is exported.
        name: ROP node name. Default "fbx_character_out"; reused if it exists.

    Returns:
        ROP info, reused flag, wired inputs, range, clip, joint count, output file report
        (exists, bytes) and errors.
    """
    require_comment(comment)
    if _output.expand(file).suffix.lower() != ".fbx":
        raise ValueError(f"file must end in .fbx: {file}")
    _output.require_resolved(file, "FBX")
    rest, capture, animated, is_animated = _sources(path, capture_pose, animated_pose)

    frames = _output.parse_range(frame_range)
    anim_geo = animated[0].geometry(animated[1])
    clip = clip_info(anim_geo)

    rop, reused = _ensure_exporter(rest[0].parent(), name or "fbx_character_out", comment)
    for index, (node, output) in enumerate((rest, capture, animated)):
        rop.setInput(index, node, output)
    raw = _output.to_parm(file)
    rop.parm("outputfilepath").set(raw)
    rop.parm("mkpath").set(1)

    if frames is not None:
        rop.parm("cliprangemode").set("normal")
        range_report: dict[str, Any] = _output.set_range(rop, frames)
    elif not is_animated:
        rop.parm("cliprangemode").set("off")
        range_report = {"mode": "current_frame", "frame": hou.frame()}
    elif _output.has_frame_expressions(rop):
        hint = f" This animation's clipinfo range is {clip['frame_range']}." if clip and "frame_range" in clip else ""
        raise ValueError(
            f"frame_range is missing. The range of {rop.path()} is a $FSTART/$FEND "
            f"expression, so the whole scene would run in the foreground.{hint} Pass "
            f"[start, end], and try 1-2 frames first. (The ROP has been created.)"
        )
    else:
        rop.parm("cliprangemode").set("normal")
        range_report = {
            "start": rop.parm("f1").eval(),
            "end": rop.parm("f2").eval(),
            "step": rop.parm("f3").eval(),
            "note": "Used the range already set on the ROP.",
        }

    try:
        rop.render()
    except hou.Error as exc:
        detail = " ".join(rop.errors()) or str(exc)
        advice = (
            "The Apprentice license blocks FBX export. Re-run the same ROP on Indie or "
            "higher."
            if "Apprentice" in detail
            else "Check the input connections (skin, capture pose, animated pose) and the path."
        )
        raise ValueError(
            f"{rop.path()} failed to write the FBX: {detail} {advice} "
            f"(The ROP was left in the scene.)"
        ) from exc

    written = _output.file_report(raw)
    capture_geo = capture[0].geometry(capture[1])
    return {
        **node_brief(rop),
        "reused": reused,
        "inputs": {
            "rest_geometry": f"{rest[0].path()}[{rest[1]}]",
            "capture_pose": f"{capture[0].path()}[{capture[1]}]",
            "animated_pose": f"{animated[0].path()}[{animated[1]}]",
        },
        "range": range_report,
        "clip": clip,
        "joints": read_skeleton(capture_geo, capture[0].path()).count if capture_geo else 0,
        "output": written,
        "errors": list(rop.errors()),
        "verify": "Re-read it with import_character to check joint count and frame range.",
    }
