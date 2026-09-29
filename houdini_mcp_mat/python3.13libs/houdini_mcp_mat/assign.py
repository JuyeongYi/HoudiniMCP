"""Assign materials to geometry and verify the binding actually took effect (SOP / LOP / OBJ).

거는 것보다 **확인하는 것**이 이 모듈의 요점이다. 파라미터를 세팅하고
{"ok": true} 를 돌려주지 않는다.

    SOP  쿡한 뒤 shop_materialpath 프리미티브 어트리뷰트를 벌크로 읽어
         실제로 몇 개의 프리미티브에 걸렸는지 센다.
    LOP  UsdShade.MaterialBindingAPI 로 **컴포지션이 끝난 스테이지**에서
         바인딩을 질의한다. Assign 노드의 파라미터를 다시 읽지 않는다.
    OBJ  오브젝트 레벨 shop_materialpath 파라미터.

hou API 레퍼런스: https://www.sidefx.com/docs/houdini/hom/hou/index.html
"""

from __future__ import annotations

from collections import Counter
from typing import Any

import hou

from houdini_mcp import tool, undoable

from .common import (
    effective_node,
    insert_after,
    lop_stage,
    require_comment,
    require_node,
)

MATERIAL_ATTRIB = "shop_materialpath"
"""Houdini 가 SOP 레벨에서 머티리얼 할당에 쓰는 어트리뷰트 이름."""

MAX_PRIMS = 500
"""LOP 스테이지에서 훑을 프림 수 상한. 스테이지는 수십만 프림이 될 수 있다."""


# ---- 머티리얼 경로 ---------------------------------------------------


def _usd_material_path(material: str) -> str:
    """VOP 노드 경로를 USD 머티리얼 프림 경로로 바꾼다.

    materiallibrary LOP 안의 VOP 머티리얼은 스테이지에서 matpathprefix 아래에
    나타난다. 사용자가 노드 경로를 줘도 프림 경로로 알아서 바꾼다.
    """
    node = hou.node(material)
    if node is None:
        # 이미 프림 경로다.
        return material
    if not isinstance(node, hou.VopNode):
        raise ValueError(
            f"{material} is not a shader node. Pass a USD material prim path "
            f"or a VOP material node path."
        )

    library = node.parent()
    while library is not None and library.type().name() != "materiallibrary":
        library = library.parent()
    if library is None:
        raise ValueError(
            f"{material} is not inside a materiallibrary LOP. "
            f"To assign in LOP, the material must live in a materiallibrary. "
            f"Alternatively pass the stage prim path directly, e.g. /materials/wall_stone"
        )
    prefix_parm = library.parm("matpathprefix")
    prefix = prefix_parm.eval() if prefix_parm is not None else "/materials/"
    if not prefix.endswith("/"):
        prefix = prefix + "/"
    return prefix + node.name()


# ---- 할당 ------------------------------------------------------------


def _sop_counts(node: hou.SopNode) -> tuple[dict[str, int], int]:
    """쿡한 지오메트리의 머티리얼 어트리뷰트를 벌크로 센다. (값별 개수, 프림 수)."""
    geometry = node.geometry()
    if geometry is None:
        return {}, 0
    counts: dict[str, int] = {}
    if geometry.findPrimAttrib(MATERIAL_ATTRIB) is not None:
        # 벌크 경로로 한 번에 읽는다. 프리미티브를 파이썬으로 돌지 않는다.
        counts = dict(Counter(geometry.primStringAttribValues(MATERIAL_ATTRIB)))
    return counts, len(geometry.prims())


def _assign_sop(
    target: hou.SopNode, material: str, comment: str, group: str
) -> dict[str, Any]:
    """SOP 뒤에 material SOP 을 끼워 건다. 하류에서 어트리뷰트로 확인한다."""
    if hou.node(material) is None:
        raise ValueError(
            f"No such material node: {material}. "
            f"Call list_materials first to see the materials in the scene."
        )

    node, rewired = insert_after(target, "material", f"assign_{target.name()}", comment)
    node.parm("shop_materialpath1").set(material)
    if group:
        node.parm("group1").set(group)

    # 새 노드가 아니라 네트워크가 실제로 보여 주는 노드에서 센다. 하류가
    # 어트리뷰트를 지우거나 덮어쓰면 여기서 드러난다.
    check = effective_node(node)
    counts, total = _sop_counts(check)
    assigned = counts.get(material, 0)

    result: dict[str, Any] = {
        "context": "sop",
        "node": node.path(),
        "comment": node.comment(),
        "material": material,
        "group": group or "*",
        "rewired": rewired,
        "verified_at": check.path(),
        "prims_assigned": assigned,
        "prims_total": total,
        "assignments_by_material": counts,
        "verified": assigned > 0,
    }
    if not assigned:
        local, _ = _sop_counts(node) if check != node else (counts, total)
        if local.get(material, 0):
            result["hint"] = (
                f"Assigned at {node.path()}, but a downstream node removed or "
                f"overwrote shop_materialpath before {check.path()}. "
                f"Check downstream with list_assignments."
            )
        else:
            result["hint"] = (
                "No primitives were assigned. Check that group is correct; "
                "leave it empty to assign to all."
            )
    return result


def _bound_prims(node: hou.LopNode, prim_path: str) -> list[str]:
    """컴포지션이 끝난 스테이지에서 prim_path 머티리얼이 실제로 바인딩된 프림들."""
    from pxr import UsdShade

    stage = node.stage()
    bound: list[str] = []
    if stage is None:
        return bound
    for index, prim in enumerate(stage.Traverse()):
        if index >= MAX_PRIMS:
            break
        if not prim.HasRelationship("material:binding"):
            continue
        api = UsdShade.MaterialBindingAPI(prim)
        material_prim, _ = api.ComputeBoundMaterial()
        if material_prim and str(material_prim.GetPath()) == prim_path:
            bound.append(str(prim.GetPath()))
    return bound


def _assign_lop(
    target: hou.LopNode, material: str, comment: str, prim_pattern: str
) -> dict[str, Any]:
    """LOP 뒤에 assignmaterial 을 끼우고, 하류 스테이지에서 바인딩을 확인한다."""
    prim_path = _usd_material_path(material)
    node, rewired = insert_after(
        target, "assignmaterial", f"assign_{target.name()}", comment
    )
    node.parm("primpattern1").set(prim_pattern or "%type:Mesh")
    node.parm("matspecpath1").set(prim_path)

    # 디스플레이 노드가 하류에 있으면 거기서 읽는다. 하류의 다른 할당이 덮어쓰면
    # 새 노드에서는 걸렸어도 실제 결과에는 없다.
    check = effective_node(node)
    bound = _bound_prims(check, prim_path)

    result: dict[str, Any] = {
        "context": "lop",
        "node": node.path(),
        "comment": node.comment(),
        "material": prim_path,
        "prim_pattern": node.parm("primpattern1").eval(),
        "rewired": rewired,
        "verified_at": check.path(),
        "bound_prims": bound,
        "bound_count": len(bound),
        "verified": bool(bound),
    }
    if not bound:
        local = _bound_prims(node, prim_path) if check != node else []
        if local:
            result["hint"] = (
                f"Bound at {node.path()}, but overridden by a different material "
                f"at {check.path()}. See the downstream bindings with "
                f"list_assignments(path={check.path()!r})."
            )
        else:
            result["hint"] = (
                "No prims were bound. Check prim_pattern. It is quicker to look at "
                "the stage prim paths first with list_prims (lop package)."
            )
    return result


def _assign_obj(target: hou.ObjNode, material: str) -> dict[str, Any]:
    """오브젝트 레벨에 통째로 건다."""
    parm = target.parm("shop_materialpath")
    if parm is None:
        raise ValueError(
            f"{target.path()} has no shop_materialpath parameter. "
            f"It does not look like a geometry object (geo)."
        )
    parm.set(material)
    return {
        "context": "obj",
        "node": target.path(),
        "material": parm.eval(),
        "verified": parm.eval() == material,
        "note": "Assigned to the whole object. To assign to part of it, pass a SOP path.",
    }


@tool()
@undoable("Assign material")
def assign_material(
    target: str,
    material: str,
    comment: str,
    group: str = "",
    prim_pattern: str = "",
) -> dict[str, Any]:
    """Assign a material to geometry and return whether it **actually took effect**.

    Picks the right method by what target is:

        SOP  inserts a material SOP after it, cooks, then reads the
             shop_materialpath attribute and counts the primitives assigned.
             0 means group is wrong.
        LOP  inserts an assignmaterial after it and queries the stage bindings
             with UsdShade.
        OBJ  sets the shop_materialpath parameter, applying to the whole object.

    SOP and LOP are **spliced in**, not branched: nodes that were already after
    target are rewired behind the new assignment node (rewired), and the display
    and render flags follow. Verification happens at the network's display node
    (verified_at), not the new node: if downstream removes or overrides the
    assignment, verified is false and hint says why.

    Args:
        target: Node to assign to. SOP / LOP / OBJ path.
        material: Material path. A VOP node path is converted to a USD prim path
            automatically in LOP. e.g. /mat/wall_stone, /materials/wall_stone.
        comment: Comment for the created assignment node. Required, in English.
            e.g. "Stone material on the wall body".
        group: SOP only. Primitive group or pattern. Empty means all.
        prim_pattern: LOP only. Prim pattern. Empty means %type:Mesh.
    """
    comment = require_comment(comment, "this assignment node")
    node = require_node(target)

    if isinstance(node, hou.SopNode):
        return _assign_sop(node, material, comment, group)
    if isinstance(node, hou.LopNode):
        return _assign_lop(node, material, comment, prim_pattern)
    if isinstance(node, hou.ObjNode):
        return _assign_obj(node, material)

    raise ValueError(
        f"Cannot assign a material on {target} "
        f"({node.type().category().name()}). Pass a SOP, LOP or OBJ node."
    )


# ---- 조회 ------------------------------------------------------------


def _sop_assignments(node: hou.SopNode) -> dict[str, Any]:
    """SOP 지오메트리의 머티리얼 어트리뷰트를 벌크로 읽는다."""
    geometry = node.geometry()
    if geometry is None:
        raise ValueError(
            f"Could not read the geometry of {node.path()}; "
            f"the node may not have cooked."
        )

    result: dict[str, Any] = {
        "context": "sop",
        "node": node.path(),
        "comment": node.comment(),
        "prims": len(geometry.prims()),
        "by_material": {},
        "unassigned_prims": len(geometry.prims()),
    }

    scopes = (
        ("prim", geometry.findPrimAttrib, geometry.primStringAttribValues),
        ("point", geometry.findPointAttrib, geometry.pointStringAttribValues),
    )
    for scope, finder, values_of in scopes:
        if finder(MATERIAL_ATTRIB) is None:
            continue
        counts = Counter(values_of(MATERIAL_ATTRIB))
        result[f"{scope}_attribute"] = True
        if scope == "prim":
            result["by_material"] = dict(counts)
            result["unassigned_prims"] = counts.get("", 0)
        else:
            result["by_material_points"] = dict(counts)

    detail = geometry.findGlobalAttrib(MATERIAL_ATTRIB)
    if detail is not None:
        result["detail_material"] = geometry.stringAttribValue(MATERIAL_ATTRIB)

    # 걸린 머티리얼이 실제로 존재하는지까지 확인한다.
    missing = [
        path
        for path in result["by_material"]
        if path and hou.node(path) is None
    ]
    if missing:
        result["missing_materials"] = missing
        result["hint"] = (
            "No material node exists at these paths. It was renamed or deleted."
        )
    return result


def _lop_assignments(node: hou.LopNode, max_prims: int) -> dict[str, Any]:
    """LOP 스테이지의 실제 바인딩을 UsdShade 로 질의한다."""
    from pxr import UsdShade

    stage = lop_stage(node.path())
    direct: list[dict[str, str]] = []
    collections = 0
    scanned = 0
    for prim in stage.Traverse():
        scanned += 1
        if scanned > max_prims:
            break
        api = UsdShade.MaterialBindingAPI(prim)
        if prim.HasRelationship("material:binding"):
            material, relationship = api.ComputeBoundMaterial()
            if material:
                direct.append(
                    {
                        "prim": str(prim.GetPath()),
                        "type": str(prim.GetTypeName()),
                        "material": str(material.GetPath()),
                        "bound_by": str(relationship.GetPath()) if relationship else "",
                    }
                )
        if api.GetCollectionBindings():
            collections += 1

    by_material = Counter(entry["material"] for entry in direct)
    return {
        "context": "lop",
        "node": node.path(),
        "comment": node.comment(),
        "scanned_prims": min(scanned, max_prims),
        "truncated": scanned > max_prims,
        "bindings": direct,
        "by_material": dict(by_material),
        "prims_with_collection_bindings": collections,
    }


@tool()
def list_assignments(path: str, max_prims: int = 200) -> dict[str, Any]:
    """Show which material is assigned to what, reading the result rather than parameters.

    For a SOP, reads the shop_materialpath attribute of the cooked geometry; for a
    LOP, the UsdShade bindings of the composed stage. It reports what is actually
    bound, not what an Assign node claims to have set.

    Args:
        path: SOP or LOP node path.
        max_prims: LOP only. Maximum number of prims to scan.
    """
    node = require_node(path)
    if isinstance(node, hou.SopNode):
        return _sop_assignments(node)
    if isinstance(node, hou.LopNode):
        return _lop_assignments(node, min(max_prims, MAX_PRIMS))
    raise ValueError(
        f"Cannot read material assignments on {path} "
        f"({node.type().category().name()}). Pass a SOP or LOP node."
    )
