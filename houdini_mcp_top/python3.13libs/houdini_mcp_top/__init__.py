"""TOP (PDG) tools: cook TOP networks (foreground, session-async or background hython), count work items by state, inspect why work items failed, and list schedulers. Building TOP networks is done with the base create_node / connect_nodes / set_parms.

    cook       cook_top(generate/cook/dirty/cancel, 앞창·세션 비동기·백그라운드),
               top_status(상태별 워크아이템 수, 스케줄러, 노드 에러)
    workitems  failed_work_items(실패 항목을 같은 원인끼리 묶어 로그 꼬리와 함께),
               work_item_info(어트리뷰트, 출력 파일, 커맨드, 로그)
    scheduler  list_schedulers(스케줄러 종류, 슬롯, 지금 도는 작업 수)

TOP 네트워크를 짓는 것은 base 의 create_node / connect_nodes / set_parms 가 한다.
이 팩은 PDG 에만 있는 것 - 쿡과 워크아이템 - 만 다룬다.

`_pdg`, `_jobs` 는 툴이 아닌 헬퍼다. `_pdg` 는 houdini_mcp 를 import 하지 않아서
백그라운드 hython 프로세스도 같은 코드로 결과를 요약한다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = ("cook", "workitems", "scheduler")
