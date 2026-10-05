"""Foundation tools used in every context: scene and node inspection, node creation and wiring, parameters, errors, geometry stats, viewport, ROPs and scripting.

어떤 컨텍스트에서 무엇을 하든 쓰이는 것들을 담는다. 모듈로만 나눈다.

    info       씬·노드·그래프 조회 - 포트, 직접 연결과 간접 참조까지 한 그래프로
    edit       네트워크 종류를 가리지 않는 노드 생성·조작·연결·플래그·락
    annotate   그래프를 사람이 읽게 - 노드 색·모양·위치, 네트워크 박스, 스티키 노트
    build      노드 여럿을 파라미터·연결까지 한 번에 원자적으로 만든다
    parms      파라미터 조회 - 이름·라벨 검색, 인스턴스 메뉴, 램프 값
    parmedit   파라미터 자체를 고친다 - 스페어, 링크, 잠금, 되돌리기, 버튼, 램프
    presets    노드 파라미터 프리셋 찾기·적용
    transform  노드 변환과 OBJ 계층 - world/parm/local/pre 를 갈라서 본다
    context    노드 하나의 의존 관계 - 직접 연결뿐 아니라 간접 참조까지, 양방향
    explain    노드 하나를 종합 설명 - 다섯 번 부르던 것을 한 번으로
    analyze    네트워크 전체를 훑는다 - 요약, 쿡 순서, 비싼 노드, 스냅샷 비교
    geometry   지오메트리 개수·어트리뷰트·그룹 - 프레임 지정 가능
    geostats   분포 통계, 그룹 멤버, 프림 인트린식, 시간에 따른 추이
    cache      디스크 캐시 - 쓰고, 최신인지 보고, 지운다
    rop        ROP 실행 - 타입을 가리지 않고 굽고 결과 파일을 확인한다. 긴 작업은 백그라운드로
    jobs       백그라운드 작업 상태·취소 - 어느 팩이 띄웠든 잡 파일로 본다
    viewport   뷰포트 캡처·시점·표시 옵션 - 만든 결과를 눈으로 확인한다
    video      프레임을 영상으로 굽고 A/B 비교 영상을 만든다 - FFMPEG_BIN_PATH 의 외부 ffmpeg
    volumes    볼륨 필드를 위치로 읽고, 두 필드를 견준다 - SOP 볼륨·VDB 와 COP 레이어
    measure    VEX 스니펫으로 무엇이든 재서 통계로 - 씬을 바꾸지 않는다(파라미터는 잠시 바꿨다 되돌림)
    visualize  어트리뷰트 비주얼라이저 - 값이 어떻게 퍼져 있는지 색으로 본다
    nodetypes  노드 타입 카탈로그와 도움말 - 무엇을 만들 수 있는지 먼저 본다
    scene      씬 파일 저장·열기, 프레임 범위
    deps       씬의 파일 참조 - 목록·이식성 판정·수집·경로 치환
    takes      테이크 - 파라미터 변형을 갈라 두고 오간다
    diagnose   에러·경고 조회와 쿡, 안 쓰는 노드 정리
    anim       파라미터 식과 키프레임
    history    Undo / Redo 와 쿡 업데이트 모드
    execute    툴로 안 되는 일을 하는 탈출구. 마지막 수단이다

툴이 없는 모듈은 TOOL_MODULES 에 넣지 않는다.

    _common       base 모듈이 함께 쓰는 헬퍼(노드 찾기, 순회, 후보 제시, 지오메트리, type info, 박스·노트 판독)
    _nodeops      노드 생성·연결·보고 헬퍼 - edit(create_node 등)과 build(create_network)가 함께 쓴다
    _stats        분포 통계(min/max/분위수/히스토그램) - geostats 와 measure 가 함께 쓴다
    _vexrun       VEX 스니펫을 노드 없이 돌리는 Attribute VOP verb - volumes 와 measure 가 함께 쓴다
    _ports        노드 입출력 포트(이름·라벨·데이터 타입·연결), 이름->번호, VOP/COP 타입 검사
    parmset       파라미터에 값을 거는 엔진(메뉴 검증, 벡터, 후보, 경고)
    helpdocs      $HFS/houdini/help/nodes.zip 의 노드 도움말과 Tab 메뉴 색인
    parmtemplate  hou.ParmTemplate 을 만드는 공통 헬퍼
    paths         경로 전개·원문 보존·시퀀스·$HFS
    ffmpeg        외부 ffmpeg 찾기·실행·인코더 선택·drawtext·ffprobe 검증

다른 툴 팩은 이 팩을 import 하지 않는다(팩은 서로 독립이다). paths·rop·parmtemplate
같은 헬퍼가 필요하면 자기 팩으로 복사한다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
"""

TOOL_MODULES = (
    "info",
    "edit",
    "annotate",
    "build",
    "parms",
    "parmedit",
    "presets",
    "transform",
    "context",
    "explain",
    "analyze",
    "geometry",
    "geostats",
    "volumes",
    "measure",
    "cache",
    "rop",
    "jobs",
    "viewport",
    "video",
    "visualize",
    "nodetypes",
    "scene",
    "deps",
    "takes",
    "diagnose",
    "anim",
    "history",
    "execute",
)
