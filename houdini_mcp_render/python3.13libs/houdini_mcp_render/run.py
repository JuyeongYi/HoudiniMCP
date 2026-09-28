"""렌더를 백그라운드로 거는 툴과 끊는 툴.

**`start_render`** — 씬에 USD Render ROP(`usdrender_rop`, Karma)을 만들거나 다시 쓰고,
범위·출력을 건 뒤 별도 hython 프로세스에서 그 ROP 을 렌더한다. Houdini 는 멈추지
않는다. 파이썬으로 스테이지를 내보내 husk 를 직접 띄우지 않는다 - 디스크로 나가는
결과물은 ROP 으로 만든다(CLAUDE.md). ROP 은 씬에 남으므로 사람이 같은 렌더를 버튼
하나로 다시 돌릴 수 있고, 프레임마다 LOP 을 다시 쿡하므로 SOP Import 같은 애니메이션도
프레임마다 맞게 렌더된다.

진행 상황은 base 의 `job_status` 가 본다. 띄운 직후 잡 파일(`_common.md` 의
백그라운드 잡 규약)을 쓰고, husk 가 `alfprogress` 로 찍는 `ALF_PROGRESS n%` 를
진행률로 읽게 한다. 결과 이미지는 `image_info` / `image_sequence_report` 로 연다.

짧은 확인 렌더를 그 자리에서 끝까지 돌리고 싶으면(블로킹) base 의 `run_rop` 을 쓴다.
ROP 의 `executebackground` 버튼은 쓰지 않는다(`_rop` 모듈의 실측 참고).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import _paths as paths
from . import _rop as rop_util
from ._common import clip, lop_stage
from ._usdrender import expected_product_outputs, render_checks
from .check import _resolve_lop

RENDER_ROP_TYPES = ("usdrender_rop", "usdrender")
"""LOP 네트워크 안의 USD Render ROP 과 /out 의 USD Render ROP."""

USD_SUFFIXES = (".usd", ".usda", ".usdc", ".usdz")


def _safe_name(text: str) -> str:
    """노드 이름으로 쓸 수 있게. Houdini 노드 이름은 영숫자·밑줄만 안전하다."""
    name = re.sub(r"[^A-Za-z0-9_]", "_", text).strip("_") or "usd"
    return name if not name[0].isdigit() else f"n_{name}"


def _open_usd(usd_file: Path):
    """점검용으로 .usd 파일을 읽기 전용으로 연다. 못 열면 None."""
    from pxr import Usd

    try:
        return Usd.Stage.Open(usd_file.as_posix())
    except Exception:  # noqa: BLE001 - 점검을 못 할 뿐 렌더는 husk 가 판단한다
        return None


def _plan_target(target: str) -> tuple[str, Any]:
    """target 이 무엇인지 가린다. 씬은 아직 바꾸지 않는다(점검에 실패하면 흔적이 없게).

    ("usd_file", Path) / ("rop", RopNode) / ("lop", LopNode) 중 하나.
    """
    node = hou.node(target)
    if node is None:
        usd_file = paths.to_path(target)
        if not usd_file.is_file():
            raise ValueError(
                f"노드도 파일도 아닙니다: {target}. LOP 노드 경로(/stage/...), USD Render "
                f"ROP 경로, 또는 있는 .usd 파일 경로를 주세요."
            )
        if usd_file.suffix.lower() not in USD_SUFFIXES:
            raise ValueError(
                f"USD 파일이 아닙니다: {usd_file.as_posix()} (확장자 {usd_file.suffix!r}). "
                f"{'/'.join(USD_SUFFIXES)} 만 렌더할 수 있습니다."
            )
        if hou.node("/stage") is None:
            raise ValueError("/stage 네트워크가 없습니다. USD Render ROP 을 둘 LOP 네트워크가 필요합니다.")
        return "usd_file", usd_file
    if isinstance(node, hou.RopNode):
        if node.type().name() not in RENDER_ROP_TYPES:
            raise ValueError(
                f"{target} 는 {node.type().name()} 입니다. start_render 는 USD Render ROP "
                f"({', '.join(RENDER_ROP_TYPES)})만 돌립니다. 다른 ROP 은 base 의 "
                f"run_rop(path, background=True) 를 쓰세요."
            )
        return "rop", node
    if isinstance(node, hou.LopNode):
        return "lop", node
    raise ValueError(
        f"{target} 는 {node.type().category().name()} 노드({node.type().name()})입니다. "
        f"LOP 노드, USD Render ROP, 또는 .usd 파일 경로를 주세요."
    )


def _validation_stage(kind: str, subject: Any):
    """렌더 전에 점검할 스테이지. ROP 이 파일을 렌더하게 걸려 있으면 그 파일을 연다."""
    if kind == "usd_file":
        return _open_usd(subject)
    if kind == "rop":
        existing = subject.parm("dorenderexisting")
        if existing is not None and existing.eval():
            return _open_usd(paths.to_path(subject.evalParm("renderexisting")))
        try:
            return lop_stage(_resolve_lop(subject.path()))
        except ValueError:
            return None
    return lop_stage(subject)


def _make_rop(kind: str, subject: Any, comment: str, rop_name: str | None) -> hou.RopNode:
    """점검을 통과한 뒤 ROP 을 만들거나 다시 쓰고 대상을 건다."""
    if kind == "rop":
        subject.setComment(comment)
        subject.setGenericFlag(hou.nodeFlag.DisplayComment, True)
        return subject
    if kind == "usd_file":
        # ROP 의 Render Existing File 로 파일을 그대로 husk 에 넘긴다. LOP 으로 올리지
        # 않는 이유(실측): reference LOP 은 내용을 /<파일 이름> 아래로 옮겨 RenderSettings
        # 경로와 기본 설정 메타데이터를 잃고, sublayer LOP 은 Houdini 가 쓴 파일의
        # HoudiniLayerInfo(Placeholder) 때문에 ROP 이 저장할 때 내용을 빼 버려 husk 가
        # "No cameras found" 로 실패한다. Render Existing File 은 둘 다 없다.
        rop = rop_util.ensure_rop(
            hou.node("/stage"), "usdrender_rop",
            rop_name or f"render_usd_{_safe_name(subject.stem)}", comment,
        )
        rop.parm("dorenderexisting").set(1)
        rop.parm("renderexisting").set(paths.to_parm(subject.as_posix()))
        return rop
    rop = rop_util.ensure_rop(
        subject.parent(), "usdrender_rop", rop_name or f"render_{subject.name()}", comment
    )
    rop.parm("loppath").set(subject.path())
    existing = rop.parm("dorenderexisting")
    if existing is not None:
        existing.set(0)  # 전에 .usd 파일 렌더에 쓴 ROP 이면 LOP 쪽으로 되돌린다.
    return rop


def _menu_tokens(parm: hou.Parm) -> list[str]:
    try:
        return [token for token in parm.menuItems() if token and token != "_separator_"]
    except hou.OperationFailed:
        return []


def _apply_overrides(
    rop: hou.RopNode,
    output: str | None,
    resolution: list[int] | None,
    renderer: str | None,
    settings_prim: str | None,
    samples_percent: float | None,
) -> dict[str, Any]:
    """ROP 에 거는 override. 무엇을 걸었는지 돌려준다."""
    applied: dict[str, Any] = {}
    if renderer:
        parm = rop.parm("renderer")
        tokens = _menu_tokens(parm) if parm is not None else []
        if renderer not in tokens:
            raise ValueError(
                f"이 ROP 이 받는 렌더 델리게이트가 아닙니다: {renderer!r}. 받는 값: "
                f"{', '.join(tokens) or '없음'}. list_renderers 로 설치본의 델리게이트를 "
                f"확인하세요."
            )
        parm.set(renderer)
        applied["renderer"] = renderer
    if output:
        paths.require_resolved(output)
        rop.parm("outputimage").set(paths.to_parm(output))
        mkpath = rop.parm("mkpath")
        if mkpath is not None:
            mkpath.set(1)
        applied["outputimage"] = paths.to_parm(output)
    if resolution:
        if len(resolution) != 2 or min(int(v) for v in resolution) <= 0:
            raise ValueError(
                f"resolution 은 [가로, 세로] 형태의 양수 둘이어야 합니다: {resolution}"
            )
        rop.parm("override_res").set("specific")
        rop.parm("res_user1").set(int(resolution[0]))
        rop.parm("res_user2").set(int(resolution[1]))
        applied["resolution"] = [int(resolution[0]), int(resolution[1])]
    if settings_prim:
        rop.parm("rendersettings").set(settings_prim)
        applied["rendersettings"] = settings_prim
    if samples_percent is not None:
        if not 0 < samples_percent <= 100:
            raise ValueError(
                f"samples_percent 는 0 초과 100 이하입니다: {samples_percent}. 절대 샘플 "
                f"수를 바꾸려면 set_render_settings(samples=...) 를 쓰세요."
            )
        rop.parm("karma_percentofsamples").set(float(samples_percent))
        applied["karma_percentofsamples"] = float(samples_percent)
    return applied


@tool()
@undoable("Start render")
def start_render(
    target: str,
    comment: str,
    frame_range: list[float] | None = None,
    output: str | None = None,
    resolution: list[int] | None = None,
    renderer: str | None = None,
    settings_prim: str | None = None,
    samples_percent: float | None = None,
    rop_name: str | None = None,
    skip_validation: bool = False,
) -> dict[str, Any]:
    """USD Render ROP(Karma)을 씬에 두고 별도 hython 에서 렌더한다. Houdini 는 멈추지 않는다.

    target 에 따라 ROP 을 정한다.

    - LOP 노드: 같은 네트워크에 `render_<LOP 이름>` USD Render ROP 을 만들거나 다시
      쓰고 `loppath` 를 그 LOP 에 건다.
    - USD Render ROP: 그 ROP 을 그대로 쓴다.
    - .usd 파일: /stage 에 `render_usd_<파일 이름>` USD Render ROP 을 두고 그 ROP 의
      Render Existing File 로 파일을 렌더한다.

    시작 전에 `validate_render` 와 같은 점검을 돌린다. 카메라가 없거나 출력 경로에 쓸 수
    없으면 렌더를 걸지 않는다(`skip_validation=True` 로 끈다). 씬은 한 번 이상 저장돼
    있어야 한다. 사용자의 .hip 은 덮어쓰지 않고, 현재 상태를 사본으로 내려 그것을 렌더한다.

    돌려주는 `job` 으로 base 의 `job_status(job)` 를 부르면 진행률(ALF_PROGRESS)·로그
    끝부분·기대 출력의 존재를 볼 수 있다. 끝나면 `image_info` / `image_sequence_report`
    로 결과 픽셀을 반드시 확인한다. 중단은 `cancel_render(job)`.
    짧은 확인 렌더를 블로킹으로 끝까지 돌리려면 base 의 `run_rop` 을 쓴다.

    Args:
        target: LOP 노드 경로(/stage/karma_settings), USD Render ROP 경로
            (/stage/render_beauty), 또는 렌더할 .usd/.usda/.usdc/.usdz 파일 경로.
        comment: ROP 에 달 영어 코멘트. 이 렌더가 무엇을
            위한 것인지. 예: "Beauty check render of the castle, 16 spp".
        frame_range: [시작], [시작, 끝] 또는 [시작, 끝, 증가폭]. 생략하면 현재 프레임
            하나만 렌더한다. ROP 의 `$FSTART`/`$FEND` 식은 지우고 이 값을 건다.
            긴 시퀀스 전에 1~2 프레임으로 먼저 시험한다.
        output: 출력 이미지 경로 override(ROP 의 `outputimage`). 원문 그대로 걸린다
            ($HIP, $F4 사용 가능). 생략하면 RenderSettings 의 RenderProduct 경로.
        resolution: [가로, 세로] override(ROP 의 Override Resolution).
        renderer: Hydra 델리게이트 토큰. 예: BRAY_HdKarma, BRAY_HdKarmaXPU. ROP 의 메뉴에
            없는 값은 거절한다. `list_renderers` 로 확인한다.
        settings_prim: 쓸 RenderSettings 프림 경로. 생략하면 스테이지 기본값.
        samples_percent: Karma 샘플 수를 이 퍼센트로 줄인다(0~100]. 확인 렌더용.
        rop_name: 새로 만들 ROP 이름. 역할이 드러나게 짓는다(render_castle_beauty).
            생략하면 render_<LOP 이름> 또는 render_usd_<파일 이름>.
        skip_validation: 렌더 전 점검을 건너뛴다.
    """
    if not comment or not comment.strip():
        raise ValueError(
            "comment 가 비어 있습니다. 이 렌더 ROP 이 왜 있는지 영어로 한 줄 적어 주세요."
        )
    rop_util.require_saved_scene()
    kind, subject = _plan_target(target)
    stage = _validation_stage(kind, subject)

    validation: dict[str, Any] | None = None
    if stage is not None and not skip_validation:
        validation = render_checks(stage, settings_prim)
        errors = list(validation["errors"])
        if output:
            # override 한 출력이 있으면 RenderProduct 경로 문제는 렌더를 막지 않는다.
            errors = [e for e in errors if "출력 경로" not in e and "productName" not in e]
        if errors:
            raise ValueError(
                "렌더를 걸 수 없는 상태입니다:\n- " + "\n- ".join(errors)
                + "\n고친 뒤 다시 부르거나, 그래도 걸어 보려면 skip_validation=True 를 주세요."
            )

    rop = _make_rop(kind, subject, comment.strip(), rop_name)
    applied = _apply_overrides(rop, output, resolution, renderer, settings_prim, samples_percent)
    start, end, step = rop_util.set_range(rop, frame_range)
    frames = rop_util.frames_of(start, end, step)
    expected = rop_util.rop_outputs(rop, frames)
    if not expected and stage is not None:
        expected = expected_product_outputs(stage, settings_prim, frames)

    job = rop_util.launch(rop, start, end, step, expected)
    result: dict[str, Any] = {
        "job": job["job"],
        "rop": rop.path(),
        "rop_type": rop.type().name(),
        "comment": rop.comment(),
        "source": kind,
        "loppath": rop.evalParm("loppath") if kind != "usd_file" else None,
        "usd_file": subject.as_posix() if kind == "usd_file" else None,
        "frame_range": [start, end, step],
        "overrides": applied,
        "expected_outputs": expected,
        "pid": job["pid"],
        "log": job["log"],
        "next": (
            f"job_status('{job['job']}') 로 진행률과 로그를 보세요. 끝나면 image_info 로 "
            f"결과 픽셀을 확인하세요."
        ),
    }
    if not expected:
        result["note"] = (
            "출력 경로를 미리 알 수 없습니다(RenderProduct 의 productName 을 읽지 못했습니다). "
            "output 인자로 경로를 주면 기대 출력을 잡을 수 있습니다."
        )
    if validation and validation["warnings"]:
        result["warnings"] = validation["warnings"]
    return result


@tool()
def cancel_render(job: str) -> dict[str, Any]:
    """start_render 로 띄운 백그라운드 렌더를 끊는다. hython 과 그 아래 husk 까지.

    끊기 전까지 쓴 프레임은 남는다. 끊은 뒤 상태는 base 의 `job_status(job)` 로 본다.

    Args:
        job: start_render 가 돌려준 잡 id. 예: houdini_mcp_render-1a2b3c4d
    """
    record = rop_util.read_job(job)
    if record.get("pack") != rop_util.PACK:
        raise ValueError(
            f"{job} 는 {record.get('pack')} 팩의 잡입니다. cancel_render 는 start_render 가 "
            f"띄운 렌더만 끊습니다."
        )
    pid = int(record["pid"])
    running = rop_util.is_running(job)
    if running is False or "exit_code" in record:
        return {
            "job": job,
            "state": "finished",
            "exit_code": record.get("exit_code"),
            "note": "이미 끝난 잡입니다. 끊을 것이 없습니다.",
        }
    if running is None:
        # 이 Houdini 세션이 띄운 잡이 아니다. pid 는 재사용되므로 남의 프로세스를
        # 끊을 수 있다 - 추측으로 죽이지 않는다.
        raise ValueError(
            f"{job} 는 이 Houdini 세션이 띄운 렌더가 아니라서 안전하게 끊을 수 없습니다"
            f"(pid {pid} 가 이미 다른 프로세스일 수 있습니다). job_status('{job}') 로 "
            f"살아 있는지 확인하고, 살아 있으면 OS 의 작업 관리자에서 pid {pid} 를 끊으세요."
        )
    detail = rop_util.kill_tree(pid)
    rop_util.mark_cancelled(job)
    return {
        "job": job,
        "state": "cancelled",
        "pid": pid,
        "detail": clip(detail, 300),
        "next": f"job_status('{job}') 로 이미 쓴 프레임을 확인하세요.",
    }
