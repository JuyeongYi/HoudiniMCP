"""Rigging tools: skeletons, skin weights, APEX rig graphs, character FBX, motion clips, retargeting, rig validation.

    skeleton   조인트를 만들고 계층을 읽고 포즈를 건다(kinefx::rigpose)
    skin       스킨 웨이트를 만들고 numpy 로 분석하고 고치고 디폼한다
    apexgraph  APEX 리그 그래프를 읽고 코드로 되돌리고, APEX 스크립트로 다시 쓴다
    character  FBX 캐릭터를 들여오고(3출력 검증) ROP 으로 내보낸다
    motion     스켈레톤 애니메이션을 MotionClip 으로 굽고 요약한다
    retarget   rigmatchpose -> mappoints -> fullbodyik 체인을 만들고 결과를 잰다
    check      validate_rig — 리그가 맞는지 검사한다

이 팩이 기존 구현과 갈라지는 지점은 둘이다.

1. **검증한다.** 조사한 기존 MCP 구현 다섯 중 리그가 맞는지 보는 것이 하나도
   없다. `validate_rig` 가 계층·이름·조인트 방향·웨이트 합·바인드 포즈를
   numpy 로 한 번에 검사하고, 지적마다 다음에 무엇을 할지 알려 준다.
   `retarget_report` 는 리타깃 결과를 프레임별로 잰다.
2. **APEX 를 쓴다.** 기존 다섯은 전부 KineFX SOP 노드를 놓는 수준에 머문다.
   `apex_rig_script` 는 리그 그래프를 APEX 스크립트 코드로 디컴파일하고,
   `apex_script_apply` 는 고친 코드를 다시 컴파일해 에러를 돌려준다.

**경계** — KineFX 애니메이션(FBX 캐릭터 임포트·MotionClip·리타깃·캐릭터 FBX
내보내기)은 이 팩이 맡는다. 데이터가 SOP 스켈레톤이기 때문이다. CHOP 채널과 그
분석(channel_stats 등)은 `houdini_mcp_chop` 이 맡는다.

다른 툴 팩(`houdini_mcp_base` 포함)을 import 하지 않는다. 필요한 헬퍼는
`_common.py`, `_output.py` 에 있다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "skeleton",
    "skin",
    "apexgraph",
    "character",
    "motion",
    "retarget",
    "check",
)
