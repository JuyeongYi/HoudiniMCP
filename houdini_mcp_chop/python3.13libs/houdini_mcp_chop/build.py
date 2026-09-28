"""CHOP 뒤에 필터를 건다.

CHOP 네트워크(chopnet)나 CHOP 노드를 만드는 것은 `houdini_mcp_base` 의
`create_node` 몫이다(`create_node(node_type="chopnet")`, CHOP 노드는
`report=True` 로 채널 요약까지 받는다) — 이 팩은 그 위에 필터만 얹는다.

필터를 걸고 끝내지 않는다. 반드시 쿡해서 채널 요약을 돌려주고, **전후
표준편차를 나란히** 준다. 모델이 "lag 가 실제로 먹었나"를 다시 묻지 않아도
되게 하기 위해서다.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from typing import Any


from houdini_mcp import tool, undoable

from . import _common as c

# 필터 이름 -> (노드 타입, 강도 파라미터 이름들). 강도 하나로 조절할 수 있게
# 묶어 두고, 세부는 parms 로 덮어쓴다. Houdini 22.0 에서 실측한 파라미터 이름이다.
FILTERS: dict[str, dict[str, Any]] = {
    "lag": {
        "type": "lag",
        "strength": ("lag1", "lag2"),
        "doc": "값이 목표를 뒤따라오게 한다. strength 는 초 단위 지연이다.",
    },
    "smooth": {
        "type": "filter",
        "strength": ("width",),
        "doc": "이동 평균으로 고른다. strength 는 창 너비(프레임)다.",
    },
    "limit": {
        "type": "limit",
        "strength": (),
        "doc": "값을 min/max 로 자르거나 양자화한다. parms 로 min/max 를 준다.",
    },
    "shift": {
        "type": "shift",
        "strength": ("scroll",),
        "doc": "채널을 시간축으로 민다. strength 는 미는 양이다.",
    },
    "resample": {
        "type": "resample",
        "strength": ("rate",),
        "doc": "샘플레이트를 바꾼다. strength 는 새 rate 다.",
    },
    "spring": {
        "type": "spring",
        "strength": ("springk",),
        "doc": "스프링으로 뒤따라오며 오버슈트한다. strength 는 스프링 상수다.",
    },
    "jiggle": {
        "type": "jiggle",
        "strength": ("stiff",),
        "doc": "2차 진동을 더한다. strength 는 강성이다.",
    },
}
FILTER_NAMES = tuple(FILTERS)


@tool()
@undoable("Apply CHOP filter")
def apply_chop_filter(
    path: str,
    filter: str,
    comment: str,
    name: str | None = None,
    strength: float | None = None,
    parms: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """CHOP 뒤에 필터를 달고 **전후 통계를 비교해서** 돌려준다.

    lag / smooth / limit / shift / resample / spring / jiggle 을 받는다.
    `smooth` 는 Filter CHOP 이다 — Houdini 에 smooth CHOP 은 없다.

    `strength` 는 필터마다 다른 파라미터로 간다(단위도 다르다).

        lag        lag1, lag2 (초 단위 지연)
        smooth     width (창 너비, 프레임)
        limit      없음 — parms 로 min/max 를 직접 준다
        shift      scroll (미는 양, 프레임)
        resample   rate (새 샘플레이트)
        spring     springk (스프링 상수)
        jiggle     stiff (강성)

    정확한 파라미터 이름이 더 필요하면 `node_type_info("Chop", <타입>)` 로
    확인한다. 돌려주는 `settings` 가 실제로 건 파라미터 이름과 값이고,
    `comparison` 을 보면 필터가 실제로 무엇을 했는지 알 수 있다. 고르게 하는
    필터는 std 가 줄고, 미는 필터는 std 가 그대로면서 첫 값이 바뀐다.

    Args:
        path: 필터를 걸 CHOP 경로.
        filter: lag, smooth, limit, shift, resample, spring, jiggle 중 하나.
        comment: 왜 이 필터를 거는지. 영어로 적는다.
        name: 노드 이름. 생략하면 Houdini 가 정한다.
        strength: 필터의 주 파라미터. 생략하면 노드 기본값. 어느 파라미터로
            가는지는 위 표를 본다. limit 처럼 strength 가 없는 필터에 주면
            에러가 난다 — parms 를 대신 쓴다.
        parms: 세부 파라미터를 직접 덮어쓴다. 예: {"min": 0, "max": 1}
    """
    if filter not in FILTERS:
        lines = "\n".join(
            f"  {key}: {spec['doc']}" for key, spec in FILTERS.items()
        )
        raise ValueError(
            f"filter 는 {', '.join(FILTER_NAMES)} 중 하나여야 합니다: {filter!r}\n{lines}"
        )

    source = c.require_chop(path)
    before = {
        track.name(): c.channel_brief(source, track)
        for track in c.cooked_tracks(source)
    }

    spec = FILTERS[filter]
    settings: dict[str, Any] = {}
    if strength is not None:
        if not spec["strength"]:
            raise ValueError(
                f"{filter} 필터에는 strength 가 없습니다. "
                f"parms 로 직접 주세요. {spec['doc']}"
            )
        settings.update({key: strength for key in spec["strength"]})
    if parms:
        settings.update(parms)

    node = c.build(source.parent(), spec["type"], comment, name, settings, [source])
    report = c.node_report(node)

    comparison = []
    for channel in report["channels"]:
        previous = before.get(channel["name"])
        if previous is None or previous.get("std") is None:
            continue
        comparison.append(
            {
                "name": channel["name"],
                "std_before": previous["std"],
                "std_after": channel["std"],
                "std_delta": (channel["std"] or 0.0) - previous["std"],
                "range_before": [previous["min"], previous["max"]],
                "range_after": [channel["min"], channel["max"]],
                "first_before": previous["first"],
                "first_after": channel["first"],
            }
        )
    report["filter"] = filter
    report["source"] = source.path()
    report["settings"] = settings
    report["comparison"] = comparison
    return report
