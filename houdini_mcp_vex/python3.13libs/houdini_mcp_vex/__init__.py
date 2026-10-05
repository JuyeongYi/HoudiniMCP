"""VEX tools: write wrangles, compile-check VEX without nodes (vcc), look up VEX functions, diagnose OpenCL kernels.

VEX 코드를 쓰고, **컴파일해 보고**, 진단한다. 핵심은 검증에 노드를 쓰지 않는
것이다. Houdini 는 VEX 컴파일러를 `$HFS/bin/vcc` 에 실행 파일로 갖고 있으므로,
씬을 건드리지 않고 줄·열 번호까지 정확한 진단을 받을 수 있다. OpenCL 커널은
그런 독립 실행 파일이 없어 노드를 쿡해야 진단할 수 있다 - diagnose_opencl 이
그 예외다.

다른 툴 팩(`houdini_mcp_base` 포함)을 import 하지 않는다 - `_common.py` 가
필요한 경로 헬퍼를 자체적으로 들고 있다.

    _common    경로 헬퍼(vcc include 경로, OpenCL kernelfile) - houdini_mcp_base.paths
               에서 이 팩이 쓰는 만큼만 옮겨 왔다 (툴 없음)
    compiler   vcc 발견·호출·진단 파싱 (툴 없음)
    snippet    wrangle 의 @어트리뷰트 문법을 순수 VEX 로 옮기는 번역기 (툴 없음)
    helpdocs   설치본 도움말 zip(vex.zip, expressions.zip)에서 함수 요약·인자
               이름을 뽑는다 - vcc 는 타입 시그니처만 주고 이름·요약이 없다 (툴 없음)
    validate   validate_vex - 노드를 만들지 않는 검증(입력을 주면 대조도 한다)
    wrangle    create_wrangle, update_wrangle, list_wrangles, diagnose_wrangle
    channels   ch() 계열 호출의 스페어 파라미터 자동 생성·참조 확인, 어트리뷰트 통계 (툴 없음)
    typeinfo   wrangle 이 새로 만든 위치·방향류 어트리뷰트에 type info 가 빠졌는지 검사 -
               create_wrangle/update_wrangle 이 거절하고 create_attributes 를 안내한다 (툴 없음)
    reference  list_vex_contexts, vex_function_info(name 또는 query 로 찾는다 -
               2026-09 에 search_vex_functions 를 흡수), expression_function_info -
               VEX/HScript 식 언어 자체의 레퍼런스
    opencl     diagnose_opencl - OpenCL SOP 커널 진단

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다. 툴이 없는 모듈은
목록에 없다 - 툴 모듈이 알아서 import 한다.
"""

TOOL_MODULES = (
    "validate",
    "wrangle",
    "reference",
    "opencl",
)
