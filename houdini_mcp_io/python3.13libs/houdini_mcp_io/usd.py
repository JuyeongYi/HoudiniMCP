"""USD export: writes through the `/stage` USD ROP (`usd_rop`) and re-opens the file with pxr to compare.

포맷마다 쓰는 길과 검증하는 길은 export.py 모듈 docstring 의 표에 있다.

실측(Houdini 22.0.368, hython Apprentice):

- 예전 기록 "usd_rop.render() 는 아무 파일도 쓰지 않는다"는 틀렸다. Apprentice 는
  출력 확장자를 **`.usdnc` 로 바꿔 쓴다**(`out.usd` -> `out.usdnc`, `.usda`·`.usdc`
  도 같다). 원래 경로만 보고 없다고 판단했던 것이다. 상용 라이선스는 준 경로
  그대로 쓴다. 그래서 렌더 뒤 원래 경로가 없으면 `.usdnc` 를 찾아 검증한다.
- `sopimport` 는 `enable_savepath` 가 기본으로 켜져 `$HIP/usd/<노드>.usd` 를 몰래
  쓴다. 끄면 SOP 레이어가 암묵 경로를 갖게 되어 USD ROP 이 "Layer saved to a
  location generated from a node path" 로 실패한다. `flattensoplayers=1` 이면
  SOP 레이어가 출력 파일에 평탄화돼 들어가 파일 하나만 나온다.
- `ensuremetricsset=1`(기본)이 upAxis·metersPerUnit 을, `clearhoudinicustomdata=1`
  (기본)이 `op:/obj/...` 같은 Houdini 전용 customData 를 처리한다. 예전에 pxr 로
  직접 채우던 일이다. defaultPrim 은 sopimport 프림 경로를 바꾼 구성에서 비워 두면
  저자되지 않으므로 `defaultprim` 에 `/<SOP 이름>` 을 건다.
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
"""USD ROP 이 쓰는 확장자. .usdz 는 패키징이라 `usdzip` ROP 의 일이다."""


# --------------------------------------------------------------------------
# 노드 구성
# --------------------------------------------------------------------------


def _source_lop(node: hou.Node, comment: str) -> tuple[hou.Node, hou.Node, dict[str, Any]]:
    """USD ROP 의 입력이 될 LOP 과 ROP 을 둘 네트워크, 소스 요약을 돌려준다.

    LOP 이면 그대로 쓴다(ROP 은 그 LOP 의 네트워크에). SOP 이면 `/stage` 에
    `<SOP>_usd_import` sopimport 를 만들거나 다시 써서 통과시킨다. 이 노드도 ROP 과
    함께 씬에 남는다.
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
    # 프림 이름을 LOP 노드 이름($OS) 대신 SOP 이름으로. 받는 쪽이 읽는 이름이다.
    prim = f"/{sop.name()}"
    for parm_name in ("primpath", "pathprefix"):
        parm = importer.parm(parm_name)
        if parm is not None:
            parm.set(prim)
    # $HIP/usd/ 사이드카를 쓰지 않는다. ROP 의 flattensoplayers 가 파일 하나로 담는다.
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
    """ROP 이 실제로 쓴 파일. Apprentice 는 확장자를 .usdnc 로 바꾼다(실측)."""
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
# 검증
# --------------------------------------------------------------------------


def _verify_usd(target: Path, source: dict[str, Any], run_checker: bool) -> dict[str, Any]:
    """쓴 USD 를 pxr 로 다시 열어 확인한다.

    파일이 생겼는지가 아니라 **프림이 실제로 들어 있는지**를 본다. LOP 스테이지가
    비어 있으면 여기서 잡힌다.
    """
    result: dict[str, Any] = {"reread": False, "verified": False}
    if not target.is_file():
        result["error"] = "The file was not created. Check the ROP errors and the output path."
        return result

    try:
        from pxr import Usd, UsdGeom
    except ImportError as exc:  # pragma: no cover - 번들에 항상 있다
        result["error"] = f"Cannot verify: pxr could not be imported: {exc}"
        return result

    try:
        stage = Usd.Stage.Open(str(target))
    except Exception as exc:  # pxr 는 hou.Error 를 쓰지 않는다
        result["error"] = f"The file does not open as USD: {str(exc).strip()[:400]}"
        return result
    if stage is None:
        result["error"] = "The file does not open as USD (stage is None)."
        return result

    type_counts: dict[str, int] = {}
    # Mesh 만 세면 포인트 클라우드나 커브를 내보냈을 때 거짓 경보가 난다.
    # PointBased 는 Mesh / Points / BasisCurves / NurbsCurves 의 공통 조상이다.
    gprim_points = 0
    for prim in stage.Traverse():
        name = prim.GetTypeName() or "(untyped)"
        type_counts[str(name)] = type_counts.get(str(name), 0) + 1
        if prim.IsA(UsdGeom.PointBased):
            points = UsdGeom.PointBased(prim).GetPointsAttr().Get(stage.GetStartTimeCode())
            if points:
                gprim_points += len(points)

    default_prim = stage.GetDefaultPrim()
    # HoudiniLayerInfo 는 Houdini 가 넣는 메타 프림이다. 이것만 남은 파일은
    # 비어 있는 것이므로 내용 프림을 따로 센다.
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

    # 지오메트리 프림이 하나도 없고 감싸는 Xform 만 남았으면 빈 파일이다.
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
        # usdchecker 는 비상용 형식을 열지 못한다("Cannot determine file format", 실측).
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
# 툴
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
    # SOP 이면 sopimport 가 만든 프림(/<SOP 이름>)을 defaultPrim 으로 건다. 비워 두면
    # 이 구성에서는 저자되지 않는다(실측) — usdchecker 가 MissingDefaultPrim 을 낸다.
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
