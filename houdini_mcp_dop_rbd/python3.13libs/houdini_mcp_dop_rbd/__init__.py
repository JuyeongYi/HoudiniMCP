"""RBD specialist tools: inspect fracture pieces before a sim and read RBD simulations frame by frame. Targets Bullet RBD Solver DOPs inside a dopnet only.

    diagnose      rbd_piece_stats(시뮬 전 조각 점검), rbd_sim_report(프레임별 시뮬 읽기)
    constraints   rbd_constraint_stats(제약 종류·강도·조각별 연결 수)

houdini_mcp_dop 은 솔버를 가리지 않는 것을 담고, RBD 에만 뜻이 있는 것은 여기에
둔다(프로젝트 CLAUDE.md 의 팩 분리 규칙). 대상은 dopnet 안의 Bullet RBD Solver
DOP 뿐이다(확정 결정) - SOP 레벨 "RBD Bullet Solver" SOP 은 안에 DOP 을 통째로
감춰 dopnet 진단으로 못 보므로 받지 않는다(`_common._require_sop` 가 거절한다).

이 팩은 다른 툴 팩을 import 하지 않는다(houdini_mcp_base 포함 - 확정 결정).
필요한 헬퍼는 이 팩 안의 `_common.py` 에 둔다. 코드 중복은 허용해도 MCP 툴
중복은 허용하지 않는다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = ("diagnose", "constraints")
