"""Pick-from-candidates tool: Houdini node type names cannot be guessed.

That "break apart" is `voronoifracture` and "scatter points" is `scatter` cannot be known
from the names alone. This tool **only picks** (the re-ranking pattern of the docs).

Gathering candidates is done by the caller. Give them directly with `candidates` or narrow
with `pattern`. If neither is given it refuses - cutting from the front in alphabetical order
and asking would pick anything with the answer absent from the candidates (measured: for the
query "표면에 점 뿌리기" - "scatter points on the surface" - `add` came out).

The node type list is read from `hou`, so only that piece is handed to the main thread. The
judgement itself is a network round trip, so it is done on a worker thread.
"""

from __future__ import annotations

from typing import Any

import hou

from houdini_mcp import AFFINITY_ANY, run_in_main_thread, tool

from . import ask

MAX_CANDIDATES = 60
"""Number of candidates to put in a Choice. The API accepts up to 255, but more costs more tokens."""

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
    """The version part of `boolean::2.0` as a comparable value. String sorting puts 10 before 2."""
    version = name.split("::")[-1] if "::" in name else ""
    parts = []
    for chunk in version.split("."):
        parts.append((0, int(chunk)) if chunk.isdigit() else (1, chunk))
    return tuple(parts)


def _resolve(name: str, types: dict[str, Any]) -> str | None:
    """Resolve a name to a type name present in this installation. None if absent.

    The model writes `boolean`, but the actual type is `boolean::2.0`. hou.nodeType does not
    resolve this either (measured). Among the same base names, pick the highest version.
    """
    if name in types:
        return name
    versioned = [n for n in types if n.split("::")[0] == name]
    if not versioned:
        return None
    return max(versioned, key=_version_key)


def _lookup(category: str, pattern: str | None, names: list[str] | None, limit: int) -> dict[str, Any]:
    """Gather candidates. Hidden and deprecated ones are dropped, and whether it was truncated is returned too."""
    categories = hou.nodeTypeCategories()
    if category not in categories:
        raise ValueError(
            f"No such category: {category}. "
            f"Available: {', '.join(sorted(CATEGORIES))}"
        )
    types = categories[category].nodeTypes()
    unknown: list[str] = []
    if names:
        # One wrong name does not kill the whole call. Drop it and say what was dropped.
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

    # Put the candidate list in state too. Questions cannot see each other's criteria
    # (parallel, independent evaluation), so for two questions to point at the same list it must be in state.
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
            # A Noul asks only a single yes/no. If bundled as "A or B", it is unclear what a value
            # near 0.5 means (measured: even when the answer was obvious, 0.47 came out).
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
        # Names absent from this installation that were dropped from the candidates. Names the model invented gather here.
        "unknown_candidates": unknown,
        "category": category,
        "model": result["model"],
        "usage": result["usage"],
        "note": (
            "Before using the chosen type, check its parameters and inputs/outputs with node_type_info. "
            "A low covered_probability means the answer may lie outside the candidate list."
        ),
    }
