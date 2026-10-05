"""SOP tool pack: merge and copy to points, loop blocks, attributes with explicit type
info, and checks (mesh validity, UV quality, before/after cook reports, nearest/ray/volume
queries). Single-node edits such as bevel, extrude, transform, boolean or UV projection
need no tool here: use create_node + set_parms (base).

컨텍스트를 가리지 않는 조회(`geometry_stats`, `list_attributes`, `attrib_stats`,
`group_members`, `prim_intrinsics` 등)는 `houdini_mcp_base` 의 geometry 모듈로 옮겼다.
여기는 SOP 에서만 의미가 있는 것을 담는다. 이 팩은 base 를 import 하지 않는다 —
팩은 서로 독립이다.

노드 하나를 놓고 파라미터를 거는 것이 전부인 얇은 래퍼(프리미티브·커브 생성, 베벨,
익스트루드, 브리지, 리볼브, 불리언, 컨버트, 삼각화, 리메시, 감면, 트랜스폼, 삭제, 노멀,
그룹, UV 투영·자동 UV)는 두지 않는다. base 의 create_node + set_parms 로 모두 된다.
자주 쓰거나 노드 하나로 끝나지 않는 지식이 있는 것만 남긴다.

    create     포인트에 복사, SOP 합치기(merge)
    attribs    어트리뷰트 만들기 — 클래스·데이터 타입·타입 정보를 원소마다 받아 detail wrangle
               하나로(attribcreate 는 행렬·int 타입 정보를 못 건다), 분석용 .npy 덤프
    typeinfo   이미 있는 어트리뷰트의 타입 정보 고치기(detail wrangle 하나)

툴이 없는 모듈:

    _attribtypes  타입 정보 어휘(VEX 이름 12개)·맞는 데이터 모양·HOM 판독 - attribs 와 typeinfo 가 쓴다
    uv         UV 품질 리포트
    loops      루프 블록(For-Each / 반복)
    check      기존 SOP 검사 — 메시 유효성, 쿡 전후 비교
    query      근접 질의·레이 교차·볼륨

이 팩의 조작 툴은 노드를 만들고 끝내지 않는다. 반드시 쿡해서 전후 통계를 비교해
돌려준다. 모델이 "먹었는지"를 다시 묻지 않아도 되게 하기 위해서다.
실패하면 그 호출이 만든 노드를 지우고 디스플레이 플래그를 되돌린다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "create",
    "attribs",
    "typeinfo",
    "uv",
    "loops",
    "check",
    "query",
)
