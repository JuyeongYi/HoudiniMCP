"""레시피 표 — DOP 오브젝트 타입마다 어떤 솔버가 붙고, 소스를 어떻게 받고, 결과를
어떻게 되읽는지. 툴은 없다(조회 툴은 setup 의 `dop_recipes`).

두 층이다.

1. **솔버 짝짓기** — SideFX 의 `doptoolutils.theDopObjectTypeDict` 에서 가져오고,
   거기에 없거나 틀린 타입만 우리 표로 덮는다. doptoolutils 가 깨져도 우리 표만으로
   동작한다.
2. **소스·되읽기** — doptoolutils 에는 없는 정보다. 우리가 실측으로 채운다.

실측(Houdini 22.0.368):

- doptoolutils 의 `flipfluidobject` 는 **이 설치본에 없는 DOP 타입**이다. FLIP 은
  `flipobject` + `flipsolver::2.0` 이다. `clothsolver` 도 이름 그대로는 없고
  `clothsolver::2.0` 으로 풀린다. 그래서 표에 `exists` 열을 두고 설치본에서 확인한다.
- 스모크 컨테이너(`smokeobject`)는 `geometry()` 가 None 이다. DOP Import 의 fetch
  로는 아무것도 못 읽는다. 필드는 `dopimportfield` 로 읽는다(defobj=오브젝트 이름).
- FLIP 오브젝트는 파티클 지오메트리를 가진다 - fetch 로 읽힌다.
- Vellum Object 는 `soppath` 가 없다. `displaysoppath`(Initial Geometry)와
  `constraintsoppath`(Initial Constraints) 두 경로를 받는다. 이것만으로 천이 돈다.
- 소스 노드와 솔버 입력:
    Volume Source(`volumesource`) → pyrosolver::2.0 / smokesolver::2.0 의
    "Sourcing (post-solve)"(4), pyrosolver_sparse 의 "Sourcing"(2),
    flipsolver::2.0 의 "Sourcing (post-solve)"(3).
    POP Source(`popsource::2.0`, 입력 없음) → popsolver::2.0 의 "Sources (post-solve)"(2).
    Vellum Source(`vellumsource`, 입력 없음) → vellumsolver 의 "Post-Solve"(2).
  입력 번호는 버전마다 바뀔 수 있어 **라벨로 찾는다**.
- POP 힘은 솔버 입력에 문다: popsolver 는 소스 뒤에 체인으로, vellumsolver 는
  "Particle Forces"(1), flipsolver 는 "Particle Velocity"(1). DOP 힘(gravity 등)은
  솔버 뒤 출력 체인에 둔다.
"""

from __future__ import annotations

from typing import Any

import hou

# 솔버·합침·역할만 덮는 표. (솔버 타입, 여러 오브젝트를 한 솔버로 합치는가, 역할).
_EXTRA_RECIPES: dict[str, tuple[str, bool, str]] = {
    "popobject": ("popsolver::2.0", True, "Particle system"),
    "vellumobject": ("vellumsolver", True, "Vellum cloth / hair / softbody"),
    "mpmobject": ("mpmsolver", True, "MPM continuum material"),
    # 파이로는 스모크의 상위 집합이다. 스모크만 원하면 solver_type 으로 smokesolver 를 준다.
    "smokeobject": ("pyrosolver::2.0", False, "Dense smoke / pyro container"),
    "smokeobject_sparse": ("pyrosolver_sparse", False, "Sparse pyro container (auto-resizes)"),
    "flipobject": ("flipsolver::2.0", False, "FLIP liquid"),
    "filamentobject": ("filamentsolver", True, "Vortex filament"),
    "rippleobject": ("ripplesolver", True, "Surface ripple"),
    "crowdobject": ("crowdsolver::3.0", True, "Crowd agents"),
}

_ROLES: dict[str, str] = {
    "rbdobject": "Rigid body from geometry",
    "rbdfracturedobject": "Fractured rigid body",
    "rbdglueobject": "Glued fractured rigid body",
    "rbdpackedobject": "Packed rigid bodies (one object per packed prim)",
    "rbdpointobject": "Rigid bodies instanced onto points",
    "staticobject": "Passive collider",
    "terrainobject": "Passive heightfield collider",
    "clothobject": "Cloth",
    "clothobject::2.0": "Cloth",
    "wireobject": "Wire / hair strands",
    "femsolidobject": "FEM solid",
    "femhybridobject": "FEM hybrid solid",
    "solidobject": "FEM solid",
    "sandobject": "Granular sand",
    "fluidobject": "Dense fluid container",
    "flipfluidobject": "FLIP liquid (shelf name - use flipobject)",
    "particlefluidobject": "SPH particle fluid",
}

# 같은 오브젝트에 붙어도 되는 다른 솔버. 솔버 짝 진단이 이것까지 허용한다.
_ALT_SOLVERS: dict[str, tuple[str, ...]] = {
    "smokeobject": ("smokesolver", "pyrosolver"),
    "smokeobject_sparse": ("smokesolver_sparse", "pyrosolver_sparse"),
    "rbdobject": ("bulletrbdsolver", "rbdsolver"),
    "rbdpackedobject": ("bulletrbdsolver",),
    "rbdfracturedobject": ("bulletrbdsolver", "rbdsolver"),
    "rbdglueobject": ("bulletrbdsolver", "rbdsolver"),
    "rbdpointobject": ("bulletrbdsolver", "rbdsolver"),
}

# 솔버 짝을 반드시 지켜야 하는 오브젝트 타입. 다른 솔버에 물리면 아무것도 안 풀린다.
PAIR_CHECKED = ("smokeobject", "smokeobject_sparse", "flipobject", "vellumobject", "popobject")

# 소스 SOP 경로를 받는 오브젝트 파라미터. 없으면 soppath 가 있을 때 soppath.
_SOURCE_PARMS: dict[str, tuple[str, ...]] = {
    "vellumobject": ("displaysoppath",),
    "popobject": (),
    "smokeobject": (),
    "smokeobject_sparse": (),
    "fluidobject": (),
}

# 결과를 SOP 으로 되읽는 방식. fetch = DOP Import(fetch), fields = DOP Import Fields.
_READBACK: dict[str, str] = {
    "smokeobject": "fields",
    "smokeobject_sparse": "fields",
    "fluidobject": "fields",
    "staticobject": "none",
    "terrainobject": "none",
}

# 오브젝트 타입 -> add_sim_source 가 만드는 소스 종류.
SOURCE_KINDS: dict[str, str] = {
    "smokeobject": "volume",
    "smokeobject_sparse": "volume",
    "flipobject": "flip",
    "popobject": "pop",
    "vellumobject": "vellum",
}

# 소스 종류 -> (DOP 노드 타입, 솔버 입력 라벨에 들어 있는 말).
SOURCE_NODES: dict[str, tuple[str, str]] = {
    "volume": ("volumesource", "Sourc"),
    "flip": ("volumesource", "Sourc"),
    "pop": ("popsource::2.0", "Sources"),
    "vellum": ("vellumsource", "Post-Solve"),
}

# 솔버(버전 접미사 뺀 이름) -> POP/가스 힘을 무는 입력 라벨. 없는 솔버는 출력 체인만.
FORCE_INPUTS: dict[str, str] = {
    "popsolver": "Sources",
    "vellumsolver": "Particle Forces",
    "flipsolver": "Particle Velocity",
    "pyrosolver": "Velocity Update",
    "smokesolver": "Velocity Update",
    "pyrosolver_sparse": "Forces",
    "smokesolver_sparse": "Forces",
}

# 볼륨 소스의 기본 매핑(SOP 볼륨 이름 -> DOP 필드)과 필드별 기본 연산.
VOLUME_FIELD_DEFAULTS: dict[str, str] = {
    "density": "density",
    "temperature": "temperature",
    "flame": "flame",
    "fuel": "fuel",
    "burn": "burn",
    "heat": "heat",
    "divergence": "divergence",
    "Cd": "Cd",
    "v": "vel",
    "vel": "vel",
}
FLIP_FIELD_DEFAULTS: dict[str, str] = {"surface": "surface", "v": "vel", "vel": "vel"}
VECTOR_FIELDS = frozenset({"vel", "Cd", "collisionvel"})
DEFAULT_OPS: dict[str, dict[str, str]] = {
    # Volume Source 의 Source Smoke 프리셋과 같다: 전부 add.
    "volume": {},
    # Source FLIP 프리셋: surface 는 min(SDF 합집합). 속도는 surface 안쪽만 copy.
    "flip": {"surface": "min", "vel": "copy"},
}
VOLUME_OPS = ("copy", "add", "sub", "mul", "div", "max", "min", "average", "guide", "blend", "none")


def base_name(type_name: str) -> str:
    """버전 접미사(::2.0)를 뗀 타입 이름."""
    return type_name.split("::", 1)[0]


def dop_type_exists(type_name: str) -> bool:
    """이 설치본에 그 DOP 타입이 있는가. 버전 없는 이름은 최신 버전으로 풀린다."""
    types = hou.dopNodeTypeCategory().nodeTypes()
    if type_name in types:
        return True
    return any(name.startswith(f"{type_name}::") for name in types)


def _row(name: str, solver: str, merge: bool, role: str, origin: str) -> dict[str, Any]:
    alt = _ALT_SOLVERS.get(name, ())
    source_parms = _SOURCE_PARMS.get(name)
    kind = SOURCE_KINDS.get(name)
    return {
        "solver": solver,
        "alt_solvers": list(alt),
        "merge_objects": merge,
        "role": role,
        "source_parms": list(source_parms) if source_parms is not None else ["soppath"],
        "extra_source_parms": ["constraintsoppath"] if name == "vellumobject" else [],
        "readback": _READBACK.get(name, "fetch"),
        "sim_source": (
            {"kind": kind, "node_type": SOURCE_NODES[kind][0], "solver_input": SOURCE_NODES[kind][1]}
            if kind
            else None
        ),
        "force_input": FORCE_INPUTS.get(base_name(solver)),
        "origin": origin,
    }


def recipes() -> dict[str, dict[str, Any]]:
    """오브젝트 타입 -> 레시피 행. doptoolutils 를 먼저 읽고 우리 표로 덮는다."""
    table: dict[str, dict[str, Any]] = {}
    try:
        import doptoolutils

        for name, info in doptoolutils.theDopObjectTypeDict.items():
            table[name] = _row(
                name, info.solvertype, bool(info.mergeobjects),
                _ROLES.get(name, "DOP object"), "doptoolutils",
            )
    except Exception:
        # doptoolutils 없이도 팩은 동작해야 한다. 아래 표로 간다.
        pass
    for name, (solver, merge, role) in _EXTRA_RECIPES.items():
        table[name] = _row(name, solver, merge, role, "houdini_mcp_dop")
    return table


def compatible_solvers(object_type: str) -> set[str]:
    """이 오브젝트 타입에 물려도 되는 솔버(버전 뺀 이름)."""
    row = recipes().get(object_type)
    if row is None:
        return set()
    return {base_name(row["solver"]), *(base_name(s) for s in row["alt_solvers"])}


def solver_order() -> list[str]:
    """솔버 머지 순서. 정적 -> 강체 -> 천 -> 파티클 -> 유체 순이다."""
    try:
        import doptoolutils

        return list(doptoolutils.theSolverOrder)
    except Exception:
        return [
            "staticsolver", "rigidbodysolver", "rbdsolver", "clothsolver", "femsolver",
            "wiresolver", "popsolver", "sandsolver", "particlefluidsolver", "flipsolver",
            "fluidsolver", "pyrosolver", "smokesolver",
        ]


def solver_rank(type_name: str) -> int:
    """솔버 타입의 머지 순위. 모르는 솔버는 맨 뒤로."""
    base = base_name(type_name)
    order = solver_order()
    for index, name in enumerate(order):
        if base == name or base.startswith(name):
            return index
    return len(order)


def input_by_label(node: hou.Node, needle: str) -> int | None:
    """입력 라벨에 needle 이 들어 있는 첫 입력 번호. 번호는 버전마다 바뀔 수 있다."""
    for index, label in enumerate(node.inputLabels()):
        if needle.lower() in label.lower():
            return index
    return None
