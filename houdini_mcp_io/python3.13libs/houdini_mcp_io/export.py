"""내보내기 툴 — ROP 으로 쓰고, 쓰고 나서 **반드시 다시 읽어 검증한다.**

기존 MCP 구현들은 ROP 을 만들고 렌더 버튼을 누른 뒤 `{"ok": true}` 를 돌려준다.
파일이 비어 있어도 모델은 알 수 없다. 여기서는 포맷마다 맞는 리더로 다시 열어
점·프리미티브 수를 대조하고, **안 맞으면 안 맞는다고 돌려준다.**

쓰는 것은 전부 ROP 이다(CLAUDE.md "디스크로 나가는 결과물은 ROP 으로"). ROP 은
이름과 코멘트를 달아 씬에 남으므로, 사람이 나중에 같은 출력을 버튼 하나로 다시
돌릴 수 있다. 포그라운드와 백그라운드는 같은 ROP 을 쓰고 실행 방식만 다르다.

| 포맷 | 쓰는 ROP | 검증하는 길 |
|---|---|---|
| bgeo/geo/obj/ply/stl/vdb | `/out` Geometry ROP (`geometry`) | `hou.Geometry.loadFromFile` 로 재독 |
| USD | `/stage` `usd_rop` (SOP 이면 `sopimport` 를 앞에 둔다) | `Usd.Stage.Open` + 프림/포인트 대조 |
| Alembic | `/out` Alembic ROP (`alembic`) | `$HFS/bin/abcinfo` (파이썬 바인딩 없음) |
| FBX | OBJ 는 `/out` `filmboxfbx`, SOP 은 그 옆의 `rop_fbx` | 파일 시그니처 + 크기 |
| glTF | `/out` glTF ROP (`gltf`) | glTF JSON 을 읽어 메시·POSITION 수 |

`saveToFile` 과 Geometry ROP 은 `.usd` / `.abc` / `.fbx` / `.gltf` 를 받고도
내용은 ASCII `.geo` 를 쓴다. 확장자만 바뀐 가짜 파일이 생기고, Houdini 로 다시
읽으면 내용을 스니핑해서 읽히므로 왕복 검사로도 안 잡힌다. 그래서
`write_geometry` 는 그 확장자들을 거부하고 전용 툴로 보낸다.

Apprentice 라이선스는 Alembic·FBX 내보내기가 막혀 있다(실측 확인). 노드를
만들어 놓고 실패하느니 먼저 알려 준다. glTF 와 USD 는 된다(USD 는 확장자가
`.usdnc` 로 바뀐다 - usd.py 참고).

모듈은 포맷별로 나뉜다. 여기에는 네이티브 포맷(`write_geometry`)과
`export_formats`, USD 는 usd.py, Alembic·FBX·glTF 는 interchange.py.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any, Sequence


from houdini_mcp import tool, undoable

from . import _paths as paths
from . import _rop as rop
from ._common import (
    DELEGATED_FORMATS,
    NATIVE_FORMATS,
    USD_SUFFIXES,
    cooked_geometry,
    frame_list,
    geometry_summary,
    license_name,
    require_sop,
    suffix_of,
    verify_native_file,
)

MAX_REPORTED_FRAMES = 40
"""응답에 프레임별 항목을 몇 개까지 담을지. 1000 프레임을 다 실으면 컨텍스트만 탄다."""

# --------------------------------------------------------------------------
# 네이티브 지오메트리 포맷
# --------------------------------------------------------------------------


def _reject_delegated(target: Path) -> None:
    suffix = suffix_of(target)
    if suffix in DELEGATED_FORMATS:
        raise ValueError(
            f"{suffix} 는 write_geometry 로 쓰면 안 됩니다. Geometry ROP 은 이 확장자를 "
            f"받고도 내용은 ASCII .geo 를 씁니다(확장자만 바뀐 가짜 파일). "
            f"{DELEGATED_FORMATS[suffix]} 를 쓰세요."
        )
    if suffix not in NATIVE_FORMATS:
        raise ValueError(
            f"{target.name} 의 확장자 {suffix!r} 로는 포맷을 정할 수 없습니다. "
            f"쓸 수 있는 확장자: {', '.join(NATIVE_FORMATS)}. "
            f"USD/Alembic/FBX/glTF 는 export_usd / export_alembic / export_fbx / "
            f"export_gltf 를 쓰세요."
        )


@tool()
@undoable("Write geometry")
def write_geometry(
    path: str,
    file_path: str,
    comment: str,
    overwrite: bool = False,
    frame_range: Sequence[float] | None = None,
    verify: bool = True,
    background: bool = False,
) -> dict[str, Any]:
    """SOP 지오메트리를 Geometry ROP 으로 네이티브 포맷에 쓰고, 다시 읽어 맞는지 확인한다.

    `/out` 에 `<오브젝트>_<SOP>_geo` Geometry ROP 을 만들거나(같은 이름이 있으면
    다시 써서) 쿡한다. ROP 은 comment 를 달고 씬에 남는다 — 사람이 나중에 같은
    출력을 버튼으로 다시 돌릴 수 있다.

    지오메트리를 디스크에 쓰는 길은 셋이다. 목적이 다르다.

    | 쓰임 | 툴 |
    |---|---|
    | SOP 체인 안에 File Cache 를 두고 캐시를 다시 읽어 쓴다 | `write_cache` (houdini_mcp_base) |
    | 파일(또는 시퀀스)을 내보내고 다시 읽어 검증한다. 체인은 건드리지 않는다 | `write_geometry` (여기) |
    | DOP 시뮬레이션을 굽는다 | `write_sim_cache` (houdini_mcp_dop) |

    검증: 쓴 파일을 **다시 읽어** 점·프림·어트리뷰트를 대조한다. 프레임마다
    그 프레임의 SOP 결과(`geometryAtFrame`)와 비교하고, 안 맞으면
    verification.mismatches 에 담는다. `.obj` / `.ply` / `.stl` / `.vdb` 는
    왕복하면 수가 달라지는 것이 정상이라 lossy 로 표시하고 델타만 보여 준다.

    `.usd` / `.abc` / `.fbx` / `.gltf` 는 **거부한다.** Geometry ROP 은 그
    확장자를 받고도 내용은 .geo 를 쓰기 때문이다. export_usd / export_alembic /
    export_fbx / export_gltf 로 가야 진짜 파일이 나온다.

    Args:
        path: 내보낼 SOP 노드 경로. 예: /obj/castle/wall_body
        file_path: 저장할 경로. $HIP 같은 Houdini 변수를 써도 된다(원문 그대로
            ROP 에 걸린다). 쓸 수 있는 확장자: .bgeo.sc(권장) / .bgeo / .geo /
            .obj / .ply / .stl / .vdb. frame_range 를 주면 $F4 같은 프레임 토큰이
            있어야 한다. 예: $HIP/geo/wall_body.$F4.bgeo.sc
        comment: 만들 ROP 에 달 코멘트. 씬에 저장되므로 영어로.
            예: "Bake wall geometry for layout, frames 1-24"
        overwrite: 이미 있는 파일을 덮어쓸 때 True. 아니면 하나라도 있으면 거절한다.
        frame_range: [start, end] 또는 [start, end, step]. 생략하면 현재 프레임 하나.
            ROP 의 f1/f2 식($FSTART/$FEND)은 지우고 이 값을 건다.
        verify: False 면 다시 읽지 않는다. 아주 큰 캐시에만 쓴다.
        background: True 면 같은 ROP 을 별도 hython 프로세스에서 굽고 바로 돌아온다.
            긴 시퀀스(수백 프레임)는 메인 스레드 120초 제한에 걸리므로 그때 쓴다.
            씬이 한 번은 저장돼 있어야 한다($HIP 을 정하려고). 저장하지 않은 변경까지
            담은 현재 세션의 사본을 잡 디렉토리에 떠서 그 사본을 굽는다 — 사용자의
            .hip 은 저장하지도 덮어쓰지도 않는다. 완료를 기다리지 않아 검증도 하지
            않는다. job_status 와 probe_file 로 확인한다.
    """
    node = require_sop(path)
    note = rop.require_comment(comment)
    window = rop.parse_range(frame_range)
    rop.guard_foreground(window, background, "write_geometry")

    _reject_delegated(paths.to_path(file_path))
    if window is not None and not paths.has_sequence_token(file_path):
        raise ValueError(
            f"frame_range 를 줬는데 file_path 에 프레임 토큰이 없습니다: {file_path!r}. "
            f"프레임마다 같은 파일을 덮어쓰게 됩니다. $F4 를 넣으세요. "
            f"예: $HIP/geo/wall_body.$F4.bgeo.sc"
        )

    frames = frame_list(window)
    targets = (
        [paths.prepare_output(file_path, overwrite)]
        if frames is None
        else [paths.prepare_output(file_path, overwrite, frame) for frame in frames]
    )
    # 쿡 에러를 ROP 을 돌리기 전에 드러낸다. ROP 에러보다 노드 에러가 읽기 쉽다.
    geo = cooked_geometry(node)

    driver = rop.ensure_rop(rop.out_network(), "geometry", rop.rop_name(node, "geo"), note)
    driver.parm("soppath").set(node.path())
    raw = rop.set_output(driver, "sopoutput", file_path)
    range_info = rop.set_range(driver, window)

    base = {
        "path": node.path(),
        "comment": node.comment(),
        "rop": driver.path(),
        "rop_comment": driver.comment(),
        "output": raw,
        "format": suffix_of(targets[0]),
        "frames": range_info,
    }

    if background:
        job = rop.launch(
            driver, f"{node.path()} 내보내기", window,
            rop.expected_outputs(driver, "sopoutput", window),
        )
        return {**base, "job": job, "verified": False}

    rop.render_foreground(driver, f"{node.path()} 내보내기")

    entries: list[dict[str, Any]] = []
    for index, target in enumerate(targets):
        entry: dict[str, Any] = {"file": target.as_posix(), **paths.file_stat(target)}
        if frames is not None:
            entry["frame"] = frames[index]
        if verify:
            source = geo if frames is None else node.geometryAtFrame(frames[index])
            entry["verification"] = verify_native_file(target, geometry_summary(source))
        entries.append(entry)

    verified = [e for e in entries if e.get("verification", {}).get("verified", True)]
    return {
        **base,
        "expected": {key: geometry_summary(geo)[key] for key in ("points", "prims", "vertices")},
        "frame_count": len(entries),
        "verified_frames": len(verified),
        "all_verified": len(verified) == len(entries),
        "total_bytes": sum(e.get("bytes", 0) for e in entries),
        "files": entries[:MAX_REPORTED_FRAMES],
        "truncated": max(0, len(entries) - MAX_REPORTED_FRAMES),
    }


@tool(affinity="any")
def export_formats() -> dict[str, Any]:
    """어떤 포맷을 어느 툴로 쓰고 읽어야 하는지, 이 설치에서 무엇이 되는지 알려 준다.

    라이선스와 `$HFS/bin` 실측을 섞어 돌려주므로, 내보내기·들이기를 시도하기 전에
    무엇이 가능한지 한 번에 알 수 있다. Apprentice 에서 Alembic ROP 을 돌려
    보고서야 막힌 것을 아는 왕복을 없앤다. `import` 는 들이는 쪽 — 확장자마다
    어느 툴·리더 노드로 들어오는지다.
    """
    name = license_name()
    apprentice = name.startswith("Apprentice")
    blocked = f"{name} 라이선스" if apprentice else None
    return {
        "license": name,
        "native": {
            "tool": "write_geometry",
            "rop": "/out geometry",
            "suffixes": list(NATIVE_FORMATS),
            "available": True,
            "verified_by": "hou.Geometry.loadFromFile 재독",
        },
        "usd": {
            "tool": "export_usd",
            "rop": "/stage usd_rop (SOP 이면 sopimport 를 앞에 둔다)",
            "suffixes": [s for s in USD_SUFFIXES if s != ".usdz"],
            "available": True,
            "note": "Apprentice 는 USD ROP 출력 확장자를 .usdnc 로 바꿉니다." if apprentice else None,
            "verified_by": "pxr.Usd.Stage.Open",
            "usdchecker": paths.hfs_bin("usdchecker") is not None,
        },
        "alembic": {
            "tool": "export_alembic",
            "rop": "/out alembic",
            "suffixes": [".abc"],
            "available": not apprentice,
            "blocked_by": blocked,
            "verified_by": "$HFS/bin/abcinfo",
            "abcinfo": paths.hfs_bin("abcinfo") is not None,
        },
        "fbx": {
            "tool": "export_fbx",
            "rop": "OBJ 는 /out filmboxfbx, SOP 은 그 옆의 rop_fbx",
            "suffixes": [".fbx"],
            "available": not apprentice,
            "blocked_by": blocked,
            "verified_by": "파일 시그니처만 (Houdini 지오메트리 리더가 FBX 를 읽지 못한다)",
        },
        "gltf": {
            "tool": "export_gltf",
            "rop": "/out gltf",
            "suffixes": [".gltf", ".glb"],
            "available": True,
            "verified_by": "glTF JSON 의 메시·POSITION 수",
        },
        "import": {
            "geometry": {
                "tool": "import_geometry",
                "readers": {
                    ".abc": "alembic SOP",
                    ".usd/.usda/.usdc/.usdz": "usdimport SOP",
                    ".gltf/.glb": "gltf SOP (flattened geometry)",
                    "그 밖(.bgeo.sc/.obj/.ply/.stl/.vdb ...)": "file SOP",
                },
            },
            "fbx_scene": {
                "tool": "import_fbx",
                "what": "카메라·라이트·오브젝트 계층을 /obj 서브넷으로 (hou.hipFile.importFBX)",
            },
            "fbx_character": {
                "tool": "import_character (houdini_mcp_rig)",
                "what": "KineFX 스켈레톤·스킨·애니메이션",
            },
            "scene": {"tool": "import_scene", "what": "다른 .hip 의 노드를 합친다"},
            "inspect_first": "probe_file",
        },
        "warning": (
            "hou.Geometry.saveToFile 과 Geometry ROP 은 .usd/.abc/.fbx/.gltf 확장자를 "
            "받고도 내용은 ASCII .geo 를 씁니다. write_geometry 가 그 확장자를 거부하는 "
            "이유입니다. File SOP 과 loadFromFile 은 .fbx 를 읽지 못합니다."
        ),
    }
