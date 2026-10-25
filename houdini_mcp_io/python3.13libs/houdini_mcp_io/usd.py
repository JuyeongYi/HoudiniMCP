"""USD export: writes through the `/stage` USD ROP (`usd_rop`) and re-opens the file with pxr to compare.

The route used to write and the route used to verify for each format are in the table in the export.py module docstring.

Measured (Houdini 22.0.368, hython Apprentice):

- The earlier note "usd_rop.render() writes no file at all" was wrong. Apprentice
  **changes the output extension to `.usdnc`** (`out.usd` -> `out.usdnc`, and `.usda`/`.usdc`
  likewise). It had been judged absent by looking only at the original path. A commercial license writes the given path
  as is. So if the original path is absent after rendering, look for `.usdnc` and verify that.
- `sopimport` has `enable_savepath` on by default and secretly writes `$HIP/usd/<node>.usd`. Turning it
  off gives the SOP layer an implicit path, and the USD ROP fails with "Layer saved to a
  location generated from a node path". With `flattensoplayers=1`, the
  SOP layer is flattened into the output file and only one file comes out.
- `ensuremetricsset=1` (default) handles upAxis and metersPerUnit, and `clearhoudinicustomdata=1`
  (default) handles Houdini-specific customData like `op:/obj/...`. That used to be filled in directly with pxr.
  If defaultPrim is left empty in a configuration where the sopimport prim path was changed, it is not
  authored, so `/<SOP name>` is set in `defaultprim`.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence

import hou

from houdini_mcp import tool, undoable

from . import _paths as paths
from . import _rop as rop
from ._common import (
    USD_SUFFIXES,
    cooked_geometry,
    geometry_summary,
    require_node,
    require_sop,
    suffix_of,
)

STAGE_NETWORK = "/stage"

WRITABLE_SUFFIXES = tuple(s for s in USD_SUFFIXES if s != ".usdz")
"""Extensions the USD ROP writes. .usdz is packaging, so it is the job of the `usdzip` ROP."""


# --------------------------------------------------------------------------
# Node setup
# --------------------------------------------------------------------------


def _source_lop(node: hou.Node, comment: str) -> tuple[hou.Node, hou.Node, dict[str, Any]]:
    """Return the LOP that will be the input of the USD ROP, the network to put the ROP in, and the source summary.

    A LOP is used as is (the ROP goes in that LOP's network). A SOP is passed through by making or reusing a
    `<SOP>_usd_import` sopimport in `/stage`. This node also stays in the scene together with the ROP.
    """
    if isinstance(node, hou.LopNode):
        try:
            node.cook(force=True)
        except hou.Error as exc:
            raise ValueError(
                f"Could not cook the USD stage of {node.path()}: {exc} "
                f"Check this LOP's errors first with validate_stage (lop package)."
            ) from exc
        return node, node.parent(), {"kind": "lop"}

    sop = require_sop(node.path())
    summary = geometry_summary(cooked_geometry(sop))
    stage_net = hou.node(STAGE_NETWORK)
    if stage_net is None:
        raise ValueError(f"Network {STAGE_NETWORK} not found. This Houdini build has no LOPs.")

    name = rop.rop_name(sop, "usd_import")
    importer = stage_net.node(name)
    if importer is not None and importer.type().name() != "sopimport":
        raise ValueError(
            f"{importer.path()} is a {importer.type().name()}, not a sopimport, so it "
            f"cannot be reused. Rename that node, then call again."
        )
    if importer is None:
        importer = stage_net.createNode("sopimport", name)
        importer.moveToGoodPosition()
    importer.parm("soppath").set(sop.path())
    # Make the prim name the SOP name instead of the LOP node name ($OS). It is the name the receiver reads.
    prim = f"/{sop.name()}"
    for parm_name in ("primpath", "pathprefix"):
        parm = importer.parm(parm_name)
        if parm is not None:
            parm.set(prim)
    # Do not write the $HIP/usd/ sidecar. The ROP's flattensoplayers puts it all in one file.
    importer.parm("enable_savepath").set(0)
    importer.setComment(comment)
    importer.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    return importer, stage_net, {
        "kind": "sop",
        "importer": importer.path(),
        "prim": prim,
        "points": summary["points"],
        "prims": summary["prims"],
    }


def _written_file(target: Path) -> tuple[Path, str | None]:
    """The file the ROP actually wrote. Apprentice changes the extension to .usdnc (measured)."""
    if target.is_file():
        return target, None
    renamed = target.with_suffix(".usdnc")
    if renamed.is_file():
        return renamed, (
            f"Because of the {hou.licenseCategory()} license the USD ROP wrote {renamed.name}. "
            f"Non-commercial USD cannot be opened outside non-commercial Houdini."
        )
    return target, None


# --------------------------------------------------------------------------
# Verification
# --------------------------------------------------------------------------


def _verify_usd(target: Path, source: dict[str, Any], run_checker: bool) -> dict[str, Any]:
    """Reopen the written USD with pxr and check it.

    Look not at whether a file was created but at **whether prims are really in it**. If the LOP stage is
    empty, it is caught here.
    """
    result: dict[str, Any] = {"reread": False, "verified": False}
    if not target.is_file():
        result["error"] = "The file was not created. Check the ROP errors and the output path."
        return result

    try:
        from pxr import Usd, UsdGeom
    except ImportError as exc:  # pragma: no cover - always in the bundle
        result["error"] = f"Cannot verify: pxr could not be imported: {exc}"
        return result

    try:
        stage = Usd.Stage.Open(str(target))
    except Exception as exc:  # pxr does not use hou.Error
        result["error"] = f"The file does not open as USD: {str(exc).strip()[:400]}"
        return result
    if stage is None:
        result["error"] = "The file does not open as USD (stage is None)."
        return result

    type_counts: dict[str, int] = {}
    # Counting only Mesh gives false alarms when a point cloud or curves were exported.
    # PointBased is the common ancestor of Mesh / Points / BasisCurves / NurbsCurves.
    gprim_points = 0
    for prim in stage.Traverse():
        name = prim.GetTypeName() or "(untyped)"
        type_counts[str(name)] = type_counts.get(str(name), 0) + 1
        if prim.IsA(UsdGeom.PointBased):
            points = UsdGeom.PointBased(prim).GetPointsAttr().Get(stage.GetStartTimeCode())
            if points:
                gprim_points += len(points)

    default_prim = stage.GetDefaultPrim()
    # HoudiniLayerInfo is a meta prim Houdini inserts. A file with only this left
    # is empty, so count the content prims separately.
    content_prims = sum(
        count for name, count in type_counts.items() if name != "HoudiniLayerInfo"
    )
    result.update(
        {
            "reread": True,
            "prim_types": dict(sorted(type_counts.items())),
            "prim_count": sum(type_counts.values()),
            "content_prims": content_prims,
            "gprim_points": gprim_points,
            "up_axis": str(UsdGeom.GetStageUpAxis(stage)),
            "meters_per_unit": UsdGeom.GetStageMetersPerUnit(stage),
            "default_prim": default_prim.GetPath().pathString if default_prim else None,
            "start_time": stage.GetStartTimeCode(),
            "end_time": stage.GetEndTimeCode(),
        }
    )

    mismatches: list[dict[str, Any]] = []
    if content_prims == 0:
        mismatches.append({"field": "content_prims", "expected": ">0", "actual": 0})
    expected_points = source.get("points")
    if expected_points is not None and gprim_points != expected_points:
        mismatches.append(
            {"field": "gprim_points", "expected": expected_points, "actual": gprim_points}
        )

    # If there is not a single geometry prim and only the wrapping Xform is left, it is an empty file.
    empty = gprim_points == 0 and content_prims <= 1
    result["empty"] = empty
    if empty:
        result["note"] = (
            "The exported USD has no geometry prims. Check whether the source is empty; "
            "for a LOP, check the stage first with validate_stage (lop package)."
        )
    result["mismatches"] = mismatches
    result["verified"] = not mismatches and not empty

    if run_checker and target.suffix.lower() == ".usdnc":
        # usdchecker cannot open the fallback format ("Cannot determine file format", measured).
        result["usdchecker"] = {
            "passed": None,
            "skipped": "usdchecker cannot open .usdnc (Apprentice output). Re-export with a commercial license.",
        }
    elif run_checker:
        checker = paths.run_hfs_tool("usdchecker", [str(target)])
        if checker.get("available"):
            result["usdchecker"] = {
                "passed": checker.get("ok"),
                "output": (checker.get("stdout") or checker.get("stderr") or "").strip()[:1500],
            }
        else:
            result["usdchecker"] = checker
    return result


# --------------------------------------------------------------------------
# Tools
# --------------------------------------------------------------------------


@tool()
@undoable("Export USD")
def export_usd(
    path: str,
    file_path: str,
    comment: str,
    overwrite: bool = False,
    frame_range: Sequence[float] | None = None,
    flatten: bool = True,
    set_metadata: bool = True,
    default_prim: str | None = None,
    run_usdchecker: bool = False,
    background: bool = False,
) -> dict[str, Any]:
    """Export a SOP or LOP through a USD ROP and re-open it with pxr to verify.

    For a LOP, a `<LOP>_usd` USD ROP (`usd_rop`) is created and wired in that LOP's
    network. For a SOP, a `<SOP>_usd_import` sopimport is placed in `/stage` followed by the
    USD ROP (prim name `/<SOP name>`). Both nodes keep their comment and stay in the scene,
    so the same output can be re-run with one button.

    Verification checks the content, not just file existence. The file is re-opened to read
    prim counts per type, the point total (at the start time), up axis, default prim and
    time range, and the point count is compared with the source SOP. Apprentice writes the
    extension as `.usdnc`; that file is found, verified and reported in `license_note`.

    Args:
        path: Path of the SOP or LOP node to export, e.g. /obj/castle/wall_body, /stage/layout.
        file_path: Output path: .usd / .usda (text) / .usdc (binary). $HIP is allowed. The
            USD ROP does not write .usdz packages; write .usd and then use usdzip.
        comment: Comment for the created ROP (and sopimport); stored in the scene, so write
            it in English, e.g. "Export castle layout for Unreal".
        overwrite: True to overwrite an existing file.
        frame_range: [start, end] or [start, end, step]. If given, frames are stored as time
            samples in one file. Default: the current frame only.
        flatten: True flattens the whole stage (savestyle=flattenstage; a self-contained file
            with references and sublayers resolved). False flattens only implicit layers and
            keeps file references (flattenimplicitlayers); moving the file may break it.
        set_metadata: True (default) makes the ROP fill upAxis and metersPerUnit
            (ensuremetricsset). Without them other DCCs do not know orientation and units.
        default_prim: Prim path to use as defaultPrim, e.g. /wall_body. Default: `/<SOP name>`
            for a SOP (when set_metadata=True); for a LOP the ROP default applies.
        run_usdchecker: True also runs a conformance check with $HFS/bin/usdchecker.
        background: True writes in a separate hython process and returns immediately (no
            verification). The scene must have been saved once (a copy of the current session
            is cooked; the user's .hip is not saved). Check with job_status and probe_file.
    """
    node = require_node(path)
    note = rop.require_comment(comment)
    target = paths.prepare_output(file_path, overwrite)
    suffix = suffix_of(target)
    if suffix not in WRITABLE_SUFFIXES:
        raise ValueError(
            f"{target.name} does not have an extension the USD ROP writes. "
            f"Supported extensions: {', '.join(WRITABLE_SUFFIXES)}. "
            f"For .usdz, write .usd and then pack it with $HFS/bin/usdzip."
        )
    if not isinstance(node, (hou.LopNode, hou.SopNode)):
        raise ValueError(
            f"{path} is a {node.type().category().name()} node. Pass a SOP or LOP path. "
            f"For an OBJ, pass the display SOP inside it (e.g. {path}/OUT)."
        )
    window = rop.parse_range(frame_range)
    rop.guard_foreground(window, background, "export_usd")

    source_lop, network, source = _source_lop(node, note)
    driver = rop.ensure_rop(network, "usd_rop", rop.rop_name(node, "usd"), note, input_node=source_lop)
    raw = rop.set_output(driver, "lopoutput", file_path)
    rop.set_parm_checked(driver, "savestyle", "flattenstage" if flatten else "flattenimplicitlayers")
    rop.set_parm_checked(driver, "flattensoplayers", 1)
    rop.set_parm_checked(driver, "ensuremetricsset", 1 if set_metadata else 0)
    # For a SOP, set the prim sopimport made (/<SOP name>) as defaultPrim. If left empty it is
    # not authored in this configuration (measured) - usdchecker emits MissingDefaultPrim.
    chosen = default_prim or (source.get("prim") if set_metadata else None) or ""
    rop.set_parm_checked(driver, "defaultprim", chosen)
    range_info = rop.set_range(driver, window)

    base = {
        "path": node.path(),
        "comment": node.comment(),
        "source": source,
        "rop": driver.path(),
        "rop_comment": driver.comment(),
        "output": raw,
        "flattened": flatten,
        "frames": range_info,
    }
    if background:
        job = rop.launch(driver, f"USD export of {node.path()}", window,
                         rop.expected_outputs(driver, "lopoutput", None))
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"USD export of {node.path()}")
    written, license_note = _written_file(target)
    verification = _verify_usd(written, source, run_usdchecker)
    return {
        **base,
        "file": written.as_posix(),
        "license_note": license_note,
        **paths.file_stat(written),
        "verification": verification,
        "verified": verification["verified"],
    }
