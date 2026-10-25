"""Recipe tables - for each DOP object type, which solver attaches, how it takes sources, and how the
result is read back. There are no tools (the lookup tool is `dop_recipes` in setup).

There are two layers.

1. **Solver pairing** - taken from SideFX's `doptoolutils.theDopObjectTypeDict`,
   overriding with our table only the types that are missing there or wrong. It works
   from our table alone even if doptoolutils breaks.
2. **Sources and readback** - information doptoolutils does not have. We fill it in by measurement.

Measured (Houdini 22.0.368):

- doptoolutils' `flipfluidobject` is a **DOP type that does not exist in this install**. FLIP is
  `flipobject` + `flipsolver::2.0`. `clothsolver` also does not exist under that exact name and
  resolves to `clothsolver::2.0`. So the table has an `exists` column, checked against the install.
- A smoke container (`smokeobject`) has `geometry()` None. DOP Import's fetch cannot read
  anything from it. Fields are read with `dopimportfield` (defobj=object name).
- A FLIP object has particle geometry - it is read by fetch.
- A Vellum Object has no `soppath`. It takes two paths, `displaysoppath` (Initial Geometry) and
  `constraintsoppath` (Initial Constraints). That alone is enough for cloth to run.
- Source nodes and solver inputs:
    Volume Source (`volumesource`) -> "Sourcing (post-solve)" (4) of pyrosolver::2.0 / smokesolver::2.0,
    "Sourcing" (2) of pyrosolver_sparse,
    "Sourcing (post-solve)" (3) of flipsolver::2.0.
    POP Source (`popsource::2.0`, no inputs) -> "Sources (post-solve)" (2) of popsolver::2.0.
    Vellum Source (`vellumsource`, no inputs) -> "Post-Solve" (2) of vellumsolver.
  Input numbers can change between versions, so **find them by label**.
- POP forces plug into a solver input: for popsolver, chained after the source; for vellumsolver,
  "Particle Forces" (1); for flipsolver, "Particle Velocity" (1). DOP forces (gravity etc.) go
  in the output chain after the solver.
"""

from __future__ import annotations

from typing import Any

import hou

# Table that overrides only solver, merging and role. (solver type, whether several objects merge into one solver, role).
_EXTRA_RECIPES: dict[str, tuple[str, bool, str]] = {
    "popobject": ("popsolver::2.0", True, "Particle system"),
    "vellumobject": ("vellumsolver", True, "Vellum cloth / hair / softbody"),
    "mpmobject": ("mpmsolver", True, "MPM continuum material"),
    # Pyro is a superset of smoke. If only smoke is wanted, give smokesolver as solver_type.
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

# Other solvers that may attach to the same object. The solver-pairing diagnosis allows these too.
_ALT_SOLVERS: dict[str, tuple[str, ...]] = {
    "smokeobject": ("smokesolver", "pyrosolver"),
    "smokeobject_sparse": ("smokesolver_sparse", "pyrosolver_sparse"),
    "rbdobject": ("bulletrbdsolver", "rbdsolver"),
    "rbdpackedobject": ("bulletrbdsolver",),
    "rbdfracturedobject": ("bulletrbdsolver", "rbdsolver"),
    "rbdglueobject": ("bulletrbdsolver", "rbdsolver"),
    "rbdpointobject": ("bulletrbdsolver", "rbdsolver"),
}

# Object types whose solver pairing must be respected. Attached to another solver, nothing solves.
PAIR_CHECKED = ("smokeobject", "smokeobject_sparse", "flipobject", "vellumobject", "popobject")

# The object parameter that takes the source SOP path. If absent, soppath when there is one.
_SOURCE_PARMS: dict[str, tuple[str, ...]] = {
    "vellumobject": ("displaysoppath",),
    "popobject": (),
    "smokeobject": (),
    "smokeobject_sparse": (),
    "fluidobject": (),
}

# How the result is read back into a SOP. fetch = DOP Import (fetch), fields = DOP Import Fields.
_READBACK: dict[str, str] = {
    "smokeobject": "fields",
    "smokeobject_sparse": "fields",
    "fluidobject": "fields",
    "staticobject": "none",
    "terrainobject": "none",
}

# Object type -> the kind of source add_sim_source makes.
SOURCE_KINDS: dict[str, str] = {
    "smokeobject": "volume",
    "smokeobject_sparse": "volume",
    "flipobject": "flip",
    "popobject": "pop",
    "vellumobject": "vellum",
}

# Source kind -> (DOP node type, text found in the solver input label).
SOURCE_NODES: dict[str, tuple[str, str]] = {
    "volume": ("volumesource", "Sourc"),
    "flip": ("volumesource", "Sourc"),
    "pop": ("popsource::2.0", "Sources"),
    "vellum": ("vellumsource", "Post-Solve"),
}

# Solver (name without version suffix) -> input label that takes POP/gas forces. Solvers not listed use only the output chain.
FORCE_INPUTS: dict[str, str] = {
    "popsolver": "Sources",
    "vellumsolver": "Particle Forces",
    "flipsolver": "Particle Velocity",
    "pyrosolver": "Velocity Update",
    "smokesolver": "Velocity Update",
    "pyrosolver_sparse": "Forces",
    "smokesolver_sparse": "Forces",
}

# Default mapping for a volume source (SOP volume name -> DOP field) and the default operation per field.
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
    # Same as Volume Source's Source Smoke preset: all add.
    "volume": {},
    # Source FLIP preset: surface is min (SDF union). Velocity is copied only inside the surface.
    "flip": {"surface": "min", "vel": "copy"},
}
VOLUME_OPS = ("copy", "add", "sub", "mul", "div", "max", "min", "average", "guide", "blend", "none")


def base_name(type_name: str) -> str:
    """Type name with the version suffix (::2.0) removed."""
    return type_name.split("::", 1)[0]


def dop_type_exists(type_name: str) -> bool:
    """Whether that DOP type exists in this install. A name without a version resolves to the latest version."""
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
    """Object type -> recipe row. Reads doptoolutils first and overrides with our table."""
    table: dict[str, dict[str, Any]] = {}
    try:
        import doptoolutils

        for name, info in doptoolutils.theDopObjectTypeDict.items():
            table[name] = _row(
                name, info.solvertype, bool(info.mergeobjects),
                _ROLES.get(name, "DOP object"), "doptoolutils",
            )
    except Exception:
        # The pack must work without doptoolutils. Go with the table below.
        pass
    for name, (solver, merge, role) in _EXTRA_RECIPES.items():
        table[name] = _row(name, solver, merge, role, "houdini_mcp_dop")
    return table


def compatible_solvers(object_type: str) -> set[str]:
    """Solvers (names without version) that may attach to this object type."""
    row = recipes().get(object_type)
    if row is None:
        return set()
    return {base_name(row["solver"]), *(base_name(s) for s in row["alt_solvers"])}


def solver_order() -> list[str]:
    """Solver merge order. Static -> rigid -> cloth -> particles -> fluid."""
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
    """Merge rank of a solver type. Unknown solvers go last."""
    base = base_name(type_name)
    order = solver_order()
    for index, name in enumerate(order):
        if base == name or base.startswith(name):
            return index
    return len(order)


def input_by_label(node: hou.Node, needle: str) -> int | None:
    """First input number whose label contains needle. Numbers can change between versions."""
    for index, label in enumerate(node.inputLabels()):
        if needle.lower() in label.lower():
            return index
    return None
