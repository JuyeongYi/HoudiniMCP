# Houdini MCP tool catalog

> Generated from the tool docstrings and signatures by `scripts/gen_pack_readmes.py`.
> Do not edit by hand: regenerate with `python scripts/gen_pack_readmes.py`.
> `--check` (and `tests/core/test_tools_catalog.py`) fail when this file is stale or a tool
> name appears twice.
>
> **Before adding a tool, search this file for the same concept.** Packs do not know each
> other's code, so this catalog is where duplicates show up. One concept, one tool.

Summaries are the first docstring paragraph. Argument docs and signatures with defaults are
in each pack README.

| Pack | Tools | Load |
|---|---|---|
| [houdini_mcp_base](#houdini_mcp_base) | 101 | default |
| [houdini_mcp](#houdini_mcp) | 4 | default |
| [houdini_mcp_chop](#houdini_mcp_chop) | 12 | default |
| [houdini_mcp_cop](#houdini_mcp_cop) | 4 | default |
| [houdini_mcp_dop](#houdini_mcp_dop) | 19 | default |
| [houdini_mcp_dop_rbd](#houdini_mcp_dop_rbd) | 3 | default |
| [houdini_mcp_groom](#houdini_mcp_groom) | 3 | default |
| [houdini_mcp_hda](#houdini_mcp_hda) | 24 | default |
| [houdini_mcp_io](#houdini_mcp_io) | 10 | default |
| [houdini_mcp_lop](#houdini_mcp_lop) | 27 | default |
| [houdini_mcp_mat](#houdini_mcp_mat) | 13 | default |
| [houdini_mcp_render](#houdini_mcp_render) | 10 | default |
| [houdini_mcp_rig](#houdini_mcp_rig) | 25 | default |
| [houdini_mcp_sop](#houdini_mcp_sop) | 29 | default |
| [houdini_mcp_top](#houdini_mcp_top) | 5 | default |
| [houdini_mcp_vex](#houdini_mcp_vex) | 9 | default |
| [houdini_mcp_example](#houdini_mcp_example) | 1 | optional (`.json.example`) |
| [houdini_mcp_jev_judge](#houdini_mcp_jev_judge) | 4 | optional (`.json.example`) |

## houdini_mcp_base

[README](houdini_mcp_base/README.md) · 101 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `scene_info` | `info` | 현재 씬 파일·저장 상태·FPS·프레임 범위와 Houdini 버전·라이선스. 작업을 시작할 때 부른다. |  |  |
| `list_children` | `info` | 주어진 네트워크 아래 자식 노드들을 코멘트와 함께 나열한다. | `path: str` |  |
| `node_info` | `info` | 노드 하나의 타입, 부모, 자식 수, 플래그, 연결 상태, 입출력 포트. | `path: str`<br>`include_parameters: bool` |  |
| `find_nodes` | `info` | 패턴으로 노드를 찾는다. 코멘트도 함께 준다. | `pattern: str`<br>`root: str` |  |
| `network_graph` | `info` | 네트워크의 노드와 연결을 한 번에 훑는다. 원하면 간접 참조까지. | `path: str`<br>`depth: int`<br>`include_references: bool` |  |
| `create_node` | `edit` | 네트워크 안에 노드를 만든다. 파라미터·입력 연결·결과 확인까지 한 번에 한다. | `parent: str`<br>`node_type: str`<br>`comment: str`<br>`name: str \| None`<br>`parms: dict[str, ParmValue] \| None`<br>`inputs: list[str \| None] \| None`<br>`report: bool`<br>`display: bool` |  |
| `set_comment` | `edit` | 노드 코멘트를 바꾼다. | `path: str`<br>`comment: str` |  |
| `delete_node` | `edit` | 노드를 지운다. | `path: str` |  |
| `rename_node` | `edit` | 노드 이름을 바꾼다. | `path: str`<br>`name: str` |  |
| `set_parms` | `edit` | 노드 파라미터를 건다. 건 뒤 실제로 들어간 값을 돌려준다. | `path: str`<br>`parms: dict[str, ParmValue]` |  |
| `connect_nodes` | `edit` | source 의 출력을 target 의 입력에 잇는다. 포트는 번호나 **이름**으로 준다. | `source: str`<br>`target: str`<br>`input_index: Port`<br>`output_index: Port` |  |
| `disconnect_input` | `edit` | 노드의 입력 하나를 끊는다. 번호나 이름으로 준다. | `path: str`<br>`input_index: Port` |  |
| `set_flags` | `edit` | 노드 플래그를 건다. 준 것만 바뀐다. | `path: str`<br>`display: bool \| None`<br>`render: bool \| None`<br>`bypass: bool \| None`<br>`template: bool \| None` |  |
| `set_node_lock` | `edit` | 노드의 쿡 결과를 굳힌다(하드/소프트 락). 파라미터 잠금은 lock_parm, HDA 잠금은 set_hda_editable. | `path: str`<br>`hard: bool \| None`<br>`soft: bool \| None` |  |
| `layout_children` | `edit` | 네트워크 안 노드들을 보기 좋게 정렬한다. | `path: str` |  |
| `copy_node` | `edit` | 노드를 복제한다. 파라미터와 내부 네트워크까지 함께 복사된다. | `path: str`<br>`parent: str \| None`<br>`name: str \| None` |  |
| `reorder_inputs` | `edit` | 노드의 입력 순서를 바꾼다. | `path: str`<br>`order: list[int]` |  |
| `set_node_appearance` | `edit` | 네트워크 뷰에서의 노드 색·위치·모양을 정한다. | `path: str`<br>`color: list[float] \| None`<br>`position: list[float] \| None`<br>`shape: str \| None` |  |
| `get_selection` | `edit` | 지금 사용자가 네트워크 뷰에서 고른 노드들. |  |  |
| `set_selection` | `edit` | 네트워크 뷰의 선택을 바꾼다 - 경로 목록으로, 또는 패턴·타입으로 골라서. | `paths: list[str] \| None`<br>`pattern: str \| None`<br>`root: str`<br>`node_type: str \| None`<br>`clear_existing: bool` |  |
| `list_parms` | `parms` | 노드의 파라미터를 이름·라벨·타입·현재 값과 함께 나열한다. 노드 코멘트도 준다. | `path: str`<br>`pattern: str`<br>`changed_only: bool`<br>`names: list[str] \| None`<br>`spare_only: bool`<br>`search: str \| None`<br>`detailed: bool` |  |
| `parm_info` | `parms` | 파라미터 하나를 자세히 본다. 기본값, 범위, 메뉴 항목과 종류, 도움말, 램프 키. | `path: str`<br>`name: str` |  |
| `add_spare_parm` | `parmedit` | 노드에 스페어 파라미터를 붙인다. | `path: str`<br>`kind: Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator']`<br>`name: str`<br>`label: str`<br>`size: int`<br>`default: Any`<br>`min_value: float \| None`<br>`max_value: float \| None`<br>`menu_items: list[str] \| None`<br>`menu_labels: list[str] \| None`<br>`string_type: Literal['regular', 'file', 'node', 'node_list']`<br>`help_text: str \| None`<br>`folder: list[str] \| None` |  |
| `remove_spare_parm` | `parmedit` | 스페어 파라미터를 뗀다. | `path: str`<br>`name: str` |  |
| `link_parms` | `parmedit` | target 파라미터가 source 파라미터를 따라가도록 식을 건다. | `source: str`<br>`source_parm: str`<br>`target: str`<br>`target_parm: str`<br>`relative: bool` |  |
| `lock_parm` | `parmedit` | 파라미터를 잠그거나 푼다. | `path: str`<br>`names: list[str]`<br>`locked: bool` |  |
| `revert_parm` | `parmedit` | 파라미터를 기본값으로 되돌린다. 되돌리기 전 값을 함께 돌려준다. | `path: str`<br>`names: list[str] \| None` |  |
| `press_button` | `parmedit` | 버튼 파라미터를 누른다. 누른 뒤 노드의 에러·경고를 돌려준다. | `path: str`<br>`name: str` |  |
| `set_ramp` | `parmedit` | 램프 파라미터를 키 목록으로 통째로 건다. 건 뒤의 램프를 같은 모양으로 돌려준다. | `path: str`<br>`name: str`<br>`keys: list[dict[str, Any]]`<br>`default_interp: Literal['constant', 'linear', 'catmull-rom', 'monotonecubic', 'bezier', 'bspline', 'hermite']` |  |
| `list_node_presets` | `presets` | 노드 타입에 딸린 파라미터 프리셋 이름들. 설치본 것과 사용자가 저장한 것 모두. | `path: str` |  |
| `apply_node_preset` | `presets` | 노드에 파라미터 프리셋을 건다. 걸기 전후로 바뀐 파라미터를 돌려준다. | `path: str`<br>`preset: str` |  |
| `get_transform` | `transform` | 노드의 변환을 네 가지 공간으로 모두 본다. | `path: str` |  |
| `set_transform` | `transform` | OBJ 노드의 변환(t/r/s 파라미터)을 정한다. 준 것만 바뀐다. | `path: str`<br>`translate: list[float] \| None`<br>`rotate: list[float] \| None`<br>`scale: list[float] \| None`<br>`space: Literal['parm', 'world']` |  |
| `set_pivot` | `transform` | 회전·스케일의 중심점을 정한다. | `path: str`<br>`pivot: list[float] \| None`<br>`pivot_rotate: list[float] \| None` |  |
| `parent_node` | `transform` | OBJ 노드를 다른 OBJ 노드에 붙인다. 부모가 움직이면 자식이 따라간다. | `path: str`<br>`parent: str`<br>`keep_position: bool` |  |
| `unparent_node` | `transform` | OBJ 계층에서 부모를 뗀다. | `path: str`<br>`keep_position: bool` |  |
| `node_references` | `context` | 노드의 의존 관계를 본다 - 무엇을 쓰는지(uses), 누가 이것을 쓰는지(used_by). | `path: str`<br>`direction: Literal['uses', 'used_by', 'both']`<br>`root: str`<br>`depth: int` |  |
| `explain_node` | `explain` | 노드 하나를 종합해서 설명한다. 노드를 이해할 때 이걸 먼저 부른다. | `path: str`<br>`max_help_chars: int` |  |
| `network_overview` | `analyze` | 네트워크가 어떻게 생겼는지 한눈에 본다. 씬을 처음 볼 때 부른다. | `path: str`<br>`depth: int` |  |
| `cook_chain` | `analyze` | 이 노드가 나오기까지 무엇이 어떤 순서로 쿡되는지 보여 준다. | `path: str` |  |
| `find_expensive_nodes` | `analyze` | 어느 노드가 시간을 잡아먹는지 **실측값으로** 찾는다. | `root: str`<br>`depth: int`<br>`top: int` |  |
| `scene_snapshot` | `analyze` | 지금 상태를 떠 둔다. 나중에 `diff_scene` 으로 무엇이 바뀌었는지 본다. | `label: str`<br>`root: str`<br>`depth: int` |  |
| `diff_scene` | `analyze` | 스냅샷과 지금(또는 다른 스냅샷)을 비교한다. 무엇이 바뀌었는지 본다. | `label: str`<br>`other: str \| None` |  |
| `geometry_stats` | `geometry` | 포인트·프리미티브·버텍스 수, 프림 종류별 개수, 바운딩 박스. | `path: str`<br>`output: int`<br>`frame: float \| None` |  |
| `list_attributes` | `geometry` | 지오메트리의 어트리뷰트를 종류(point/prim/vertex/detail)별로 나열한다. | `path: str`<br>`output: int`<br>`frame: float \| None` |  |
| `list_groups` | `geometry` | 지오메트리의 그룹을 종류(point/prim/vertex/edge)별로, 멤버 수와 함께 나열한다. | `path: str`<br>`output: int`<br>`frame: float \| None` |  |
| `attribute_values` | `geometry` | 어트리뷰트 값을 몇 개 읽어 본다. 포인트 위치는 name="P". | `path: str`<br>`name: str`<br>`owner: Literal['point', 'prim', 'vertex', 'detail']`<br>`count: int`<br>`start: int`<br>`output: int`<br>`frame: float \| None` |  |
| `attrib_stats` | `geostats` | 어트리뷰트 전체의 분포를 통계로 돌려준다. min/max/mean/std, 분위수, 히스토그램, NaN 수. | `path: str`<br>`name: str`<br>`owner: Literal['point', 'prim', 'vertex', 'detail']`<br>`bins: int`<br>`output: int`<br>`frame: float \| None` |  |
| `group_members` | `geostats` | 그룹에 무엇이 들었는지 돌려준다. 연속된 번호는 "12-340" 처럼 범위로 접는다. | `path: str`<br>`group_name: str`<br>`group_type: Literal['point', 'prim', 'edge', 'vertex']`<br>`max_ranges: int`<br>`output: int`<br>`frame: float \| None` |  |
| `prim_intrinsics` | `geostats` | 프리미티브의 인트린식을 읽는다 - 면적, 부피, 패킹된 지오메트리의 트랜스폼 같은 것. | `path: str`<br>`prim_number: int`<br>`names: list[str] \| None`<br>`output: int`<br>`frame: float \| None` |  |
| `geometry_over_time` | `geostats` | 여러 프레임에서 요소 수·바운딩 박스·어트리뷰트 범위·NaN 추이를 한 번에 본다. | `path: str`<br>`frames: list[float]`<br>`attribs: list[str] \| None`<br>`output: int` |  |
| `write_cache` | `cache` | 지오메트리를 디스크에 캐시로 굽는다(File Cache SOP). 굽고 나서 파일이 생겼는지 확인해 준다. | `source: str`<br>`comment: str`<br>`file_path: str \| None`<br>`frame_start: float \| None`<br>`frame_end: float \| None`<br>`name: str \| None`<br>`background: bool` |  |
| `list_caches` | `cache` | 씬에 있는 캐시 노드를 전부 찾는다. | `root: str`<br>`depth: int` |  |
| `cache_status` | `cache` | 캐시가 있는지, 낡았는지 본다. | `path: str` |  |
| `clear_cache` | `cache` | 캐시를 비운다. 메모리와 디스크는 따로 다룬다. | `path: str \| None`<br>`memory: bool`<br>`delete_files: bool` |  |
| `run_rop` | `rop` | ROP 을 실행하고, 나온 파일을 열어 확인한다. 타입을 가리지 않는다 - 캐시·렌더·익스포트. | `path: str`<br>`frame_range: list[float] \| None`<br>`background: bool`<br>`output: str \| None`<br>`inspect_outputs: bool`<br>`ignore_inputs: bool` |  |
| `job_status` | `jobs` | 백그라운드 작업(ROP·캐시·렌더·시뮬·TOP 쿡)의 상태. 끝났는지, 몇 %인지, 파일이 생겼는지. | `job: str \| None`<br>`pack: str \| None` |  |
| `cancel_job` | `jobs` | 백그라운드 작업을 끊는다. 어느 팩이 띄웠든 - ROP·캐시·렌더(start_render)·TOP 쿡. | `job: str` |  |
| `viewport_snapshot` | `viewport` | 현재 뷰포트를 캡처해서 그림으로 돌려준다. | `width: int`<br>`height: int`<br>`frame: float \| None`<br>`crop_to_camera: bool` |  |
| `viewport_sequence` | `viewport` | 여러 프레임을 한 장에 모아 캡처한다. 시간에 따라 무엇이 일어나는지 볼 때. | `frames: list[float]`<br>`columns: int`<br>`tile_width: int`<br>`tile_height: int` |  |
| `frame_node` | `viewport` | 뷰포트를 특정 노드의 지오메트리에, 또는 path 를 비우면 씬 전체에 맞춘다. | `path: str \| None` |  |
| `viewport_info` | `viewport` | 현재 뷰포트의 이름, 크기, 카메라 상태, 지금 시점(피벗·거리·방위각·고도). |  |  |
| `set_viewport_camera` | `viewport` | 뷰포트를 카메라로 본다. 렌더가 실제로 무엇을 담는지 확인할 때 쓴다. | `path: str \| None`<br>`lock: bool` |  |
| `set_viewport_direction` | `viewport` | 뷰포트를 정해진 직교 방향(top/front/...)이나 persp·uv 뷰로 바꾼다. 자유 각도는 set_view. | `direction: Literal['top', 'bottom', 'front', 'back', 'left', 'right', 'persp', 'uv']` |  |
| `set_viewport_display` | `viewport` | 뷰포트가 지오메트리를 어떻게 그릴지 정한다. 셰이딩과 번호·노멀·백페이스 표시. | `shading: Literal['wire', 'wire_ghost', 'hidden_line', 'hidden_line_ghost', 'flat', 'flat_wire', 'smooth', 'smooth_wire', 'bbox'] \| None`<br>`ghost_others: bool`<br>`point_numbers: bool \| None`<br>`prim_numbers: bool \| None`<br>`vertex_numbers: bool \| None`<br>`point_markers: bool \| None`<br>`point_normals: bool \| None`<br>`prim_normals: bool \| None`<br>`vertex_normals: bool \| None`<br>`backfaces: bool \| None` |  |
| `set_view` | `viewport` | 자유 시점을 각도·거리·바라볼 대상으로 정한다. 카메라 노드를 만들지 않는다. | `azimuth: float`<br>`elevation: float`<br>`distance: float \| None`<br>`target: str \| list[float] \| None` |  |
| `set_viewport_renderer` | `viewport` | 뷰포트용 Hydra 렌더러를 바꾼다. 이름을 생략하면 고를 수 있는 것을 알려 준다. | `name: str \| None` |  |
| `list_panes` | `viewport` | 지금 열려 있는 패널 탭들. 사용자가 무엇을 보고 있는지 알 수 있다. |  |  |
| `set_current_network` | `viewport` | 네트워크 에디터가 보는 네트워크를 바꾼다. | `path: str` |  |
| `make_video` | `video` | 카메라 OpenGL 렌더나 이미지 시퀀스를 영상 하나로 굽고, 다시 읽어 확인한다. | `output: str`<br>`source: str \| None`<br>`start: float \| None`<br>`end: float \| None`<br>`fps: float`<br>`width: int`<br>`height: int`<br>`camera: str \| None`<br>`label: str \| None`<br>`font_file: str \| None`<br>`exposure: float`<br>`crf: int`<br>`overwrite: bool` |  |
| `compare_videos` | `video` | 두 소스를 나란히(또는 위아래로) 붙인 A/B 비교 영상을 굽고, 다시 읽어 확인한다. | `a: str`<br>`b: str`<br>`output: str`<br>`label_a: str \| None`<br>`label_b: str \| None`<br>`layout: Literal['horizontal', 'vertical']`<br>`start: float \| None`<br>`end: float \| None`<br>`fps: float`<br>`size: int \| None`<br>`font_file: str \| None`<br>`exposure: float`<br>`crf: int`<br>`overwrite: bool` |  |
| `visualize_attribute` | `visualize` | 어트리뷰트를 뷰포트에 색으로 표시한다. | `attribute: str`<br>`label: str`<br>`name: str \| None`<br>`geometry_class: Literal['vertex', 'point', 'primitive', 'detail', 'auto']`<br>`color_mode: Literal['attribasis', 'attribramped', 'constant', 'random', 'attribrandom']`<br>`range_mode: Literal['auto', 'min-max', 'center-width']`<br>`min_value: float \| None`<br>`max_value: float \| None` |  |
| `list_visualizers` | `visualize` | 씬 전역 비주얼라이저를 나열한다. |  |  |
| `set_visualizer_active` | `visualize` | 비주얼라이저를 켜거나 끈다. | `name: str`<br>`active: bool` |  |
| `remove_visualizer` | `visualize` | 비주얼라이저를 지운다. | `name: str` |  |
| `list_node_types` | `nodetypes` | 카테고리에서 쓸 수 있는 노드 타입을 찾는다. 무슨 노드를 써야 할지 모를 때 먼저 부른다. | `category: str`<br>`pattern: str`<br>`query: str \| None`<br>`offset: int`<br>`limit: int`<br>`parent: str \| None`<br>`include_hidden: bool`<br>`match: Literal['any', 'all']` |  |
| `node_type_info` | `nodetypes` | 노드를 만들기 전에 그 타입의 파라미터·입출력·도움말을 본다. | `category: str`<br>`type_name: str`<br>`parm_pattern: str`<br>`detailed: bool`<br>`include_help: Literal['none', 'summary', 'parms', 'inputs', 'all']`<br>`search: str \| None` |  |
| `save_scene` | `scene` | 씬을 저장한다. | `path: str \| None`<br>`overwrite: bool` |  |
| `load_scene` | `scene` | 씬 파일을 연다. | `path: str`<br>`discard_changes: bool` |  |
| `new_scene` | `scene` | 씬을 비우고 새로 시작한다. | `discard_changes: bool` |  |
| `set_frame_range` | `scene` | 플레이바의 프레임 범위를 정한다. | `start: float`<br>`end: float`<br>`current: float \| None` |  |
| `list_dependencies` | `deps` | 씬이 참조하는 외부 파일을 전부 나열하고, 실제로 있는지 확인한다. 이식성 판정도 한다. | `kinds: Sequence[str] \| None`<br>`missing_only: bool`<br>`include_outputs: bool`<br>`limit: int`<br>`check: Literal['none', 'portability']` |  |
| `collect_dependencies` | `deps` | 씬이 쓰는 파일을 한 디렉토리로 모은다. 원하면 씬이 그쪽을 보게 고친다. | `target_dir: str`<br>`kinds: Sequence[str] \| None`<br>`overwrite: bool`<br>`relink: bool`<br>`dry_run: bool` |  |
| `remap_paths` | `deps` | 파일 참조 경로의 일부를 바꾼다. 씬을 다른 기계로 옮길 때 쓴다. | `find: str`<br>`replace: str`<br>`kinds: Sequence[str] \| None`<br>`dry_run: bool` |  |
| `list_takes` | `takes` | 씬의 테이크를 나열하고 지금 어느 것이 켜져 있는지 알려 준다. name 을 주면 그 테이크가 담은 파라미터를 본다. | `name: str \| None` |  |
| `create_take` | `takes` | 테이크를 만든다. | `name: str`<br>`parent: str \| None`<br>`set_current: bool` |  |
| `set_current_take` | `takes` | 켜져 있는 테이크를 바꾼다. | `name: str` |  |
| `delete_take` | `takes` | 테이크를 지운다. 그 테이크에만 있던 파라미터 값은 사라진다. | `name: str`<br>`recurse: bool` |  |
| `take_include` | `takes` | 어떤 파라미터를 이 테이크에서 따로 움직이게 할지 정한다. | `name: str`<br>`path: str`<br>`parms: list[str] \| None`<br>`include: bool` |  |
| `node_errors` | `diagnose` | 노드 하나의 에러와 경고를 읽기만 한다. 쿡하지 않는다 - 가장 가벼운 확인. | `path: str` |  |
| `find_error_nodes` | `diagnose` | 범위 안에서 에러나 경고가 붙은 노드를 찾는다. 씬이 이상한데 어디가 문제인지 모를 때 먼저 부른다. | `root: str`<br>`depth: int` |  |
| `cook_node` | `diagnose` | 노드를 쿡해서 실제로 계산되는지 확인한다. cook=False 면 쿡하지 않고 쿡 상태만 본다. | `path: str`<br>`force: bool`<br>`cook: bool` |  |
| `delete_unused` | `diagnose` | 결과에 기여하지 않는 노드를 찾고, dry_run=False 면 지운다. 기본은 목록만 준다. | `parent: str`<br>`keep: list[str] \| None`<br>`dry_run: bool` |  |
| `get_expression` | `anim` | 파라미터에 걸린 식을 읽는다. | `path: str`<br>`name: str` |  |
| `set_expression` | `anim` | 파라미터에 식을 건다. | `path: str`<br>`name: str`<br>`expression: str`<br>`language: Literal['hscript', 'python']` |  |
| `clear_expression` | `anim` | 파라미터의 식과 키프레임을 떼고 보통 값으로 되돌린다. **키 애니메이션도 함께 지워진다.** | `path: str`<br>`name: str`<br>`keep_value: bool` |  |
| `set_keyframes` | `anim` | 키프레임을 여러 개 한 번에 찍는다. 여러 파라미터·여러 프레임이 Undo 하나로 묶인다. | `path: str`<br>`keys: list[dict[str, Any]]` |  |
| `get_keyframes` | `anim` | 파라미터의 키프레임 목록. | `path: str`<br>`name: str` |  |
| `delete_keyframes` | `anim` | 키프레임을 지운다. 범위를 주면 그 구간만. | `path: str`<br>`name: str`<br>`start: float \| None`<br>`end: float \| None` |  |
| `list_animated_parms` | `anim` | 노드에서 키프레임이나 식이 걸린 파라미터를 찾는다. | `path: str` |  |
| `run_python` | `execute` | Houdini 안에서 Python 을 실행한다. 전용 툴로 안 될 때만 쓴다. | `code: str`<br>`comment: str` |  |

## houdini_mcp

[README](houdini_mcp/README.md) · 4 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `get_entries` | `entries` | List the tool packages: key, description, whether loaded, and the tools each one contains. | `package: str \| None` |  |
| `load_package` | `entries` | Load a tool package so its tools become callable. Returns the tools that were added. | `package: str` |  |
| `unload_package` | `entries` | Unload a tool package to free a slot and shrink the tool list. Its tools stop being callable. | `package: str` |  |
| `describe_tool` | `entries` | Show one loaded tool's full description, argument schema, package and undo behaviour. | `name: str` |  |

## houdini_mcp_chop

[README](houdini_mcp_chop/README.md) · 12 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `apply_chop_filter` | `build` | CHOP 뒤에 필터를 달고 **전후 통계를 비교해서** 돌려준다. | `path: str`<br>`filter: str`<br>`comment: str`<br>`name: str \| None`<br>`strength: float \| None`<br>`parms: dict[str, Any] \| None` |  |
| `list_channels` | `data` | CHOP 의 채널 목록. 이름·샘플 수·값 범위까지 한 줄씩. | `path: str`<br>`output_index: int` |  |
| `channel_stats` | `data` | 채널의 전체 분석. 이 팩의 핵심 툴이다. | `path: str`<br>`channels: Sequence[str] \| None`<br>`output_index: int`<br>`sections: Sequence[Literal['stats', 'spikes', 'still', 'loop', 'sparkline']] \| None`<br>`spike_threshold: float`<br>`still_tolerance: float \| None`<br>`loop_tolerance: float`<br>`sparkline_points: int` |  |
| `channel_samples` | `data` | 채널의 **실제 값**을 본다. 구간을 좁히거나 추려서. | `path: str`<br>`channel: str`<br>`start_frame: float \| None`<br>`end_frame: float \| None`<br>`max_points: int`<br>`output_index: int` |  |
| `export_to_keyframes` | `transfer` | CHOP 채널을 파라미터 키프레임으로 굽는다. **값이 맞는지 검증해서** 돌려준다. | `path: str`<br>`targets: dict[str, str] \| None`<br>`channels: Sequence[str] \| None`<br>`interpolation: str`<br>`output_index: int` |  |
| `import_from_parms` | `transfer` | 애니메이션된 파라미터를 Channel CHOP 으로 가져온다. | `parent: str`<br>`parms: Sequence[str]`<br>`comment: str`<br>`name: str \| None` |  |
| `set_chop_export` | `transfer` | CHOP 의 익스포트 플래그를 켜고 끈다. 파라미터를 **살아 있는 채로** 몬다. | `path: str`<br>`enable: bool` |  |
| `export_channels` | `files` | CHOP 노드 출력(채널)을 클립 파일로 쓴다 — 파라미터 키프레임이 아니다. 채널 이름이 보존된다. | `path: str`<br>`file_path: str`<br>`start_frame: float \| None`<br>`end_frame: float \| None`<br>`step: float` |  |
| `import_channels` | `files` | 채널 파일을 File CHOP 으로 읽어 들이고, 실제로 무엇이 들어왔는지 돌려준다. | `parent: str`<br>`file_path: str`<br>`comment: str`<br>`name: str \| None`<br>`envelope_points: int`<br>`set_audio_flag: bool` |  |
| `export_parm_channels` | `files` | 파라미터 키프레임(애니메이션)을 `.chan` / `.bchan` 으로 쓴다 — CHOP 노드 출력이 아니다. 다른 DCC 가 읽는다. | `parms: Sequence[str]`<br>`file_path: str`<br>`start_frame: float \| None`<br>`end_frame: float \| None` |  |
| `import_parm_channels` | `files` | `.chan` / `.bchan` 을 파라미터 키프레임으로 읽어 넣는다 — CHOP 노드를 만들지 않는다. | `parms: Sequence[str]`<br>`file_path: str`<br>`start_frame: float \| None`<br>`end_frame: float \| None` |  |
| `bake_channels` | `bake` | 파라미터에 걸린 식을 키프레임으로 굽는다 — CHOP 노드를 만들지 않는다. 값이 보존됐는지 확인해서 준다. | `parms: Sequence[str]`<br>`start_frame: float \| None`<br>`end_frame: float \| None`<br>`step: float`<br>`interpolation: str`<br>`keep_expression: bool` |  |

## houdini_mcp_cop

[README](houdini_mcp_cop/README.md) · 4 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `cop_preview` | `preview` | COP 노드가 만든 이미지를 그림으로 본다. composite view 를 대신한다. | `nodes: list[str]`<br>`frame: float \| None`<br>`tile_size: int`<br>`columns: int`<br>`normalize: Literal['auto', 'on', 'off']` |  |
| `cop_layer_info` | `preview` | COP 노드의 출력마다 레이어 정보를 수치로 돌려준다. | `path: str`<br>`frame: float \| None` |  |
| `validate_cop_network` | `network` | copnet 하나를 훑어 연결 실수를 모아 알린다. subnet/block 안에 중첩된 COP 노드도 재귀적으로 본다(직속 자식만 보면 한 단계 아래가 깨져 있어도 ok=True 가 나올 수 있다). | `path: str`<br>`cook: bool` |  |
| `export_cop_layers` | `export` | COP 노드의 출력을 `image` ROP 으로 파일에 굽고, 다시 읽어 검증한다. | `cop_path: str`<br>`outputs: list[str]`<br>`file_pattern: str`<br>`comment: str`<br>`frame_range: list[float] \| None`<br>`color: Literal['auto', 'raw', 'converted']`<br>`resolution: list[int] \| None` |  |

## houdini_mcp_dop

[README](houdini_mcp_dop/README.md) · 19 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_dopnet` | `setup` | 빈 DOP 네트워크를 만들고 중력·머지·출력을 이어 돌려준다. | `parent: str`<br>`name: str`<br>`comment: str`<br>`gravity: float`<br>`start_frame: int \| None`<br>`substeps: int \| None`<br>`cache_size_mb: int \| None` |  |
| `dop_recipes` | `setup` | DOP 오브젝트 타입별 레시피 표 — 솔버 짝, 소스를 받는 파라미터, 소스 노드, 되읽기 방식. | `object_type: str \| None` |  |
| `add_dop_object` | `setup` | 오브젝트를 시뮬에 편입시키고 솔버·되읽기까지 이은 뒤, 만든 것을 전부 설명해 돌려준다. | `dopnet: str`<br>`object_type: str`<br>`comment: str`<br>`source_object: str \| None`<br>`name: str \| None`<br>`solver_type: str \| None`<br>`parms: dict[str, Any] \| None`<br>`constraints_sop: str \| None`<br>`create_import: bool` |  |
| `add_dop_force` | `setup` | 힘 노드를 알맞은 자리에 끼워 넣고 무엇이 바뀌었는지 돌려준다. | `dopnet: str`<br>`force_type: str`<br>`comment: str`<br>`name: str \| None`<br>`parms: dict[str, Any] \| None`<br>`affect_objects: str \| None`<br>`target_solver: str \| None` |  |
| `add_sim_source` | `sources` | SOP 소스를 DOP 오브젝트의 솔버 소싱 입력에 문다. 만든 노드와 걸린 필드 행을 돌려준다. | `dopnet: str`<br>`source_sop: str`<br>`target_object: str`<br>`comment: str`<br>`fields_map: dict[str, str] \| None`<br>`op: Literal['copy', 'add', 'sub', 'mul', 'div', 'max', 'min', 'average', 'guide', 'blend', 'none'] \| None`<br>`name: str \| None`<br>`constraints_sop: str \| None`<br>`parms: dict[str, Any] \| None` |  |
| `list_dop_objects` | `objects` | 쿡된 시뮬 안의 오브젝트들과 각각의 상태. | `dopnet: str`<br>`pattern: str` |  |
| `dop_object_info` | `objects` | 시뮬 오브젝트 하나를 깊게. 레코드, 서브데이터, 만든 노드와 그 코멘트. | `dopnet: str`<br>`name: str`<br>`group_subdata: bool` |  |
| `dop_relationships` | `objects` | 시뮬의 릴레이션십 — 무엇이 무엇에 영향을 주고 어떤 컨스트레인트가 있는지. | `dopnet: str` |  |
| `simulation_info` | `objects` | 시뮬 구성 전체 — 솔버, 타임스텝, 서브스텝, 캐시 설정, 현재 상태. | `dopnet: str` |  |
| `list_dop_fields` | `fields` | 시뮬 오브젝트가 가진 볼륨 필드 목록 — 종류, 해상도, 복셀 수, 메모리. | `dopnet: str`<br>`name: str`<br>`include_temp: bool` |  |
| `field_stats` | `fields` | 필드 하나의 값 통계. 복셀을 통째로 넘기지 않는다. | `dopnet: str`<br>`name: str`<br>`field: str`<br>`deep: bool`<br>`bins: int` |  |
| `step_simulation` | `run` | 현재 프레임에서 N 프레임 진행시키고 프레임별 상태를 돌려준다. | `dopnet: str`<br>`frames: int`<br>`deep_fields: bool`<br>`speed_limit: float` |  |
| `test_simulation` | `run` | 저해상도로 N 프레임 돌려 보고 프레임별 리포트를 돌려준다. | `dopnet: str`<br>`start: int`<br>`end: int`<br>`resolution_factor: float`<br>`substeps: int \| None`<br>`deep_fields: bool`<br>`speed_limit: float`<br>`extra_parms: list[str] \| None` |  |
| `reset_simulation` | `run` | 시뮬 캐시를 버리고 처음 상태로 돌린다. 버린 메모리를 돌려준다. | `dopnet: str`<br>`cook_first_frame: bool` |  |
| `sim_memory` | `run` | 시뮬 메모리를 오브젝트별·서브데이터별로 갈라 준다. | `dopnet: str`<br>`top: int` |  |
| `write_sim_cache` | `cache` | 시뮬을 /out 의 Dynamics ROP 으로 프레임 범위만큼 .sim 파일로 굽는다. | `dopnet: str`<br>`directory: str`<br>`start: int`<br>`end: int`<br>`comment: str`<br>`filename: str \| None`<br>`compress: bool`<br>`deep_fields: bool`<br>`speed_limit: float`<br>`background: bool` |  |
| `load_sim_cache` | `cache` | 구운 .sim 캐시를 시뮬에 되읽게 하거나(enable=True) 되읽기를 끈다(enable=False). | `dopnet: str`<br>`comment: str`<br>`pattern: str \| None`<br>`enable: bool` |  |
| `sim_cache_status` | `cache` | 이 시뮬의 캐시 상태 — 메모리 캐시, Dynamics ROP 출력, File DOP 의 .sim 파일. | `dopnet: str`<br>`start: int \| None`<br>`end: int \| None` |  |
| `validate_simulation` | `check` | 돌리기 전에 시뮬 셋업을 점검하고, 무엇이 빠졌고 어떻게 고치는지 돌려준다. | `dopnet: str` |  |

## houdini_mcp_dop_rbd

[README](houdini_mcp_dop_rbd/README.md) · 3 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `rbd_piece_stats` | `diagnose` | RBD 조각을 시뮬 전에 점검한다. 시작하자마자 떨어질 조각을 미리 찾는다. | `path: str`<br>`constraints: str \| None`<br>`constraints_output: int`<br>`density: float`<br>`sliver_volume: float`<br>`output: int`<br>`limit: int` |  |
| `rbd_sim_report` | `diagnose` | RBD 시뮬을 프레임별로 읽어 무엇이 언제 움직이고 끊겼는지 돌려준다. | `path: str`<br>`frames: list[float] \| None`<br>`start: float`<br>`end: float`<br>`exclude: str`<br>`quiet_until: float \| None`<br>`constraints: str \| None`<br>`constraints_output: int \| None`<br>`moved_threshold: float`<br>`output: int`<br>`group_by: str`<br>`limit: int` |  |
| `rbd_constraint_stats` | `constraints` | RBD 제약 지오메트리를 종류·강도·조각별 연결 수로 요약한다. | `path: str`<br>`output: int`<br>`limit: int` |  |

## houdini_mcp_groom

[README](houdini_mcp_groom/README.md) · 3 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `card_fit_report` | `cards` | 헤어 카드 메시가 원본 스트랜드를 얼마나 덮는지(거리 통계·커버리지)를 잰다. | `cards_path: str`<br>`strands_path: str`<br>`tolerance: float \| None`<br>`card_attrib: str \| None`<br>`skin_path: str \| None` |  |
| `groom_chain_info` | `groom` | 그룸 체인의 Guides/Skin/Skin VDB 3스트림 배선을 검증하고 위반 지점을 리포트한다. | `path: str` |  |
| `strand_stats` | `strands` | 가이드·헤어 커브의 수, 길이 분포, 점 수, 폭 범위, 루트 퍼짐, 이상치를 요약한다. | `path: str`<br>`output: int`<br>`group: str \| None`<br>`width_attribs: Sequence[str]` |  |

## houdini_mcp_hda

[README](houdini_mcp_hda/README.md) · 24 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_hda` | `create` | 서브넷을 디지털 에셋(HDA)으로 굽는다. | `path: str`<br>`name: str`<br>`hda_file: str`<br>`comment: str`<br>`namespace: str \| None`<br>`version: str \| None`<br>`label: str \| None`<br>`icon: str \| None`<br>`min_inputs: int`<br>`max_inputs: int` |  |
| `save_as_hda` | `create` | 이미 있는 HDA 정의를 다른 .hda 파일로 복사한다. 이름도 바꿀 수 있다. | `target: str`<br>`hda_file: str`<br>`name: str \| None`<br>`namespace: str \| None`<br>`version: str \| None`<br>`label: str \| None`<br>`install: bool` |  |
| `hda_interface` | `interface` | HDA 정의의 파라미터 인터페이스를 폴더까지 펼쳐 읽는다. | `target: str` |  |
| `add_hda_parm` | `interface` | HDA 정의의 인터페이스에 파라미터를 새로 붙이고 .hda 파일에 저장한다. | `target: str`<br>`kind: Literal['float', 'int', 'string', 'toggle', 'menu', 'button', 'ramp_float', 'ramp_color', 'separator']`<br>`name: str`<br>`label: str`<br>`size: int`<br>`default: Any`<br>`min_value: float \| None`<br>`max_value: float \| None`<br>`menu_items: list[str] \| None`<br>`menu_labels: list[str] \| None`<br>`string_type: Literal['regular', 'file', 'node', 'node_list']`<br>`help_text: str \| None`<br>`folder: list[str] \| None`<br>`disable_when: str \| None`<br>`hide_when: str \| None`<br>`script_callback: str \| None`<br>`script_callback_language: Literal['python', 'hscript']` |  |
| `promote_parm` | `interface` | 내부 노드의 파라미터를 HDA 인터페이스로 끌어올리고 식으로 묶는다. | `path: str`<br>`inner: str`<br>`parm: str`<br>`name: str \| None`<br>`label: str \| None`<br>`folder: list[str] \| None`<br>`link: bool`<br>`relock: bool` |  |
| `remove_hda_parm` | `interface` | HDA 인터페이스에서 파라미터나 폴더를 뗀다. | `target: str`<br>`name: str` |  |
| `reorder_hda_parms` | `interface` | HDA 인터페이스의 최상위 항목 순서를 바꾼다. | `target: str`<br>`order: list[str]` |  |
| `edit_hda_parm` | `interface` | 이미 있는 HDA 인터페이스 파라미터를 제자리에서 고친다. | `target: str`<br>`name: str`<br>`label: str \| None`<br>`default: Any`<br>`min_value: float \| None`<br>`max_value: float \| None`<br>`disable_when: str \| None`<br>`hide_when: str \| None`<br>`help_text: str \| None`<br>`script_callback: str \| None`<br>`script_callback_language: Literal['python', 'hscript']` |  |
| `collapse_to_subnet` | `edit_loop` | 여러 노드를 서브넷 하나로 묶는다. HDA 를 굽기 전 준비 단계. | `paths: list[str]`<br>`name: str`<br>`comment: str` |  |
| `set_hda_editable` | `edit_loop` | HDA 인스턴스의 내용물 잠금을 풀거나 되돌린다. | `path: str`<br>`editable: bool` |  |
| `save_hda_contents` | `edit_loop` | 잠금을 푼 인스턴스의 내용물을 정의에 굽고 .hda 파일에 저장한다. | `path: str`<br>`note: str`<br>`relock: bool` |  |
| `hda_sections` | `sections` | HDA 정의 안의 섹션을 나열한다. 크기와 언어, 내용 앞부분까지. | `target: str` |  |
| `get_hda_section` | `sections` | 섹션 하나의 내용을 통째로 읽는다. | `target: str`<br>`name: str` |  |
| `set_hda_section` | `sections` | 섹션 내용을 쓰고 .hda 파일에 저장한다. 없으면 만든다. | `target: str`<br>`name: str`<br>`contents: str`<br>`language: Literal['python', 'hscript', 'text'] \| None` |  |
| `remove_hda_section` | `sections` | 섹션을 지우고 .hda 파일에 저장한다. | `target: str`<br>`name: str` |  |
| `install_hda` | `manage` | .hda 라이브러리를 이 세션에 설치한다. 무엇이 들어오는지 함께 돌려준다. | `file_path: str` |  |
| `uninstall_hda` | `manage` | .hda 라이브러리를 이 세션에서 뺀다. 파일은 그대로 둔다. | `file_path: str`<br>`force: bool` |  |
| `reload_hda` | `manage` | .hda 파일을 디스크에서 다시 읽는다. 씬의 인스턴스가 새 정의로 갱신된다. | `file_path: str` |  |
| `list_installed_hdas` | `manage` | 이 세션에 설치된 HDA 라이브러리와 그 안의 에셋들을 나열한다. | `pattern: str \| None`<br>`category: str \| None`<br>`limit: int` |  |
| `hda_info` | `manage` | HDA 정의 하나를 자세히 읽는다 — 메타데이터·옵션·섹션·인스턴스까지. | `target: str` |  |
| `set_hda_options` | `manage` | 이미 있는 HDA 정의의 메타데이터를 고친다. `create_hda` 는 구울 때만 이걸 정했다. | `target: str`<br>`preferred: bool \| None`<br>`hidden: bool \| None`<br>`tab_submenu: list[str] \| None`<br>`min_inputs: int \| None`<br>`max_inputs: int \| None`<br>`label: str \| None`<br>`icon: str \| None` |  |
| `expand_hda` | `vcs` | .hda 파일을 디렉토리로 펼친다. Git 에 올릴 수 있는 모양으로. | `file_path: str`<br>`directory: str`<br>`uncompress_contents: bool` |  |
| `collapse_hda` | `vcs` | 펼쳐 둔 디렉토리를 다시 .hda 파일로 접는다. | `directory: str`<br>`file_path: str`<br>`install: bool` |  |
| `validate_hda` | `check` | HDA 를 실제로 인스턴스화하고 쿡해서 동작하는지 확인한다. 임시 노드는 지운다. | `target: str`<br>`parms: dict[str, Any] \| None`<br>`frame: float \| None`<br>`inputs: list[str] \| None`<br>`test_input: Literal['box', 'grid'] \| None` |  |

## houdini_mcp_io

[README](houdini_mcp_io/README.md) · 10 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `write_geometry` | `export` | SOP 지오메트리를 Geometry ROP 으로 네이티브 포맷에 쓰고, 다시 읽어 맞는지 확인한다. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`verify: bool`<br>`background: bool` |  |
| `export_formats` | `export` | 어떤 포맷을 어느 툴로 쓰고 읽어야 하는지, 이 설치에서 무엇이 되는지 알려 준다. |  |  |
| `export_usd` | `usd` | SOP 이나 LOP 을 USD ROP 으로 내보내고, pxr 로 다시 열어 확인한다. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`flatten: bool`<br>`set_metadata: bool`<br>`default_prim: str \| None`<br>`run_usdchecker: bool`<br>`background: bool` |  |
| `export_alembic` | `interchange` | SOP 을 Alembic ROP 으로 내보내고, 다시 읽어 점 수와 계층을 확인한다. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`background: bool` |  |
| `export_fbx` | `interchange` | OBJ 서브트리나 SOP 하나를 FBX ROP 으로 내보내고, 헤더를 확인한다. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`ascii_format: bool`<br>`convert_units: bool`<br>`axis: Literal['yupright', 'yupleft', 'zupright', 'currentup'] \| None`<br>`deforms_as_vertex_cache: bool`<br>`background: bool` |  |
| `export_gltf` | `interchange` | SOP 이나 OBJ 를 glTF ROP 으로 .gltf/.glb 로 내보내고, 파일을 읽어 확인한다. | `path: str`<br>`file_path: str`<br>`comment: str`<br>`overwrite: bool`<br>`frame_range: Sequence[float] \| None`<br>`export_materials: bool`<br>`draco_compression: bool`<br>`background: bool` |  |
| `probe_file` | `load` | 파일을 **실제로 열어** 안에 무엇이 들었는지 돌려준다. | `file_path: str`<br>`detail: bool` |  |
| `import_geometry` | `load` | 디스크의 지오메트리 파일을 SOP 으로 들인다(파일 -> SOP). 쿡해서 무엇이 들어왔는지 돌려준다. | `parent: str`<br>`file_path: str`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` |  |
| `import_fbx` | `load` | 씬 FBX(카메라·라이트·오브젝트 계층·애니메이션)를 /obj 로 들이고, 무엇이 들어왔는지 센다. | `file_path: str`<br>`comment: str`<br>`as_subnet: bool`<br>`name: str \| None`<br>`import_animation: bool`<br>`import_materials: bool`<br>`convert_units: bool` |  |
| `import_scene` | `load` | 다른 .hip 의 노드를 현재 씬에 합친다. 무엇이 들어왔는지 세어 준다. | `file_path: str`<br>`node_pattern: str`<br>`overwrite_on_conflict: bool` |  |

## houdini_mcp_lop

[README](houdini_mcp_lop/README.md) · 27 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `stage_info` | `stage` | 스테이지 요약 - 프림 수, 타입별 분포, 레이어 수, up axis, 단위, 시간 범위. | `lop: str`<br>`frame: float \| None` |  |
| `list_prims` | `stage` | 계층을 깊이·개수 제한을 두고 훑는다. | `lop: str`<br>`root: str`<br>`depth: int`<br>`limit: int`<br>`include_inactive: bool`<br>`frame: float \| None` |  |
| `find_prims` | `stage` | Houdini 의 프림 패턴으로 프림을 찾는다. | `lop: str`<br>`pattern: str`<br>`limit: int`<br>`traversal: Literal['default', 'all', 'defined', 'active', 'loaded']` |  |
| `prim_info` | `stage` | 프림 하나의 전부 - 타입, 스키마, 가시성, 바운드, 머티리얼 바인딩, 배리언트. | `lop: str`<br>`primpath: str`<br>`include_attributes: bool`<br>`frame: float \| None` |  |
| `prim_stats` | `stage` | 프림 아래의 통계 - 타입별 개수, 지오메트리 양, kind, 페이로드 로드 상태. | `lop: str`<br>`primpath: str`<br>`geometry_counts: bool`<br>`frame: float \| None` |  |
| `usd_schema_info` | `schema` | USD 프림 타입·API 스키마 목록과, 스키마 하나가 정의하는 속성(이름·타입·기본값). | `name: str \| None`<br>`query: str \| None`<br>`kind: Literal['all', 'typed', 'api']`<br>`property_query: str \| None`<br>`limit: int` |  |
| `list_usd_attributes` | `attrs` | 프림의 어트리뷰트 목록 - 이름, 타입, 값이 걸렸는지, 시간에 따라 변하는지. | `lop: str`<br>`primpath: str`<br>`authored_only: bool`<br>`frame: float \| None` |  |
| `get_usd_attribute` | `attrs` | 어트리뷰트 값을 컴포지션이 끝난 뒤의 값으로 읽는다. | `lop: str`<br>`primpath: str`<br>`name: str`<br>`frame: float \| None`<br>`max_array: int` |  |
| `set_usd_attribute` | `attrs` | 어트리뷰트에 값을 건다. `pythonscript` LOP 을 끼워 넣는 방식이다. | `lop: str`<br>`primpath: str`<br>`name: str`<br>`value: UsdValue`<br>`comment: str`<br>`type_name: str \| None`<br>`frame: float \| None`<br>`node_name: str \| None` |  |
| `layer_stack` | `layers` | 스테이지의 루트 레이어 스택 - 어떤 레이어가 어떤 순서로 겹쳐 있는가. | `lop: str`<br>`include_session: bool` |  |
| `layer_contents` | `layers` | 레이어의 실제 내용을 USDA 텍스트로 본다. | `lop: str`<br>`identifier: str`<br>`primpath: str \| None`<br>`max_chars: int` |  |
| `prim_origin` | `layers` | 이 프림(또는 어트리뷰트) 값이 **어느 레이어의 어느 아크에서 왔는가**. | `lop: str`<br>`primpath: str`<br>`attribute: str \| None`<br>`frame: float \| None` |  |
| `composition_arcs` | `composition` | 이 프림에 걸린 컴포지션 아크 전부 - 무엇이 어디서 끌려왔는가. | `lop: str`<br>`primpath: str`<br>`arc_types: list[Literal['reference', 'payload', 'variant', 'inherit', 'specialize', 'relocate', 'root']] \| None`<br>`include_ancestral: bool` |  |
| `set_variant` | `composition` | 배리언트를 고른다. `setvariant` LOP 을 끼워 넣는다. | `lop: str`<br>`primpath: str`<br>`variant_set: str`<br>`variant: str`<br>`comment: str`<br>`node_name: str \| None` |  |
| `add_reference` | `composition` | 레퍼런스·페이로드·인헤릿·스페셜라이즈를 건다. `reference` LOP 을 끼워 넣는다. | `lop: str`<br>`primpath: str`<br>`comment: str`<br>`file_path: str \| None`<br>`reference_type: Literal['file', 'payload', 'prim', 'inherit', 'specialize']`<br>`source_prim: str \| None`<br>`create_prims: bool`<br>`node_name: str \| None` |  |
| `add_sublayer` | `composition` | USD 파일을 서브레이어로 깐다. `sublayer` LOP 을 끼워 넣는다. | `lop: str`<br>`file_path: str`<br>`comment: str`<br>`node_name: str \| None` |  |
| `set_prim_transform` | `layout` | 프림을 이 위치·회전·크기로 놓는다(절대값). `pythonscript` LOP 을 끼워 넣는다. | `lop: str`<br>`primpath: str`<br>`comment: str`<br>`translate: list[float] \| None`<br>`rotate: list[float] \| None`<br>`scale: list[float] \| None`<br>`space: Literal['local', 'world']`<br>`frame: float \| None`<br>`node_name: str \| None` |  |
| `set_prim_active` | `layout` | 프림을 비활성화하거나 다시 활성화한다. `configureprimitive` LOP 을 끼워 넣는다. | `lop: str`<br>`primpath: str`<br>`active: bool`<br>`comment: str`<br>`node_name: str \| None` |  |
| `import_sop` | `layout` | 살아있는 **SOP 노드**의 지오메트리를 스테이지로 들여온다. `sopimport` LOP 을 끼워 넣는다. 인자로 받는 것은 디스크의 파일이 아니라 SOP 노드 경로다 - 디스크의 지오메트리 파일(.abc/.usd/.gltf/...)을 먼저 SOP 으로 읽으려면 houdini_mcp_io 의 `import_geometry` 를 쓰고, 그 결과 SOP 경로를 여기 `sop_path` 로 넘기세요. | `lop: str`<br>`sop_path: str`<br>`primpath: str`<br>`comment: str`<br>`node_name: str \| None` |  |
| `create_camera` | `camera` | USD 카메라를 만든다(camera LOP). frame_prims 를 주면 그 프림들이 화면에 차게 놓는다. | `lop: str`<br>`primpath: str`<br>`comment: str`<br>`frame_prims: str \| None`<br>`focal: float \| None`<br>`resolution: list[int] \| None`<br>`direction: list[float] \| None`<br>`padding: float`<br>`translate: list[float] \| None`<br>`rotate: list[float] \| None`<br>`node_name: str \| None` |  |
| `list_lights` | `lights` | 스테이지의 라이트 전부 - 타입, 세기, 색, 위치. | `lop: str`<br>`limit: int` |  |
| `light_info` | `lights` | 라이트 하나의 전부 - 세기, 색, 모양, 셰이핑, 그림자, 링킹, 변환. | `lop: str`<br>`primpath: str` |  |
| `create_light` | `lights` | UsdLux 라이트를 만든다(light / domelight LOP). | `lop: str`<br>`light_type: LightType`<br>`primpath: str`<br>`comment: str`<br>`intensity: float \| None`<br>`exposure: float \| None`<br>`color: list[float] \| None`<br>`translate: list[float] \| None`<br>`rotate: list[float] \| None`<br>`texture: str \| None`<br>`properties: dict[str, Any] \| None`<br>`node_name: str \| None` |  |
| `set_light` | `lights` | 이미 있는 라이트 프림의 속성을 바꾼다. `pythonscript` LOP 을 끼워 넣는다. | `lop: str`<br>`primpath: str`<br>`comment: str`<br>`properties: dict[str, Any] \| None`<br>`node_name: str \| None` |  |
| `set_light_link` | `lights` | 라이트가 비출(또는 그림자를 드리울) 지오메트리를 정한다 - 라이트 링킹. | `lop: str`<br>`light: str`<br>`comment: str`<br>`include: list[str] \| None`<br>`exclude: list[str] \| None`<br>`link: Literal['light', 'shadow']`<br>`node_name: str \| None` |  |
| `create_light_rig` | `lightrig` | 검증용 기본 조명 - 대상과 카메라 기준 3점 조명(key/fill/rim)과 환경 돔. | `lop: str`<br>`comment: str`<br>`target: str \| None`<br>`camera: str \| None`<br>`root: str`<br>`key_intensity: float`<br>`fill_intensity: float`<br>`rim_intensity: float`<br>`dome_texture: str \| None`<br>`dome_intensity: float` |  |
| `validate_stage` | `check` | 스테이지를 훑어 흔한 문제를 찾는다 - 깨진 에셋 경로, 빈 프림, 바인딩 누락. | `lop: str`<br>`check_materials: bool` |  |

## houdini_mcp_mat

[README](houdini_mcp_mat/README.md) · 13 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_material` | `build` | 머티리얼을 만든다. 셰이더 노드와 출력 배선까지 갖춘 채로 나온다. | `parent: str`<br>`name: str`<br>`comment: str`<br>`kind: Literal['materialx', 'karma', 'usdpreview', 'principled']` |  |
| `list_materials` | `query` | 씬의 머티리얼을 나열한다. 코멘트와 계열을 함께 준다. | `root: str`<br>`lop: str`<br>`max_results: int` |  |
| `material_info` | `query` | 머티리얼 하나를 전부 본다 — 셰이더, 연결, 텍스처, 이 머티리얼을 거는 노드. | `path: str` |  |
| `validate_material` | `query` | 머티리얼이 실제로 유효한지 검증한다. MaterialX 라이브러리가 판정한다. | `path: str` |  |
| `assign_material` | `assign` | 머티리얼을 지오메트리에 걸고, **실제로 걸렸는지 확인해서** 돌려준다. | `target: str`<br>`material: str`<br>`comment: str`<br>`group: str`<br>`prim_pattern: str` |  |
| `list_assignments` | `assign` | 무엇에 어떤 머티리얼이 걸려 있는지 본다. 파라미터가 아니라 결과를 읽는다. | `path: str`<br>`max_prims: int` |  |
| `assign_texture` | `texture` | 텍스처를 셰이더 입력에 붙인다. 붙이기 전에 **파일을 열어 확인한다.** | `material: str`<br>`to_input: str`<br>`file: str`<br>`comment: str`<br>`usage: Literal['color', 'scalar', 'normal'] \| None`<br>`colorspace: str`<br>`name: str`<br>`output: Literal['surface', 'displacement']` |  |
| `reload_textures` | `texture` | 텍스처 캐시를 비운다. 디스크에서 텍스처를 바꿨을 때 쓴다. |  |  |
| `list_color_spaces` | `color` | 쓸 수 있는 컬러스페이스 - OCIO 설정과, 텍스처 파라미터 메뉴가 받는 값. | `pattern: str`<br>`path: str`<br>`parm: str` |  |
| `set_color_space` | `color` | 텍스처 노드의 컬러스페이스를 건다. 메뉴에 없는 값이면 거절한다. | `path: str`<br>`colorspace: str`<br>`parm: str` |  |
| `save_material` | `preset` | 머티리얼을 MaterialX 문서(.mtlx)로 저장하고, 저장한 것을 다시 읽어 검증한다. | `material: str`<br>`file: str` |  |
| `list_material_presets` | `preset` | 디렉토리의 MaterialX(.mtlx) 문서를 나열한다. 안에 무엇이 들었는지까지. | `directory: str` |  |
| `load_material` | `preset` | MaterialX 문서를 읽어 머티리얼로 세운다. save_material 의 반대다. | `file: str`<br>`parent: str`<br>`name: str`<br>`comment: str`<br>`nodegraph: str` |  |

## houdini_mcp_render

[README](houdini_mcp_render/README.md) · 10 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `render_settings` | `settings` | LOP 노드가 만든 스테이지의 렌더 설정을 UsdRender 스키마로 읽는다. | `path: str`<br>`settings_prim: str \| None` |  |
| `list_renderers` | `settings` | 이 설치본에서 husk 로 최종 렌더에 쓸 수 있는 Hydra 렌더 델리게이트. |  |  |
| `list_aov_sources` | `configure` | 이 설치본의 Karma 가 내보낼 수 있는 AOV(RenderVar) 이름과 소스를 나열한다. | `renderer: Literal['karma']`<br>`pattern: str \| None` |  |
| `set_render_settings` | `configure` | Karma Render Settings LOP 을 만들거나 고치고, 스테이지에서 다시 읽어 검증한다. | `lop: str`<br>`comment: str`<br>`camera: str \| None`<br>`resolution: list[int] \| None`<br>`samples: int \| None`<br>`output: str \| None`<br>`aovs: list[str] \| None`<br>`name: str \| None` |  |
| `validate_render` | `check` | 렌더를 걸어도 되는 상태인지 스테이지를 훑어 점검한다. | `path: str`<br>`settings_prim: str \| None` |  |
| `start_render` | `run` | USD Render ROP(Karma)을 씬에 두고 별도 hython 에서 렌더한다. Houdini 는 멈추지 않는다. | `target: str`<br>`comment: str`<br>`frame_range: list[float] \| None`<br>`output: str \| None`<br>`resolution: list[int] \| None`<br>`renderer: str \| None`<br>`settings_prim: str \| None`<br>`samples_percent: float \| None`<br>`rop_name: str \| None`<br>`skip_validation: bool` |  |
| `image_info` | `result` | 이미지·텍스처를 열어 해상도·채널·AOV·비트뎁스와 채널별 픽셀 통계를 낸다. | `path: str`<br>`frame: float \| None`<br>`subimage: int`<br>`stats: bool`<br>`usage: Literal['color', 'scalar', 'normal'] \| None` |  |
| `image_preview` | `result` | 렌더된 이미지를 썸네일로 줄여 그림으로 돌려준다. 눈으로 확인할 때. | `path: str`<br>`width: int`<br>`frame: float \| None`<br>`subimage: int`<br>`exposure: float` |  |
| `compare_images` | `result` | 두 렌더를 픽셀 단위로 비교한다. 고친 것이 정말 달라졌는지 확인할 때. | `a: str`<br>`b: str`<br>`frame: float \| None`<br>`fail_threshold: float`<br>`warn_threshold: float` |  |
| `image_sequence_report` | `result` | 렌더한 시퀀스 전체를 훑어 빠진 프레임·검은 프레임·깜빡임을 찾는다. | `path: str`<br>`start: float`<br>`end: float`<br>`inc: float` |  |

## houdini_mcp_rig

[README](houdini_mcp_rig/README.md) · 25 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_skeleton` | `skeleton` | 조인트 목록으로 KineFX 스켈레톤을 만든다. | `parent: str`<br>`joints: Sequence[dict[str, Any]]`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` |  |
| `skeleton_info` | `skeleton` | 스켈레톤 전체를 한눈에 — 조인트 수, 루트, 깊이, 본 길이, 어트리뷰트. | `path: str`<br>`attributes: bool`<br>`limit: int` |  |
| `list_joints` | `skeleton` | 조인트를 계층 정보와 함께 나열한다. | `path: str`<br>`pattern: str`<br>`limit: int` |  |
| `joint_info` | `skeleton` | 조인트 하나를 자세히 — 계층 경로, 월드 위치, 회전행렬, 자식, 본 길이. | `path: str`<br>`joint: str` |  |
| `pose_joints` | `skeleton` | 조인트를 돌리거나 옮긴다. 자손이 FK 로 함께 따라온다. | `path: str`<br>`poses: Sequence[dict[str, Any]]`<br>`comment: str`<br>`name: str \| None`<br>`space: Literal['local', 'world']`<br>`display: bool` |  |
| `compare_poses` | `skeleton` | 두 스켈레톤의 짝지은 조인트가 얼마나 벌어졌는지 한 프레임에서 비교한다. | `path: str`<br>`reference: str`<br>`limit: int`<br>`mapping: dict[str, str] \| None` |  |
| `capture_skin` | `skin` | 메시를 스켈레톤에 붙이고, 붙은 결과를 통계로 돌려준다. | `mesh: str`<br>`skeleton: str`<br>`comment: str`<br>`name: str \| None`<br>`method: Literal['proximity', 'biharmonic']`<br>`max_influences: int`<br>`dropoff: float \| None`<br>`normalize: bool`<br>`display: bool` |  |
| `weight_stats` | `skin` | 스킨 웨이트 전체의 분포를 통계로 돌려준다. | `path: str`<br>`top: int` |  |
| `find_unweighted_points` | `skin` | 어디에도 붙지 않은 점을 찾는다. 디폼할 때 제자리에 남는 점들이다. | `path: str`<br>`limit: int` |  |
| `joint_influence` | `skin` | 조인트 하나가 어느 점을 얼마나 끌고 있는지 본다. | `path: str`<br>`joint: str`<br>`limit: int` |  |
| `deform_skin` | `skin` | 스킨을 포즈에 맞춰 디폼하고, 실제로 움직였는지 측정해서 돌려준다. | `rest: str`<br>`capture_pose: str`<br>`animated_pose: str`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` |  |
| `fix_weights` | `skin` | 스킨 웨이트를 고친다 — 스무딩, 작은 웨이트 버리기, 영향 수 제한, 합 1 정규화. 전후 요약을 준다. | `path: str`<br>`comment: str`<br>`normalize: bool`<br>`prune_below: float \| None`<br>`max_influences: int \| None`<br>`smooth_iterations: int`<br>`smooth_strength: float`<br>`name: str \| None`<br>`display: bool` |  |
| `apex_graph_info` | `apexgraph` | APEX 리그 그래프의 구조를 요약한다 — 노드·와이어·포트 수, 콜백 분포, 에러. 노드 목록도 준다. | `path: str`<br>`nodes: bool`<br>`pattern: str`<br>`limit: int`<br>`parms: bool` |  |
| `apex_rig_script` | `apexgraph` | APEX 그래프를 APEX 스크립트 코드로 디컴파일해서 돌려준다. | `path: str` |  |
| `apex_callbacks` | `apexgraph` | APEX 콜백·서브그래프 레지스트리를 검색한다. 리그 그래프에서 쓸 수 있는 연산 목록이다. | `pattern: str`<br>`limit: int`<br>`include_hidden: bool`<br>`kind: Literal['callback', 'subgraph']` |  |
| `apex_callback_info` | `apexgraph` | APEX 콜백 또는 서브그래프 하나의 시그니처 — 입력·출력 이름과 타입, 파라미터 기본값. | `name: str` |  |
| `build_fk_rig` | `apexgraph` | 스켈레톤에서 APEX FK 리그 그래프를 만든다 — `apex::buildfkgraph` 노드 래퍼다. | `skeleton: str`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` |  |
| `apex_script_apply` | `apexgraph` | APEX Script SOP 에 코드를 쓰고 컴파일해서 에러와 만들어진 그래프를 돌려준다. | `path: str`<br>`code: str`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` |  |
| `import_character` | `character` | FBX 캐릭터(스킨 + 스켈레톤 + 애니메이션)를 KineFX 로 들여오고 세 출력을 검증한다. | `fbx_file: str`<br>`comment: str`<br>`parent: str`<br>`name: str \| None`<br>`animation_file: str \| None`<br>`display: bool` |  |
| `export_character_fbx` | `character` | 캐릭터(스킨 + 스켈레톤 + 애니메이션)를 FBX 로 내보낸다. ROP FBX Character Output 을 쓴다. | `path: str`<br>`file: str`<br>`comment: str`<br>`frame_range: Sequence[float] \| None`<br>`capture_pose: str \| None`<br>`animated_pose: str \| None`<br>`name: str \| None` |  |
| `motionclip_info` | `motion` | MotionClip 을 요약한다 — 샘플 수, 프레임 범위, 루트 이동, 가장 많이 움직이는 조인트. | `path: str`<br>`limit: int` |  |
| `skeleton_to_motionclip` | `motion` | 애니메이션 스켈레톤을 MotionClip 으로 굽는다(kinefx::motionclip) 그리고 요약한다. | `path: str`<br>`comment: str`<br>`frame_range: Sequence[float] \| None`<br>`name: str \| None`<br>`display: bool` |  |
| `retarget_skeleton` | `retarget` | 원본 스켈레톤의 애니메이션을 대상 스켈레톤으로 옮기는 KineFX 리타깃 체인을 만든다. | `source: str`<br>`target: str`<br>`comment: str`<br>`mapping: dict[str, str] \| None`<br>`name: str \| None`<br>`display: bool` |  |
| `retarget_report` | `retarget` | 리타깃 결과가 원본 모션을 따라가는지 프레임별로 잰다 — 회전 오차, 루트 이동, 발 미끄러짐. | `source: str`<br>`target: str`<br>`mapping: dict[str, str] \| None`<br>`frame_range: Sequence[float] \| None`<br>`feet: Sequence[str] \| None`<br>`contact_tolerance: float` |  |
| `validate_rig` | `check` | 리그가 맞는지 검사한다. 이 팩의 간판이다. | `skeleton: str`<br>`skin: str \| None`<br>`max_influences: int` |  |

## houdini_mcp_sop

[README](houdini_mcp_sop/README.md) · 29 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `create_primitive` | `create` | 기본 도형 SOP 을 만들고 쿡해서 결과 통계를 돌려준다. | `parent: str`<br>`shape: Literal['box', 'sphere', 'tube', 'grid', 'torus', 'circle', 'platonic']`<br>`comment: str`<br>`name: str \| None`<br>`size: Sequence[float] \| None`<br>`center: Sequence[float] \| None`<br>`rotate: Sequence[float] \| None`<br>`divisions: Sequence[int] \| None`<br>`prim_type: Literal['poly', 'polysoup', 'polymesh', 'mesh', 'nurbs', 'bezier', 'prim', 'points']`<br>`platonic_solid: Literal['tetrahedron', 'cube', 'octahedron', 'icosahedron', 'dodecahedron', 'soccerball', 'teapot']`<br>`display: bool` |  |
| `create_curve` | `create` | 점 목록으로 곡선을 만든다. | `parent: str`<br>`points: Sequence[Sequence[float]]`<br>`comment: str`<br>`name: str \| None`<br>`closed: bool`<br>`curve_type: Literal['poly', 'nurbs', 'bezier']`<br>`display: bool` |  |
| `copy_to_points` | `create` | 소스 지오메트리를 타깃의 각 점에 복사한다. | `source: str`<br>`target: str`<br>`comment: str`<br>`name: str \| None`<br>`target_group: str`<br>`pack: bool`<br>`pivot: Literal['origin', 'centroid']`<br>`use_target_orientation: bool`<br>`display: bool` |  |
| `merge_sops` | `create` | 여러 SOP 을 하나로 합친다(Merge SOP). 입력마다 개수와, 입력 사이에 어긋나는 어트리뷰트를 알려 준다. | `inputs: list[str]`<br>`comment: str`<br>`name: str \| None`<br>`display: bool` |  |
| `bevel` | `polyedit` | 에지나 점을 깎는다(PolyBevel). 전후 포인트·프림 수를 비교해 돌려준다. | `path: str`<br>`comment: str`<br>`offset: float`<br>`group: str`<br>`group_type: Literal['edge', 'point', 'prim', 'guess']`<br>`divisions: int`<br>`shape: Literal['round', 'chamfer', 'crease', 'solid', 'none']`<br>`name: str \| None`<br>`display: bool` |  |
| `extrude_faces` | `polyedit` | 면을 밀어낸다(PolyExtrude). 인셋만 하려면 distance=0, inset>0 을 준다. | `path: str`<br>`comment: str`<br>`distance: float`<br>`inset: float`<br>`group: str`<br>`divisions: int`<br>`split_type: Literal['elements', 'components']`<br>`output_front: bool`<br>`output_side: bool`<br>`output_back: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `bridge_edges` | `polyedit` | 두 에지 루프 사이에 면을 만든다(PolyBridge). | `path: str`<br>`comment: str`<br>`source_group: str`<br>`destination_group: str`<br>`divisions: int`<br>`keep_input: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `revolve_profile` | `polyedit` | 프로파일 커브를 축 둘레로 돌려 회전체를 만든다(선반/lathe). | `path: str`<br>`comment: str`<br>`axis: Sequence[float] \| None`<br>`origin: Sequence[float] \| None`<br>`divisions: int`<br>`begin_angle: float`<br>`end_angle: float`<br>`cap: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `boolean_op` | `polyedit` | 두 메시로 불리언 연산을 한다(Boolean SOP). | `path_a: str`<br>`path_b: str`<br>`comment: str`<br>`operation: Literal['union', 'intersect', 'subtract', 'shatter', 'seam']`<br>`subtract_order: Literal['aminusb', 'bminusa', 'both']`<br>`a_is_solid: bool`<br>`b_is_solid: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `convert_geometry` | `topology` | 프리미티브 타입을 바꾼다(Convert SOP). | `path: str`<br>`comment: str`<br>`to_type: Literal['poly', 'polySoup', 'mesh', 'nurbCurve', 'nurbSurf', 'bezCurve', 'bezSurf', 'pasteSurf', 'circle', 'trimBezSurf', 'trimNurbSurf', 'tribez', 'volume', 'vdb']`<br>`from_type: Literal['all', 'sphere', 'tube', 'part', 'metaball', 'poly', 'mesh', 'bezCurve', 'bezSurf', 'nurbCurve', 'nurbSurf', 'pasteSurf', 'circle', 'tristrip', 'trifan', 'tribez', 'volume', 'polySoup', 'vdb']`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `triangulate` | `topology` | 폴리곤을 삼각형(또는 지정한 변 수 이하)으로 쪼갠다(Divide SOP). | `path: str`<br>`comment: str`<br>`max_sides: int`<br>`avoid_slivers: bool`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `remesh_geometry` | `topology` | 삼각형 크기를 고르게 다시 짠다(Remesh SOP). | `path: str`<br>`comment: str`<br>`target_size: float`<br>`iterations: int`<br>`smoothing: float`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `reduce_polygons` | `topology` | 폴리곤 수를 줄인다(PolyReduce SOP). | `path: str`<br>`comment: str`<br>`target: float`<br>`mode: Literal['poly_percent', 'pt_percent', 'poly_count', 'pt_count']`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `transform_geometry` | `topology` | 지오메트리(또는 그 일부)를 옮기고 돌리고 키운다(Transform SOP). | `path: str`<br>`comment: str`<br>`translate: Sequence[float] \| None`<br>`rotate: Sequence[float] \| None`<br>`scale: Sequence[float] \| None`<br>`pivot: Sequence[float] \| None`<br>`group: str`<br>`group_type: Literal['guess', 'point', 'prim', 'edge', 'breakpoint']`<br>`name: str \| None`<br>`display: bool` |  |
| `delete_geometry` | `topology` | 그룹이나 패턴에 걸린 것을 지운다(Blast SOP). | `path: str`<br>`comment: str`<br>`group: str`<br>`group_type: Literal['guess', 'point', 'prim', 'edge', 'breakpoint']`<br>`keep_selected: bool`<br>`delete_unused_points: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `export_attribute` | `attribs` | 어트리뷰트 값 전체를 .npy 파일로 쓰고 경로를 돌려준다(분석용 덤프, 원본 배열). | `path: str`<br>`name: str`<br>`file_path: str`<br>`owner: Literal['point', 'prim', 'vertex']` |  |
| `add_normals` | `attribs` | 노멀을 만든다(Normal SOP). 이미 있으면 덮어쓰기 전에 알려 준다. | `path: str`<br>`comment: str`<br>`owner: Literal['point', 'vertex', 'prim', 'detail']`<br>`cusp_angle: float`<br>`weighting: Literal['angle', 'area', 'uniform']`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `create_attribute` | `attribs` | 어트리뷰트를 만들어 상수 값을 채운다(AttribCreate SOP). | `path: str`<br>`comment: str`<br>`attrib_name: str`<br>`owner: Literal['point', 'prim', 'vertex', 'detail']`<br>`attrib_type: Literal['float', 'int', 'vector', 'vector4', 'string']`<br>`value: Sequence[float] \| float \| str \| None`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `create_group` | `groups` | 그룹을 만들고 **실제로 몇 개가 걸렸는지** 돌려준다(GroupCreate SOP). | `path: str`<br>`comment: str`<br>`group_name: str`<br>`group_type: Literal['point', 'prim', 'edge', 'vertex']`<br>`pattern: str`<br>`bounding_box: Sequence[float] \| None`<br>`normal_direction: Sequence[float] \| None`<br>`normal_angle: float`<br>`keep_by_normals: bool`<br>`name: str \| None`<br>`display: bool` |  |
| `uv_report` | `uv` | UV 가 제대로 깔렸는지 확인한다. | `path: str`<br>`uv_attrib: str` |  |
| `uv_project` | `uv` | 투영으로 UV 를 만든다(UVProject SOP). 만든 뒤 UV 품질까지 확인해 돌려준다. | `path: str`<br>`comment: str`<br>`projection: Literal['texture', 'polar', 'cylin', 'torus', 'wrap']`<br>`uv_attrib: str`<br>`fit_to_bounds: bool`<br>`translate: Sequence[float] \| None`<br>`rotate: Sequence[float] \| None`<br>`scale: Sequence[float] \| None`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `auto_uv` | `uv` | UV 를 자동으로 펴고 0~1 안에 배치한다. 결과 품질까지 확인해 돌려준다. | `path: str`<br>`comment: str`<br>`method: Literal['flatten', 'unwrap']`<br>`uv_attrib: str`<br>`pack_scale: float`<br>`padding: int`<br>`group: str`<br>`name: str \| None`<br>`display: bool` |  |
| `create_loop_block` | `loops` | 루프 블록(Block Begin/End 짝 + 메타데이터 노드)을 만들어 입력 SOP 뒤에 잇는다. | `path: str`<br>`comment: str`<br>`kind: Literal['feedback', 'pieces', 'count']`<br>`iterations: int \| None`<br>`piece_attrib: str \| None`<br>`piece_class: Literal['prim', 'point']`<br>`name: str \| None`<br>`display: bool` |  |
| `mesh_report` | `check` | 메시가 온전한지 검사한다 — 열린 에지·비다양체·뒤집힌 면·퇴화 프림·겹친 점. | `path: str`<br>`tolerance: float`<br>`output: int` |  |
| `sop_report` | `check` | 기존 SOP 을 다시 쿡해서 입력 대비 전후를 비교한다. | `path: str`<br>`compare_to: str \| None`<br>`output: int` |  |
| `nearest_point` | `query` | 주어진 위치에 가장 가까운 포인트를 찾는다. | `path: str`<br>`position: Sequence[float]`<br>`count: int`<br>`max_radius: float \| None`<br>`point_group: str \| None` |  |
| `nearest_prim` | `query` | 주어진 위치에 가장 가까운 프리미티브와 그 위의 최근접 점을 찾는다. | `path: str`<br>`position: Sequence[float]` |  |
| `ray_intersect` | `query` | 지오메트리에 레이를 쏴서 맞는 지점을 찾는다. | `path: str`<br>`origin: Sequence[float]`<br>`direction: Sequence[float]`<br>`max_distance: float \| None` |  |
| `volume_info` | `query` | 볼륨/VDB 프리미티브의 해상도·복셀 크기·값 범위를 돌려준다. | `path: str`<br>`prim_number: int \| None` |  |

## houdini_mcp_top

[README](houdini_mcp_top/README.md) · 5 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `cook_top` | `cook` | TOP 노드나 TOP 네트워크를 쿡한다 - generate / cook / dirty / cancel. | `path: str`<br>`mode: Literal['generate', 'cook', 'dirty', 'cancel']`<br>`background: bool`<br>`wait: bool`<br>`remove_outputs: bool` |  |
| `top_status` | `cook` | 이 세션 TOP 노드·네트워크의 워크아이템 상태 개수, 진행률, 스케줄러, 노드 에러를 준다. | `path: str` |  |
| `failed_work_items` | `workitems` | 실패한 워크아이템을 원인별로 묶어 커맨드·종료 코드·로그 꼬리와 함께 준다. | `path: str \| None`<br>`limit: int`<br>`tail_lines: int`<br>`job: str \| None` |  |
| `work_item_info` | `workitems` | 워크아이템 하나의 어트리뷰트, 출력 파일, 커맨드, 의존, 로그를 준다. | `path: str`<br>`index: int \| None`<br>`id: int \| None`<br>`tail_lines: int` |  |
| `list_schedulers` | `scheduler` | TOP 네트워크의 스케줄러마다 종류, 기본 여부, 슬롯 설정, 지금 도는·대기 작업 수를 준다. | `topnet: str` |  |

## houdini_mcp_vex

[README](houdini_mcp_vex/README.md) · 9 tools

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `validate_vex` | `validate` | wrangle 코드를 컴파일해서 검증한다. 노드를 만들지 않고 씬도 안 건드린다. | `code: str`<br>`mode: Literal['snippet', 'source']`<br>`context: str`<br>`attrib_types: dict[str, Literal['float', 'int', 'vector', 'vector2', 'vector4', 'matrix2', 'matrix3', 'matrix', 'string', 'dict']] \| None`<br>`include_dirs: list[str] \| None`<br>`input_path: str \| None`<br>`run_over: Literal['point', 'prim', 'vertex', 'detail']` |  |
| `create_wrangle` | `wrangle` | wrangle 노드를 만들고 VEX 코드를 넣는다. 넣기 전에 먼저 컴파일해 본다. | `parent: str`<br>`code: str`<br>`comment: str`<br>`node_type: str`<br>`name: str \| None`<br>`run_over: ElementClass`<br>`group: str \| None`<br>`input_paths: list[str] \| None`<br>`attrib_types: dict[str, VexType] \| None`<br>`create_channel_parms: bool`<br>`channel_values: dict[str, Any] \| None`<br>`display: bool` |  |
| `update_wrangle` | `wrangle` | wrangle 의 VEX 코드를 갈아 끼운다. 넣기 전에 먼저 컴파일해 본다. | `path: str`<br>`code: str`<br>`comment: str \| None`<br>`attrib_types: dict[str, VexType] \| None`<br>`create_channel_parms: bool`<br>`channel_values: dict[str, Any] \| None` |  |
| `list_wrangles` | `wrangle` | 범위 안의 wrangle 과 그 코드를 훑는다. | `root: str`<br>`depth: int`<br>`contains: str \| None` |  |
| `diagnose_wrangle` | `wrangle` | wrangle 하나를 컴파일 에러·쿡 에러·어트리뷰트 세 방향에서 본다. | `path: str`<br>`cook: bool` |  |
| `list_vex_contexts` | `reference` | VEX 컨텍스트 목록. 하나를 지정하면 그 컨텍스트의 전역 변수까지 준다. | `context: str \| None` |  |
| `vex_function_info` | `reference` | VEX 함수를 찾는다. 이름을 알면 name, 목적만 알면 query 로 찾는다. | `name: str \| None`<br>`query: str \| None`<br>`context: str \| None`<br>`offset: int` |  |
| `expression_function_info` | `reference` | HScript 식 함수를 찾는다. set_expression 등 파라미터 식에서 쓰는 함수다. | `name: str \| None`<br>`query: str \| None`<br>`offset: int` |  |
| `diagnose_opencl` | `opencl` | OpenCL SOP 커널을 쿡해서 컴파일 에러·바인딩 문제를 읽는다. | `path: str`<br>`input_path: str \| None` |  |

## houdini_mcp_example

[README](houdini_mcp_example/README.md) · 1 tools · optional

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `add_sticky_note` | `tools` | 네트워크에 스티키 노트를 붙인다(예시 팩의 예시 툴). | `parent: str`<br>`text: str`<br>`color: Literal['yellow', 'blue', 'green', 'red']` |  |

## houdini_mcp_jev_judge

[README](houdini_mcp_jev_judge/README.md) · 4 tools · optional

| Tool | Module | Summary | Args | Returns |
|---|---|---|---|---|
| `ask_noul` | `query` | 재 놓은 사실을 근거로 예/아니오를 묻고 "예"의 확률을 받는다. 한 번에 여러 개. | `state: dict[str, Any] \| str`<br>`questions: list[str]`<br>`model: str \| None` |  |
| `ask_choice` | `query` | 재 놓은 사실을 근거로 정해진 선택지 중 하나를 고르게 하고 확률 분포를 받는다. | `state: dict[str, Any] \| str`<br>`questions: list[str]`<br>`options: dict[str, str]`<br>`model: str \| None` |  |
| `ask_score` | `query` | 재 놓은 사실을 근거로 정도를 재고, 단계 위의 위치와 확률 분포를 받는다. | `state: dict[str, Any] \| str`<br>`questions: list[str]`<br>`levels: list[str]`<br>`model: str \| None` |  |
| `suggest_node_type` | `lookup` | 하려는 일을 적으면 그 일을 하는 노드 타입을 후보 중에서 골라 준다. | `description: str`<br>`category: str`<br>`pattern: str \| None`<br>`candidates: list[str] \| None`<br>`limit: int`<br>`model: str \| None` |  |
