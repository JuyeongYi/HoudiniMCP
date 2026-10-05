"""Layout edits: prim transforms, activate/deactivate, importing SOP geometry.

Solaris 레이아웃의 기본 동작을 전용 툴로 둔다. 전부 노드로 남는다.

    set_prim_transform   pythonscript LOP 으로 XformCommonAPI 를 써서 로컬
                         변환(t/r/s)을 **절대값으로** 건다. xform LOP 은 기존
                         변환 위에 덧붙이는(상대) 노드라 "여기에 놓아라"를
                         표현하지 못한다(22.0.368 실측: setabsolutexform 을 켜도
                         기존 translate 위에 더해졌다).
    set_prim_active      configureprimitive LOP 의 activation. 비활성화뿐 아니라
                         다시 활성화도 된다(prune 은 끄기만 한다).
    import_sop           sopimport LOP. primpath 와 pathprefix 를 같게 둬서
                         지오메트리가 <primpath>/mesh_0 처럼 그 아래로 온다.

인스턴싱(PointInstancer)은 별도 툴을 두지 않는다. prim_info 가 인스턴서의
프로토타입·인스턴스 수를 돌려주는 데서 시작한다.
"""

from __future__ import annotations

from typing import Any, Literal

import hou

from houdini_mcp import tool, undoable

from .usdcommon import (
    author_python,
    expand_pattern,
    jsonify,
    node_report,
    place_lop,
    prim_at,
    python_lop_code,
    resolve_lop,
    stage_of,
)

Space = Literal["local", "world"]

MAX_REPORT = 20
"""결과에 실을 프림 수 상한."""

XFORM_BODY = '''\
from pxr import Gf, UsdGeom

for item in spec:
    prim = stage.GetPrimAtPath(item["prim"])
    if not prim:
        raise hou.NodeError("No such prim: " + item["prim"])
    time = Usd.TimeCode.Default() if item["time"] is None else Usd.TimeCode(item["time"])

    def author(api):
        return (
            api.SetTranslate(Gf.Vec3d(*item["translate"]), time)
            and api.SetRotate(
                Gf.Vec3f(*item["rotate"]), UsdGeom.XformCommonAPI.RotationOrderXYZ, time
            )
            and api.SetScale(Gf.Vec3f(*item["scale"]), time)
        )

    if not author(UsdGeom.XformCommonAPI(prim)):
        # The existing op stack (e.g. a single matrix op) is not compatible with
        # XformCommonAPI. Reset it; the values below are the full local transform.
        UsdGeom.Xformable(prim).ClearXformOpOrder()
        if not author(UsdGeom.XformCommonAPI(prim)):
            raise hou.NodeError("Could not author a common transform on " + item["prim"])
'''
"""절대 로컬 변환을 거는 pythonscript 본문. t/r/s 는 셋 다 채워서 넘긴다."""


def _to_hou(matrix) -> hou.Matrix4:
    return hou.Matrix4([list(row) for row in matrix])


def _explode(matrix: hou.Matrix4) -> dict[str, list[float]]:
    parts = matrix.explode(transform_order="srt", rotate_order="xyz")
    return {key: list(parts[key]) for key in ("translate", "rotate", "scale")}


def _transforms(prim, frame: float | None):
    """(로컬 행렬, 부모 월드 행렬) - 둘 다 hou.Matrix4."""
    from pxr import Usd, UsdGeom

    time = Usd.TimeCode(frame) if frame is not None else Usd.TimeCode.Default()
    local = UsdGeom.Xformable(prim).GetLocalTransformation(time)
    cache = UsdGeom.XformCache(time)
    parent_world = cache.GetParentToWorldTransform(prim)
    return _to_hou(local), _to_hou(parent_world)


@tool()
@undoable("Set prim transform")
def set_prim_transform(
    lop: str,
    primpath: str,
    comment: str,
    translate: list[float] | None = None,
    rotate: list[float] | None = None,
    scale: list[float] | None = None,
    space: Space = "local",
    frame: float | None = None,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Place a prim at this position/rotation/scale (absolute) by inserting a `pythonscript` LOP.

    This sets the xformOps of a **USD prim** on the stage. For an OBJ network node's
    transform use `set_transform` (base); for SOP point positions add a Transform SOP
    (`create_node` with node_type="xform", base). The three act on different layers
    (USD prim / OBJ node / SOP geometry).

    Components you omit keep their current values. Authored through `XformCommonAPI`
    (translate, rotateXYZ, scale); if the existing transform does not fit that form (e.g. a
    single matrix op), the xform op stack is rebuilt, and the resulting placement is still
    determined by the given and current values. The result includes before/after local
    t/r/s and the world position.

    Args:
        lop: Input LOP node path.
        primpath: Prim to move, e.g. /world/props/chair.
        comment: Why it is moved. Stored as the node comment (English).
        translate: Position [x, y, z].
        rotate: Rotation [rx, ry, rz] in degrees, XYZ order.
        scale: Scale [sx, sy, sz].
        space: "local" (values relative to the parent) or "world" (the values are
            world-space; the parent transform is inverted to compute the local values).
        frame: Author as a time sample at this time. Omit for the default value.
        node_name: Name of the created node. Omit to derive it from the prim name.
    """
    from pxr import UsdGeom

    if translate is None and rotate is None and scale is None:
        raise ValueError("Pass at least one of translate, rotate, scale.")
    for label, values in (("translate", translate), ("rotate", rotate), ("scale", scale)):
        if values is not None and len(values) != 3:
            raise ValueError(f"{label} must have exactly three values: {values!r}")

    node = resolve_lop(lop)
    prim = prim_at(stage_of(node, frame), primpath)
    if not prim.IsA(UsdGeom.Xformable):
        raise ValueError(
            f"{primpath} ({prim.GetTypeName() or 'no type'}) cannot have a transform. "
            f"Pass an Xformable prim such as Xform, Mesh, Camera or a light."
        )

    local, parent_world = _transforms(prim, frame)
    before = _explode(local)
    current = _explode(local * parent_world) if space == "world" else before
    wanted = {
        "translate": list(translate) if translate is not None else current["translate"],
        "rotate": list(rotate) if rotate is not None else current["rotate"],
        "scale": list(scale) if scale is not None else current["scale"],
    }
    if space == "world":
        world = hou.hmath.buildTransform(wanted, transform_order="srt", rotate_order="xyz")
        wanted = _explode(world * parent_world.inverted())

    spec = [
        {
            "prim": str(prim.GetPath()),
            "translate": wanted["translate"],
            "rotate": wanted["rotate"],
            "scale": wanted["scale"],
            "time": frame,
        }
    ]
    leaf = primpath.rstrip("/").rsplit("/", 1)[-1] or "prim"
    created = author_python(
        node, node_name or f"place_{leaf}", comment, python_lop_code(XFORM_BODY, spec)
    )
    edited = created["node"]
    after_prim = prim_at(stage_of(edited, frame), primpath)
    after_local, after_parent = _transforms(after_prim, frame)

    return node_report(
        edited,
        {
            "path": primpath,
            "space": space,
            "before": before,
            "after": _explode(after_local),
            "world_translate": list((after_local * after_parent).extractTranslates()),
            "xform_ops": [
                op.GetOpName() for op in UsdGeom.Xformable(after_prim).GetOrderedXformOps()
            ],
            "rewired": created["rewired"],
        },
    )


@tool()
@undoable("Set prim active")
def set_prim_active(
    lop: str,
    primpath: str,
    active: bool,
    comment: str,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Deactivate or reactivate prims by inserting a `configureprimitive` LOP.

    An inactive prim drops out of the stage together with its children (like deleting,
    but reversible). To merely hide it, use visibility instead:
    set_usd_attribute(name="visibility", value="invisible").

    Args:
        lop: Input LOP node path.
        primpath: Prim path or prim pattern, e.g. "/world/old_tree",
            "/world/props/* & %type:Mesh". Inactive prims are matched too.
        active: False deactivates, True reactivates.
        comment: Why it is toggled. Stored as the node comment (English).
        node_name: Name of the created node. Omit to derive it from the prim name.
    """
    node = resolve_lop(lop)
    targets = expand_pattern(node, primpath, include_inactive=True)
    before_counts = node.stagePrimStats()

    leaf = primpath.rstrip("/").rsplit("/", 1)[-1] or "prims"
    safe = "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in leaf).strip("_")
    prefix = "activate" if active else "deactivate"
    created, rewired = place_lop(
        node.path(), "configureprimitive", node_name or f"{prefix}_{safe or 'prims'}", comment
    )
    created.parm("primpattern").set(primpath)
    created.parm("setactivation").set(1)
    created.parm("activation").set(1 if active else 0)

    stage = stage_of(created)
    states = []
    for path in targets[:MAX_REPORT]:
        prim = stage.GetPrimAtPath(path)
        states.append({"path": path, "active": bool(prim) and prim.IsActive()})
    wrong = [s["path"] for s in states if s["active"] != active]

    report = node_report(
        created,
        {
            "pattern": primpath,
            "active": active,
            "count": len(targets),
            "prims": states,
            "prim_counts_before": jsonify(before_counts),
            "prim_counts_after": jsonify(created.stagePrimStats()),
            "rewired": rewired,
        },
    )
    if wrong:
        report["warnings"] = list(report["warnings"]) + [
            f"Activation did not take effect on: {', '.join(wrong)}"
        ]
    return report


def _sop_source(sop_path: str) -> hou.SopNode:
    node = hou.node(sop_path)
    if node is None:
        raise ValueError(
            f"No such node: {sop_path}. Pass a SOP node path like /obj/<geo>/<sop>."
        )
    if isinstance(node, hou.SopNode):
        return node
    if isinstance(node, hou.ObjNode) and node.displayNode() is not None:
        return node.displayNode()
    raise ValueError(
        f"{sop_path} is not a SOP node (type {node.type().name()}). "
        f"Pass a SOP node, or a geo object that has a display SOP."
    )


@tool()
@undoable("Import SOP geometry")
def import_sop(
    lop: str,
    sop_path: str,
    primpath: str,
    comment: str,
    node_name: str | None = None,
) -> dict[str, Any]:
    """Import the geometry of a live **SOP node** into the stage by inserting a `sopimport` LOP.

    Takes a SOP node path, not a file on disk. To load a geometry file
    (.abc/.usd/.gltf/...) into SOPs first, use `import_geometry` (io package) and pass
    the resulting SOP path as `sop_path`.

    Geometry lands under `primpath` (e.g. /world/rock -> /world/rock/mesh_0), following
    the `path` / `name` primitive attributes if present. After import, per-type counts
    and point/polygon counts under it are returned. An empty LOP network creates the
    node with no input.

    Content that does not carry over to USD is warned about: points without primitives
    (make them particles) and Houdini volumes (convert to VDB).

    Args:
        lop: Input LOP node or network path (usually /stage).
        sop_path: SOP node to import. A geo object uses its display SOP.
        primpath: Prim path that will hold the geometry, e.g. /world/rock.
        comment: What is imported. Stored as the node comment (English).
        node_name: Name of the created node. Omit to derive it from the prim name.
    """
    sop = _sop_source(sop_path)
    geometry = sop.geometry()
    if geometry is None:
        errors = "\n".join(sop.errors()) or "(no error message)"
        raise ValueError(f"{sop.path()} produced no geometry:\n{errors}")

    source = {
        "sop": sop.path(),
        "points": len(geometry.points()),
        "prims": len(geometry.prims()),
    }
    notes = []
    if source["points"] and not source["prims"]:
        notes.append(
            "The SOP has points but no primitives; loose points are skipped by "
            "sopimport. Add a particle system (e.g. Add SOP) before importing."
        )
    if geometry.countPrimType(hou.primType.Volume):
        notes.append(
            "The SOP has Houdini volumes; they do not import. Convert them to VDB "
            "(Convert VDB SOP) first."
        )

    leaf = primpath.rstrip("/").rsplit("/", 1)[-1] or "geo"
    created, rewired = place_lop(lop, "sopimport", node_name or f"import_{leaf}", comment)
    created.parm("soppath").set(sop.path())
    created.parm("primpath").set(primpath)
    created.parm("pathprefix").set(primpath)

    stage = stage_of(created)
    prim = stage.GetPrimAtPath(primpath)
    report = node_report(
        created,
        {
            "source": source,
            "primpath": primpath,
            "resolved": bool(prim),
            "children": [c.GetName() for c in prim.GetChildren()][:MAX_REPORT] if prim else [],
            "stats": jsonify(
                created.stagePrimStats(primpath=primpath, do_geometry_counts=True)
            )
            if prim
            else None,
            "rewired": rewired,
        },
    )
    if notes:
        report["warnings"] = list(report["warnings"]) + notes
    return report
