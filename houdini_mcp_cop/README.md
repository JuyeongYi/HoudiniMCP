# houdini_mcp_cop

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 서버와 팩의 구조는
> [docs/architecture.md](../docs/architecture.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_cop.json` |
| requires | `houdini_mcp` |
| 툴 | 5개 |
| 모듈 (`TOOL_MODULES`) | `preview`, `network`, `export` |

## 개요

```text
COP(Copernicus) 전문 팩 - 이미지 네트워크를 짓고, 결과를 보고, 파일로 내보낸다.

    preview  cop_preview(노드 출력을 그림으로), cop_layer_info(레이어 수치)
    network  cop_node_ports(만들기 전 커넥터 타입), validate_cop_network(연결 검증)
    export   export_cop_layers(`image` ROP 으로 내보내고 다시 읽어 검증)

만든 계기(2026-09-13, 성 파괴 씬): COP 으로 석재·지면 텍스처를 만들었는데 결과를
볼 방법이 없어 파일로 내보낸 뒤 외부 도구로 PNG 를 만들어 봤다. 단일 채널 맵은
검게 나와 사실상 확인하지 못한 채 재질에 붙였고, 렌더에서 스펀지 같은 품질로
드러났다. COP 의 composite view 에 해당하는 것을 모델이 직접 볼 수 있어야 한다.

옛 COP2(cop2net)는 다루지 않는다. Houdini 20.5 부터의 Copernicus(copnet)만 받는다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`cop_preview`](#cop_preview) | `preview` | COP 노드가 만든 이미지를 그림으로 본다. composite view 를 대신한다. |  |
| [`cop_layer_info`](#cop_layer_info) | `preview` | COP 노드의 출력마다 레이어 정보를 수치로 돌려준다. |  |
| [`cop_node_ports`](#cop_node_ports) | `network` | COP 노드 타입을 만들기 전에 입출력 커넥터 이름과 데이터 타입을 본다. |  |
| [`validate_cop_network`](#validate_cop_network) | `network` | copnet 하나를 훑어 연결 실수를 모아 알린다. subnet/block 안에 중첩된 COP 노드도 재귀적으로 본다(직속 자식만 보면 한 단계 아래가 깨져 있어도 ok=True 가 나올 수 있다). |  |
| [`export_cop_layers`](#export_cop_layers) | `export` | COP 노드의 출력을 `image` ROP 으로 파일에 굽고, 다시 읽어 검증한다. | ✓ |

## 모듈별 상세

### `preview`

COP 노드의 결과 이미지를 보고 수치로 읽는다.

#### cop_preview

```python
cop_preview(nodes: list[str], frame: float | None = None, tile_size: int = 384, columns: int = 4, normalize: Literal['auto', 'on', 'off'] = 'auto')
```

COP 노드가 만든 이미지를 그림으로 본다. composite view 를 대신한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `nodes` | `list[str]` | 필수 | COP 노드 경로들. 출력을 고르려면 ":" 뒤에 이름이나 번호를 붙인다. 최대 16개. 예: ["/img/tex/noise1", "/img/tex/worley1:dist2"] |
| `frame` | `float \| None` | `None` | 볼 프레임. 생략하면 현재 프레임. |
| `tile_size` | `int` | `384` | 칸 하나의 한 변 픽셀. 이미지 비율은 유지한다. |
| `columns` | `int` | `4` | 한 줄의 칸 수. |
| `normalize` | `Literal['auto', 'on', 'off']` | `'auto'` | "auto", "on"(항상 범위로 늘림), "off"(항상 0..1 로 자름). |

#### cop_layer_info

```python
cop_layer_info(path: str, frame: float | None = None)
```

COP 노드의 출력마다 레이어 정보를 수치로 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | COP 노드 경로. 예: "/img/tex/worley1" |
| `frame` | `float \| None` | `None` | 볼 프레임. 생략하면 현재 프레임. |

### `network`

COP 네트워크의 구조를 짓기 전/후에 확인한다.

#### cop_node_ports

```python
cop_node_ports(node_type: str)
```

COP 노드 타입을 만들기 전에 입출력 커넥터 이름과 데이터 타입을 본다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `node_type` | `str` | 필수 | COP 노드 타입 이름. 예: "worleynoise", "blur", "heighttonormal". 버전이 붙은 이름(예: "foo::2.0")도 된다. |

#### validate_cop_network

```python
validate_cop_network(path: str, cook: bool = True)
```

copnet 하나를 훑어 연결 실수를 모아 알린다. subnet/block 안에 중첩된 COP 노드도 재귀적으로 본다(직속 자식만 보면 한 단계 아래가 깨져 있어도 ok=True 가 나올 수 있다).

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | copnet 경로. 예: "/img/tex" |
| `cook` | `bool` | `True` | True 면 검사 전에 자식 노드를 쿡해 최신 에러를 받는다. False 면 마지막으로 쿡된 상태(캐시)만 본다 - 빠르지만 오래된 에러일 수 있다. |

### `export`

Copernicus 결과를 디스크로 굽는다.

#### export_cop_layers

```python
export_cop_layers(cop_path: str, outputs: list[str], file_pattern: str, comment: str, frame_range: list[float] | None = None, color: Literal['auto', 'raw', 'converted'] = 'auto', resolution: list[int] | None = None)
```

COP 노드의 출력을 `image` ROP 으로 파일에 굽고, 다시 읽어 검증한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `cop_path` | `str` | 필수 | 내보낼 COP 노드 경로. 예: "/img/tex/worley1" |
| `outputs` | `list[str]` | 필수 | 내보낼 출력들. 이름(`cop_layer_info` 나 `cop_node_ports` 로 확인) 이나 숫자 인덱스 문자열. 예: ["dist1", "2"] |
| `file_pattern` | `str` | 필수 | 출력 파일 경로 원문($HIP 등 변수 가능). 출력이 둘 이상이면 "{output}" 자리표시자가 있어야 한다(출력 이름으로 채운다). 여러 프레임을 구우면 "$F4" 같은 프레임 토큰도 있어야 한다. 예: "$HIP/tex/{output}.$F4.exr" |
| `comment` | `str` | 필수 | 만들거나 재사용하는 각 ROP 에 달 코멘트. 왜 이 내보내기가 있는지 나중에 씬을 여는 사람이 알 수 있어야 한다. |
| `frame_range` | `list[float] \| None` | `None` | [start] / [start, end] / [start, end, step]. 생략하면 현재 프레임 한 장만 굽는다. |
| `color` | `Literal['auto', 'raw', 'converted']` | `'auto'` | "auto"(기본), "raw"(전부 색 변환 없이), "converted"(전부 ROP 의 OCIO 변환). auto 규칙: typeInfo 가 Color 면 변환. RGB/RGBA 이고 typeInfo 가 Raw 면(constant·ramp 등 절차적 색은 대개 Raw 다) png/jpg/tga/bmp 로 쓸 때만 변환하고 EXR 등에는 raw 로 쓰며 `color_warning` 을 준다. Mono/UV/ID 와 노멀·위치·SDF 같은 데이터는 raw. RGB 데이터 맵을 PNG 로 쓸 때는 color="raw" 를 명시한다. |
| `resolution` | `list[int] \| None` | `None` | [가로, 세로] 양의 정수(최대 16384). 주면 COP 네트워크 기본 해상도 대신 이 크기로 굽는다. |
