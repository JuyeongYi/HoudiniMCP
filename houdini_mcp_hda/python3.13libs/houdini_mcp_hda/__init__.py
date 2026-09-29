"""HDA authoring and management tools: bake subnets into digital assets, build
their interface, install them and keep them under version control.

    create      서브넷 → HDA, 정의 복사
    interface   HDA **정의**의 파라미터 인터페이스 — 추가·승격·수정·삭제·재배치
    edit_loop   내용물 편집 루프 — 서브넷 묶기, 잠금 해제, 정의에 다시 굽기
    sections    정의 안의 섹션 — PythonModule, OnCreated 등 콜백 스크립트
    manage      설치·해제·리로드·조회·Tab 메뉴/입력 개수 옵션
    vcs         Git 친화 디렉토리로 펼치고 다시 접기
    check       인스턴스를 실제로 놓고 쿡해서 검증(입력 와이어링 포함)

`houdini_mcp_base` 의 parmedit 과 경계가 다르다. 거기는 **노드 인스턴스 하나**에
스페어 파라미터를 붙인다(그 노드에만 남는다). 여기는 **HDA 정의**의 인터페이스를
고친다(그 타입의 모든 인스턴스가 함께 바뀌고 .hda 파일에 저장된다).

파라미터 템플릿을 만드는 일은 이 팩의 `parmtemplate` 헬퍼가 한다(base 에서 복사했다 -
팩은 서로 import 하지 않는다).
DialogScript 문자열을 손으로 조립하지 않는다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "create",
    "interface",
    "edit_loop",
    "sections",
    "manage",
    "vcs",
    "check",
)
