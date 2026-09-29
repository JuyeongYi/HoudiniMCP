"""SOP tool pack: create, edit and inspect geometry.

컨텍스트를 가리지 않는 조회(`geometry_stats`, `list_attributes`, `attrib_stats`,
`group_members`, `prim_intrinsics` 등)는 `houdini_mcp_base` 의 geometry 모듈에
있다. 여기는 SOP 에서만 의미가 있는 것을 담는다. 이 팩은 base 를 import 하지
않는다 — 팩은 서로 독립이다.

    create     프리미티브·커브 생성, 포인트에 복사
    polyedit   폴리곤 편집 — 베벨·익스트루드·브리지·리볼브·불리언
    topology   토폴로지 변환 — 컨버트·삼각화·리메시·감면·트랜스폼·삭제
    attribs    어트리뷰트 — 노멀, 어트리뷰트 생성, 분석용 .npy 덤프
    groups     그룹 생성
    uv         UV 투영·자동 UV·UV 품질 리포트
    loops      루프 블록(For-Each / 반복)
    check      기존 SOP 검사 — 메시 유효성, 쿡 전후 비교
    query      근접 질의·레이 교차·볼륨

이 팩의 조작 툴은 노드를 만들고 끝내지 않는다. 반드시 쿡해서 전후 통계를 비교해
돌려준다. 모델이 "베벨이 먹었는지"를 다시 묻지 않아도 되게 하기 위해서다.
실패하면 그 호출이 만든 노드를 지우고 디스플레이 플래그를 되돌린다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "create",
    "polyedit",
    "topology",
    "attribs",
    "groups",
    "uv",
    "loops",
    "check",
    "query",
)
