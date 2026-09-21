"""후보 중에서 고르는 툴 - Houdini 노드 타입 이름은 짐작으로 못 맞힌다.

"부수기"가 `voronoifracture` 이고 "점 흩뿌리기"가 `scatter` 라는 것은 이름만
보고는 알 수 없다. 이 툴은 **고르기만** 한다(문서의 re-ranking 패턴).

후보를 모으는 일은 부르는 쪽이 한다. `candidates` 로 직접 주거나 `pattern` 으로
좁힌다. 둘 다 없으면 거절한다 - 알파벳 순으로 앞에서 잘라 물어보면 답이 후보에
없는 채로 아무거나 고르게 된다(실측: "표면에 점 뿌리기"에 `add` 가 나왔다).

노드 타입 목록은 `hou` 에서 읽으므로 그 조각만 메인 스레드로 넘긴다. 판정
자체는 네트워크 왕복이라 워커 스레드에서 한다.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import AFFINITY_ANY, run_in_main_thread, tool

from . import ask

MAX_CANDIDATES = 60
"""Choice 에 담을 후보 수. API 는 255개까지 받지만, 늘릴수록 토큰이 든다."""

CATEGORIES = {
    "Sop": "SOP - geometry",
    "Object": "OBJ - objects",
    "Dop": "DOP - simulation",
    "Cop": "COP - images",
    "Lop": "LOP - USD stage",
    "Chop": "CHOP - channels",
    "Vop": "VOP - shading/vex networks",
    "Driver": "ROP - output",
    "Top": "TOP - PDG",
}


def _lookup(category: str, pattern: str | None, names: list[str] | None, limit: int) -> dict[str, Any]:
    """후보를 모은다. 숨김·폐기는 빼고, 잘렸는지도 함께 돌려준다."""
    categories = hou.nodeTypeCategories()
    if category not in categories:
        raise ValueError(
            f"그런 카테고리가 없습니다: {category}. "
            f"쓸 수 있는 것: {', '.join(sorted(CATEGORIES))}"
        )
    types = categories[category].nodeTypes()
    if names:
        missing = [name for name in names if name not in types]
        if missing:
            raise ValueError(
                f"{category} 에 없는 타입입니다: {', '.join(missing[:8])}. "
                f"list_node_types 로 실제 이름을 확인하세요."
            )
        chosen = [(name, types[name]) for name in names]
    else:
        chosen = [
            (name, node_type)
            for name, node_type in sorted(types.items())
            if not node_type.hidden() and not node_type.deprecated()
            and (not pattern or pattern.lower() in f"{name} {node_type.description() or name}".lower())
        ]
    found = [
        {"name": name, "label": node_type.description() or name} for name, node_type in chosen[:limit]
    ]
    return {"candidates": found, "matched": len(chosen), "truncated": max(0, len(chosen) - len(found))}


@tool(affinity=AFFINITY_ANY)
def suggest_node_type(
    description: str,
    category: str = "Sop",
    pattern: str | None = None,
    candidates: list[str] | None = None,
    limit: int = MAX_CANDIDATES,
    model: str | None = None,
) -> dict[str, Any]:
    """하려는 일을 적으면 그 일을 하는 노드 타입을 후보 중에서 골라 준다.

    후보는 이 설치본에 실제로 있는 노드 타입이다. 없는 이름을 지어내지 않는다.
    **후보를 먼저 좁혀야 한다.** `candidates` 로 직접 주거나 `pattern` 으로 거른다.
    좁히는 재료는 `list_node_types`, `node_type_help`, 또는 문서 검색에서 얻는다.
    그냥 부르면 후보가 너무 많다고 거절한다 - 답이 후보에 없으면 고를 수 없다.

    돌려주는 것은 고른 타입, 타입별 확률, 신뢰도다. 신뢰도가 낮으면 후보 중에
    뚜렷한 답이 없다는 뜻이므로 `pattern` 을 바꾸거나 상위 후보를
    `node_type_info` 로 직접 확인한다.

    Args:
        description: 하려는 일. 영어로 쓴다.
            예: "break a mesh into pieces for a rigid body destruction"
        category: 노드 카테고리. Sop / Object / Dop / Cop / Lop / Chop / Vop / Driver / Top.
        pattern: 후보를 좁히는 문자열. 이름이나 라벨에 들어 있으면 남는다. 예: "fracture"
        candidates: 후보 타입 이름들을 직접 준다. 주면 pattern 은 무시한다.
            예: ["scatter", "scatterandalign", "copytopoints"]
        limit: 후보 수 상한. 최대 60.
        model: 쓸 모델 이름. 생략하면 SDK 기본값.
    """
    if not description or not description.strip():
        raise ValueError(
            "description 이 비어 있습니다. 하려는 일을 영어로 한 줄 적어 주세요. "
            '예: "scatter points on a surface"'
        )
    if limit < 2 or limit > MAX_CANDIDATES:
        raise ValueError(f"limit 은 2~{MAX_CANDIDATES} 이어야 합니다: {limit}")

    if not candidates and not pattern:
        raise ValueError(
            "후보를 좁혀 주세요. pattern 으로 거르거나 candidates 로 직접 주면 됩니다. "
            "좁히지 않으면 알파벳 순 앞부분만 후보가 되어, 정답이 빠진 채로 고르게 됩니다. "
            'list_node_types 로 먼저 찾아보세요. 예: pattern="fracture"'
        )

    sdk = ask.require_client()
    lookup_result = run_in_main_thread(_lookup, category, pattern, candidates, limit)
    found = lookup_result["candidates"]
    if len(found) < 2:
        raise ValueError(
            f"후보가 {len(found)}개뿐입니다(category={category}, pattern={pattern!r}). "
            f"pattern 을 넓히거나 candidates 로 직접 주세요."
        )
    if lookup_result["truncated"]:
        raise ValueError(
            f"후보가 {lookup_result['matched']}개라 {limit}개를 넘습니다. 더 좁은 pattern 이나 "
            f"candidates 를 주세요. 잘라서 물어보면 정답이 빠질 수 있습니다."
        )

    # 후보 목록을 state 에도 넣는다. 질문끼리는 서로의 criteria 를 볼 수 없으므로
    # (병렬·독립 평가), 두 질문이 같은 목록을 가리키려면 state 에 있어야 한다.
    state = {
        "goal": description.strip(),
        "context": f"Houdini {hou.applicationVersionString()}, {CATEGORIES.get(category, category)}",
        "candidate_node_types": found,
    }
    questions = {
        "pick": sdk.Choice(
            instructions=(
                "Pick the node type that performs `goal`. Each option is a node type available in "
                "this Houdini installation; the description is its interface label."
            ),
            criteria={entry["name"]: entry["label"] for entry in found},
        ),
        "covered": sdk.Noul(
            # Noul 은 예/아니오 하나만 묻는다. "A 냐 B 냐" 로 묶으면 0.5 부근이
            # 무슨 뜻인지 알 수 없다(실측: 답이 뻔한 경우에도 0.47 이 나왔다).
            instructions=(
                "Does at least one entry in `candidate_node_types` perform `goal` on its own, "
                "without needing a different node or a combination of nodes?"
            ),
        ),
    }
    result = ask.ask(state, questions, model=model)
    pick = result["answers"].get("pick", {})
    probabilities = pick.get("probabilities") or {}
    ranked = sorted(probabilities.items(), key=lambda item: item[1], reverse=True)[:5]
    confidence = pick.get("confidence")
    return {
        "node_type": pick.get("choice"),
        "confidence": confidence,
        "action": ask.action_for(confidence),
        "top": [{"name": name, "probability": round(float(value), 4)} for name, value in ranked],
        "covered_probability": result["answers"].get("covered", {}).get("noul"),
        "candidates_considered": len(found),
        "candidates": [entry["name"] for entry in found],
        "category": category,
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            "고른 타입을 쓰기 전에 node_type_info 로 파라미터와 입출력을 확인하세요. "
            "covered_probability 가 낮으면 후보 목록 밖에 답이 있을 수 있습니다."
        ),
    }
