"""Pick-from-candidates tool: Houdini node type names cannot be guessed.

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


def _version_key(name: str) -> tuple[Any, ...]:
    """`boolean::2.0` 의 버전 부분을 비교할 수 있는 값으로. 문자열 정렬은 10 을 2 앞에 둔다."""
    version = name.split("::")[-1] if "::" in name else ""
    parts = []
    for chunk in version.split("."):
        parts.append((0, int(chunk)) if chunk.isdigit() else (1, chunk))
    return tuple(parts)


def _resolve(name: str, types: dict[str, Any]) -> str | None:
    """이름을 이 설치본에 있는 타입 이름으로 푼다. 없으면 None.

    모델은 `boolean` 이라고 쓰지만 실제 타입은 `boolean::2.0` 이다. hou.nodeType
    도 이것을 풀어 주지 않는다(실측). 같은 밑이름 중 가장 높은 버전을 고른다.
    """
    if name in types:
        return name
    versioned = [n for n in types if n.split("::")[0] == name]
    if not versioned:
        return None
    return max(versioned, key=_version_key)


def _lookup(category: str, pattern: str | None, names: list[str] | None, limit: int) -> dict[str, Any]:
    """후보를 모은다. 숨김·폐기는 빼고, 잘렸는지도 함께 돌려준다."""
    categories = hou.nodeTypeCategories()
    if category not in categories:
        raise ValueError(
            f"No such category: {category}. "
            f"Available: {', '.join(sorted(CATEGORIES))}"
        )
    types = categories[category].nodeTypes()
    unknown: list[str] = []
    if names:
        # 이름 하나가 틀렸다고 호출 전체를 죽이지 않는다. 버리고 무엇을 버렸는지 알려 준다.
        chosen = []
        for name in names:
            resolved = _resolve(name, types)
            if resolved is None:
                unknown.append(name)
            else:
                chosen.append((resolved, types[resolved]))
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
    return {
        "candidates": found,
        "matched": len(chosen),
        "truncated": max(0, len(chosen) - len(found)),
        "unknown": unknown,
    }


@tool(affinity=AFFINITY_ANY)
def suggest_node_type(
    description: str,
    category: str = "Sop",
    pattern: str | None = None,
    candidates: list[str] | None = None,
    limit: int = MAX_CANDIDATES,
    model: str | None = None,
) -> dict[str, Any]:
    """Describe what you want to do and get the node type that does it, chosen from candidates.

    Candidates are node types that really exist in this installation; names are never
    invented. **Narrow the candidates first**: pass them in `candidates` or filter with
    `pattern`. Material for narrowing comes from `list_node_types`,
    `node_type_info(include_help=...)` or a documentation search. Calling without either
    is rejected as too broad, because an answer missing from the candidates cannot be picked.

    Returns the chosen type, per-type probabilities and a confidence. Low confidence means
    no candidate stands out: change `pattern`, or check the top candidates yourself with
    `node_type_info`.

    Args:
        description: What you want to do, in English,
            e.g. "break a mesh into pieces for a rigid body destruction".
        category: Node category: Sop / Object / Dop / Cop / Lop / Chop / Vop / Driver / Top.
        pattern: Substring that narrows the candidates; kept if it appears in the name or
            label, e.g. "fracture".
        candidates: Candidate type names given directly; pattern is ignored when set,
            e.g. ["scatter", "scatterandalign", "copytopoints"]. For versioned types the
            base name is enough (`boolean` -> `boolean::2.0`). Names missing from this
            installation are dropped and reported in `unknown_candidates`.
        limit: Maximum number of candidates, at most 60.
        model: Model name to use. Default: the SDK default.
    """
    if not description or not description.strip():
        raise ValueError(
            "description is empty. Write what you want to do in one English line, "
            'e.g. "scatter points on a surface"'
        )
    if limit < 2 or limit > MAX_CANDIDATES:
        raise ValueError(f"limit must be between 2 and {MAX_CANDIDATES}: {limit}")

    if not candidates and not pattern:
        raise ValueError(
            "Narrow the candidates: filter with pattern or pass them in candidates. "
            "Without narrowing only the alphabetical head would be considered and the right answer would be missing. "
            'Search with list_node_types first, e.g. pattern="fracture"'
        )

    sdk = ask.require_client()
    lookup_result = run_in_main_thread(_lookup, category, pattern, candidates, limit)
    found = lookup_result["candidates"]
    unknown = lookup_result["unknown"]
    if len(found) < 2:
        gone = f" These names are not in {category}: {', '.join(unknown[:8])}." if unknown else ""
        raise ValueError(
            f"Only {len(found)} candidate(s) (category={category}, pattern={pattern!r}).{gone} "
            f"Widen pattern or pass candidates directly. "
            f"list_node_types shows the real names."
        )
    if lookup_result["truncated"]:
        raise ValueError(
            f"{lookup_result['matched']} candidates exceed the limit of {limit}. Give a narrower "
            f"pattern or candidates. Truncating the list could drop the right answer."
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
        # 이 설치본에 없어 후보에서 빠진 이름들. 모델이 지어낸 이름이 여기 모인다.
        "unknown_candidates": unknown,
        "category": category,
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            "Before using the chosen type, check its parameters and inputs/outputs with node_type_info. "
            "A low covered_probability means the answer may lie outside the candidate list."
        ),
    }
