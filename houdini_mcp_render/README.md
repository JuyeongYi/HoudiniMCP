# houdini_mcp_render

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 서버와 팩의 구조는
> [docs/architecture.md](../docs/architecture.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_render.json` |
| requires | `houdini_mcp` |
| 툴 | 11개 |
| 모듈 (`TOOL_MODULES`) | `settings`, `configure`, `check`, `run`, `result` |

## 개요

```text
렌더를 걸고, 진행 상황을 알고, 결과 이미지를 실제로 읽어 확인하는 팩.

이 팩의 존재 이유는 마지막 한 줄이다. 렌더를 걸어 놓고 "끝났습니다" 로
돌려주면 새까만 프레임이 나와도 알 수 없다. 여기의 툴은 렌더가 끝나면
OpenImageIO 로 픽셀을 읽어 채널별 통계를 내고, 검거나 NaN 이 섞였으면
그렇다고 말한다.

모듈 구성:

    settings   UsdRender 스키마로 렌더 설정을 읽는다, 쓸 수 있는 델리게이트
    configure  Karma Render Settings 를 쓰고 다시 읽어 검증한다, AOV 소스 목록
    check      렌더를 걸기 전에 무엇이 빠졌는지 점검한다
    run        USD Render ROP 을 백그라운드 hython 으로 렌더한다, 중단
    result     이미지를 읽어 통계·AOV·텍스처 용도·썸네일·비교를 낸다

진행 상황은 이 팩에 없다. 백그라운드 잡 파일 규약에 따라 잡 파일을 쓰고, base 의
`job_status` 가 읽는다. 블로킹 ROP 실행은 base 의 `run_rop` 이 맡는다.

밑줄로 시작하는 모듈(_common, _paths, _rop, _usdrender, _image)은 헬퍼라 여기
적지 않는다. 다른 툴 팩(houdini_mcp_base 포함)은 import 하지 않는다.
TOOL_MODULES 에 적힌 것만 register_pack 이 격리해서 읽는다.
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`render_settings`](#render_settings) | `settings` | LOP 노드가 만든 스테이지의 렌더 설정을 UsdRender 스키마로 읽는다. |  |
| [`list_renderers`](#list_renderers) | `settings` | 이 설치본에서 실제로 쓸 수 있는 Hydra 렌더 델리게이트. |  |
| [`list_aov_sources`](#list_aov_sources) | `configure` | 이 설치본의 Karma 가 내보낼 수 있는 AOV(RenderVar) 이름과 소스를 나열한다. |  |
| [`set_render_settings`](#set_render_settings) | `configure` | Karma Render Settings LOP 을 만들거나 고치고, 스테이지에서 다시 읽어 검증한다. | ✓ |
| [`validate_render`](#validate_render) | `check` | 렌더를 걸어도 되는 상태인지 스테이지를 훑어 점검한다. |  |
| [`start_render`](#start_render) | `run` | USD Render ROP(Karma)을 씬에 두고 별도 hython 에서 렌더한다. Houdini 는 멈추지 않는다. | ✓ |
| [`cancel_render`](#cancel_render) | `run` | start_render 로 띄운 백그라운드 렌더를 끊는다. hython 과 그 아래 husk 까지. |  |
| [`image_info`](#image_info) | `result` | 이미지·텍스처를 열어 해상도·채널·AOV·비트뎁스와 채널별 픽셀 통계를 낸다. |  |
| [`image_preview`](#image_preview) | `result` | 렌더된 이미지를 썸네일로 줄여 그림으로 돌려준다. 눈으로 확인할 때. |  |
| [`compare_images`](#compare_images) | `result` | 두 렌더를 픽셀 단위로 비교한다. 고친 것이 정말 달라졌는지 확인할 때. |  |
| [`image_sequence_report`](#image_sequence_report) | `result` | 렌더한 시퀀스 전체를 훑어 빠진 프레임·검은 프레임·깜빡임을 찾는다. |  |

## 모듈별 상세

### `settings`

렌더 설정을 읽는 툴들.

#### render_settings

```python
render_settings(path: str, settings_prim: str | None = None)
```

LOP 노드가 만든 스테이지의 렌더 설정을 UsdRender 스키마로 읽는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | LOP 노드 경로. 예: /stage/karma_settings |
| `settings_prim` | `str \| None` | `None` | 읽을 RenderSettings 프림 경로. 생략하면 스테이지 기본값. |

#### list_renderers

```python
list_renderers()
```

이 설치본에서 실제로 쓸 수 있는 Hydra 렌더 델리게이트.

### `configure`

렌더 설정을 쓰는 툴과, 쓸 수 있는 AOV 를 알려 주는 툴.

#### list_aov_sources

```python
list_aov_sources(renderer: Literal['karma'] = 'karma', pattern: str | None = None)
```

이 설치본의 Karma 가 내보낼 수 있는 AOV(RenderVar) 이름과 소스를 나열한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `renderer` | `Literal['karma']` | `'karma'` | 렌더러. 지금은 karma 만 지원한다(CPU·XPU 가 같은 AOV 정의를 쓴다). |
| `pattern` | `str \| None` | `None` | 이름·라벨·sourceName 에 들어 있어야 할 글자(대소문자 무시). 예: "diffuse", "crypto". 생략하면 전부. |

#### set_render_settings

```python
set_render_settings(lop: str, comment: str, camera: str | None = None, resolution: list[int] | None = None, samples: int | None = None, output: str | None = None, aovs: list[str] | None = None, name: str | None = None)
```

Karma Render Settings LOP 을 만들거나 고치고, 스테이지에서 다시 읽어 검증한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `lop` | `str` | 필수 | 고칠 karmarendersettings 경로, 또는 그 뒤에 새로 붙일 LOP 경로. 예: /stage/karma_settings, /stage/lights |
| `comment` | `str` | 필수 | 노드에 달 영어 코멘트. 이 설정이 무엇을 위한 것인지. 예: "Preview settings: 640x360, 8 spp, beauty + diffuse". |
| `camera` | `str \| None` | `None` | 렌더 카메라의 USD 프림 경로(노드 경로 아님). 예: /cameras/shot_cam. 입력 스테이지에 실제로 있는 카메라인지 확인한다. |
| `resolution` | `list[int] \| None` | `None` | [가로, 세로]. 해상도 모드를 manual 로 바꾼다. |
| `samples` | `int \| None` | `None` | 픽셀당 기본(primary) 샘플 수(`samplesperpixel`). 확인용은 4~16. |
| `output` | `str \| None` | `None` | 출력 이미지 경로(`picture`). 원문 그대로 건다($HIP/render/beauty.$F4.exr). |
| `aovs` | `list[str] \| None` | `None` | 켤 AOV 이름들. `list_aov_sources` 의 toggles 나 render_vars 의 name. 예: ["combineddiffuse", "albedo", "P", "CryptoObject"]. 끄지는 않는다. |
| `name` | `str \| None` | `None` | 새로 만들 때의 노드 이름. 역할이 드러나게(preview_settings). 생략하면 karma_settings. |

### `check`

렌더를 걸기 전에 점검하는 툴.

#### validate_render

```python
validate_render(path: str, settings_prim: str | None = None)
```

렌더를 걸어도 되는 상태인지 스테이지를 훑어 점검한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | LOP 노드 경로, 또는 usdrender_rop / karma ROP 경로. ROP 를 주면 그것이 가리키는 LOP 을 따라간다. |
| `settings_prim` | `str \| None` | `None` | 점검할 RenderSettings 프림. 생략하면 스테이지 기본값. |

### `run`

렌더를 백그라운드로 거는 툴과 끊는 툴.

#### start_render

```python
start_render(target: str, comment: str, frame_range: list[float] | None = None, output: str | None = None, resolution: list[int] | None = None, renderer: str | None = None, settings_prim: str | None = None, samples_percent: float | None = None, rop_name: str | None = None, skip_validation: bool = False)
```

USD Render ROP(Karma)을 씬에 두고 별도 hython 에서 렌더한다. Houdini 는 멈추지 않는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `target` | `str` | 필수 | LOP 노드 경로(/stage/karma_settings), USD Render ROP 경로 (/stage/render_beauty), 또는 렌더할 .usd/.usda/.usdc/.usdz 파일 경로. |
| `comment` | `str` | 필수 | ROP 에 달 영어 코멘트. 이 렌더가 무엇을 위한 것인지. 예: "Beauty check render of the castle, 16 spp". |
| `frame_range` | `list[float] \| None` | `None` | [시작], [시작, 끝] 또는 [시작, 끝, 증가폭]. 생략하면 현재 프레임 하나만 렌더한다. ROP 의 `$FSTART`/`$FEND` 식은 지우고 이 값을 건다. 긴 시퀀스 전에 1~2 프레임으로 먼저 시험한다. |
| `output` | `str \| None` | `None` | 출력 이미지 경로 override(ROP 의 `outputimage`). 원문 그대로 걸린다 ($HIP, $F4 사용 가능). 생략하면 RenderSettings 의 RenderProduct 경로. |
| `resolution` | `list[int] \| None` | `None` | [가로, 세로] override(ROP 의 Override Resolution). |
| `renderer` | `str \| None` | `None` | Hydra 델리게이트 토큰. 예: BRAY_HdKarma, BRAY_HdKarmaXPU. ROP 의 메뉴에 없는 값은 거절한다. `list_renderers` 로 확인한다. |
| `settings_prim` | `str \| None` | `None` | 쓸 RenderSettings 프림 경로. 생략하면 스테이지 기본값. |
| `samples_percent` | `float \| None` | `None` | Karma 샘플 수를 이 퍼센트로 줄인다(0~100]. 확인 렌더용. |
| `rop_name` | `str \| None` | `None` | 새로 만들 ROP 이름. 역할이 드러나게 짓는다(render_castle_beauty). 생략하면 render_<LOP 이름> 또는 render_usd_<파일 이름>. |
| `skip_validation` | `bool` | `False` | 렌더 전 점검을 건너뛴다. |

#### cancel_render

```python
cancel_render(job: str)
```

start_render 로 띄운 백그라운드 렌더를 끊는다. hython 과 그 아래 husk 까지.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `job` | `str` | 필수 | start_render 가 돌려준 잡 id. 예: houdini_mcp_render-1a2b3c4d |

### `result`

렌더 결과 이미지를 읽는 툴들.

#### image_info

```python
image_info(path: str, frame: float | None = None, subimage: int = 0, stats: bool = True, usage: Literal['color', 'scalar', 'normal'] | None = None)
```

이미지·텍스처를 열어 해상도·채널·AOV·비트뎁스와 채널별 픽셀 통계를 낸다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 이미지 경로. $HIP/$F4 같은 Houdini 변수와 <UDIM> 토큰을 써도 된다. |
| `frame` | `float \| None` | `None` | 경로에 $F 가 있을 때 풀어 넣을 프레임. |
| `subimage` | `int` | `0` | 볼 서브이미지(AOV) 번호. `aovs[].index`. |
| `stats` | `bool` | `True` | 픽셀 통계와 진단을 낼지. False 면 헤더와 AOV 목록만(큰 파일에서 빠르다). |
| `usage` | `Literal['color', 'scalar', 'normal'] \| None` | `None` | 텍스처 용도 - color / scalar / normal. 주면 용도에 맞는 파일인지 판정한다. |

#### image_preview

```python
image_preview(path: str, width: int = 512, frame: float | None = None, subimage: int = 0, exposure: float = 0.0)
```

렌더된 이미지를 썸네일로 줄여 그림으로 돌려준다. 눈으로 확인할 때.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 이미지 경로. |
| `width` | `int` | `512` | 썸네일 가로 픽셀. 세로는 비율대로. |
| `frame` | `float \| None` | `None` | 경로에 $F 가 있을 때 풀어 넣을 프레임. |
| `subimage` | `int` | `0` | 볼 서브이미지(AOV) 번호. |
| `exposure` | `float` | `0.0` | 스톱 단위 노출 보정. 어두운 렌더를 볼 때 +2 처럼. |

#### compare_images

```python
compare_images(a: str, b: str, frame: float | None = None, fail_threshold: float = 0.01, warn_threshold: float = 0.001)
```

두 렌더를 픽셀 단위로 비교한다. 고친 것이 정말 달라졌는지 확인할 때.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `a` | `str` | 필수 | 첫 번째 이미지 경로. |
| `b` | `str` | 필수 | 두 번째 이미지 경로. |
| `frame` | `float \| None` | `None` | 두 경로에 $F 가 있을 때 풀어 넣을 프레임. |
| `fail_threshold` | `float` | `0.01` | 이 값보다 큰 차이를 '실패 픽셀'로 센다. |
| `warn_threshold` | `float` | `0.001` | 이 값보다 큰 차이를 '경고 픽셀'로 센다. |

#### image_sequence_report

```python
image_sequence_report(path: str, start: float, end: float, inc: float = 1.0)
```

렌더한 시퀀스 전체를 훑어 빠진 프레임·검은 프레임·깜빡임을 찾는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | $F4 같은 프레임 변수가 든 경로. 예: $HIP/render/beauty.$F4.exr |
| `start` | `float` | 필수 | 시작 프레임. |
| `end` | `float` | 필수 | 끝 프레임. |
| `inc` | `float` | `1.0` | 프레임 증가폭. |
