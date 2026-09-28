"""레이아웃 쓰기 - 프림 변환, 활성/비활성, SOP 지오메트리 들여오기.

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
    """프림을 이 위치·회전·크기로 놓는다(절대값). `pythonscript` LOP 을 끼워 넣는다.

    이것은 스테이지 위 **USD 프림**의 xformOp 을 건다. OBJ 네트워크의 노드
    변환은 houdini_mcp_base 의 `set_transform`, SOP 지오메트리의 점 좌표는
    houdini_mcp_sop 의 `transform_geometry` 를 쓴다 - 셋은 서로 다른 계층(USD
    프림 / OBJ 노드 / SOP 지오메트리)을 건드리므로 겹치지 않는다.

    주지 않은 성분은 지금 값을 그대로 둔다. `XformCommonAPI`(translate,
    rotateXYZ, scale)로 쓰며, 기존 변환이 그 형식과 맞지 않으면(행렬 하나 등)
    변환 스택을 새로 짠다 - 그래도 결과 위치는 준 값과 지금 값으로 정해진다.
    결과에 전후 로컬 t/r/s 와 월드 위치가 붙는다.

    Args:
        lop: 입력이 될 LOP 노드 경로.
        primpath: 옮길 프림 경로. 예: /world/props/chair
        comment: 왜 옮기는지. 노드 코멘트로 남는다. 영어로 쓴다.
        translate: 위치 [x, y, z].
        rotate: 회전 [rx, ry, rz] (도, XYZ 순서).
        scale: 크기 [sx, sy, sz].
        space: "local"(부모 기준 값) 또는 "world"(월드에서 이 값이 되게 부모
            변환을 역으로 계산해 로컬로 건다).
        frame: 이 시각의 시간 샘플로 건다. 생략하면 default 값.
        node_name: 만들 노드 이름. 생략하면 프림 이름에서 짓는다.
    """
    from pxr import UsdGeom

    if translate is None and rotate is None and scale is None:
        raise ValueError("translate, rotate, scale 중 하나 이상을 주세요.")
    for label, values in (("translate", translate), ("rotate", rotate), ("scale", scale)):
        if values is not None and len(values) != 3:
            raise ValueError(f"{label} 는 값이 셋이어야 합니다: {values!r}")

    node = resolve_lop(lop)
    prim = prim_at(stage_of(node, frame), primpath)
    if not prim.IsA(UsdGeom.Xformable):
        raise ValueError(
            f"{primpath}({prim.GetTypeName() or '타입 없음'}) 는 변환을 가질 수 없는 "
            f"프림입니다. Xform·Mesh·Camera·라이트처럼 Xformable 인 프림을 주세요."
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
    """프림을 비활성화하거나 다시 활성화한다. `configureprimitive` LOP 을 끼워 넣는다.

    비활성 프림은 자식까지 통째로 스테이지에서 빠진다(지우는 것과 같지만 되돌릴
    수 있다). 보이지만 않게 하려면 이것이 아니라 visibility 를 쓴다
    (set_usd_attribute(name="visibility", value="invisible")).

    Args:
        lop: 입력이 될 LOP 노드 경로.
        primpath: 프림 경로 또는 프림 패턴. 예: "/world/old_tree",
            "/world/props/* & %type:Mesh". 비활성 프림도 찾는다.
        active: False 면 비활성화, True 면 다시 활성화.
        comment: 왜 끄거나 켜는지. 노드 코멘트로 남는다. 영어로 쓴다.
        node_name: 만들 노드 이름. 생략하면 프림 이름에서 짓는다.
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
            f"그런 노드가 없습니다: {sop_path}. /obj/<geo>/<sop> 같은 SOP 노드 "
            f"경로를 주세요."
        )
    if isinstance(node, hou.SopNode):
        return node
    if isinstance(node, hou.ObjNode) and node.displayNode() is not None:
        return node.displayNode()
    raise ValueError(
        f"{sop_path} 는 SOP 노드가 아닙니다(타입 {node.type().name()}). "
        f"SOP 노드나 디스플레이 SOP 가 있는 geo 오브젝트 경로를 주세요."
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
    """살아있는 **SOP 노드**의 지오메트리를 스테이지로 들여온다. `sopimport` LOP 을
    끼워 넣는다. 인자로 받는 것은 디스크의 파일이 아니라 SOP 노드 경로다 - 디스크의
    지오메트리 파일(.abc/.usd/.gltf/...)을 먼저 SOP 으로 읽으려면
    houdini_mcp_io 의 `import_geometry` 를 쓰고, 그 결과 SOP 경로를 여기 `sop_path`
    로 넘기세요.

    지오메트리는 `primpath` 아래로 온다(예: /world/rock -> /world/rock/mesh_0).
    `path` / `name` 프림 어트리뷰트가 있으면 그 계층을 따른다. 들여온 뒤 그
    아래의 타입별 개수와 점·폴리곤 수를 돌려준다. 빈 LOP 네트워크를 주면 입력
    없이 만든다.

    USD 로 넘어가지 않는 것은 먼저 경고한다: 프리미티브 없는 점(파티클로 만들어야
    한다), Houdini 볼륨(VDB 로 바꿔야 한다).

    Args:
        lop: 입력이 될 LOP 노드 또는 네트워크 경로(보통 /stage).
        sop_path: 들여올 SOP 노드 경로. geo 오브젝트를 주면 그 디스플레이 SOP.
        primpath: 지오메트리를 담을 프림 경로. 예: /world/rock
        comment: 무엇을 들여오는지. 노드 코멘트로 남는다. 영어로 쓴다.
        node_name: 만들 노드 이름. 생략하면 프림 이름에서 짓는다.
    """
    sop = _sop_source(sop_path)
    geometry = sop.geometry()
    if geometry is None:
        errors = "\n".join(sop.errors()) or "(에러 메시지 없음)"
        raise ValueError(f"{sop.path()} 가 지오메트리를 내놓지 못했습니다:\n{errors}")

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
