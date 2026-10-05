"""Helpers shared by the LOP tools (no tools here): node/stage resolution, JSON conversion, authoring via pythonscript LOPs.

핵심은 다섯이다.

    resolve_lop / stage_of   어느 LOP 노드의 어느 스테이지를 볼 것인가
    jsonify                  pxr 값(Gf, Vt, Sdf)을 JSON 으로 나갈 수 있게
    author_python            씬을 바꾸는 값 쓰기를 pythonscript LOP 로
    insert_lop / place_lop   편집 노드를 하류 연결을 살려 끼워 넣기
    set_usd_parm             USD 속성 이름으로 LOP 파라미터 걸기(_control 포함)

**값을 쓰는 방법에 대하여.** `hou.LopNode.editableStage()` 는 Python LOP 의 쿡
안에서만 유효하다. 일반 LOP 노드에서 부르면 예외도 없이 `None` 이 온다(실측).
그래서 스테이지에 값을 쓰는 툴은 전부 `pythonscript` LOP 노드를 만들어 그 안에서
쓴다. 이렇게 하면 (1) 편집이 노드로 남아 재쿡·Undo·저장이 자연스럽고,
(2) 사용자가 무엇이 쓰였는지 코드로 볼 수 있고, (3) 스테이지를 몰래 오염시키지
않는다.

생성되는 코드는 이 팩을 import 하지 않는다. 팩이 없는 머신에서 씬을 열어도
노드가 쿡돼야 하기 때문이다.
"""

from __future__ import annotations

import difflib
import json
from typing import Any

import hou

HOUDINI_LAYER_INFO = "HoudiniLayerInfo"
"""Houdini 가 레이어마다 심어 두는 장부 프림의 타입.

씬의 내용이 아니라 Houdini 의 내부 기록(어느 노드가 이 레이어를 만들었는지)이다.
순회 결과에 섞이면 모델이 진짜 프림으로 착각하므로 걸러 낸다. 대신 그 정보는
layer_brief 가 사람이 읽을 수 있는 이름으로 바꿔 준다.
"""

MAX_ARRAY = 16
"""배열 값을 JSON 으로 내보낼 때 남길 원소 수. 스테이지에는 원소 수십만 개짜리
어트리뷰트가 흔하다. 전부 보내면 컨텍스트만 태운다."""


# ---- 노드와 스테이지 --------------------------------------------------


def resolve_lop(path: str) -> hou.LopNode:
    """경로로 LOP 노드를 찾는다. LOP 네트워크를 주면 그 디스플레이 노드를 쓴다.

    `/stage` 처럼 네트워크를 주는 것이 보통 쓰기 편하다 - 모델이 "지금 보이는
    스테이지"를 그대로 가리킬 수 있다.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Pass a LOP node path or a LOP network path (usually /stage)."
        )

    if isinstance(node, hou.LopNode):
        return node

    if node.childTypeCategory() == hou.lopNodeTypeCategory():
        display = node.displayNode()
        if display is None:
            raise ValueError(
                f"{path} has no LOP node with the display flag set. "
                f"Create a node and turn on its display flag, or pass a LOP node "
                f"path directly."
            )
        return display

    raise ValueError(
        f"{path} is not a LOP node (type {node.type().name()}). "
        f"Pass a LOP node path or a LOP network path (usually /stage)."
    )


def stage_of(node: hou.LopNode, frame: float | None = None):
    """노드의 출력 스테이지. 부르면 필요한 만큼 알아서 쿡된다(실측 확인).

    쿡이 실패하면 `None` 이 오므로 여기서 걸러 무엇을 해야 하는지 알려 준다.
    """
    stage = node.stage(frame=frame) if frame is not None else node.stage()
    if stage is None:
        errors = "\n".join(node.errors()) or "(no error message)"
        raise ValueError(
            f"{node.path()} produced no stage. Fix its cook errors first:\n{errors}"
        )
    return stage


def prim_at(stage, primpath: str):
    """스테이지에서 프림을 꺼낸다. 없으면 무엇을 해야 하는지 알려 준다."""
    from pxr import Sdf

    if not Sdf.Path.IsValidPathString(primpath):
        raise ValueError(
            f"Not a USD prim path: {primpath!r}. "
            f"Pass an absolute path starting with a slash, like '/world/ball'."
        )
    prim = stage.GetPrimAtPath(primpath)
    if not prim:
        raise ValueError(
            f"No such prim on the stage: {primpath}. "
            f"Check real paths first with list_prims or find_prims."
        )
    return prim


# ---- 값 변환 ----------------------------------------------------------


def jsonify(value: Any, max_array: int = MAX_ARRAY) -> Any:
    """pxr 값을 JSON 으로 나갈 수 있는 모양으로 바꾼다.

    Gf 벡터·행렬은 리스트로, Vt 배열은 잘라서 리스트로, Sdf.Path 와 Tf.Token 은
    문자열로. 배열이 잘리면 `{"truncated": ...}` 로 감싸 원래 길이를 함께 준다.
    """
    from pxr import Gf, Sdf

    if value is None or isinstance(value, (bool, int, float, str)):
        return value

    if isinstance(value, Sdf.AssetPath):
        return {"asset_path": value.path, "resolved": value.resolvedPath or None}

    if isinstance(value, (Sdf.Path, Sdf.ValueTypeName)):
        return str(value)

    # Vt 배열에는 공통 베이스 클래스가 없다(pxr.Vt.Array 는 존재하지 않는다).
    # 모듈과 이름으로 가른다.
    if type(value).__module__ == "pxr.Vt" and type(value).__name__.endswith("Array"):
        total = len(value)
        head = [jsonify(v, max_array) for v in value[:max_array]]
        if total <= max_array:
            return head
        return {"count": total, "head": head, "truncated": True}

    if isinstance(value, (Gf.Matrix2d, Gf.Matrix3d, Gf.Matrix4d, Gf.Matrix4f)):
        return [list(row) for row in value]

    if isinstance(value, dict):
        return {str(k): jsonify(v, max_array) for k, v in value.items()}

    if isinstance(value, (list, tuple)):
        return [jsonify(v, max_array) for v in value]

    # Gf.Vec*, Gf.Quat*, Gf.Range* 등 시퀀스로 풀리는 것들.
    try:
        return [jsonify(v, max_array) for v in value]
    except TypeError:
        return str(value)


def brief_prim(prim) -> dict[str, Any]:
    """프림 하나를 짧게. 목록에 쓴다."""
    return {
        "path": str(prim.GetPath()),
        "name": prim.GetName(),
        "type": str(prim.GetTypeName()) or None,
        "specifier": str(prim.GetSpecifier()).rsplit(".", 1)[-1],
        "active": prim.IsActive(),
        "children": len(prim.GetChildren()),
    }


def arc_brief(arc) -> dict[str, Any]:
    """`Usd.CompositionArc` 하나를 요약한다.

    레퍼런스·페이로드·배리언트·인헤릿·스페셜라이즈·서브레이어가 모두 여기로
    나온다. 어느 레이어의 어느 프림을 어디에 끌어왔는지가 핵심이다.
    """
    target_layer = arc.GetTargetLayer()
    introducing = arc.GetIntroducingLayer()
    return {
        "arc": str(arc.GetArcType().displayName),
        "target_layer": target_layer.identifier if target_layer else None,
        "target_path": str(arc.GetTargetPrimPath()),
        "introducing_layer": introducing.identifier if introducing else None,
        "introducing_path": str(arc.GetIntroducingPrimPath()),
        "has_specs": arc.HasSpecs(),
        "ancestral": arc.IsAncestral(),
        "implicit": arc.IsImplicit(),
        "in_root_layer_stack": arc.IsIntroducedInRootLayerStack(),
    }


def layer_brief(layer) -> dict[str, Any]:
    """레이어 하나를 짧게. 익명 레이어는 husd 가 붙여 주는 이름을 쓴다.

    Houdini 의 LOP 스테이지는 레이어가 거의 다 익명이다. 그냥 identifier 를
    보여 주면 `anon:0000000041645800:LOP` 같은 주소라 아무 쓸모가 없다.
    `husd.GetLabelForLayer` 가 그 레이어를 만든 LOP 노드 경로를 붙여 준다.
    """
    import husd

    try:
        label = husd.GetLabelForLayer(layer)
    except Exception:
        label = layer.GetDisplayName()

    try:
        editors = [node.path() for node in husd.GetEditorNodesForLayer(layer)]
    except Exception:
        editors = []

    return {
        "identifier": layer.identifier,
        "label": label,
        "anonymous": layer.anonymous,
        "editor_nodes": editors,
    }


# ---- 씬을 바꾸는 경로 --------------------------------------------------

_HEADER = "# Authored by houdini_mcp_lop. Edit freely - this is plain USD."


def python_lop_code(body: str, spec: Any) -> str:
    """pythonscript LOP 에 넣을 코드를 만든다.

    `spec` 은 JSON 으로 직렬화해 코드 안에 박는다. 이 팩을 import 하지 않는
    자족적인 코드라, 팩이 없는 머신에서 씬을 열어도 쿡된다.
    """
    # json.dumps 는 따옴표를 이스케이프하므로 r\"\"\" ... \"\"\" 안에서 안전하다.
    payload = json.dumps(spec, indent=4)
    return f'{_HEADER}\nimport json\n\nfrom pxr import Sdf, Usd\n\nnode = hou.pwd()\nstage = node.editableStage()\nspec = json.loads(r"""{payload}""")\n\n{body}'


def insert_lop(
    lop: hou.LopNode, type_name: str, name: str, comment: str
) -> tuple[hou.LopNode, list[str]]:
    """`lop` 바로 뒤에 노드를 끼워 넣는다. 만든 노드와 다시 이은 하류 노드들.

    원래 `lop` 의 출력으로 가던 연결은 새 노드 뒤로 다시 잇는다(splice). 그래야
    편집이 하류에 실제로 반영된다. 디스플레이 플래그도 따라온다.

    Args:
        lop: 편집의 입력이 될 LOP 노드.
        type_name: 만들 LOP 노드 타입.
        name: 새 노드 이름. 역할이 드러나게 짓는다.
        comment: 노드 코멘트. 왜 이 노드가 있는지. Houdini 에 남으므로 영어로.
    """
    parent = lop.parent()
    downstream = list(lop.outputConnections())

    node = parent.createNode(type_name, name)
    node.setInput(0, lop)

    # 코멘트는 노드 생성 시점에 넣을 수 없다. 만든 직후에 달고 네트워크 뷰에도
    # 보이게 한다.
    node.setComment(comment)
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)

    rewired = []
    for connection in downstream:
        target = connection.outputNode()
        target.setInput(connection.inputIndex(), node, 0)
        rewired.append(target.path())

    if lop.isDisplayFlagSet():
        node.setDisplayFlag(True)
    node.moveToGoodPosition()

    return node, rewired


def resolve_target(path: str) -> tuple[hou.Node, hou.LopNode | None]:
    """새 LOP 노드를 둘 곳. (부모 네트워크, 입력이 될 LOP 노드 또는 None).

    LOP 노드를 주면 그 뒤에 끼운다. LOP 네트워크를 주면 디스플레이 노드 뒤에
    끼우고, 네트워크가 비어 있으면(디스플레이 노드가 없으면) 입력 없이 만든다 -
    빈 /stage 에 처음 카메라나 SOP 지오메트리를 들여올 때가 그렇다.
    """
    node = hou.node(path)
    if node is None:
        raise ValueError(
            f"No such node: {path}. "
            f"Pass a LOP node path or a LOP network path (usually /stage)."
        )
    if isinstance(node, hou.LopNode):
        return node.parent(), node
    if node.childTypeCategory() == hou.lopNodeTypeCategory():
        return node, node.displayNode()
    raise ValueError(
        f"{path} is neither a LOP node nor a LOP network (type {node.type().name()}). "
        f"Pass a LOP node path or a LOP network path (usually /stage)."
    )


def place_lop(
    target: str, type_name: str, name: str, comment: str
) -> tuple[hou.LopNode, list[str]]:
    """`target` 뒤에 노드를 끼우거나, 빈 네트워크면 입력 없이 만든다.

    insert_lop 과 같은 규칙(코멘트, splice, 디스플레이 플래그)을 따른다. 입력이
    없는 경우에는 새 노드가 디스플레이 노드가 된다.
    """
    parent, source = resolve_target(target)
    if source is not None:
        return insert_lop(source, type_name, name, comment)

    node = parent.createNode(type_name, name)
    node.setComment(comment)
    node.setGenericFlag(hou.nodeFlag.DisplayComment, True)
    node.setDisplayFlag(True)
    node.moveToGoodPosition()
    return node, []


def author_python(
    lop: hou.LopNode,
    name: str,
    comment: str,
    code: str,
) -> dict[str, Any]:
    """`lop` 바로 뒤에 pythonscript LOP 을 끼워 넣어 스테이지에 값을 쓴다."""
    node, rewired = insert_lop(lop, "pythonscript", name, comment)
    node.parm("python").set(code)
    return {"node": node, "rewired": rewired}


SET_ATTR_BODY = '''\
for item in spec:
    prim = stage.GetPrimAtPath(item["prim"])
    if not prim:
        raise hou.NodeError("No such prim: " + item["prim"])

    if item.get("apply") and not prim.HasAPI(item["apply"]):
        prim.ApplyAPI(item["apply"])

    attr = prim.GetAttribute(item["name"])
    if not attr:
        attr = prim.CreateAttribute(
            item["name"], Sdf.ValueTypeNames.Find(item["type"])
        )

    value = item["value"]
    type_name = attr.GetTypeName()
    if type_name == Sdf.ValueTypeNames.Asset and isinstance(value, str):
        value = Sdf.AssetPath(value)
    else:
        python_class = type_name.type.pythonClass
        if python_class is not None and value is not None:
            value = python_class(value)

    if item["time"] is None:
        attr.Set(value)
    else:
        attr.Set(value, item["time"])
'''
"""어트리뷰트를 거는 pythonscript 본문.

`spec` 은 {prim, name, type, value, time, apply?} 딕셔너리의 리스트다. 항목 하나가
속성 하나이고, 리스트 전체가 노드 하나다(set_usd_attribute 의 values). 라이트
속성도 결국 어트리뷰트라서 이 경로로 쓴다. `apply` 가 있으면 그 API 스키마(예:
ShapingAPI)를 먼저 적용한다 - 셰이핑·섀도 속성은 API 가 붙어 있어야 렌더러가 읽는다.
어느 API 를 적용할지는 툴이 스키마 레지스트리로 정해 spec 에 적어 둔다(생성 코드는
이 팩을 import 하지 않는다). `hou.NodeError` 가 쿡 에러로 노드에 뜬다.
"""


def attr_spec(
    primpath: str,
    name: str,
    type_name: str,
    value: Any,
    time: float | None = None,
    apply: str | None = None,
) -> dict[str, Any]:
    """SET_ATTR_BODY 가 먹는 항목 하나."""
    spec = {
        "prim": primpath,
        "name": name,
        "type": type_name,
        "value": value,
        "time": time,
    }
    if apply:
        spec["apply"] = apply
    return spec


def author_attributes(
    lop: hou.LopNode, name: str, comment: str, spec: list[dict[str, Any]]
) -> dict[str, Any]:
    """어트리뷰트 여러 개를 한 노드로 건다."""
    return author_python(lop, name, comment, python_lop_code(SET_ATTR_BODY, spec))


def node_report(node: hou.LopNode, extra: dict[str, Any] | None = None) -> dict[str, Any]:
    """만든 노드를 돌려줄 때 쓰는 공통 보고. 경고·에러를 반드시 함께 준다."""
    report: dict[str, Any] = {
        "node": node.path(),
        "type": node.type().name(),
        "comment": node.comment(),
        "errors": list(node.errors()),
        "warnings": list(node.warnings()),
    }
    if extra:
        report.update(extra)
    return report


# ---- USD 이름으로 LOP 파라미터 걸기 ------------------------------------

CONTROL_SUFFIX = "_control"
"""LOP 파라미터마다 붙는 짝 메뉴의 접미사. set / setnotauthored / block / none 등.

`none` 이면 값을 아무리 넣어도 스테이지에 쓰이지 않는다. 섀도 속성
(`inputs:shadow:*`)과 Karma 전용 속성은 기본값이 `none` 이다(22.0.368 실측).
짝 이름은 USD 이름에 접미사를 붙여 **인코딩한 것**이다:
`hou.text.encode("inputs:intensity_control")` -> `xn__inputsintensity_control_jeb`.
"""


def usd_parm_names(node: hou.Node) -> dict[str, str]:
    """노드의 파라미터 이름 -> 디코딩한 USD 이름. `_control` 짝은 뺀다."""
    names: dict[str, str] = {}
    for parm_tuple in node.parmTuples():
        name = parm_tuple.name()
        decoded = hou.text.decode(name) if name.startswith("xn__") else name
        if decoded.endswith(CONTROL_SUFFIX):
            continue
        names[name] = decoded
    return names


def _parm_hint(node: hou.Node, usd_name: str) -> str:
    """없는 USD 이름을 받았을 때 가까운 이름을 인코딩 규칙과 함께 알려 준다."""
    decoded = sorted(set(usd_parm_names(node).values()))
    close = difflib.get_close_matches(usd_name, decoded, n=5, cutoff=0.5)
    listed = ", ".join(
        f"{name} (parm {hou.text.encode(name)})" for name in close
    ) or "(nothing similar)"
    return (
        f"{node.type().name()} has no parameter for USD attribute {usd_name!r}. "
        f"LOP parameter names are the USD names punycode-encoded "
        f"(hou.text.encode: {usd_name!r} -> {hou.text.encode(usd_name)!r}). "
        f"Closest: {listed}. If this node type lacks the attribute, author it "
        f"directly on the stage with set_usd_attribute."
    )


def set_usd_parm(node: hou.Node, usd_name: str, value: Any) -> dict[str, Any]:
    """USD 속성 이름으로 LOP 파라미터를 걸고, 짝 `_control` 을 set 으로 올린다.

    인코딩된 이름(`xn__inputsintensity_i0a`)을 하드코딩하지 않고
    `hou.text.encode` 로 만든다. 벡터는 `parmTuple` 로 건다. 무엇을 걸었는지
    (인코딩된 이름, control 전후) 돌려준다.
    """
    encoded = hou.text.encode(usd_name)
    if isinstance(value, (list, tuple)):
        target = node.parmTuple(encoded)
        if target is None:
            raise ValueError(_parm_hint(node, usd_name))
        if len(target) != len(value):
            raise ValueError(
                f"{usd_name!r} is a parameter with {len(target)} components. "
                f"Received: {list(value)!r}"
            )
        target.set(tuple(value))
    else:
        target = node.parm(encoded)
        if target is None:
            tuple_parm = node.parmTuple(encoded)
            if tuple_parm is not None:
                raise ValueError(
                    f"{usd_name!r} is a vector parameter. Pass a list "
                    f"({len(tuple_parm)} components)."
                )
            raise ValueError(_parm_hint(node, usd_name))
        target.set(value)

    report: dict[str, Any] = {"usd": usd_name, "parm": encoded, "control": None}
    control = node.parm(hou.text.encode(usd_name + CONTROL_SUFFIX))
    if control is not None:
        before = control.evalAsString()
        if before != "set":
            control.set("set")
        report["control"] = {"parm": control.name(), "was": before, "now": "set"}
    return report


# ---- 프림 선택과 바운드 --------------------------------------------------


def expand_pattern(
    node: hou.LopNode, pattern: str, include_inactive: bool = True
) -> list[str]:
    """Houdini 프림 패턴을 실제 프림 경로 목록으로. 비면 무엇을 할지 알려 준다."""
    rule = hou.LopSelectionRule()
    rule.setPathPattern(pattern)
    rule.setTraversalDemands(
        hou.lopTraversalDemands.NoDemands
        if include_inactive
        else hou.lopTraversalDemands.Default
    )
    try:
        paths = [str(p) for p in rule.expandedPaths(node)]
    except hou.Error as exc:
        raise ValueError(
            f"Could not expand the pattern: {pattern!r} ({exc}). "
            f"Use a form like '/world/ball', '/world/**' or '%type:Mesh'."
        ) from exc
    if not paths:
        raise ValueError(
            f"No prim on the {node.path()} stage matches {pattern!r}. "
            f"Check real paths first with find_prims or list_prims."
        )
    return paths


def world_bound(stage, paths: list[str], frame: float | None = None):
    """프림들의 월드 바운드 합. [min, max, center, radius] 또는 비었으면 None.

    radius 는 바운드 대각선의 절반 - 이 구 하나가 대상을 전부 담는다.
    """
    from pxr import Gf, Usd, UsdGeom

    time = Usd.TimeCode(frame) if frame is not None else Usd.TimeCode.Default()
    cache = UsdGeom.BBoxCache(time, [UsdGeom.Tokens.default_, UsdGeom.Tokens.render])
    total = Gf.Range3d()
    for path in paths:
        prim = (
            stage.GetPseudoRoot() if path in ("", "/") else stage.GetPrimAtPath(path)
        )
        if not prim:
            continue
        rng = cache.ComputeWorldBound(prim).ComputeAlignedRange()
        if not rng.IsEmpty():
            total.UnionWith(rng)
    if total.IsEmpty():
        return None
    lo, hi = total.GetMin(), total.GetMax()
    center = (lo + hi) * 0.5
    radius = max((hi - lo).GetLength() * 0.5, 1e-6)
    return [list(lo), list(hi), list(center), radius]


def up_vector(stage) -> tuple[float, float, float]:
    """스테이지 up axis 의 단위 벡터. Houdini 기본은 Y 다."""
    from pxr import UsdGeom

    if UsdGeom.GetStageUpAxis(stage) == UsdGeom.Tokens.z:
        return (0.0, 0.0, 1.0)
    return (0.0, 1.0, 0.0)


def look_at_rotation(eye, target, up) -> list[float]:
    """-Z 축이 eye 에서 target 을 보게 하는 회전 [rx, ry, rz] (도, xyz 순서).

    카메라와 라이트 모두 로컬 -Z 로 본다. LOP 의 기본 변환 순서(srt, xyz)와 같은
    순서로 뽑는다(22.0.368 실측: +Z 에서 원점을 보면 [0, 0, 0]).
    """
    matrix = hou.hmath.buildRotateLookAt(
        hou.Vector3(eye), hou.Vector3(target), hou.Vector3(up)
    )
    return list(matrix.extractRotates(transform_order="srt", rotate_order="xyz"))


def set_xform_parms(
    node: hou.Node, translate: list[float] | None, rotate: list[float] | None
) -> None:
    """LOP 의 변환 파라미터(tx..rz)를 건다. 벡터는 성분 이름으로 건다."""
    for values, parms in (
        (translate, ("tx", "ty", "tz")),
        (rotate, ("rx", "ry", "rz")),
    ):
        if values is None:
            continue
        if len(values) != 3:
            raise ValueError(
                f"translate and rotate must each have exactly three values: {values!r}"
            )
        for value, parm in zip(values, parms):
            node.parm(parm).set(float(value))
