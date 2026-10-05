"""LOP / Solaris / USD tools: query and edit the composed USD stage (prims, attributes, layers, composition arcs, layout, cameras, lights, validation).

Works on the composed stage from `hou.LopNode.stage()` rather than LOP node parameters, so results reflect the actual values after sublayers, references, payloads, variants and inherits are combined.

    stage        스테이지 조회 - 요약, 계층, 검색, 프림 상세(라이트면 light 섹션)
    schema       USD 스키마 조회 - 프림 타입·API 스키마와 그 속성
    attrs        USD 어트리뷰트 읽기·쓰기 - 여러 개를 노드 하나로, 정의한 API 스키마 적용
    layers       레이어 스택과 값의 출처 추적 (prim_origin)
    composition  컴포지션 아크 - 레퍼런스·페이로드·서브레이어·배리언트
    layout       레이아웃 쓰기 - 프림 변환, 활성/비활성, SOP 들여오기
    camera       USD 카메라 만들기와 프레이밍
    lights       UsdLux 라이트 - 목록·만들기·링킹 (값 읽기는 prim_info, 고치기는 set_usd_attribute)
    lightrig     검증용 기본 조명(대상·카메라 기준 3점 + 돔)
    check        스테이지 검증

툴이 없는 공용 헬퍼는 TOOL_MODULES 에 넣지 않는다: usdcommon, _paths(경로),
_schemas(스키마 레지스트리), _lightcommon(라이트 요약·prim_info 의 light 섹션).
이 팩은 다른 툴 팩을 import 하지 않는다(팩 독립).

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "stage",
    "schema",
    "attrs",
    "layers",
    "composition",
    "layout",
    "camera",
    "lights",
    "lightrig",
    "check",
)
