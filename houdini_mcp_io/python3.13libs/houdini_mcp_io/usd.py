"""USD 내보내기 - `/stage` 의 USD ROP(`usd_rop`)으로 쓰고, pxr 로 다시 열어 대조한다.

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
                f"{node.path()} 의 USD 스테이지를 쿡하지 못했습니다: {exc} "
                f"validate_stage 로 이 LOP 의 에러를 먼저 확인하세요."
            ) from exc
        return node, node.parent(), {"kind": "lop"}

    sop = require_sop(node.path())
    summary = geometry_summary(cooked_geometry(sop))
    stage_net = hou.node(STAGE_NETWORK)
    if stage_net is None:
        raise ValueError(f"{STAGE_NETWORK} 네트워크를 찾지 못했습니다. 이 Houdini 빌드에 LOP 이 없습니다.")

    name = rop.rop_name(sop, "usd_import")
    importer = stage_net.node(name)
    if importer is not None and importer.type().name() != "sopimport":
        raise ValueError(
            f"{importer.path()} 는 {importer.type().name()} 입니다. sopimport 가 아니라서 "
            f"다시 쓸 수 없습니다. 그 노드 이름을 바꾼 뒤 다시 부르세요."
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
            f"{hou.licenseCategory()} 라이선스라 USD ROP 이 {renamed.name} 로 썼습니다. "
            f"비상용 USD 는 상용 Houdini 밖에서 열리지 않습니다."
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
        result["error"] = "파일이 생기지 않았습니다. ROP 에러와 출력 경로를 확인하세요."
        return result

    try:
        from pxr import Usd, UsdGeom
    except ImportError as exc:  # pragma: no cover - 번들에 항상 있다
        result["error"] = f"pxr 를 읽지 못해 검증할 수 없습니다: {exc}"
        return result

    try:
        stage = Usd.Stage.Open(str(target))
    except Exception as exc:  # pxr 는 hou.Error 를 쓰지 않는다
        result["error"] = f"USD 로 열리지 않습니다: {str(exc).strip()[:400]}"
        return result
    if stage is None:
        result["error"] = "USD 로 열리지 않습니다(스테이지가 None)."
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
            "내보낸 USD 에 지오메트리 프림이 없습니다. 원본이 비어 있는지, "
            "LOP 이면 validate_stage 로 스테이지를 먼저 확인하세요."
        )
    result["mismatches"] = mismatches
    result["verified"] = not mismatches and not empty

    if run_checker and target.suffix.lower() == ".usdnc":
        # usdchecker 는 비상용 형식을 열지 못한다("Cannot determine file format", 실측).
        result["usdchecker"] = {
            "passed": None,
            "skipped": "usdchecker 는 .usdnc(Apprentice 출력)를 열지 못합니다. 상용 라이선스로 다시 쓰세요.",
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
    """SOP 이나 LOP 을 USD ROP 으로 내보내고, pxr 로 다시 열어 확인한다.

    LOP 을 주면 그 LOP 의 네트워크에 `<LOP>_usd` USD ROP(`usd_rop`)을 만들어
    연결한다. SOP 을 주면 `/stage` 에 `<SOP>_usd_import` sopimport 를 두고 그 뒤에
    USD ROP 을 단다(프림 이름은 `/<SOP 이름>`). 두 노드는 comment 를 달고 씬에
    남는다 — 같은 출력을 버튼으로 다시 돌릴 수 있다.

    검증은 파일 존재가 아니라 내용이다. 다시 열어 프림 종류별 개수, 포인트 합계
    (시작 시각), up axis, default prim, 시간 범위를 읽어 원본 SOP 의 포인트 수와
    대조한다. Apprentice 는 확장자를 `.usdnc` 로 바꿔 쓴다 — 그 파일을 찾아
    검증하고 `license_note` 로 알린다.

    Args:
        path: 내보낼 SOP 또는 LOP 노드 경로. 예: /obj/castle/wall_body, /stage/layout
        file_path: 저장할 경로. .usd / .usda(텍스트) / .usdc(바이너리). $HIP 사용 가능.
            .usdz 패키지는 USD ROP 이 쓰지 않는다 — .usd 로 쓴 뒤 usdzip 을 쓴다.
        comment: 만들 ROP(과 sopimport)에 달 코멘트. 씬에 저장되므로 영어로.
            예: "Export castle layout for Unreal"
        overwrite: 이미 있는 파일을 덮어쓸 때 True.
        frame_range: [start, end] 또는 [start, end, step]. 주면 한 파일 안에 시간
            샘플로 담긴다. 생략하면 현재 프레임 하나.
        flatten: True 면 스테이지를 통째로 평탄화한다(savestyle=flattenstage, 참조·
            서브레이어가 풀린 자립 파일). False 면 암묵 레이어만 평탄화하고 파일
            참조는 남긴다(flattenimplicitlayers) — 옮기면 깨질 수 있다.
        set_metadata: True(기본)면 ROP 이 upAxis·metersPerUnit 을 채운다
            (ensuremetricsset). 그냥 두면 다른 DCC 가 방향과 단위를 모른다.
        default_prim: defaultPrim 으로 쓸 프림 경로. 예: /wall_body. 생략하면 SOP 은
            `/<SOP 이름>`(set_metadata=True 일 때), LOP 은 ROP 기본 동작을 따른다.
        run_usdchecker: True 면 $HFS/bin/usdchecker 로 규격 검사까지 돌린다.
        background: True 면 별도 hython 프로세스에서 쓰고 바로 돌아온다(검증 없음).
            씬이 한 번은 저장돼 있어야 한다(현재 세션의 사본을 떠서
            굽고 사용자의 .hip 은 저장하지 않는다). job_status 와 probe_file 로 확인한다.
    """
    node = require_node(path)
    note = rop.require_comment(comment)
    target = paths.prepare_output(file_path, overwrite)
    suffix = suffix_of(target)
    if suffix not in WRITABLE_SUFFIXES:
        raise ValueError(
            f"{target.name} 은 USD ROP 이 쓰는 확장자가 아닙니다. "
            f"쓸 수 있는 확장자: {', '.join(WRITABLE_SUFFIXES)}. "
            f".usdz 는 .usd 로 쓴 뒤 $HFS/bin/usdzip 으로 묶으세요."
        )
    if not isinstance(node, (hou.LopNode, hou.SopNode)):
        raise ValueError(
            f"{path} 는 {node.type().category().name()} 노드입니다. SOP 이나 LOP 경로를 "
            f"주세요. OBJ 라면 그 안의 표시 SOP(예: {path}/OUT)을 주세요."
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
        job = rop.launch(driver, f"{node.path()} USD 내보내기", window,
                         rop.expected_outputs(driver, "lopoutput", None))
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"{node.path()} USD 내보내기")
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
