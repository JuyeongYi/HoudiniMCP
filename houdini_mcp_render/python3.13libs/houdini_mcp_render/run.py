"""Start renders in the background with a USD Render ROP (start_render).

**`start_render`** — 씬에 USD Render ROP(`usdrender_rop`, Karma)을 만들거나 다시 쓰고,
범위·출력을 건 뒤 별도 hython 프로세스에서 그 ROP 을 렌더한다. Houdini 는 멈추지
않는다. 파이썬으로 스테이지를 내보내 husk 를 직접 띄우지 않는다 - 디스크로 나가는
결과물은 ROP 으로 만든다(CLAUDE.md). ROP 은 씬에 남으므로 사람이 같은 렌더를 버튼
하나로 다시 돌릴 수 있고, 프레임마다 LOP 을 다시 쿡하므로 SOP Import 같은 애니메이션도
프레임마다 맞게 렌더된다.

시작 전에 `validate_render` 와 같은 점검을 돌려(pre-validation) 카메라·라이트·출력
경로가 없는 채로 비싼 렌더를 거는 것을 막는다(`skip_validation=True` 로 끌 수 있다).
확인 렌더는 `samples_percent` 로 Karma 샘플 수를 줄여 빨리 돌리고, `target` 에는 LOP
뿐 아니라 이미 있는 `.usd`/`.usda`/`.usdc`/`.usdz` 파일 경로를 바로 줄 수도 있다(그
파일을 ROP 의 Render Existing File 로 그대로 렌더한다 - LOP 으로 올리지 않는다).

진행 상황은 base 의 `job_status` 가 본다. 띄운 직후 잡 파일(`_common.md` 의
백그라운드 잡 규약)을 pid·pack·kind 까지 채워 쓰고, husk 가 `alfprogress` 로 찍는
`ALF_PROGRESS n%` 를 진행률로 읽게 한다. **중단은 base 의 `cancel_job(job)`** 이 한다 -
render 자체 `cancel_render` 는 감사(D6) 이후 없앴다. render 는 잡 파일에 필요한 필드를
남기는 것까지만 맡는다.

짧은 확인 렌더를 그 자리에서 끝까지 돌리고 싶으면(블로킹, 진행률을 볼 필요가 없을
때) base 의 `run_rop` 을 쓴다. `start_render` 는 항상 백그라운드다. ROP 의
`executebackground` 버튼은 쓰지 않는다(`_rop` 모듈의 실측 참고).
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import hou

from houdini_mcp import tool, undoable

from . import _paths as paths
from . import _rop as rop_util
from ._common import lop_stage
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
                f"Neither a node nor a file: {target}. Pass a LOP node path (/stage/...), "
                f"a USD Render ROP path, or the path of an existing .usd file."
            )
        if usd_file.suffix.lower() not in USD_SUFFIXES:
            raise ValueError(
                f"Not a USD file: {usd_file.as_posix()} (extension {usd_file.suffix!r}). "
                f"Only {'/'.join(USD_SUFFIXES)} can be rendered."
            )
        if hou.node("/stage") is None:
            raise ValueError("There is no /stage network. A LOP network is needed to hold the USD Render ROP.")
        return "usd_file", usd_file
    if isinstance(node, hou.RopNode):
        if node.type().name() not in RENDER_ROP_TYPES:
            raise ValueError(
                f"{target} is a {node.type().name()}. start_render only runs USD Render "
                f"ROPs ({', '.join(RENDER_ROP_TYPES)}). For other ROPs use base "
                f"run_rop(path, background=True)."
            )
        return "rop", node
    if isinstance(node, hou.LopNode):
        return "lop", node
    raise ValueError(
        f"{target} is a {node.type().category().name()} node ({node.type().name()}). "
        f"Pass a LOP node, a USD Render ROP, or a .usd file path."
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
                f"Not a render delegate this ROP accepts: {renderer!r}. Accepted values: "
                f"{', '.join(tokens) or 'none'}. Check the installed delegates with "
                f"list_renderers."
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
                f"resolution must be two positive numbers as [width, height]: {resolution}"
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
                f"samples_percent must be greater than 0 and at most 100: {samples_percent}. "
                f"To change the absolute sample count use set_render_settings(samples=...)."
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
    """Put a USD Render ROP (Karma) in the scene and render it in a separate hython; Houdini does not block.

    The ROP is chosen by target:

    - LOP node: creates or reuses a `render_<LOP name>` USD Render ROP in the same
      network and points its `loppath` at that LOP.
    - USD Render ROP: that ROP is used as is.
    - .usd file: puts a `render_usd_<file name>` USD Render ROP in /stage and
      renders the file through the ROP's Render Existing File.

    Runs the same check as `validate_render` first, and does not start the render
    if there is no camera or the output path is not writable (turn off with
    `skip_validation=True`). The scene must have been saved at least once. The
    user's .hip is not overwritten; the current state is saved as a copy and that
    is rendered.

    Call base `job_status(job)` with the returned `job` to see progress
    (ALF_PROGRESS), the log tail and whether the expected outputs exist. When it
    finishes, always verify the result pixels with `image_info` /
    `image_sequence_report`. To stop, use base `cancel_job(job)` (render only
    records pid, pack and kind in the job file). To run a short check render to
    completion in blocking mode, use base `run_rop`.

    Args:
        target: LOP node path (/stage/karma_settings), USD Render ROP path
            (/stage/render_beauty), or the path of a .usd/.usda/.usdc/.usdz file
            to render.
        comment: English comment for the ROP, saying what this render is for.
            e.g. "Beauty check render of the castle, 16 spp".
        frame_range: [start], [start, end] or [start, end, step]. If omitted, only
            the current frame is rendered. Any `$FSTART`/`$FEND` expressions on the
            ROP are cleared and this value is set. Try 1-2 frames before a long
            sequence.
        output: Output image path override (`outputimage` on the ROP). Set as
            written ($HIP, $F4 allowed). If omitted, the RenderProduct path of
            RenderSettings is used.
        resolution: [width, height] override (Override Resolution on the ROP).
        renderer: Hydra delegate token, e.g. BRAY_HdKarma, BRAY_HdKarmaXPU. Values
            not in the ROP's menu are rejected. Check with `list_renderers`.
        settings_prim: RenderSettings prim path to use. Defaults to the stage default.
        samples_percent: Reduce the Karma sample count to this percentage, in
            (0, 100]. For check renders.
        rop_name: Name for a newly created ROP, showing its role
            (render_castle_beauty). Defaults to render_<LOP name> or
            render_usd_<file name>.
        skip_validation: Skip the pre-render check.
    """
    if not comment or not comment.strip():
        raise ValueError(
            "comment is empty. Write one line in English saying why this render ROP exists."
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
            errors = [e for e in errors if "output path" not in e.lower() and "productName" not in e]
        if errors:
            raise ValueError(
                "The render cannot be started:\n- " + "\n- ".join(errors)
                + "\nFix these and call again, or pass skip_validation=True to try anyway."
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
            f"See progress and log with job_status('{job['job']}'). When it finishes, "
            f"verify the result pixels with image_info."
        ),
    }
    if not expected:
        result["note"] = (
            "The output path is not known in advance (could not read productName of the "
            "RenderProduct). Pass the path with the output argument to track expected outputs."
        )
    if validation and validation["warnings"]:
        result["warnings"] = validation["warnings"]
    return result
