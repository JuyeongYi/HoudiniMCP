# houdini_mcp_io

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 전체 팩 목록과 설치는
> [저장소 README](../README.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_io.json` |
| requires | `houdini_mcp` |
| 툴 | 10개 |
| 모듈 (`TOOL_MODULES`) | `export`, `usd`, `interchange`, `load` |

## 개요

```text
임포트·익스포트 툴 팩 — 씬과 디스크 사이를 오간다.

    export       네이티브 지오메트리 내보내기(Geometry ROP)와 포맷 안내
    usd          USD 내보내기. /stage 의 USD ROP 으로 쓰고 pxr 로 다시 연다
    interchange  Alembic·FBX·glTF 내보내기. 각자의 ROP 으로 쓰고 포맷별로 검증한다
    load         파일을 씬으로 들이기(`import` 는 예약어라 모듈명이 load 다)

    _paths / _rop / _common  툴 없는 헬퍼. base 에서 필요한 부분을 복사했다
                              (팩은 서로 import 하지 않는다)

이 팩이 기존 구현과 갈라지는 지점은 둘이다.

1. **쓰는 것은 ROP 이다.** 이름과 코멘트를 달아 씬에 남기므로 사람이 같은 출력을
   다시 돌릴 수 있다. 포그라운드와 백그라운드는 같은 ROP, 실행 방식만 다르다.
2. **쓰고 끝내지 않는다.** 내보낸 파일을 포맷에 맞는 리더로 다시 열어
   점·프리미티브 수를 대조한다. 안 맞으면 안 맞는다고 돌려준다.
   `hou.Geometry.saveToFile()` 과 Geometry ROP 은 `.usd` / `.abc` / `.fbx` 확장자를
   받고도 내용은 ASCII `.geo` 를 쓴다(실측 확인). 다시 읽어 보지 않으면 이
   거짓말을 못 잡는다.

씬의 파일 참조 목록·수집·경로 치환·이식성 판정은 houdini_mcp_base 의 `deps` /
`portability` 가, 이미지 내용은 houdini_mcp_render 의 `image_info` 가, KineFX
캐릭터 FBX 는 houdini_mcp_rig 가 다룬다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`write_geometry`](#write_geometry) | `export` | SOP 지오메트리를 Geometry ROP 으로 네이티브 포맷에 쓰고, 다시 읽어 맞는지 확인한다. | ✓ |
| [`export_formats`](#export_formats) | `export` | 어떤 포맷을 어느 툴로 쓰고 읽어야 하는지, 이 설치에서 무엇이 되는지 알려 준다. |  |
| [`export_usd`](#export_usd) | `usd` | SOP 이나 LOP 을 USD ROP 으로 내보내고, pxr 로 다시 열어 확인한다. | ✓ |
| [`export_alembic`](#export_alembic) | `interchange` | SOP 을 Alembic ROP 으로 내보내고, 다시 읽어 점 수와 계층을 확인한다. | ✓ |
| [`export_fbx`](#export_fbx) | `interchange` | OBJ 서브트리나 SOP 하나를 FBX ROP 으로 내보내고, 헤더를 확인한다. | ✓ |
| [`export_gltf`](#export_gltf) | `interchange` | SOP 이나 OBJ 를 glTF ROP 으로 .gltf/.glb 로 내보내고, 파일을 읽어 확인한다. | ✓ |
| [`probe_file`](#probe_file) | `load` | 파일을 **실제로 열어** 안에 무엇이 들었는지 돌려준다. |  |
| [`import_geometry`](#import_geometry) | `load` | 디스크의 지오메트리 파일을 SOP 으로 들인다(파일 -> SOP). 쿡해서 무엇이 들어왔는지 돌려준다. | ✓ |
| [`import_fbx`](#import_fbx) | `load` | 씬 FBX(카메라·라이트·오브젝트 계층·애니메이션)를 /obj 로 들이고, 무엇이 들어왔는지 센다. | ✓ |
| [`import_scene`](#import_scene) | `load` | 다른 .hip 의 노드를 현재 씬에 합친다. 무엇이 들어왔는지 세어 준다. | ✓ |

## 모듈별 상세

### `export`

내보내기 툴 — ROP 으로 쓰고, 쓰고 나서 **반드시 다시 읽어 검증한다.**

#### write_geometry

```python
write_geometry(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, verify: bool = True, background: bool = False)
```

SOP 지오메트리를 Geometry ROP 으로 네이티브 포맷에 쓰고, 다시 읽어 맞는지 확인한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 내보낼 SOP 노드 경로. 예: /obj/castle/wall_body |
| `file_path` | `str` | 필수 | 저장할 경로. $HIP 같은 Houdini 변수를 써도 된다(원문 그대로 ROP 에 걸린다). 쓸 수 있는 확장자: .bgeo.sc(권장) / .bgeo / .geo / .obj / .ply / .stl / .vdb. frame_range 를 주면 $F4 같은 프레임 토큰이 있어야 한다. 예: $HIP/geo/wall_body.$F4.bgeo.sc |
| `comment` | `str` | 필수 | 만들 ROP 에 달 코멘트. 씬에 저장되므로 영어로. 예: "Bake wall geometry for layout, frames 1-24" |
| `overwrite` | `bool` | `False` | 이미 있는 파일을 덮어쓸 때 True. 아니면 하나라도 있으면 거절한다. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] 또는 [start, end, step]. 생략하면 현재 프레임 하나. ROP 의 f1/f2 식($FSTART/$FEND)은 지우고 이 값을 건다. |
| `verify` | `bool` | `True` | False 면 다시 읽지 않는다. 아주 큰 캐시에만 쓴다. |
| `background` | `bool` | `False` | True 면 같은 ROP 을 별도 hython 프로세스에서 굽고 바로 돌아온다. 긴 시퀀스(수백 프레임)는 메인 스레드 120초 제한에 걸리므로 그때 쓴다. 씬이 한 번은 저장돼 있어야 한다($HIP 을 정하려고). 저장하지 않은 변경까지 담은 현재 세션의 사본을 잡 디렉토리에 떠서 그 사본을 굽는다 — 사용자의 .hip 은 저장하지도 덮어쓰지도 않는다. 완료를 기다리지 않아 검증도 하지 않는다. job_status 와 probe_file 로 확인한다. |

#### export_formats

```python
export_formats()
```

어떤 포맷을 어느 툴로 쓰고 읽어야 하는지, 이 설치에서 무엇이 되는지 알려 준다.

### `usd`

USD 내보내기 - `/stage` 의 USD ROP(`usd_rop`)으로 쓰고, pxr 로 다시 열어 대조한다.

#### export_usd

```python
export_usd(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, flatten: bool = True, set_metadata: bool = True, default_prim: str | None = None, run_usdchecker: bool = False, background: bool = False)
```

SOP 이나 LOP 을 USD ROP 으로 내보내고, pxr 로 다시 열어 확인한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 내보낼 SOP 또는 LOP 노드 경로. 예: /obj/castle/wall_body, /stage/layout |
| `file_path` | `str` | 필수 | 저장할 경로. .usd / .usda(텍스트) / .usdc(바이너리). $HIP 사용 가능. .usdz 패키지는 USD ROP 이 쓰지 않는다 — .usd 로 쓴 뒤 usdzip 을 쓴다. |
| `comment` | `str` | 필수 | 만들 ROP(과 sopimport)에 달 코멘트. 씬에 저장되므로 영어로. 예: "Export castle layout for Unreal" |
| `overwrite` | `bool` | `False` | 이미 있는 파일을 덮어쓸 때 True. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] 또는 [start, end, step]. 주면 한 파일 안에 시간 샘플로 담긴다. 생략하면 현재 프레임 하나. |
| `flatten` | `bool` | `True` | True 면 스테이지를 통째로 평탄화한다(savestyle=flattenstage, 참조· 서브레이어가 풀린 자립 파일). False 면 암묵 레이어만 평탄화하고 파일 참조는 남긴다(flattenimplicitlayers) — 옮기면 깨질 수 있다. |
| `set_metadata` | `bool` | `True` | True(기본)면 ROP 이 upAxis·metersPerUnit 을 채운다 (ensuremetricsset). 그냥 두면 다른 DCC 가 방향과 단위를 모른다. |
| `default_prim` | `str \| None` | `None` | defaultPrim 으로 쓸 프림 경로. 예: /wall_body. 생략하면 SOP 은 `/<SOP 이름>`(set_metadata=True 일 때), LOP 은 ROP 기본 동작을 따른다. |
| `run_usdchecker` | `bool` | `False` | True 면 $HFS/bin/usdchecker 로 규격 검사까지 돌린다. |
| `background` | `bool` | `False` | True 면 별도 hython 프로세스에서 쓰고 바로 돌아온다(검증 없음). 씬이 한 번은 저장돼 있어야 한다(현재 세션의 사본을 떠서 굽고 사용자의 .hip 은 저장하지 않는다). job_status 와 probe_file 로 확인한다. |

### `interchange`

Alembic·FBX·glTF 내보내기 - DCC·게임엔진 교환 포맷. 전부 ROP 으로 쓴다.

#### export_alembic

```python
export_alembic(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, background: bool = False)
```

SOP 을 Alembic ROP 으로 내보내고, 다시 읽어 점 수와 계층을 확인한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 내보낼 SOP 노드 경로. 예: /obj/castle/wall_body |
| `file_path` | `str` | 필수 | 저장할 .abc 경로. $HIP 사용 가능. |
| `comment` | `str` | 필수 | 만들 ROP 에 달 코멘트. 씬에 저장되므로 영어로. 예: "Alembic of wall body for Maya layout" |
| `overwrite` | `bool` | `False` | 이미 있는 파일을 덮어쓸 때 True. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] 또는 [start, end, step]. 생략하면 현재 프레임만. Alembic 한 파일 안에 프레임들이 시간 샘플로 들어간다. |
| `background` | `bool` | `False` | True 면 별도 hython 프로세스에서 쓰고 바로 돌아온다(검증 없음). 긴 범위에 쓴다. 씬이 한 번은 저장돼 있어야 한다(현재 세션의 사본을 떠서 굽고 사용자의 .hip 은 저장하지 않는다). job_status·probe_file 로 확인한다. |

#### export_fbx

```python
export_fbx(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, ascii_format: bool = False, convert_units: bool = False, axis: FbxAxis | None = None, deforms_as_vertex_cache: bool = False, background: bool = False)
```

OBJ 서브트리나 SOP 하나를 FBX ROP 으로 내보내고, 헤더를 확인한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 내보낼 노드 경로. OBJ 노드(서브트리 통째로) 또는 SOP(그것만). |
| `file_path` | `str` | 필수 | 저장할 .fbx 경로. $HIP 사용 가능. |
| `comment` | `str` | 필수 | 만들 ROP 에 달 코멘트. 씬에 저장되므로 영어로. 예: "FBX of castle props for Unity" |
| `overwrite` | `bool` | `False` | 이미 있는 파일을 덮어쓸 때 True. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] 또는 [start, end, step]. 생략하면 현재 프레임만. |
| `ascii_format` | `bool` | `False` | True 면 텍스트 FBX(`exportkind`)로 쓴다. 디버깅용이고 파일이 커진다. 기본은 바이너리. (ROP 의 기본값은 ASCII 라 여기서 끈다.) |
| `convert_units` | `bool` | `False` | True 면 Houdini 단위(기본 미터)를 FBX 기본 단위 센티미터로 바꾼다(`convertunits`). Unreal·Maya 로 보낼 때 크기가 1/100 로 보이면 켠다. |
| `axis` | `FbxAxis \| None` | `None` | 축 체계(`axissystem`, `convertaxis` 를 켠다). yupright(Y-up 오른손, Maya·Unity), yupleft(Y-up 왼손), zupright(Z-up 오른손, 3ds Max·Unreal 쪽), currentup(Houdini 그대로). 생략하면 변환하지 않는다. |
| `deforms_as_vertex_cache` | `bool` | `False` | True 면 Deform SOP 이 있는 오브젝트를 스킨 대신 버텍스 캐시로 쓴다(`deformsasvcs`). frame_range 가 있어야 의미가 있다. |
| `background` | `bool` | `False` | True 면 별도 hython 프로세스에서 쓰고 바로 돌아온다(검증 없음). 씬이 한 번은 저장돼 있어야 한다(현재 세션의 사본을 떠서 굽고 사용자의 .hip 은 저장하지 않는다). job_status·probe_file 로 확인한다. |

#### export_gltf

```python
export_gltf(path: str, file_path: str, comment: str, overwrite: bool = False, frame_range: Sequence[float] | None = None, export_materials: bool = True, draco_compression: bool = False, background: bool = False)
```

SOP 이나 OBJ 를 glTF ROP 으로 .gltf/.glb 로 내보내고, 파일을 읽어 확인한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 내보낼 SOP 또는 OBJ 노드 경로. 예: /obj/castle/wall_body, /obj/castle |
| `file_path` | `str` | 필수 | 저장할 경로. .glb(한 파일, 권장) 또는 .gltf(JSON + 옆에 .bin). |
| `comment` | `str` | 필수 | 만들 ROP 에 달 코멘트. 씬에 저장되므로 영어로. 예: "glTF of castle props for the web viewer" |
| `overwrite` | `bool` | `False` | 이미 있는 파일을 덮어쓸 때 True. |
| `frame_range` | `Sequence[float] \| None` | `None` | [start, end] 또는 [start, end, step]. 주면 그 범위를 애니메이션 으로 담는다. 생략하면 현재 프레임만. |
| `export_materials` | `bool` | `True` | False 면 머티리얼을 빼고 지오메트리만 쓴다. |
| `draco_compression` | `bool` | `False` | True 면 Draco 로 메시를 압축한다. 받는 쪽이 KHR_draco_mesh_compression 을 지원해야 한다. |
| `background` | `bool` | `False` | True 면 별도 hython 프로세스에서 쓰고 바로 돌아온다(검증 없음). 씬이 한 번은 저장돼 있어야 한다(현재 세션의 사본을 떠서 굽고 사용자의 .hip 은 저장하지 않는다). job_status·probe_file 로 확인한다. |

### `load`

들이는 툴 — 파일을 씬으로, 그리고 들이기 전에 파일을 열어 본다.

#### probe_file

```python
probe_file(file_path: str, detail: bool = False)
```

파일을 **실제로 열어** 안에 무엇이 들었는지 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `file_path` | `str` | 필수 | 열어 볼 파일 경로. $HIP 같은 Houdini 변수를 써도 된다. |
| `detail` | `bool` | `False` | True 면 더 깊게 본다(USD 는 해석된 레이어 목록, Alembic 은 어트리뷰트와 페이스셋까지). 느려진다. |

#### import_geometry

```python
import_geometry(parent: str, file_path: str, comment: str, name: str | None = None, display: bool = False)
```

디스크의 지오메트리 파일을 SOP 으로 들인다(파일 -> SOP). 쿡해서 무엇이 들어왔는지 돌려준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `parent` | `str` | 필수 | 노드를 만들 네트워크 경로. 예: /obj 또는 /obj/castle |
| `file_path` | `str` | 필수 | 읽을 파일 경로. $HIP 같은 Houdini 변수를 써도 된다. |
| `comment` | `str` | 필수 | 이 노드가 왜 있는지 영어로. 씬을 여는 사람이 읽는다. |
| `name` | `str \| None` | `None` | 노드 이름. 생략하면 Houdini 가 짓는다. 역할이 드러나게 지으세요. |
| `display` | `bool` | `False` | 기존 SOP 네트워크에 넣을 때 True 면 표시·렌더 플래그를 리더로 옮긴다. 기본 False. parent 가 /obj 라 새 geo 를 만들 때는 늘 표시한다. |

#### import_fbx

```python
import_fbx(file_path: str, comment: str, as_subnet: bool = True, name: str | None = None, import_animation: bool = True, import_materials: bool = True, convert_units: bool = False)
```

씬 FBX(카메라·라이트·오브젝트 계층·애니메이션)를 /obj 로 들이고, 무엇이 들어왔는지 센다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `file_path` | `str` | 필수 | 들일 .fbx 경로. $HIP 같은 Houdini 변수를 써도 된다. |
| `comment` | `str` | 필수 | 들어온 서브넷(또는 최상위 노드들)에 달 코멘트. 영어로. 예: "Layout cameras and lights from the client FBX" |
| `as_subnet` | `bool` | `True` | True(기본)면 /obj 아래 서브넷 하나에 담는다. False 면 /obj 에 바로 풀어 놓는다 — 이름이 겹치면 Houdini 가 바꾼다. |
| `name` | `str \| None` | `None` | 서브넷 이름. 생략하면 파일 이름에서 짓는다(예: layout_fbx). 역할이 드러나게 지으세요. |
| `import_animation` | `bool` | `True` | False 면 애니메이션 없이 들인다. |
| `import_materials` | `bool` | `True` | False 면 머티리얼을 들이지 않는다. |
| `convert_units` | `bool` | `False` | True 면 FBX 단위(보통 cm)를 Houdini 단위로 바꾼다. 들여 보니 100배 크면 켠다. |

#### import_scene

```python
import_scene(file_path: str, node_pattern: str = '*', overwrite_on_conflict: bool = False)
```

다른 .hip 의 노드를 현재 씬에 합친다. 무엇이 들어왔는지 세어 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `file_path` | `str` | 필수 | 합칠 .hip / .hipnc / .hiplc 경로. |
| `node_pattern` | `str` | `'*'` | 이 패턴에 맞는 노드만 들인다. 기본은 전부. |
| `overwrite_on_conflict` | `bool` | `False` | 같은 경로의 노드를 덮어쓴다. 되돌리기 어려우므로 명시적으로 요구한다. |
