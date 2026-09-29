# houdini_mcp_rig

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 전체 팩 목록과 설치는
> [저장소 README](../README.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_rig.json` |
| requires | `houdini_mcp` |
| 툴 | 25개 |
| 모듈 (`TOOL_MODULES`) | `skeleton`, `skin`, `apexgraph`, `character`, `motion`, `retarget`, `check` |

## 개요

```text
리깅 툴 팩 — 스켈레톤 · 스킨 웨이트 · APEX 리그 그래프 · 캐릭터 FBX · 모션 · 리타깃 · 리그 검증.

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
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`create_skeleton`](#create_skeleton) | `skeleton` | 조인트 목록으로 KineFX 스켈레톤을 만든다. | ✓ |
| [`skeleton_info`](#skeleton_info) | `skeleton` | 스켈레톤 전체를 한눈에 — 조인트 수, 루트, 깊이, 본 길이, 어트리뷰트. |  |
| [`list_joints`](#list_joints) | `skeleton` | 조인트를 계층 정보와 함께 나열한다. |  |
| [`joint_info`](#joint_info) | `skeleton` | 조인트 하나를 자세히 — 계층 경로, 월드 위치, 회전행렬, 자식, 본 길이. |  |
| [`pose_joints`](#pose_joints) | `skeleton` | 조인트를 돌리거나 옮긴다. 자손이 FK 로 함께 따라온다. | ✓ |
| [`compare_poses`](#compare_poses) | `skeleton` | 두 스켈레톤의 짝지은 조인트가 얼마나 벌어졌는지 한 프레임에서 비교한다. |  |
| [`capture_skin`](#capture_skin) | `skin` | 메시를 스켈레톤에 붙이고, 붙은 결과를 통계로 돌려준다. | ✓ |
| [`weight_stats`](#weight_stats) | `skin` | 스킨 웨이트 전체의 분포를 통계로 돌려준다. |  |
| [`find_unweighted_points`](#find_unweighted_points) | `skin` | 어디에도 붙지 않은 점을 찾는다. 디폼할 때 제자리에 남는 점들이다. |  |
| [`joint_influence`](#joint_influence) | `skin` | 조인트 하나가 어느 점을 얼마나 끌고 있는지 본다. |  |
| [`deform_skin`](#deform_skin) | `skin` | 스킨을 포즈에 맞춰 디폼하고, 실제로 움직였는지 측정해서 돌려준다. | ✓ |
| [`fix_weights`](#fix_weights) | `skin` | 스킨 웨이트를 고친다 — 스무딩, 작은 웨이트 버리기, 영향 수 제한, 합 1 정규화. 전후 요약을 준다. | ✓ |
| [`apex_graph_info`](#apex_graph_info) | `apexgraph` | APEX 리그 그래프의 구조를 요약한다 — 노드·와이어·포트 수, 콜백 분포, 에러. 노드 목록도 준다. |  |
| [`apex_rig_script`](#apex_rig_script) | `apexgraph` | APEX 그래프를 APEX 스크립트 코드로 디컴파일해서 돌려준다. |  |
| [`apex_callbacks`](#apex_callbacks) | `apexgraph` | APEX 콜백·서브그래프 레지스트리를 검색한다. 리그 그래프에서 쓸 수 있는 연산 목록이다. |  |
| [`apex_callback_info`](#apex_callback_info) | `apexgraph` | APEX 콜백 또는 서브그래프 하나의 시그니처 — 입력·출력 이름과 타입, 파라미터 기본값. |  |
| [`build_fk_rig`](#build_fk_rig) | `apexgraph` | 스켈레톤에서 APEX FK 리그 그래프를 만든다 — `apex::buildfkgraph` 노드 래퍼다. | ✓ |
| [`apex_script_apply`](#apex_script_apply) | `apexgraph` | APEX Script SOP 에 코드를 쓰고 컴파일해서 에러와 만들어진 그래프를 돌려준다. | ✓ |
| [`import_character`](#import_character) | `character` | FBX 캐릭터(스킨 + 스켈레톤 + 애니메이션)를 KineFX 로 들여오고 세 출력을 검증한다. | ✓ |
| [`export_character_fbx`](#export_character_fbx) | `character` | 캐릭터(스킨 + 스켈레톤 + 애니메이션)를 FBX 로 내보낸다. ROP FBX Character Output 을 쓴다. | ✓ |
| [`motionclip_info`](#motionclip_info) | `motion` | MotionClip 을 요약한다 — 샘플 수, 프레임 범위, 루트 이동, 가장 많이 움직이는 조인트. |  |
| [`skeleton_to_motionclip`](#skeleton_to_motionclip) | `motion` | 애니메이션 스켈레톤을 MotionClip 으로 굽는다(kinefx::motionclip) 그리고 요약한다. | ✓ |
| [`retarget_skeleton`](#retarget_skeleton) | `retarget` | 원본 스켈레톤의 애니메이션을 대상 스켈레톤으로 옮기는 KineFX 리타깃 체인을 만든다. | ✓ |
| [`retarget_report`](#retarget_report) | `retarget` | 리타깃 결과가 원본 모션을 따라가는지 프레임별로 잰다 — 회전 오차, 루트 이동, 발 미끄러짐. |  |
| [`validate_rig`](#validate_rig) | `check` | 리그가 맞는지 검사한다. 이 팩의 간판이다. |  |

## 모듈별 상세

### `skeleton`

스켈레톤을 만들고 읽고 포즈를 건다.

#### create_skeleton

```python
create_skeleton(parent: str, joints: Sequence[dict[str, Any]], comment: str, name: str | None = None, display: bool = False)
```

조인트 목록으로 KineFX 스켈레톤을 만든다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `parent` | `str` | 필수 | 스켈레톤을 만들 부모 네트워크. 보통 /obj 아래 geo 노드. |
| `joints` | `Sequence[dict[str, Any]]` | 필수 | 조인트 목록. 각각 다음 키를 갖는다. name     - 조인트 이름 (영어). 반드시 유일해야 한다. position - 월드 위치 [x, y, z]. parent   - 부모 조인트 이름. 루트는 생략하거나 null. |
| `comment` | `str` | 필수 | 이 스켈레톤이 무엇인지 영어로. 예: Three joint test skeleton |
| `name` | `str \| None` | `None` | 노드 이름. 생략하면 Houdini 가 정한다. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. |

#### skeleton_info

```python
skeleton_info(path: str, attributes: bool = False, limit: int = 12)
```

스켈레톤 전체를 한눈에 — 조인트 수, 루트, 깊이, 본 길이, 어트리뷰트.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 스켈레톤을 내보내는 SOP 노드 경로. |
| `attributes` | `bool` | `False` | 점 어트리뷰트의 역할과 값 예시까지 줄지. |
| `limit` | `int` | `12` | attributes=True 일 때 어트리뷰트마다 보여줄 조인트 수. 최대 40. |

#### list_joints

```python
list_joints(path: str, pattern: str = '*', limit: int = 200)
```

조인트를 계층 정보와 함께 나열한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 스켈레톤을 내보내는 SOP 노드 경로. |
| `pattern` | `str` | `'*'` | 이름 패턴. Houdini 글로브를 쓴다. 예: arm_*, *_L |
| `limit` | `int` | `200` | 돌려줄 조인트 수 상한. 최대 400. |

#### joint_info

```python
joint_info(path: str, joint: str)
```

조인트 하나를 자세히 — 계층 경로, 월드 위치, 회전행렬, 자식, 본 길이.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 스켈레톤을 내보내는 SOP 노드 경로. |
| `joint` | `str` | 필수 | 조인트 이름. list_joints 로 확인한다. |

#### pose_joints

```python
pose_joints(path: str, poses: Sequence[dict[str, Any]], comment: str, name: str | None = None, space: Literal['local', 'world'] = 'local', display: bool = False)
```

조인트를 돌리거나 옮긴다. 자손이 FK 로 함께 따라온다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 스켈레톤을 내보내는 SOP 노드 경로. transform 어트리뷰트가 있어야 한다. |
| `poses` | `Sequence[dict[str, Any]]` | 필수 | 포즈 목록. 각각 다음 키를 갖는다. joint     - 조인트 이름. rotate    - [rx, ry, rz] 도 단위, XYZ 순서. 생략하면 0. translate - [tx, ty, tz]. 생략하면 0. |
| `comment` | `str` | 필수 | 이 포즈가 무엇인지 영어로. 예: Bend elbow 45 degrees |
| `name` | `str \| None` | `None` | 노드 이름. 생략하면 pose. 역할이 드러나게 짓는다. |
| `space` | `Literal['local', 'world']` | `'local'` | local 또는 world. 위 설명 참고. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. |

#### compare_poses

```python
compare_poses(path: str, reference: str, limit: int = 20, mapping: dict[str, str] | None = None)
```

두 스켈레톤의 짝지은 조인트가 얼마나 벌어졌는지 한 프레임에서 비교한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 비교할 스켈레톤 SOP 경로. |
| `reference` | `str` | 필수 | 기준이 되는 스켈레톤 SOP 경로. 보통 바인드 포즈. |
| `limit` | `int` | `20` | 많이 움직인 조인트를 몇 개까지 보여줄지. 최대 100. |
| `mapping` | `dict[str, str] \| None` | `None` | {path 쪽 조인트: reference 쪽 조인트}. 생략하면 같은 이름끼리. |

### `skin`

스킨 웨이트를 만들고 읽고 적용한다.

#### capture_skin

```python
capture_skin(mesh: str, skeleton: str, comment: str, name: str | None = None, method: Literal['proximity', 'biharmonic'] = 'proximity', max_influences: int = 4, dropoff: float | None = None, normalize: bool = True, display: bool = False)
```

메시를 스켈레톤에 붙이고, 붙은 결과를 통계로 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `mesh` | `str` | 필수 | 스킨이 될 메시 SOP 경로. |
| `skeleton` | `str` | 필수 | 스켈레톤 SOP 경로. 바인드 포즈여야 한다. |
| `comment` | `str` | 필수 | 무엇을 캡처하는지 영어로. 예: Capture body mesh to spine joints |
| `name` | `str \| None` | `None` | 노드 이름. 생략하면 Houdini 가 정한다. |
| `method` | `Literal['proximity', 'biharmonic']` | `'proximity'` | proximity(거리 기반, 빠름) 또는 biharmonic(메시 내부를 풀어 매끄럽지만 느림). |
| `max_influences` | `int` | `4` | 점 하나에 붙일 조인트 수 상한. |
| `dropoff` | `float \| None` | `None` | 거리 감쇠. 생략하면 노드 기본값. |
| `normalize` | `bool` | `True` | 웨이트 합을 1로 맞출지. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. |

#### weight_stats

```python
weight_stats(path: str, top: int = 12)
```

스킨 웨이트 전체의 분포를 통계로 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | boneCapture 를 가진 SOP 노드 경로. |
| `top` | `int` | `12` | 영향이 큰 조인트를 몇 개까지 보여줄지. 최대 100. |

#### find_unweighted_points

```python
find_unweighted_points(path: str, limit: int = 20)
```

어디에도 붙지 않은 점을 찾는다. 디폼할 때 제자리에 남는 점들이다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | boneCapture 를 가진 SOP 노드 경로. |
| `limit` | `int` | `20` | 점을 몇 개까지 보여줄지. 최대 100. |

#### joint_influence

```python
joint_influence(path: str, joint: str, limit: int = 20)
```

조인트 하나가 어느 점을 얼마나 끌고 있는지 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | boneCapture 를 가진 SOP 노드 경로. |
| `joint` | `str` | 필수 | 조인트 이름. weight_stats 의 top_joints 에서 확인한다. |
| `limit` | `int` | `20` | 웨이트가 큰 점을 몇 개까지 보여줄지. 최대 100. |

#### deform_skin

```python
deform_skin(rest: str, capture_pose: str, animated_pose: str, comment: str, name: str | None = None, display: bool = False)
```

스킨을 포즈에 맞춰 디폼하고, 실제로 움직였는지 측정해서 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `rest` | `str` | 필수 | 캡처된 메시 SOP 경로 (boneCapture 를 가진 것). |
| `capture_pose` | `str` | 필수 | 바인드 포즈 스켈레톤 SOP 경로. |
| `animated_pose` | `str` | 필수 | 목표 포즈 스켈레톤 SOP 경로. |
| `comment` | `str` | 필수 | 무엇을 디폼하는지 영어로. 예: Deform body to bent elbow pose |
| `name` | `str \| None` | `None` | 노드 이름. 생략하면 Houdini 가 정한다. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. |

#### fix_weights

```python
fix_weights(path: str, comment: str, normalize: bool = True, prune_below: float | None = None, max_influences: int | None = None, smooth_iterations: int = 0, smooth_strength: float = 0.5, name: str | None = None, display: bool = False)
```

스킨 웨이트를 고친다 — 스무딩, 작은 웨이트 버리기, 영향 수 제한, 합 1 정규화. 전후 요약을 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | boneCapture 를 가진 스킨 SOP 경로. |
| `comment` | `str` | 필수 | 무엇을 고치는지 영어로. 예: Clean up weights to 4 influences for game |
| `normalize` | `bool` | `True` | 점마다 웨이트 합을 1 로 맞출지. |
| `prune_below` | `float \| None` | `None` | 이보다 작은 웨이트를 0 으로 버린다. 0 을 주면 음수만 버린다. 예: 0.01 |
| `max_influences` | `int \| None` | `None` | 점 하나에 남길 조인트 수 상한. 큰 웨이트부터 남긴다. |
| `smooth_iterations` | `int` | `0` | 이웃 평균을 몇 번 반복할지. 0 이면 스무딩하지 않는다. 최대 50. |
| `smooth_strength` | `float` | `0.5` | 한 번에 이웃 쪽으로 섞는 비율. 0~1. 기본 0.5. |
| `name` | `str \| None` | `None` | 노드 이름 앞머리. 생략하면 fix_weights. 역할이 드러나게 짓는다. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. |

### `apexgraph`

APEX 리그 그래프를 읽고, APEX 스크립트로 쓰고, 컴파일 에러를 돌려받는다.

#### apex_graph_info

```python
apex_graph_info(path: str, nodes: bool = False, pattern: str = '*', limit: int = 50, parms: bool = True)
```

APEX 리그 그래프의 구조를 요약한다 — 노드·와이어·포트 수, 콜백 분포, 에러. 노드 목록도 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | APEX 그래프를 내보내는 SOP 노드 경로. |
| `nodes` | `bool` | `False` | 노드 목록(node_list)을 함께 줄지. |
| `pattern` | `str` | `'*'` | nodes=True 일 때 노드 이름 패턴. APEX 매칭 문법. 예: arm_*, *ik* |
| `limit` | `int` | `50` | nodes=True 일 때 돌려줄 노드 수 상한. 최대 200. |
| `parms` | `bool` | `True` | nodes=True 일 때 파라미터와 포트 이름까지 함께 줄지. |

#### apex_rig_script

```python
apex_rig_script(path: str)
```

APEX 그래프를 APEX 스크립트 코드로 디컴파일해서 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | APEX 그래프를 내보내는 SOP 노드 경로. |

#### apex_callbacks

```python
apex_callbacks(pattern: str = '*', limit: int = 50, include_hidden: bool = False, kind: Literal['callback', 'subgraph'] = 'callback')
```

APEX 콜백·서브그래프 레지스트리를 검색한다. 리그 그래프에서 쓸 수 있는 연산 목록이다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `pattern` | `str` | `'*'` | 이름 패턴. 예: *ik*, fbik::*, Transform*, component::* |
| `limit` | `int` | `50` | 돌려줄 개수 상한. 최대 200. |
| `include_hidden` | `bool` | `False` | 내부용으로 숨겨진 콜백까지 포함할지. kind="callback" 에만 쓴다. |
| `kind` | `Literal['callback', 'subgraph']` | `'callback'` | callback(콜백 연산) 또는 subgraph(서브그래프·리그 컴포넌트). |

#### apex_callback_info

```python
apex_callback_info(name: str)
```

APEX 콜백 또는 서브그래프 하나의 시그니처 — 입력·출력 이름과 타입, 파라미터 기본값.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str` | 필수 | 콜백이나 서브그래프 이름. apex_callbacks 로 찾은 이름을 그대로 준다. |

#### build_fk_rig

```python
build_fk_rig(skeleton: str, comment: str, name: str | None = None, display: bool = False)
```

스켈레톤에서 APEX FK 리그 그래프를 만든다 — `apex::buildfkgraph` 노드 래퍼다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `skeleton` | `str` | 필수 | 스켈레톤 SOP 경로. transform 어트리뷰트가 있어야 한다 (create_skeleton 이나 kinefx::rigdoctor 를 거친 것). |
| `comment` | `str` | 필수 | 이 리그가 무엇인지 영어로. 예: FK rig for test tube character |
| `name` | `str \| None` | `None` | 노드 이름. 생략하면 Houdini 가 정한다. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. |

#### apex_script_apply

```python
apex_script_apply(path: str, code: str, comment: str, name: str | None = None, display: bool = False)
```

APEX Script SOP 에 코드를 쓰고 컴파일해서 에러와 만들어진 그래프를 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 이미 있는 apex::script SOP 이면 그 코드를 바꾼다. 다른 SOP 이면 그 뒤에 apex::script 를 만들어 입력 0 에 잇는다. geo 네트워크면 입력 없이 만든다. |
| `code` | `str` | 필수 | APEX 스크립트 코드 전체. 기존 코드를 대체한다. |
| `comment` | `str` | 필수 | 이 스크립트가 무엇을 하는지 영어로. 예: Add IK solver to arm chain |
| `name` | `str \| None` | `None` | 새로 만들 때의 노드 이름. 역할이 드러나게 짓는다. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. |

### `character`

FBX 캐릭터를 들여오고 내보낸다.

#### import_character

```python
import_character(fbx_file: str, comment: str, parent: str = '/obj', name: str | None = None, animation_file: str | None = None, display: bool = False)
```

FBX 캐릭터(스킨 + 스켈레톤 + 애니메이션)를 KineFX 로 들여오고 세 출력을 검증한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `fbx_file` | `str` | 필수 | 들여올 .fbx 경로. $HIP 같은 Houdini 변수를 써도 된다. |
| `comment` | `str` | 필수 | 이 캐릭터가 무엇인지 영어로. 예: Hero character from rigging dept |
| `parent` | `str` | `'/obj'` | 만들 곳. /obj 면 geo 노드를 새로 만들고, geo 노드 경로면 그 안에 만든다. |
| `name` | `str \| None` | `None` | 노드 이름 앞머리. 생략하면 파일 이름에서 딴다. 역할이 드러나게 짓는다. |
| `animation_file` | `str \| None` | `None` | 애니메이션을 다른 .fbx 에서 가져올 때 그 경로. 생략하면 fbx_file 의 애니메이션을 쓴다. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 rest 출력 널로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. parent 가 /obj 라 새 geo 를 만들 때는 그 안에 보던 노드가 없으므로 늘 표시한다. |

#### export_character_fbx

```python
export_character_fbx(path: str, file: str, comment: str, frame_range: Sequence[float] | None = None, capture_pose: str | None = None, animated_pose: str | None = None, name: str | None = None)
```

캐릭터(스킨 + 스켈레톤 + 애니메이션)를 FBX 로 내보낸다. ROP FBX Character Output 을 쓴다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 스킨 메시 SOP(boneCapture 를 가진 것). 또는 출력이 셋인 캐릭터 노드 (fbxcharacterimport 등) — 그러면 capture_pose/animated_pose 없이 세 출력을 잇는다. |
| `file` | `str` | 필수 | 쓸 .fbx 경로. $HIP/export/hero.fbx 처럼. |
| `comment` | `str` | 필수 | 이 내보내기가 무엇인지 영어로. 예: Export retargeted walk for game |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] 또는 [start, end, step]. 정적 캐릭터면 생략한다. |
| `capture_pose` | `str \| None` | `None` | 바인드 포즈 스켈레톤 SOP. path 가 출력 하나짜리면 필수. |
| `animated_pose` | `str \| None` | `None` | 애니메이션 스켈레톤 SOP. 생략하면 바인드 포즈 한 장을 내보낸다. |
| `name` | `str \| None` | `None` | ROP 노드 이름. 생략하면 fbx_character_out. 같은 이름이 있으면 다시 쓴다. |

### `motion`

MotionClip — 스켈레톤 애니메이션을 한 덩어리로 다룬다.

#### motionclip_info

```python
motionclip_info(path: str, limit: int = 10)
```

MotionClip 을 요약한다 — 샘플 수, 프레임 범위, 루트 이동, 가장 많이 움직이는 조인트.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | kinefx::motionclip 처럼 MotionClip 을 내는 SOP 경로. 스켈레톤을 주면 skeleton_to_motionclip 을 먼저 쓰라고 알려 준다. |
| `limit` | `int` | `10` | 가장 많이 움직이는 조인트를 몇 개까지 보여줄지. 최대 50. |

#### skeleton_to_motionclip

```python
skeleton_to_motionclip(path: str, comment: str, frame_range: Sequence[float] | None = None, name: str | None = None, display: bool = False)
```

애니메이션 스켈레톤을 MotionClip 으로 굽는다(kinefx::motionclip) 그리고 요약한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 애니메이션 스켈레톤 SOP 경로. 예: import_character 의 <name>_animated_pose. |
| `comment` | `str` | 필수 | 이 클립이 무엇인지 영어로. 예: Walk cycle clip for retarget |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] 또는 [start, end, step]. step 이 1 이 아니면 샘플 레이트를 씬 fps / step 으로 건다. |
| `name` | `str \| None` | `None` | 노드 이름. 생략하면 Houdini 가 정한다. 역할이 드러나게 짓는다. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. |

### `retarget`

리타깃 — 한 스켈레톤의 애니메이션을 다른 스켈레톤으로 옮기고 결과를 잰다.

#### retarget_skeleton

```python
retarget_skeleton(source: str, target: str, comment: str, mapping: dict[str, str] | None = None, name: str | None = None, display: bool = False)
```

원본 스켈레톤의 애니메이션을 대상 스켈레톤으로 옮기는 KineFX 리타깃 체인을 만든다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `source` | `str` | 필수 | 애니메이션이 있는 원본 스켈레톤 SOP. 예: 모캡 FBX 의 animated_pose. |
| `target` | `str` | 필수 | 옮겨 받을 대상 스켈레톤 SOP. 레스트(바인드) 포즈. 예: capture_pose. |
| `comment` | `str` | 필수 | 이 리타깃이 무엇인지 영어로. 예: Retarget mocap kicks onto hero |
| `mapping` | `dict[str, str] \| None` | `None` | {대상 조인트: 원본 조인트}. 생략하면 같은 이름, 그다음 네임스페이스· 대소문자·기호를 무시한 이름으로 짝을 짓는다. 체계가 다르면 반드시 준다. |
| `name` | `str \| None` | `None` | 노드 이름 앞머리. 생략하면 retarget. 역할이 드러나게 짓는다. |
| `display` | `bool` | `False` | True 면 표시·렌더 플래그를 결과 노드로 옮긴다. 기본 False - 지금 보이는 노드를 바꾸지 않는다. |

#### retarget_report

```python
retarget_report(source: str, target: str, mapping: dict[str, str] | None = None, frame_range: Sequence[float] | None = None, feet: Sequence[str] | None = None, contact_tolerance: float = 0.02)
```

리타깃 결과가 원본 모션을 따라가는지 프레임별로 잰다 — 회전 오차, 루트 이동, 발 미끄러짐.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `source` | `str` | 필수 | 원본 애니메이션 스켈레톤 SOP. |
| `target` | `str` | 필수 | 리타깃된 대상 스켈레톤 SOP. 예: retarget_skeleton 의 <name>_out. |
| `mapping` | `dict[str, str] \| None` | `None` | {대상 조인트: 원본 조인트}. 생략하면 대상의 mapping 어트리뷰트 (mappoints 가 단 것), 그다음 같은 이름으로 짝짓는다. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] 또는 [start, end, step]. 생략하면 원본 clipinfo 범위, 없으면 재생 범위. 최대 120 프레임만 고르게 평가한다. |
| `feet` | `Sequence[str] \| None` | `None` | 미끄러짐을 잴 대상 조인트 이름들. 생략하면 이름에 foot/ankle/toe/ball 이 든 조인트(최대 4개). |
| `contact_tolerance` | `float` | `0.02` | 접지 판정 높이. 대상 키에 대한 비율(0.02 = 2%). |

### `check`

리그가 맞는지 검증한다.

#### validate_rig

```python
validate_rig(skeleton: str, skin: str | None = None, max_influences: int = 4)
```

리그가 맞는지 검사한다. 이 팩의 간판이다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `skeleton` | `str` | 필수 | 스켈레톤 SOP 경로. |
| `skin` | `str \| None` | `None` | boneCapture 를 가진 스킨 메시 SOP 경로. 생략하면 스켈레톤만 본다. |
| `max_influences` | `int` | `4` | 점 하나에 허용할 영향 조인트 수. 게임 엔진은 보통 4다. |
