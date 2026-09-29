"""Solver-agnostic DOP tools: build a dopnet simulation, run it, and inspect what happened. Works on dopnet DOPs only; SOP-level solvers (Pyro/Vellum/FLIP/RBD Bullet Solver SOP) are not supported.

시뮬레이션은 dopnet 기반 DOP 으로만 다룬다. 솔버별 전문(파이로 형상 제어, FLIP 화이트워터
·메시화, RBD 프랙처)은 하위 팩의 일이고, 여기는 솔버를 가리지 않는 공통 층이다.

    setup    dopnet 생성, 오브젝트 편입, 힘 추가, 레시피 표 조회
    sources  DOP 레벨 소스 연결(Volume / POP / Vellum Source)
    objects  시뮬 오브젝트·릴레이션십·솔버 구성 조회
    fields   볼륨 필드 목록과 통계 — 복셀을 통째로 넘기지 않는다
    run      프레임 진행, 저해상도 시험 주행, 리셋, 메모리
    cache    Dynamics ROP 으로 .sim 굽기, 되읽기, 상태
    check    돌리기 전에 무엇이 빠졌는지 찾는다

툴이 없는 헬퍼: `_common`(노드 해석과 조립, dopnet 구조), `_recipes`(오브젝트 타입별
솔버·소스·되읽기 표), `_state`(쿡된 결과 읽기, 프레임 리포트), `_paths`·`_rop`
(경로와 ROP 실행 — base 에서 복사해 왔다. 팩끼리 import 하지 않는다).

이 팩의 셋업 툴은 블랙박스 매크로가 아니다. 만든 노드마다 역할과 건 파라미터,
그리고 다음에 무엇을 하면 되는지를 함께 돌려준다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "setup",
    "sources",
    "objects",
    "fields",
    "run",
    "cache",
    "check",
)
