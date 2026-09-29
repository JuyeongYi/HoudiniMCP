# houdini_mcp_base

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 전체 팩 목록과 설치는
> [저장소 README](../README.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_base.json` |
| requires | `houdini_mcp` |
| 툴 | 103개 |
| 모듈 (`TOOL_MODULES`) | `info`, `edit`, `parms`, `parmedit`, `presets`, `transform`, `context`, `explain`, `analyze`, `geometry`, `geostats`, `cache`, `rop`, `jobs`, `viewport`, `video`, `visualize`, `nodetypes`, `catalog`, `scene`, `deps`, `takes`, `diagnose`, `anim`, `execute` |

## 개요

```text
모든 작업의 토대가 되는 툴 팩.

어떤 컨텍스트에서 무엇을 하든 쓰이는 것들을 담는다. 모듈로만 나눈다.

    info       씬·노드·그래프 조회 - 포트, 직접 연결과 간접 참조까지 한 그래프로
    edit       네트워크 종류를 가리지 않는 노드 생성·조작·연결·플래그·락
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
    visualize  어트리뷰트 비주얼라이저 - 값이 어떻게 퍼져 있는지 색으로 본다
    nodetypes  노드 타입 카탈로그와 도움말 - 무엇을 만들 수 있는지 먼저 본다
    catalog    툴 팩과 툴 카탈로그 - 무슨 기능이 있는지
    scene      씬 파일 저장·열기, 프레임 범위
    deps       씬의 파일 참조 - 목록·이식성 판정·수집·경로 치환
    takes      테이크 - 파라미터 변형을 갈라 두고 오간다
    diagnose   에러·경고 조회와 쿡, 안 쓰는 노드 정리
    anim       파라미터 식과 키프레임
    execute    툴로 안 되는 일을 하는 탈출구. 마지막 수단이다

툴이 없는 모듈은 TOOL_MODULES 에 넣지 않는다.

    _common       base 모듈이 함께 쓰는 헬퍼(노드 찾기, 순회, 후보 제시, 지오메트리)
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
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`scene_info`](#scene_info) | `info` | 현재 씬 파일·저장 상태·FPS·프레임 범위와 Houdini 버전·라이선스. 작업을 시작할 때 부른다. |  |
| [`list_children`](#list_children) | `info` | 주어진 네트워크 아래 자식 노드들을 코멘트와 함께 나열한다. |  |
| [`node_info`](#node_info) | `info` | 노드 하나의 타입, 부모, 자식 수, 플래그, 연결 상태, 입출력 포트. |  |
| [`find_nodes`](#find_nodes) | `info` | 패턴으로 노드를 찾는다. 코멘트도 함께 준다. |  |
| [`network_graph`](#network_graph) | `info` | 네트워크의 노드와 연결을 한 번에 훑는다. 원하면 간접 참조까지. |  |
| [`create_node`](#create_node) | `edit` | 네트워크 안에 노드를 만든다. 파라미터·입력 연결·결과 확인까지 한 번에 한다. | ✓ |
| [`set_comment`](#set_comment) | `edit` | 노드 코멘트를 바꾼다. | ✓ |
| [`delete_node`](#delete_node) | `edit` | 노드를 지운다. | ✓ |
| [`rename_node`](#rename_node) | `edit` | 노드 이름을 바꾼다. | ✓ |
| [`set_parms`](#set_parms) | `edit` | 노드 파라미터를 건다. 건 뒤 실제로 들어간 값을 돌려준다. | ✓ |
| [`connect_nodes`](#connect_nodes) | `edit` | source 의 출력을 target 의 입력에 잇는다. 포트는 번호나 **이름**으로 준다. | ✓ |
| [`disconnect_input`](#disconnect_input) | `edit` | 노드의 입력 하나를 끊는다. 번호나 이름으로 준다. | ✓ |
| [`set_flags`](#set_flags) | `edit` | 노드 플래그를 건다. 준 것만 바뀐다. | ✓ |
| [`set_node_lock`](#set_node_lock) | `edit` | 노드의 쿡 결과를 굳힌다(하드/소프트 락). 파라미터 잠금은 lock_parm, HDA 잠금은 set_hda_editable. | ✓ |
| [`layout_children`](#layout_children) | `edit` | 네트워크 안 노드들을 보기 좋게 정렬한다. | ✓ |
| [`copy_node`](#copy_node) | `edit` | 노드를 복제한다. 파라미터와 내부 네트워크까지 함께 복사된다. | ✓ |
| [`reorder_inputs`](#reorder_inputs) | `edit` | 노드의 입력 순서를 바꾼다. | ✓ |
| [`set_node_appearance`](#set_node_appearance) | `edit` | 네트워크 뷰에서의 노드 색·위치·모양을 정한다. | ✓ |
| [`get_selection`](#get_selection) | `edit` | 지금 사용자가 네트워크 뷰에서 고른 노드들. |  |
| [`set_selection`](#set_selection) | `edit` | 네트워크 뷰의 선택을 바꾼다 - 경로 목록으로, 또는 패턴·타입으로 골라서. | ✓ |
| [`list_parms`](#list_parms) | `parms` | 노드의 파라미터를 이름·라벨·타입·현재 값과 함께 나열한다. 노드 코멘트도 준다. |  |
| [`parm_info`](#parm_info) | `parms` | 파라미터 하나를 자세히 본다. 기본값, 범위, 메뉴 항목과 종류, 도움말, 램프 키. |  |
| [`add_spare_parm`](#add_spare_parm) | `parmedit` | 노드에 스페어 파라미터를 붙인다. | ✓ |
| [`remove_spare_parm`](#remove_spare_parm) | `parmedit` | 스페어 파라미터를 뗀다. | ✓ |
| [`link_parms`](#link_parms) | `parmedit` | target 파라미터가 source 파라미터를 따라가도록 식을 건다. | ✓ |
| [`lock_parm`](#lock_parm) | `parmedit` | 파라미터를 잠그거나 푼다. | ✓ |
| [`revert_parm`](#revert_parm) | `parmedit` | 파라미터를 기본값으로 되돌린다. 되돌리기 전 값을 함께 돌려준다. | ✓ |
| [`press_button`](#press_button) | `parmedit` | 버튼 파라미터를 누른다. 누른 뒤 노드의 에러·경고를 돌려준다. | ✓ |
| [`set_ramp`](#set_ramp) | `parmedit` | 램프 파라미터를 키 목록으로 통째로 건다. 건 뒤의 램프를 같은 모양으로 돌려준다. | ✓ |
| [`list_node_presets`](#list_node_presets) | `presets` | 노드 타입에 딸린 파라미터 프리셋 이름들. 설치본 것과 사용자가 저장한 것 모두. |  |
| [`apply_node_preset`](#apply_node_preset) | `presets` | 노드에 파라미터 프리셋을 건다. 걸기 전후로 바뀐 파라미터를 돌려준다. | ✓ |
| [`get_transform`](#get_transform) | `transform` | 노드의 변환을 네 가지 공간으로 모두 본다. |  |
| [`set_transform`](#set_transform) | `transform` | OBJ 노드의 변환(t/r/s 파라미터)을 정한다. 준 것만 바뀐다. | ✓ |
| [`set_pivot`](#set_pivot) | `transform` | 회전·스케일의 중심점을 정한다. | ✓ |
| [`parent_node`](#parent_node) | `transform` | OBJ 노드를 다른 OBJ 노드에 붙인다. 부모가 움직이면 자식이 따라간다. | ✓ |
| [`unparent_node`](#unparent_node) | `transform` | OBJ 계층에서 부모를 뗀다. | ✓ |
| [`node_references`](#node_references) | `context` | 노드의 의존 관계를 본다 - 무엇을 쓰는지(uses), 누가 이것을 쓰는지(used_by). |  |
| [`explain_node`](#explain_node) | `explain` | 노드 하나를 종합해서 설명한다. 노드를 이해할 때 이걸 먼저 부른다. |  |
| [`network_overview`](#network_overview) | `analyze` | 네트워크가 어떻게 생겼는지 한눈에 본다. 씬을 처음 볼 때 부른다. |  |
| [`cook_chain`](#cook_chain) | `analyze` | 이 노드가 나오기까지 무엇이 어떤 순서로 쿡되는지 보여 준다. |  |
| [`find_expensive_nodes`](#find_expensive_nodes) | `analyze` | 어느 노드가 시간을 잡아먹는지 **실측값으로** 찾는다. |  |
| [`scene_snapshot`](#scene_snapshot) | `analyze` | 지금 상태를 떠 둔다. 나중에 `diff_scene` 으로 무엇이 바뀌었는지 본다. |  |
| [`diff_scene`](#diff_scene) | `analyze` | 스냅샷과 지금(또는 다른 스냅샷)을 비교한다. 무엇이 바뀌었는지 본다. |  |
| [`geometry_stats`](#geometry_stats) | `geometry` | 포인트·프리미티브·버텍스 수, 프림 종류별 개수, 바운딩 박스. |  |
| [`list_attributes`](#list_attributes) | `geometry` | 지오메트리의 어트리뷰트를 종류(point/prim/vertex/detail)별로 나열한다. |  |
| [`list_groups`](#list_groups) | `geometry` | 지오메트리의 그룹을 종류(point/prim/vertex/edge)별로, 멤버 수와 함께 나열한다. |  |
| [`attribute_values`](#attribute_values) | `geometry` | 어트리뷰트 값을 몇 개 읽어 본다. 포인트 위치는 name="P". |  |
| [`attrib_stats`](#attrib_stats) | `geostats` | 어트리뷰트 전체의 분포를 통계로 돌려준다. min/max/mean/std, 분위수, 히스토그램, NaN 수. |  |
| [`group_members`](#group_members) | `geostats` | 그룹에 무엇이 들었는지 돌려준다. 연속된 번호는 "12-340" 처럼 범위로 접는다. |  |
| [`prim_intrinsics`](#prim_intrinsics) | `geostats` | 프리미티브의 인트린식을 읽는다 - 면적, 부피, 패킹된 지오메트리의 트랜스폼 같은 것. |  |
| [`geometry_over_time`](#geometry_over_time) | `geostats` | 여러 프레임에서 요소 수·바운딩 박스·어트리뷰트 범위·NaN 추이를 한 번에 본다. |  |
| [`write_cache`](#write_cache) | `cache` | 지오메트리를 디스크에 캐시로 굽는다(File Cache SOP). 굽고 나서 파일이 생겼는지 확인해 준다. | ✓ |
| [`list_caches`](#list_caches) | `cache` | 씬에 있는 캐시 노드를 전부 찾는다. |  |
| [`cache_status`](#cache_status) | `cache` | 캐시가 있는지, 낡았는지 본다. |  |
| [`clear_cache`](#clear_cache) | `cache` | 캐시를 비운다. 메모리와 디스크는 따로 다룬다. |  |
| [`run_rop`](#run_rop) | `rop` | ROP 을 실행하고, 나온 파일을 열어 확인한다. 타입을 가리지 않는다 - 캐시·렌더·익스포트. | ✓ |
| [`job_status`](#job_status) | `jobs` | 백그라운드 작업(ROP·캐시·렌더·시뮬·TOP 쿡)의 상태. 끝났는지, 몇 %인지, 파일이 생겼는지. |  |
| [`cancel_job`](#cancel_job) | `jobs` | 백그라운드 작업을 끊는다. 어느 팩이 띄웠든 - ROP·캐시·렌더(start_render)·TOP 쿡. |  |
| [`viewport_snapshot`](#viewport_snapshot) | `viewport` | 현재 뷰포트를 캡처해서 그림으로 돌려준다. |  |
| [`viewport_sequence`](#viewport_sequence) | `viewport` | 여러 프레임을 한 장에 모아 캡처한다. 시간에 따라 무엇이 일어나는지 볼 때. |  |
| [`frame_node`](#frame_node) | `viewport` | 뷰포트를 특정 노드의 지오메트리에, 또는 path 를 비우면 씬 전체에 맞춘다. |  |
| [`viewport_info`](#viewport_info) | `viewport` | 현재 뷰포트의 이름, 크기, 카메라 상태, 지금 시점(피벗·거리·방위각·고도). |  |
| [`set_viewport_camera`](#set_viewport_camera) | `viewport` | 뷰포트를 카메라로 본다. 렌더가 실제로 무엇을 담는지 확인할 때 쓴다. |  |
| [`set_viewport_direction`](#set_viewport_direction) | `viewport` | 뷰포트를 정해진 직교 방향(top/front/...)이나 persp·uv 뷰로 바꾼다. 자유 각도는 set_view. |  |
| [`set_viewport_display`](#set_viewport_display) | `viewport` | 뷰포트가 지오메트리를 어떻게 그릴지 정한다. 셰이딩과 번호·노멀·백페이스 표시. |  |
| [`set_view`](#set_view) | `viewport` | 자유 시점을 각도·거리·바라볼 대상으로 정한다. 카메라 노드를 만들지 않는다. |  |
| [`set_viewport_renderer`](#set_viewport_renderer) | `viewport` | 뷰포트용 Hydra 렌더러를 바꾼다. 이름을 생략하면 고를 수 있는 것을 알려 준다. |  |
| [`list_panes`](#list_panes) | `viewport` | 지금 열려 있는 패널 탭들. 사용자가 무엇을 보고 있는지 알 수 있다. |  |
| [`set_current_network`](#set_current_network) | `viewport` | 네트워크 에디터가 보는 네트워크를 바꾼다. |  |
| [`make_video`](#make_video) | `video` | 카메라 OpenGL 렌더나 이미지 시퀀스를 영상 하나로 굽고, 다시 읽어 확인한다. |  |
| [`compare_videos`](#compare_videos) | `video` | 두 소스를 나란히(또는 위아래로) 붙인 A/B 비교 영상을 굽고, 다시 읽어 확인한다. |  |
| [`visualize_attribute`](#visualize_attribute) | `visualize` | 어트리뷰트를 뷰포트에 색으로 표시한다. | ✓ |
| [`list_visualizers`](#list_visualizers) | `visualize` | 씬 전역 비주얼라이저를 나열한다. |  |
| [`set_visualizer_active`](#set_visualizer_active) | `visualize` | 비주얼라이저를 켜거나 끈다. | ✓ |
| [`remove_visualizer`](#remove_visualizer) | `visualize` | 비주얼라이저를 지운다. | ✓ |
| [`list_node_types`](#list_node_types) | `nodetypes` | 카테고리에서 쓸 수 있는 노드 타입을 찾는다. 무슨 노드를 써야 할지 모를 때 먼저 부른다. |  |
| [`node_type_info`](#node_type_info) | `nodetypes` | 노드를 만들기 전에 그 타입의 파라미터·입출력·도움말을 본다. |  |
| [`list_packs`](#list_packs) | `catalog` | 로드된 툴 팩과 그 툴 이름, 로드에 실패한 모듈을 나열한다. |  |
| [`describe_tool`](#describe_tool) | `catalog` | 툴 하나의 전체 설명, 인자 스키마, 소속 팩, Undo 여부를 본다. |  |
| [`save_scene`](#save_scene) | `scene` | 씬을 저장한다. |  |
| [`load_scene`](#load_scene) | `scene` | 씬 파일을 연다. |  |
| [`new_scene`](#new_scene) | `scene` | 씬을 비우고 새로 시작한다. |  |
| [`set_frame_range`](#set_frame_range) | `scene` | 플레이바의 프레임 범위를 정한다. |  |
| [`list_dependencies`](#list_dependencies) | `deps` | 씬이 참조하는 외부 파일을 전부 나열하고, 실제로 있는지 확인한다. 이식성 판정도 한다. |  |
| [`collect_dependencies`](#collect_dependencies) | `deps` | 씬이 쓰는 파일을 한 디렉토리로 모은다. 원하면 씬이 그쪽을 보게 고친다. | ✓ |
| [`remap_paths`](#remap_paths) | `deps` | 파일 참조 경로의 일부를 바꾼다. 씬을 다른 기계로 옮길 때 쓴다. | ✓ |
| [`list_takes`](#list_takes) | `takes` | 씬의 테이크를 나열하고 지금 어느 것이 켜져 있는지 알려 준다. name 을 주면 그 테이크가 담은 파라미터를 본다. |  |
| [`create_take`](#create_take) | `takes` | 테이크를 만든다. | ✓ |
| [`set_current_take`](#set_current_take) | `takes` | 켜져 있는 테이크를 바꾼다. | ✓ |
| [`delete_take`](#delete_take) | `takes` | 테이크를 지운다. 그 테이크에만 있던 파라미터 값은 사라진다. | ✓ |
| [`take_include`](#take_include) | `takes` | 어떤 파라미터를 이 테이크에서 따로 움직이게 할지 정한다. | ✓ |
| [`node_errors`](#node_errors) | `diagnose` | 노드 하나의 에러와 경고를 읽기만 한다. 쿡하지 않는다 - 가장 가벼운 확인. |  |
| [`find_error_nodes`](#find_error_nodes) | `diagnose` | 범위 안에서 에러나 경고가 붙은 노드를 찾는다. 씬이 이상한데 어디가 문제인지 모를 때 먼저 부른다. |  |
| [`cook_node`](#cook_node) | `diagnose` | 노드를 쿡해서 실제로 계산되는지 확인한다. cook=False 면 쿡하지 않고 쿡 상태만 본다. |  |
| [`delete_unused`](#delete_unused) | `diagnose` | 결과에 기여하지 않는 노드를 찾고, dry_run=False 면 지운다. 기본은 목록만 준다. | ✓ |
| [`get_expression`](#get_expression) | `anim` | 파라미터에 걸린 식을 읽는다. |  |
| [`set_expression`](#set_expression) | `anim` | 파라미터에 식을 건다. | ✓ |
| [`clear_expression`](#clear_expression) | `anim` | 파라미터의 식과 키프레임을 떼고 보통 값으로 되돌린다. **키 애니메이션도 함께 지워진다.** | ✓ |
| [`set_keyframes`](#set_keyframes) | `anim` | 키프레임을 여러 개 한 번에 찍는다. 여러 파라미터·여러 프레임이 Undo 하나로 묶인다. | ✓ |
| [`get_keyframes`](#get_keyframes) | `anim` | 파라미터의 키프레임 목록. |  |
| [`delete_keyframes`](#delete_keyframes) | `anim` | 키프레임을 지운다. 범위를 주면 그 구간만. | ✓ |
| [`list_animated_parms`](#list_animated_parms) | `anim` | 노드에서 키프레임이나 식이 걸린 파라미터를 찾는다. |  |
| [`run_python`](#run_python) | `execute` | Houdini 안에서 Python 을 실행한다. 전용 툴로 안 될 때만 쓴다. | ✓ |

## 모듈별 상세

### `info`

씬과 노드 그래프의 정보를 읽는 툴들.

#### scene_info

```python
scene_info()
```

현재 씬 파일·저장 상태·FPS·프레임 범위와 Houdini 버전·라이선스. 작업을 시작할 때 부른다.

#### list_children

```python
list_children(path: str = '/obj')
```

주어진 네트워크 아래 자식 노드들을 코멘트와 함께 나열한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | `'/obj'` | 부모 노드 경로. 기본값은 /obj. |

#### node_info

```python
node_info(path: str, include_parameters: bool = False)
```

노드 하나의 타입, 부모, 자식 수, 플래그, 연결 상태, 입출력 포트.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. 예: /obj/geo1, /mat/wall_stone/mtlxstandard_surface |
| `include_parameters` | `bool` | `False` | True 면 파라미터 이름 목록도 함께 준다. 노드에 따라 수백 개가 되므로 기본값은 False 다. |

#### find_nodes

```python
find_nodes(pattern: str, root: str = '/obj')
```

패턴으로 노드를 찾는다. 코멘트도 함께 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `pattern` | `str` | 필수 | 예) "*geo*", "**/*box*" |
| `root` | `str` | `'/obj'` | 검색을 시작할 네트워크 경로. /obj 밖(/out, /stage, /mat)도 준다. |

#### network_graph

```python
network_graph(path: str = '/obj', depth: int = 1, include_references: bool = False)
```

네트워크의 노드와 연결을 한 번에 훑는다. 원하면 간접 참조까지.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | `'/obj'` | 네트워크 경로. 예: /obj/geo1, /mat/wall_stone |
| `depth` | `int` | `1` | 하위 네트워크를 몇 단계까지 따라 들어갈지. 1 이면 바로 아래만. |
| `include_references` | `bool` | `False` | True 면 Object Merge·파라미터 식 같은 간접 참조도 edges 에 싣는다. 파라미터를 전부 훑으므로 큰 네트워크에서는 느려진다. |

### `edit`

네트워크 종류와 무관하게 쓰는 노드 생성·조작·연결 툴.

#### create_node

```python
create_node(parent: str, node_type: str, comment: str, name: str | None = None, parms: dict[str, ParmValue] | None = None, inputs: list[str | None] | None = None, report: bool = False, display: bool = False)
```

네트워크 안에 노드를 만든다. 파라미터·입력 연결·결과 확인까지 한 번에 한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `parent` | `str` | 필수 | 부모 네트워크 경로. 예: /obj, /obj/geo1 |
| `node_type` | `str` | 필수 | 노드 타입 이름. 예: geo, box, merge, copytopoints |
| `comment` | `str` | 필수 | 이 노드가 무엇을 위한 것인지. 필수. 씬 파일에 저장되고 다른 도구에서도 읽히므로 영어로 쓴다. 예: "Wall body, 20 x 4 x 1.2" |
| `name` | `str \| None` | `None` | 노드 이름. 역할이 드러나게, 영어로. 생략하면 Houdini 가 정한다. |
| `parms` | `dict[str, ParmValue] \| None` | `None` | 만들자마자 걸 파라미터. 벡터는 리스트로 통째로 줄 수 있고, 메뉴는 토큰·라벨·인덱스를 받는다. 예: {"size": [2, 1, 2], "ty": 1.5, "type": "poly"} |
| `inputs` | `list[str \| None] \| None` | `None` | 입력에 꽂을 노드 경로들. 번호 순서대로, 비울 자리는 null. 예: ["/obj/geo1/wall_body", null, "/obj/geo1/points"] |
| `report` | `bool` | `False` | True 면 쿡해서 입력(전)과 결과(후)의 점·프림 수, 바운딩 박스, 에러를 준다. CHOP 노드면 대신 채널 요약(이름·샘플 수·처음/끝·최소/최대·std)을 준다. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 이 노드로 옮긴다(SOP 등 플래그가 있는 노드). |

#### set_comment

```python
set_comment(path: str, comment: str)
```

노드 코멘트를 바꾼다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `comment` | `str` | 필수 | 새 코멘트. 씬에 저장되므로 영어로 쓴다. |

#### delete_node

```python
delete_node(path: str)
```

노드를 지운다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 지울 노드 경로. |

#### rename_node

```python
rename_node(path: str, name: str)
```

노드 이름을 바꾼다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 새 이름. 역할이 드러나게, 영어로. |

#### set_parms

```python
set_parms(path: str, parms: dict[str, ParmValue])
```

노드 파라미터를 건다. 건 뒤 실제로 들어간 값을 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `parms` | `dict[str, ParmValue]` | 필수 | 이름과 값. 예: {"sizex": 2.0, "t": [0, 1.5, 0], "type": "poly", "group": "0-3"} |

#### connect_nodes

```python
connect_nodes(source: str, target: str, input_index: Port = 0, output_index: Port = 0)
```

source 의 출력을 target 의 입력에 잇는다. 포트는 번호나 **이름**으로 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `source` | `str` | 필수 | 출력 쪽 노드 경로. |
| `target` | `str` | 필수 | 입력 쪽 노드 경로. |
| `input_index` | `Port` | `0` | target 의 입력. 0부터 센 번호 또는 입력 이름(라벨도 받는다). 예: 1, "base_color", "input2" |
| `output_index` | `Port` | `0` | source 의 출력. 번호 또는 이름. MaterialX 노드는 대개 "out". |

#### disconnect_input

```python
disconnect_input(path: str, input_index: Port = 0)
```

노드의 입력 하나를 끊는다. 번호나 이름으로 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `input_index` | `Port` | `0` | 끊을 입력. 0부터 센 번호 또는 입력 이름. 예: 1, "base_color" |

#### set_flags

```python
set_flags(path: str, display: bool | None = None, render: bool | None = None, bypass: bool | None = None, template: bool | None = None)
```

노드 플래그를 건다. 준 것만 바뀐다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `display` | `bool \| None` | `None` | 뷰포트 표시 플래그. |
| `render` | `bool \| None` | `None` | 렌더 플래그. |
| `bypass` | `bool \| None` | `None` | 바이패스 플래그. |
| `template` | `bool \| None` | `None` | 템플릿(회색 참고 표시) 플래그. |

#### set_node_lock

```python
set_node_lock(path: str, hard: bool | None = None, soft: bool | None = None)
```

노드의 쿡 결과를 굳힌다(하드/소프트 락). 파라미터 잠금은 lock_parm, HDA 잠금은 set_hda_editable.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. 락을 지원하는 것은 대개 SOP 이다. |
| `hard` | `bool \| None` | `None` | 하드 락을 걸거나 푼다. |
| `soft` | `bool \| None` | `None` | 소프트 락을 걸거나 푼다. |

#### layout_children

```python
layout_children(path: str)
```

네트워크 안 노드들을 보기 좋게 정렬한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 네트워크 경로. |

#### copy_node

```python
copy_node(path: str, parent: str | None = None, name: str | None = None)
```

노드를 복제한다. 파라미터와 내부 네트워크까지 함께 복사된다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 복사할 노드 경로. |
| `parent` | `str \| None` | `None` | 붙여 넣을 네트워크. 생략하면 원본과 같은 부모. |
| `name` | `str \| None` | `None` | 새 이름. 역할이 드러나게, 영어로. 생략하면 Houdini 가 정한다. |

#### reorder_inputs

```python
reorder_inputs(path: str, order: list[int])
```

노드의 입력 순서를 바꾼다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `order` | `list[int]` | 필수 | 새 순서. 현재 입력 번호를 원하는 순서대로. |

#### set_node_appearance

```python
set_node_appearance(path: str, color: list[float] | None = None, position: list[float] | None = None, shape: str | None = None)
```

네트워크 뷰에서의 노드 색·위치·모양을 정한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `color` | `list[float] \| None` | `None` | RGB 0~1 세 값. 예: [0.9, 0.3, 0.3] |
| `position` | `list[float] \| None` | `None` | 네트워크 뷰 좌표 두 값. 예: [3.0, -2.0] |
| `shape` | `str \| None` | `None` | 노드 모양 이름. 예: circle, oval, rect, bulge, cloud |

#### get_selection

```python
get_selection()
```

지금 사용자가 네트워크 뷰에서 고른 노드들.

#### set_selection

```python
set_selection(paths: list[str] | None = None, pattern: str | None = None, root: str = '/obj', node_type: str | None = None, clear_existing: bool = True)
```

네트워크 뷰의 선택을 바꾼다 - 경로 목록으로, 또는 패턴·타입으로 골라서.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `paths` | `list[str] \| None` | `None` | 고를 노드 경로들. 빈 목록이면 아무것도 새로 고르지 않는다(선택 지우기). |
| `pattern` | `str \| None` | `None` | 노드 이름 패턴. `*` 는 한 단계, `**` 는 재귀. 예: "*wall*", "**/*merlon*" |
| `root` | `str` | `'/obj'` | pattern 검색을 시작할 네트워크 경로. |
| `node_type` | `str \| None` | `None` | pattern 결과를 타입으로 한 번 더 거른다. 버전 접미사는 무시한다. 예: box, copytopoints |
| `clear_existing` | `bool` | `True` | 기존 선택을 지우고 새로 고른다. |

### `parms`

파라미터를 들여다보는 툴들.

#### list_parms

```python
list_parms(path: str, pattern: str = '*', changed_only: bool = False, names: list[str] | None = None, spare_only: bool = False, search: str | None = None, detailed: bool = False)
```

노드의 파라미터를 이름·라벨·타입·현재 값과 함께 나열한다. 노드 코멘트도 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `pattern` | `str` | `'*'` | 이름 와일드카드. 대소문자를 가리지 않는다. 공백으로 여러 개를 주면 하나라도 맞는 것(OR). 예: "size*", "t?", "*color* *pattern*" |
| `changed_only` | `bool` | `False` | True 면 기본값과 다른 것만. |
| `names` | `list[str] \| None` | `None` | 읽을 파라미터 이름들. 주면 pattern 은 무시한다. 벡터 이름(t)도 받는다. |
| `spare_only` | `bool` | `False` | True 면 스페어 파라미터만. |
| `search` | `str \| None` | `None` | 이름·라벨·폴더·툴팁에서 찾을 말. 공백으로 여러 개(OR). 예: "velocity", "sub step" |
| `detailed` | `bool` | `False` | True 면 각 파라미터의 기본값·범위·메뉴·도움말까지 준다. |

#### parm_info

```python
parm_info(path: str, name: str)
```

파라미터 하나를 자세히 본다. 기본값, 범위, 메뉴 항목과 종류, 도움말, 램프 키.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 파라미터 이름. 벡터면 성분 이름. 예: sizex, type |

### `parmedit`

파라미터를 고치는 툴들. 값이 아니라 파라미터 자체를 다룬다.

#### add_spare_parm

```python
add_spare_parm(path: str, kind: Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator'], name: str, label: str, size: int = 1, default: Any = None, min_value: float | None = None, max_value: float | None = None, menu_items: list[str] | None = None, menu_labels: list[str] | None = None, string_type: Literal['regular', 'file', 'node', 'node_list'] = 'regular', help_text: str | None = None, folder: list[str] | None = None)
```

노드에 스페어 파라미터를 붙인다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `kind` | `Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator']` | 필수 | float / int / string / toggle / menu / button / ramp_float / ramp_color / separator. |
| `name` | `str` | 필수 | 내부 이름. 예: wall_height |
| `label` | `str` | 필수 | UI 에 뜨는 이름. 영어로. 예: "Wall Height" |
| `size` | `int` | `1` | 성분 수. float/int/string 에만 의미가 있다. |
| `default` | `Any` | `None` | 기본값. 벡터면 목록으로 주거나 값 하나로 전부 채운다. |
| `min_value` | `float \| None` | `None` | 슬라이더 최솟값. |
| `max_value` | `float \| None` | `None` | 슬라이더 최댓값. |
| `menu_items` | `list[str] \| None` | `None` | menu 종류일 때 고를 값들. |
| `menu_labels` | `list[str] \| None` | `None` | 그 값들의 표시 이름. |
| `string_type` | `Literal['regular', 'file', 'node', 'node_list']` | `'regular'` | string 종류일 때 regular / file(파일 경로) / node(노드 경로) / node_list. |
| `help_text` | `str \| None` | `None` | 파라미터 툴팁. 영어로. |
| `folder` | `list[str] \| None` | `None` | 넣을 폴더 경로. 예: ["Controls"]. 없으면 만든다. |

#### remove_spare_parm

```python
remove_spare_parm(path: str, name: str)
```

스페어 파라미터를 뗀다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 뗄 파라미터 이름. 벡터면 튜플 이름을 준다. |

#### link_parms

```python
link_parms(source: str, source_parm: str, target: str, target_parm: str, relative: bool = True)
```

target 파라미터가 source 파라미터를 따라가도록 식을 건다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `source` | `str` | 필수 | 값을 내주는 노드 경로. |
| `source_parm` | `str` | 필수 | 그 노드의 파라미터 이름. |
| `target` | `str` | 필수 | 값을 받는 노드 경로. |
| `target_parm` | `str` | 필수 | 그 노드의 파라미터 이름. |
| `relative` | `bool` | `True` | True 면 상대 경로로 건다. |

#### lock_parm

```python
lock_parm(path: str, names: list[str], locked: bool = True)
```

파라미터를 잠그거나 푼다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `names` | `list[str]` | 필수 | 파라미터 이름들. 벡터는 성분 이름으로. 예: ["tx", "ty"] |
| `locked` | `bool` | `True` | True 면 잠그고 False 면 푼다. |

#### revert_parm

```python
revert_parm(path: str, names: list[str] | None = None)
```

파라미터를 기본값으로 되돌린다. 되돌리기 전 값을 함께 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `names` | `list[str] \| None` | `None` | 되돌릴 파라미터 이름들. 생략하면 기본값이 아닌 것 전부. |

#### press_button

```python
press_button(path: str, name: str)
```

버튼 파라미터를 누른다. 누른 뒤 노드의 에러·경고를 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 버튼 파라미터 이름. 예: reload, execute |

#### set_ramp

```python
set_ramp(path: str, name: str, keys: list[dict[str, Any]], default_interp: RampInterp = 'linear')
```

램프 파라미터를 키 목록으로 통째로 건다. 건 뒤의 램프를 같은 모양으로 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 램프 파라미터 이름. 예: remap, ramp |
| `keys` | `list[dict[str, Any]]` | 필수 | 키 목록. 예: [{"pos": 0, "value": 0}, {"pos": 1, "value": 1, "interp": "linear"}]. interp 는 constant / linear / catmull-rom / monotonecubic / bezier / bspline / hermite. |
| `default_interp` | `RampInterp` | `'linear'` | 키에 interp 가 없을 때 쓸 보간. |

### `presets`

노드 파라미터 프리셋 - 설치본·사용자 프리셋을 찾고 적용한다.

#### list_node_presets

```python
list_node_presets(path: str)
```

노드 타입에 딸린 파라미터 프리셋 이름들. 설치본 것과 사용자가 저장한 것 모두.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. 프리셋은 타입에 딸리므로 그 타입의 노드 아무거나. |

#### apply_node_preset

```python
apply_node_preset(path: str, preset: str)
```

노드에 파라미터 프리셋을 건다. 걸기 전후로 바뀐 파라미터를 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `preset` | `str` | 필수 | 프리셋 이름. list_node_presets 가 준 그대로. 예: "LSystem Settings" |

### `transform`

노드의 변환과 계층을 다루는 툴들.

#### get_transform

```python
get_transform(path: str)
```

노드의 변환을 네 가지 공간으로 모두 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | OBJ 노드 경로. 예: /obj/castle |

#### set_transform

```python
set_transform(path: str, translate: list[float] | None = None, rotate: list[float] | None = None, scale: list[float] | None = None, space: Literal['parm', 'world'] = 'parm')
```

OBJ 노드의 변환(t/r/s 파라미터)을 정한다. 준 것만 바뀐다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | OBJ 노드 경로. |
| `translate` | `list[float] \| None` | `None` | 위치 세 값. 예: [0, 2, 0] |
| `rotate` | `list[float] \| None` | `None` | 회전 세 값(도). 예: [0, 45, 0] |
| `scale` | `list[float] \| None` | `None` | 스케일 세 값. 예: [1, 2, 1] |
| `space` | `Literal['parm', 'world']` | `'parm'` | parm(파라미터를 그대로) 또는 world(최종 위치를 역산해 건다). |

#### set_pivot

```python
set_pivot(path: str, pivot: list[float] | None = None, pivot_rotate: list[float] | None = None)
```

회전·스케일의 중심점을 정한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | OBJ 노드 경로. |
| `pivot` | `list[float] \| None` | `None` | 중심점 세 값. 예: [0, 0, -1] |
| `pivot_rotate` | `list[float] \| None` | `None` | 중심점의 기준 회전 세 값(도). |

#### parent_node

```python
parent_node(path: str, parent: str, keep_position: bool = True)
```

OBJ 노드를 다른 OBJ 노드에 붙인다. 부모가 움직이면 자식이 따라간다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 자식이 될 노드 경로. |
| `parent` | `str` | 필수 | 부모가 될 노드 경로. |
| `keep_position` | `bool` | `True` | 붙인 뒤에도 보이는 위치를 유지한다. |

#### unparent_node

```python
unparent_node(path: str, keep_position: bool = True)
```

OBJ 계층에서 부모를 뗀다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 떼어 낼 노드 경로. |
| `keep_position` | `bool` | `True` | 뗀 뒤에도 보이는 위치를 유지한다. |

### `context`

노드 트리와 의존 관계를 한 번에 읽어 컨텍스트로 만드는 툴들.

#### node_references

```python
node_references(path: str, direction: Direction = 'uses', root: str = '/', depth: int = 6)
```

노드의 의존 관계를 본다 - 무엇을 쓰는지(uses), 누가 이것을 쓰는지(used_by).

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `direction` | `Direction` | `'uses'` | uses(이 노드가 참조하는 것) / used_by(이 노드를 참조하는 것) / both. |
| `root` | `str` | `'/'` | used_by 를 찾을 때 훑을 범위. 기본은 씬 전체. |
| `depth` | `int` | `6` | used_by 를 찾을 때 몇 단계까지 들어갈지. |

### `explain`

노드 하나를 한 번에 설명하는 툴.

#### explain_node

```python
explain_node(path: str, max_help_chars: int = MAX_HELP)
```

노드 하나를 종합해서 설명한다. 노드를 이해할 때 이걸 먼저 부른다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. 예: /obj/castle/wall_body |
| `max_help_chars` | `int` | `MAX_HELP` | 타입 도움말 요약을 몇 자까지 실을지. |

### `analyze`

네트워크 전체를 훑어 무슨 일이 벌어지고 있는지 알아내는 툴들.

#### network_overview

```python
network_overview(path: str = '/obj', depth: int = 1)
```

네트워크가 어떻게 생겼는지 한눈에 본다. 씬을 처음 볼 때 부른다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | `'/obj'` | 네트워크 경로. 예: /obj, /obj/castle |
| `depth` | `int` | `1` | 하위 네트워크를 몇 단계까지 따라 들어갈지. |

#### cook_chain

```python
cook_chain(path: str)
```

이 노드가 나오기까지 무엇이 어떤 순서로 쿡되는지 보여 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 결과가 될 노드 경로. 예: /obj/castle/OUT |

#### find_expensive_nodes

```python
find_expensive_nodes(root: str = '/', depth: int = 4, top: int = 15)
```

어느 노드가 시간을 잡아먹는지 **실측값으로** 찾는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `root` | `str` | `'/'` | 훑기 시작할 경로. 기본은 씬 전체(/obj, /out, /stage ...). |
| `depth` | `int` | `4` | 하위 네트워크를 몇 단계까지 따라 들어갈지. |
| `top` | `int` | `15` | 느린 순으로 몇 개까지 보여줄지. |

#### scene_snapshot

```python
scene_snapshot(label: str, root: str = '/obj', depth: int = 3)
```

지금 상태를 떠 둔다. 나중에 `diff_scene` 으로 무엇이 바뀌었는지 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `label` | `str` | 필수 | 이 스냅샷을 부를 이름. 예: "before_bevel" |
| `root` | `str` | `'/obj'` | 뜰 범위. |
| `depth` | `int` | `3` | 하위 네트워크를 몇 단계까지 따라 들어갈지. |

#### diff_scene

```python
diff_scene(label: str, other: str | None = None)
```

스냅샷과 지금(또는 다른 스냅샷)을 비교한다. 무엇이 바뀌었는지 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `label` | `str` | 필수 | 기준이 될 스냅샷 이름. |
| `other` | `str \| None` | `None` | 비교 대상 스냅샷 이름. 생략하면 지금 씬과 비교한다. |

### `geometry`

지오메트리를 들여다보는 툴들 - 개수, 바운딩 박스, 어트리뷰트, 그룹.

#### geometry_stats

```python
geometry_stats(path: str, output: int = 0, frame: float | None = None)
```

포인트·프리미티브·버텍스 수, 프림 종류별 개수, 바운딩 박스.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드. 예: /obj/castle/castle_wall |
| `output` | `int` | `0` | 읽을 출력 포트 번호. 기본 0. 출력이 여럿인 노드(RBD 솔버의 제약은 1)에서 쓴다. |
| `frame` | `float \| None` | `None` | 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임. 사용자의 프레임은 바꾸지 않는다. |

#### list_attributes

```python
list_attributes(path: str, output: int = 0, frame: float | None = None)
```

지오메트리의 어트리뷰트를 종류(point/prim/vertex/detail)별로 나열한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드. |
| `output` | `int` | `0` | 읽을 출력 포트 번호. 기본 0. 출력이 여럿인 노드(RBD 솔버의 제약은 1)에서 쓴다. |
| `frame` | `float \| None` | `None` | 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임. |

#### list_groups

```python
list_groups(path: str, output: int = 0, frame: float | None = None)
```

지오메트리의 그룹을 종류(point/prim/vertex/edge)별로, 멤버 수와 함께 나열한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드. |
| `output` | `int` | `0` | 읽을 출력 포트 번호. 기본 0. |
| `frame` | `float \| None` | `None` | 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임. |

#### attribute_values

```python
attribute_values(path: str, name: str, owner: Owner = 'point', count: int = 10, start: int = 0, output: int = 0, frame: float | None = None)
```

어트리뷰트 값을 몇 개 읽어 본다. 포인트 위치는 name="P".

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드. |
| `name` | `str` | 필수 | 어트리뷰트 이름. 예: P, Cd, name |
| `owner` | `Owner` | `'point'` | point / prim / vertex / detail. UV 는 보통 vertex 다. |
| `count` | `int` | `10` | 읽을 개수. 최대 200. detail 은 하나뿐이라 무시된다. |
| `start` | `int` | `0` | 몇 번째 요소부터 읽을지. |
| `output` | `int` | `0` | 읽을 출력 포트 번호. 기본 0. 출력이 여럿인 노드(RBD 솔버의 제약은 1)에서 쓴다. |
| `frame` | `float \| None` | `None` | 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임. |

### `geostats`

지오메트리 분석 - 분포 통계, 그룹 멤버, 프림 인트린식, 시간에 따른 추이.

#### attrib_stats

```python
attrib_stats(path: str, name: str, owner: Owner = 'point', bins: int = 16, output: int = 0, frame: float | None = None)
```

어트리뷰트 전체의 분포를 통계로 돌려준다. min/max/mean/std, 분위수, 히스토그램, NaN 수.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드. |
| `name` | `str` | 필수 | 어트리뷰트 이름. 예: P, N, Cd, pscale, v |
| `owner` | `Owner` | `'point'` | point / prim / vertex / detail. |
| `bins` | `int` | `16` | 히스토그램 구간 수. 최대 64. |
| `output` | `int` | `0` | 읽을 출력 포트 번호. 기본 0. RBD 솔버의 제약처럼 1번 출력에 있는 것을 볼 때. |
| `frame` | `float \| None` | `None` | 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임. |

#### group_members

```python
group_members(path: str, group_name: str, group_type: GroupType = 'point', max_ranges: int = 50, output: int = 0, frame: float | None = None)
```

그룹에 무엇이 들었는지 돌려준다. 연속된 번호는 "12-340" 처럼 범위로 접는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드. |
| `group_name` | `str` | 필수 | 그룹 이름. |
| `group_type` | `GroupType` | `'point'` | point / prim / edge / vertex. |
| `max_ranges` | `int` | `50` | 돌려줄 범위 개수 상한. 최대 100. |
| `output` | `int` | `0` | 읽을 출력 포트 번호. 기본 0. |
| `frame` | `float \| None` | `None` | 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임. |

#### prim_intrinsics

```python
prim_intrinsics(path: str, prim_number: int = 0, names: list[str] | None = None, output: int = 0, frame: float | None = None)
```

프리미티브의 인트린식을 읽는다 - 면적, 부피, 패킹된 지오메트리의 트랜스폼 같은 것.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드. |
| `prim_number` | `int` | `0` | 볼 프리미티브 번호. |
| `names` | `list[str] \| None` | `None` | 읽을 인트린식 이름들. 생략하면 전부(최대 60개). |
| `output` | `int` | `0` | 읽을 출력 포트 번호. 기본 0. |
| `frame` | `float \| None` | `None` | 이 프레임을 쿡해서 읽는다. 생략하면 현재 프레임. |

#### geometry_over_time

```python
geometry_over_time(path: str, frames: list[float], attribs: list[str] | None = None, output: int = 0)
```

여러 프레임에서 요소 수·바운딩 박스·어트리뷰트 범위·NaN 추이를 한 번에 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | SOP 노드 경로, 또는 표시 SOP 을 읽을 OBJ 노드. |
| `frames` | `list[float]` | 필수 | 볼 프레임들. 최대 48개. 예: [1, 12, 24, 48] |
| `attribs` | `list[str] \| None` | `None` | 범위를 볼 어트리뷰트. 기본 ["v"](있으면). 예: ["v", "pscale", "density"] |
| `output` | `int` | `0` | 읽을 출력 포트 번호. 기본 0. |

### `cache`

디스크 캐시를 쓰고 상태를 보고 지우는 툴들.

#### write_cache

```python
write_cache(source: str, comment: str, file_path: str | None = None, frame_start: float | None = None, frame_end: float | None = None, name: str | None = None, background: bool = False)
```

지오메트리를 디스크에 캐시로 굽는다(File Cache SOP). 굽고 나서 파일이 생겼는지 확인해 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `source` | `str` | 필수 | 구울 SOP 경로, 또는 이미 있는 캐시 노드 경로. |
| `comment` | `str` | 필수 | 이 캐시가 무엇인지. 필수. 씬에 저장되므로 영어로. 예: "Baked wall geometry, 1.2M points" |
| `file_path` | `str \| None` | `None` | 쓸 파일 경로. 생략하면 Houdini 가 $HIP/geo 아래에 정한다. |
| `frame_start` | `float \| None` | `None` | 시작 프레임. 생략하면 현재 프레임 하나만. |
| `frame_end` | `float \| None` | `None` | 끝 프레임. |
| `name` | `str \| None` | `None` | 새로 만들 때 쓸 노드 이름. 역할이 드러나게, 영어로. |
| `background` | `bool` | `False` | True 면 씬 스냅샷을 별도 hython 프로세스로 넘겨 굽는다. 긴 범위를 앞창에서 구우면 메인 스레드 120초 제한에 걸리므로 그때 쓴다. 한 번은 저장한 씬이어야 하고, 사용자의 씬 파일은 덮어쓰지 않는다. 이 호출은 완료를 기다리지 않으므로 job_status(job) 나 cache_status 로 확인한다. |

#### list_caches

```python
list_caches(root: str = '/', depth: int = 5)
```

씬에 있는 캐시 노드를 전부 찾는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `root` | `str` | `'/'` | 훑기 시작할 경로. |
| `depth` | `int` | `5` | 하위 네트워크를 몇 단계까지 따라 들어갈지. |

#### cache_status

```python
cache_status(path: str)
```

캐시가 있는지, 낡았는지 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 캐시 노드 경로. |

#### clear_cache

```python
clear_cache(path: str | None = None, memory: bool = True, delete_files: bool = False)
```

캐시를 비운다. 메모리와 디스크는 따로 다룬다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str \| None` | `None` | 디스크 파일을 지울 캐시 노드 경로. delete_files 와 함께 쓴다. |
| `memory` | `bool` | `True` | Houdini 의 메모리 캐시를 비운다. |
| `delete_files` | `bool` | `False` | path 가 가리키는 캐시의 디스크 파일을 **영구히 지운다**. |

### `rop`

ROP 으로 굽는다 - 범용 실행 툴 하나와 팩들이 함께 쓰는 헬퍼.

#### run_rop

```python
run_rop(path: str, frame_range: list[float] | None = None, background: bool = False, output: str | None = None, inspect_outputs: bool = True, ignore_inputs: bool = False)
```

ROP 을 실행하고, 나온 파일을 열어 확인한다. 타입을 가리지 않는다 - 캐시·렌더·익스포트.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | ROP 노드 경로. 예: /out/wall_geo_rop, /stage/usdrender_rop1 |
| `frame_range` | `list[float] \| None` | `None` | [start, end] 또는 [start, end, step]. 생략하면 ROP 에 걸린 범위. ROP 의 f1/f2 파라미터에도 그대로 남아 사람이 같은 범위로 다시 돌릴 수 있다. |
| `background` | `bool` | `False` | True 면 별도 프로세스에서 굽고 완료를 기다리지 않는다. |
| `output` | `str \| None` | `None` | 출력 경로를 덮어쓴다. 원문 그대로 걸린다($HIP, $F4 같은 변수 사용 가능). |
| `inspect_outputs` | `bool` | `True` | 끝난 뒤 출력 파일을 열어 내용을 요약한다. |
| `ignore_inputs` | `bool` | `False` | True 면 이 ROP 만 돌리고 입력에 이어진 ROP 은 건너뛴다. |

### `jobs`

백그라운드 작업 상태와 취소 - 어느 팩이 띄웠든 한 곳에서 본다.

#### job_status

```python
job_status(job: str | None = None, pack: str | None = None)
```

백그라운드 작업(ROP·캐시·렌더·시뮬·TOP 쿡)의 상태. 끝났는지, 몇 %인지, 파일이 생겼는지.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `job` | `str \| None` | `None` | 작업 id. 예: houdini_mcp_base-1a2b3c4d. 생략하면 목록. |
| `pack` | `str \| None` | `None` | 목록을 이 팩의 작업으로 거른다. 예: houdini_mcp_render |

#### cancel_job

```python
cancel_job(job: str)
```

백그라운드 작업을 끊는다. 어느 팩이 띄웠든 - ROP·캐시·렌더(start_render)·TOP 쿡.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `job` | `str` | 필수 | 백그라운드 툴이 돌려준 잡 id. 예: houdini_mcp_render-1a2b3c4d. 모르면 job_status() 로 목록을 본다. |

### `viewport`

뷰포트를 보고 다루는 툴들.

#### viewport_snapshot

```python
viewport_snapshot(width: int = DEFAULT_WIDTH, height: int = DEFAULT_HEIGHT, frame: float | None = None, crop_to_camera: bool = False)
```

현재 뷰포트를 캡처해서 그림으로 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `width` | `int` | `DEFAULT_WIDTH` | 가로 픽셀. |
| `height` | `int` | `DEFAULT_HEIGHT` | 세로 픽셀. |
| `frame` | `float \| None` | `None` | 캡처할 프레임. 생략하면 현재 프레임. |
| `crop_to_camera` | `bool` | `False` | 카메라 마스크 바깥을 잘라낸다. 카메라를 보고 있을 때만 의미가 있다. |

#### viewport_sequence

```python
viewport_sequence(frames: list[float], columns: int = 4, tile_width: int = 480, tile_height: int = 270)
```

여러 프레임을 한 장에 모아 캡처한다. 시간에 따라 무엇이 일어나는지 볼 때.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `frames` | `list[float]` | 필수 | 캡처할 프레임들. 최대 16개. 예: [1, 12, 20, 24, 36, 48] |
| `columns` | `int` | `4` | 한 줄에 놓을 칸 수. |
| `tile_width` | `int` | `480` | 칸 하나의 가로 픽셀. |
| `tile_height` | `int` | `270` | 칸 하나의 세로 픽셀. |

#### frame_node

```python
frame_node(path: str | None = None)
```

뷰포트를 특정 노드의 지오메트리에, 또는 path 를 비우면 씬 전체에 맞춘다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str \| None` | `None` | SOP 또는 OBJ 노드 경로. 예: /obj/castle/castle_wall, /obj/castle. 생략하면 씬 전체(Frame All)에 맞춘다. |

#### viewport_info

```python
viewport_info()
```

현재 뷰포트의 이름, 크기, 카메라 상태, 지금 시점(피벗·거리·방위각·고도).

#### set_viewport_camera

```python
set_viewport_camera(path: str | None = None, lock: bool = False)
```

뷰포트를 카메라로 본다. 렌더가 실제로 무엇을 담는지 확인할 때 쓴다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str \| None` | `None` | 카메라 노드 경로 또는 USD 카메라 프림 경로. 예: /obj/shot_cam, /cameras/shot_cam |
| `lock` | `bool` | `False` | True 면 뷰를 카메라에 잠가 실수로 시점이 움직이지 않게 한다. |

#### set_viewport_direction

```python
set_viewport_direction(direction: Direction = 'persp')
```

뷰포트를 정해진 직교 방향(top/front/...)이나 persp·uv 뷰로 바꾼다. 자유 각도는 set_view.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `direction` | `Direction` | `'persp'` | top / bottom / front / back / left / right / persp / uv |

#### set_viewport_display

```python
set_viewport_display(shading: Shading | None = None, ghost_others: bool = False, point_numbers: bool | None = None, prim_numbers: bool | None = None, vertex_numbers: bool | None = None, point_markers: bool | None = None, point_normals: bool | None = None, prim_normals: bool | None = None, vertex_normals: bool | None = None, backfaces: bool | None = None)
```

뷰포트가 지오메트리를 어떻게 그릴지 정한다. 셰이딩과 번호·노멀·백페이스 표시.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `shading` | `Shading \| None` | `None` | wire / wire_ghost / hidden_line / hidden_line_ghost / flat / flat_wire / smooth / smooth_wire / bbox. 생략하면 그대로. |
| `ghost_others` | `bool` | `False` | 작업 중이 아닌 오브젝트를 반투명으로. |
| `point_numbers` | `bool \| None` | `None` | 포인트 번호 표시. |
| `prim_numbers` | `bool \| None` | `None` | 프리미티브 번호 표시. |
| `vertex_numbers` | `bool \| None` | `None` | 버텍스 번호 표시. |
| `point_markers` | `bool \| None` | `None` | 포인트 마커 표시. |
| `point_normals` | `bool \| None` | `None` | 포인트 노멀 표시. |
| `prim_normals` | `bool \| None` | `None` | 프리미티브(면) 노멀 표시. |
| `vertex_normals` | `bool \| None` | `None` | 버텍스 노멀 표시. |
| `backfaces` | `bool \| None` | `None` | 뒷면을 다른 색으로 표시(뒤집힌 면 찾기). |

#### set_view

```python
set_view(azimuth: float = 45.0, elevation: float = 30.0, distance: float | None = None, target: str | list[float] | None = None)
```

자유 시점을 각도·거리·바라볼 대상으로 정한다. 카메라 노드를 만들지 않는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `azimuth` | `float` | `45.0` | 위에서 봤을 때의 방위각(도). 0 은 +Z 쪽(앞)에서, 90 은 +X 쪽에서 본다. |
| `elevation` | `float` | `30.0` | 고도(도). 양수면 위에서 내려다본다. -89~89. |
| `distance` | `float \| None` | `None` | 대상까지의 거리. 생략하면 대상의 크기로 정한다. |
| `target` | `str \| list[float] \| None` | `None` | 바라볼 노드 경로(SOP/OBJ) 또는 [x, y, z]. 생략하면 지금 피벗. |

#### set_viewport_renderer

```python
set_viewport_renderer(name: str | None = None)
```

뷰포트용 Hydra 렌더러를 바꾼다. 이름을 생략하면 고를 수 있는 것을 알려 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str \| None` | `None` | 렌더러 이름. 생략하면 지금 것과 고를 수 있는 것만 돌려준다. |

#### list_panes

```python
list_panes()
```

지금 열려 있는 패널 탭들. 사용자가 무엇을 보고 있는지 알 수 있다.

#### set_current_network

```python
set_current_network(path: str)
```

네트워크 에디터가 보는 네트워크를 바꾼다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 열 네트워크 경로. 예: /obj/castle |

### `video`

영상 툴 - 프레임을 영상 하나로 굽고, 두 소스를 나란히 붙여 비교한다.

#### make_video

```python
make_video(output: str, source: str | None = None, start: float | None = None, end: float | None = None, fps: float = 24.0, width: int = 1280, height: int = 720, camera: str | None = None, label: str | None = None, font_file: str | None = None, exposure: float = 0.0, crf: int = 18, overwrite: bool = False)
```

카메라 OpenGL 렌더나 이미지 시퀀스를 영상 하나로 굽고, 다시 읽어 확인한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `output` | `str` | 필수 | 쓸 영상 경로. .mp4 / .mov / .mkv / .webm. $HIP 같은 변수를 써도 된다. |
| `source` | `str \| None` | `None` | 생략하면 camera 로 OpenGL ROP(`/out/<이름>_flipbook`) 렌더를 굽는다. 이미지 시퀀스는 `$HIP/render/beauty.$F4.exr` 나 `.../frame.%04d.png` 처럼 프레임 토큰이 든 경로. 영상 파일(.mp4 등)을 주면 라벨만 입혀 다시 굽는다. |
| `start` | `float \| None` | `None` | 시작 프레임. OpenGL 렌더에서 생략하면 플레이바 시작. 시퀀스에서 start/end 를 둘 다 생략하면 있는 파일을 전부 쓴다. |
| `end` | `float \| None` | `None` | 끝 프레임(포함). |
| `fps` | `float` | `24.0` | 초당 프레임. |
| `width` | `int` | `1280` | OpenGL 렌더의 가로 픽셀. 시퀀스는 원본 크기를 쓴다. |
| `height` | `int` | `720` | OpenGL 렌더의 세로 픽셀. |
| `camera` | `str \| None` | `None` | OpenGL 렌더에 쓸 카메라. 예: /obj/shot_cam. 생략하면 뷰포트가 보고 있는 카메라(GUI). 카메라가 없으면 씬의 카메라 목록을 알려 주고 멈춘다. |
| `label` | `str \| None` | `None` | 왼쪽 위에 넣을 글자. 예: "flag loop - after relax" |
| `font_file` | `str \| None` | `None` | 라벨 폰트(.ttf/.ttc/.otf). 생략하면 영문은 ffmpeg 기본 글꼴, 한글이 있으면 OS 의 한글 글꼴을 찾는다. |
| `exposure` | `float` | `0.0` | EXR·HDR 같은 선형 이미지에 더할 노출(스톱). 다른 이미지에는 쓰지 않는다. |
| `crf` | `int` | `18` | 화질. 낮을수록 좋고 파일이 커진다. 18 이면 눈으로 구분하기 어렵다. |
| `overwrite` | `bool` | `False` | 이미 있는 파일을 덮어쓸 때 True. |

#### compare_videos

```python
compare_videos(a: str, b: str, output: str, label_a: str | None = 'A', label_b: str | None = 'B', layout: Literal['horizontal', 'vertical'] = 'horizontal', start: float | None = None, end: float | None = None, fps: float = 24.0, size: int | None = None, font_file: str | None = None, exposure: float = 0.0, crf: int = 18, overwrite: bool = False)
```

두 소스를 나란히(또는 위아래로) 붙인 A/B 비교 영상을 굽고, 다시 읽어 확인한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `a` | `str` | 필수 | 왼쪽(위) 소스. 영상 파일 또는 `$F4`·`%04d` 프레임 토큰이 든 이미지 시퀀스 경로. |
| `b` | `str` | 필수 | 오른쪽(아래) 소스. 형식은 a 와 같다. |
| `output` | `str` | 필수 | 쓸 영상 경로. .mp4 / .mov / .mkv / .webm. |
| `label_a` | `str \| None` | `'A'` | a 에 넣을 글자. 빈 문자열이나 None 이면 넣지 않는다. 예: "before" |
| `label_b` | `str \| None` | `'B'` | b 에 넣을 글자. 예: "after relax x80" |
| `layout` | `Literal['horizontal', 'vertical']` | `'horizontal'` | "horizontal"(나란히) 또는 "vertical"(위아래). |
| `start` | `float \| None` | `None` | 이미지 시퀀스 소스의 시작 프레임. 영상 파일 소스에는 쓰지 않는다. 생략하면 있는 파일 전부. |
| `end` | `float \| None` | `None` | 이미지 시퀀스 소스의 끝 프레임(포함). |
| `fps` | `float` | `24.0` | 초당 프레임. 이미지 시퀀스를 이 속도로 읽고, 결과도 이 속도로 쓴다. |
| `size` | `int \| None` | `None` | horizontal 이면 공통 높이, vertical 이면 공통 너비(픽셀). 생략하면 두 소스 중 작은 쪽. |
| `font_file` | `str \| None` | `None` | 라벨 폰트(.ttf/.ttc/.otf). 생략하면 영문은 ffmpeg 기본 글꼴, 한글이 있으면 OS 의 한글 글꼴을 찾는다. |
| `exposure` | `float` | `0.0` | EXR·HDR 같은 선형 이미지 소스에 더할 노출(스톱). |
| `crf` | `int` | `18` | 화질. 낮을수록 좋고 파일이 커진다. |
| `overwrite` | `bool` | `False` | 이미 있는 파일을 덮어쓸 때 True. |

### `visualize`

어트리뷰트 비주얼라이저를 다루는 툴들.

#### visualize_attribute

```python
visualize_attribute(attribute: str, label: str, name: str | None = None, geometry_class: Literal['vertex', 'point', 'primitive', 'detail', 'auto'] = 'point', color_mode: Literal['attribasis', 'attribramped', 'constant', 'random', 'attribrandom'] = 'attribramped', range_mode: Literal['auto', 'min-max', 'center-width'] = 'auto', min_value: float | None = None, max_value: float | None = None)
```

어트리뷰트를 뷰포트에 색으로 표시한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `attribute` | `str` | 필수 | 표시할 어트리뷰트 이름. 예: Cd, density, cluster |
| `label` | `str` | 필수 | 뷰포트 툴바에 뜨는 이름. 영어로 쓴다. |
| `name` | `str \| None` | `None` | 내부 이름. 생략하면 어트리뷰트 이름을 쓴다. |
| `geometry_class` | `Literal['vertex', 'point', 'primitive', 'detail', 'auto']` | `'point'` | vertex / point / primitive / detail / auto. 어트리뷰트가 실제로 있는 클래스와 맞아야 색이 나온다. |
| `color_mode` | `Literal['attribasis', 'attribramped', 'constant', 'random', 'attribrandom']` | `'attribramped'` | attribasis(벡터를 그대로 색으로) / attribramped(램프) / constant / random / attribrandom |
| `range_mode` | `Literal['auto', 'min-max', 'center-width']` | `'auto'` | auto / min-max / center-width |
| `min_value` | `float \| None` | `None` | range_mode 가 min-max 일 때 하한. |
| `max_value` | `float \| None` | `None` | range_mode 가 min-max 일 때 상한. |

#### list_visualizers

```python
list_visualizers()
```

씬 전역 비주얼라이저를 나열한다.

#### set_visualizer_active

```python
set_visualizer_active(name: str, active: bool = True)
```

비주얼라이저를 켜거나 끈다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str` | 필수 | 비주얼라이저 이름. |
| `active` | `bool` | `True` | 켤지 끌지. |

#### remove_visualizer

```python
remove_visualizer(name: str)
```

비주얼라이저를 지운다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str` | 필수 | 비주얼라이저 이름. |

### `nodetypes`

노드 타입을 만들기 전에 알아보는 툴들.

#### list_node_types

```python
list_node_types(category: str = 'Sop', pattern: str = '*', query: str | None = None, offset: int = 0, limit: int = MAX_TYPES, parent: str | None = None, include_hidden: bool = False, match: QueryMode = 'any')
```

카테고리에서 쓸 수 있는 노드 타입을 찾는다. 무슨 노드를 써야 할지 모를 때 먼저 부른다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `category` | `str` | `'Sop'` | Sop / Object / Dop / Cop / Top / Chop / Driver / Lop / Vop 등. 틀리면 쓸 수 있는 목록을 알려 준다. parent 를 주면 무시한다. |
| `pattern` | `str` | `'*'` | 이름이나 라벨에 대한 와일드카드. 대소문자를 가리지 않는다. |
| `query` | `str \| None` | `None` | 하려는 일의 키워드. 공백으로 여러 개를 준다. |
| `offset` | `int` | `0` | 몇 번째 결과부터 줄지. truncated 이면 offset 을 늘려 다음을 본다. |
| `limit` | `int` | `MAX_TYPES` | 한 번에 줄 개수. 최대 200. |
| `parent` | `str \| None` | `None` | 노드를 만들 네트워크 경로. 예: /obj/geo1 -> Sop |
| `include_hidden` | `bool` | `False` | 숨김·폐기 노드까지 포함한다. |
| `match` | `QueryMode` | `'any'` | query 의 키워드를 하나라도(any) 또는 전부(all) 포함해야 하는지. |

#### node_type_info

```python
node_type_info(category: str, type_name: str, parm_pattern: str = '*', detailed: bool = False, include_help: HelpPart = 'summary', search: str | None = None)
```

노드를 만들기 전에 그 타입의 파라미터·입출력·도움말을 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `category` | `str` | 필수 | Sop / Object / Dop / Vop / Cop 등. |
| `type_name` | `str` | 필수 | 노드 타입 이름. 예: tube, copytopoints::2.0, mtlxstandard_surface, worleynoise |
| `parm_pattern` | `str` | `'*'` | 파라미터 이름 와일드카드. 공백으로 여러 개를 줄 수 있다. 예: "rad* height cols". 기본은 전부. |
| `detailed` | `bool` | `False` | True 면 메뉴 항목·범위·툴팁·조건부 활성식(DisableWhen)까지 준다. |
| `include_help` | `HelpPart` | `'summary'` | none / summary(요약·태그) / parms(파라미터 설명) / inputs(입출력 설명) / all. |
| `search` | `str \| None` | `None` | 파라미터 이름·라벨·폴더·도움말에서 찾을 말. 공백으로 여러 개(OR). 예: "velocity", "substep" |

### `catalog`

무슨 팩과 툴이 있는지 - 툴 카탈로그.

#### list_packs

```python
list_packs(pack: str | None = None)
```

로드된 툴 팩과 그 툴 이름, 로드에 실패한 모듈을 나열한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `pack` | `str \| None` | `None` | 이 팩만 본다. 예: houdini_mcp_sop. 생략하면 전부. |

#### describe_tool

```python
describe_tool(name: str)
```

툴 하나의 전체 설명, 인자 스키마, 소속 팩, Undo 여부를 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str` | 필수 | 툴 이름. 예: create_node |

### `scene`

씬 파일을 저장하고 여는 툴들.

#### save_scene

```python
save_scene(path: str | None = None, overwrite: bool = False)
```

씬을 저장한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str \| None` | `None` | 저장할 경로. 생략하면 현재 씬 경로. |
| `overwrite` | `bool` | `False` | 이미 있는 파일을 덮어쓸 때 True. |

#### load_scene

```python
load_scene(path: str, discard_changes: bool = False)
```

씬 파일을 연다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 열 .hip / .hipnc / .hiplc 경로. |
| `discard_changes` | `bool` | `False` | 저장하지 않은 변경을 버리고 연다. |

#### new_scene

```python
new_scene(discard_changes: bool = False)
```

씬을 비우고 새로 시작한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `discard_changes` | `bool` | `False` | 저장하지 않은 변경을 버린다. |

#### set_frame_range

```python
set_frame_range(start: float, end: float, current: float | None = None)
```

플레이바의 프레임 범위를 정한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `start` | `float` | 필수 | 시작 프레임. |
| `end` | `float` | 필수 | 끝 프레임. |
| `current` | `float \| None` | `None` | 현재 프레임. 생략하면 그대로 둔다. |

### `deps`

씬이 무엇에 의존하는지 — 목록·수집·경로 치환.

#### list_dependencies

```python
list_dependencies(kinds: Sequence[str] | None = None, missing_only: bool = False, include_outputs: bool = False, limit: int = MAX_LISTED, check: Literal['none', 'portability'] = 'none')
```

씬이 참조하는 외부 파일을 전부 나열하고, 실제로 있는지 확인한다. 이식성 판정도 한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `kinds` | `Sequence[str] \| None` | `None` | hou.fileType 이름으로 거른다. Geometry / Image / Otl / Usd / Alembic / Fbx / Hip / Directory / Any 등. 생략하면 전부. 텍스처만 보려면 ["Image"]. |
| `missing_only` | `bool` | `False` | True 면 없는 파일만. |
| `include_outputs` | `bool` | `False` | True 면 출력 경로 파라미터도 함께 낸다. |
| `limit` | `int` | `MAX_LISTED` | 목록에 담을 최대 개수. 집계는 전체를 대상으로 한다. |
| `check` | `Literal['none', 'portability']` | `'none'` | none(목록만) / portability(이식성 판정과 고칠 방법까지). |

#### collect_dependencies

```python
collect_dependencies(target_dir: str, kinds: Sequence[str] | None = None, overwrite: bool = False, relink: bool = False, dry_run: bool = True)
```

씬이 쓰는 파일을 한 디렉토리로 모은다. 원하면 씬이 그쪽을 보게 고친다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `target_dir` | `str` | 필수 | 모을 디렉토리. 없으면 만든다. |
| `kinds` | `Sequence[str] \| None` | `None` | hou.fileType 이름으로 거른다. 생략하면 이미지·지오메트리·HDA 등 입력 참조 전부. |
| `overwrite` | `bool` | `False` | 대상 디렉토리에 같은 이름이 이미 있을 때 덮어쓴다. |
| `relink` | `bool` | `False` | True 면 복사한 뒤 씬의 파라미터를 새 경로로 고친다. 시퀀스 토큰 ($F4, <UDIM>)은 그대로 보존한다. |
| `dry_run` | `bool` | `True` | True(기본)면 복사하지 않고 계획만 돌려준다. |

#### remap_paths

```python
remap_paths(find: str, replace: str, kinds: Sequence[str] | None = None, dry_run: bool = True)
```

파일 참조 경로의 일부를 바꾼다. 씬을 다른 기계로 옮길 때 쓴다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `find` | `str` | 필수 | 찾을 문자열. 경로의 일부면 된다. |
| `replace` | `str` | 필수 | 바꿔 넣을 문자열. $HIP 같은 Houdini 변수를 그대로 써도 된다. |
| `kinds` | `Sequence[str] \| None` | `None` | hou.fileType 이름으로 거른다. 생략하면 전부. |
| `dry_run` | `bool` | `True` | True(기본)면 바꾸지 않고 계획만 돌려준다. |

### `takes`

테이크를 다루는 툴들.

#### list_takes

```python
list_takes(name: str | None = None)
```

씬의 테이크를 나열하고 지금 어느 것이 켜져 있는지 알려 준다. name 을 주면 그 테이크가 담은 파라미터를 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str \| None` | `None` | 테이크 이름. 주면 그 테이크에 담긴 파라미터(노드·이름·값)를 준다. |

#### create_take

```python
create_take(name: str, parent: str | None = None, set_current: bool = True)
```

테이크를 만든다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str` | 필수 | 새 테이크 이름. 영어로. 예: "night_lighting" |
| `parent` | `str \| None` | `None` | 부모 테이크 이름. 생략하면 지금 테이크. |
| `set_current` | `bool` | `True` | 만들고 나서 이 테이크로 전환한다. |

#### set_current_take

```python
set_current_take(name: str)
```

켜져 있는 테이크를 바꾼다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str` | 필수 | 전환할 테이크 이름. |

#### delete_take

```python
delete_take(name: str, recurse: bool = False)
```

테이크를 지운다. 그 테이크에만 있던 파라미터 값은 사라진다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str` | 필수 | 지울 테이크 이름. |
| `recurse` | `bool` | `False` | 자식 테이크까지 함께 지운다. |

#### take_include

```python
take_include(name: str, path: str, parms: list[str] | None = None, include: bool = True)
```

어떤 파라미터를 이 테이크에서 따로 움직이게 할지 정한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str` | 필수 | 테이크 이름. |
| `path` | `str` | 필수 | 노드 경로. |
| `parms` | `list[str] \| None` | `None` | 담을 파라미터 이름들. 생략하면 기본값이 아닌 것 전부. |
| `include` | `bool` | `True` | False 면 담긴 것을 도로 뺀다. |

### `diagnose`

무엇이 잘못됐는지 알아내는 툴들.

#### node_errors

```python
node_errors(path: str)
```

노드 하나의 에러와 경고를 읽기만 한다. 쿡하지 않는다 - 가장 가벼운 확인.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |

#### find_error_nodes

```python
find_error_nodes(root: str = '/', depth: int = 4)
```

범위 안에서 에러나 경고가 붙은 노드를 찾는다. 씬이 이상한데 어디가 문제인지 모를 때 먼저 부른다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `root` | `str` | `'/'` | 훑기 시작할 경로. 예: "/", "/obj/castle", "/stage" |
| `depth` | `int` | `4` | 하위 네트워크를 몇 단계까지 따라 들어갈지. |

#### cook_node

```python
cook_node(path: str, force: bool = False, cook: bool = True)
```

노드를 쿡해서 실제로 계산되는지 확인한다. cook=False 면 쿡하지 않고 쿡 상태만 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `force` | `bool` | `False` | 이미 쿡된 노드도 다시 쿡한다. |
| `cook` | `bool` | `True` | False 면 쿡하지 않고 지금 상태(쿡 횟수, 걸린 시간, 에러)만 읽는다. |

#### delete_unused

```python
delete_unused(parent: str, keep: list[str] | None = None, dry_run: bool = True)
```

결과에 기여하지 않는 노드를 찾고, dry_run=False 면 지운다. 기본은 목록만 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `parent` | `str` | 필수 | 정리할 네트워크 경로. 예: /obj/castle |
| `keep` | `list[str] \| None` | `None` | 무조건 남길 노드 이름들. |
| `dry_run` | `bool` | `True` | True(기본)면 지우지 않고 지울 목록만 돌려준다. 확인한 뒤 False 로 다시 부른다. |

### `anim`

파라미터에 식과 키프레임을 거는 툴들.

#### get_expression

```python
get_expression(path: str, name: str)
```

파라미터에 걸린 식을 읽는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 파라미터 이름. |

#### set_expression

```python
set_expression(path: str, name: str, expression: str, language: Language = 'hscript')
```

파라미터에 식을 건다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 파라미터 이름. |
| `expression` | `str` | 필수 | 식 문자열. |
| `language` | `Language` | `'hscript'` | hscript 또는 python. |

#### clear_expression

```python
clear_expression(path: str, name: str, keep_value: bool = True)
```

파라미터의 식과 키프레임을 떼고 보통 값으로 되돌린다. **키 애니메이션도 함께 지워진다.**

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 파라미터 이름. |
| `keep_value` | `bool` | `True` | 식이 지금 프레임에서 낸 값을 그대로 남긴다. |

#### set_keyframes

```python
set_keyframes(path: str, keys: list[dict[str, Any]])
```

키프레임을 여러 개 한 번에 찍는다. 여러 파라미터·여러 프레임이 Undo 하나로 묶인다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `keys` | `list[dict[str, Any]]` | 필수 | 키 목록. 최대 500개. 각 항목의 parm 과 frame 은 필수. |

#### get_keyframes

```python
get_keyframes(path: str, name: str)
```

파라미터의 키프레임 목록.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 파라미터 이름. |

#### delete_keyframes

```python
delete_keyframes(path: str, name: str, start: float | None = None, end: float | None = None)
```

키프레임을 지운다. 범위를 주면 그 구간만.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |
| `name` | `str` | 필수 | 파라미터 이름. |
| `start` | `float \| None` | `None` | 지울 구간 시작 프레임. 생략하면 전부. |
| `end` | `float \| None` | `None` | 지울 구간 끝 프레임. |

#### list_animated_parms

```python
list_animated_parms(path: str)
```

노드에서 키프레임이나 식이 걸린 파라미터를 찾는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 노드 경로. |

### `execute`

툴로 안 되는 일을 하는 탈출구.

#### run_python

```python
run_python(code: str, comment: str)
```

Houdini 안에서 Python 을 실행한다. 전용 툴로 안 될 때만 쓴다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `code` | `str` | 필수 | 실행할 Python 코드. |
| `comment` | `str` | 필수 | 무엇을 왜 하는지. 로그에 코드와 함께 남는다. 필수. |
