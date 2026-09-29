"""CHOP channel analysis, filtering, transfer (CHOP <-> parameters) and channel/audio files. Channels come back as analysis results (stats, spikes, loops), not raw sample lists. KineFX animation is in the rig package.

KineFX 애니메이션(FBX 캐릭터 임포트·MotionClip·리타깃·캐릭터 FBX 내보내기)은
이 팩의 몫이 아니다 — `houdini_mcp_rig` 가 스켈레톤·MotionClip·APEX 그래프와
함께 맡는다. 이 팩은 채널 분석·필터·전달(CHOP<->파라미터)·파일(오디오 포함)만
다룬다. 파라미터 하나에 키를 찍고 읽고 지우는 것은 `houdini_mcp_base` 의
anim 모듈에 있다. CHOP 네트워크·노드를 만드는 것도 이 팩의 몫이 아니다 —
`houdini_mcp_base` 의 `create_node` 가 어느 컨텍스트에서든 노드를 만든다
(`create_node(node_type="chopnet")`, CHOP 노드는 `report=True` 로 채널
요약까지 받는다).

    build      CHOP 뒤에 필터 적용 (전후 통계 비교)
    data       채널 목록·통계(루프·튐 판정 포함)·샘플 — numpy 벌크 경로
    transfer   CHOP <-> 파라미터 (키로 굽기, 파라미터 끌어오기, 익스포트 플래그)
    files      Houdini 채널 파일 입출력 (.clip/.bclip, .chan/.bchan, .wav/.aiff 오디오 분석)
    bake       파라미터의 식을 키프레임으로 굽고 값이 같은지 검증

샘플을 하나씩 파지 않는다. `hou.Track.allSamples()` 가 범위를 통째로 주고,
numpy 가 그것을 압축한다. 실측으로 240샘플에 360배 차이가 난다.

이 팩은 다른 툴 팩(`houdini_mcp_base` 포함)을 import 하지 않는다. 쓰는 경로·
ROP 헬퍼는 `_paths.py`/`_common.py` 에 복사해 두었다(결정 1 — 팩은 완전히
독립이다). `houdini_mcp` 의 레지스트리·`undoable` 만 import 한다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "build",
    "data",
    "transfer",
    "files",
    "bake",
)
