# houdini_mcp_top

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 서버와 팩의 구조는
> [docs/architecture.md](../docs/architecture.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_top.json` |
| requires | `houdini_mcp` |
| 툴 | 5개 |
| 모듈 (`TOOL_MODULES`) | `cook`, `workitems`, `scheduler` |

## 개요

```text
TOP(PDG) 전문 팩 - TOP 네트워크를 쿡하고, 워크아이템이 왜 실패했는지 본다.

    cook       cook_top(generate/cook/dirty/cancel, 앞창·세션 비동기·백그라운드),
               top_status(상태별 워크아이템 수, 스케줄러, 노드 에러)
    workitems  failed_work_items(실패 항목을 같은 원인끼리 묶어 로그 꼬리와 함께),
               work_item_info(어트리뷰트, 출력 파일, 커맨드, 로그)
    scheduler  list_schedulers(스케줄러 종류, 슬롯, 지금 도는 작업 수)

TOP 네트워크를 짓는 것은 base 의 create_node / connect_nodes / set_parms 가 한다.
이 팩은 PDG 에만 있는 것 - 쿡과 워크아이템 - 만 다룬다.

`_pdg`, `_jobs` 는 툴이 아닌 헬퍼다. `_pdg` 는 houdini_mcp 를 import 하지 않아서
백그라운드 hython 프로세스도 같은 코드로 결과를 요약한다.

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`cook_top`](#cook_top) | `cook` | TOP 노드나 TOP 네트워크를 쿡한다 - generate / cook / dirty / cancel. |  |
| [`top_status`](#top_status) | `cook` | TOP 노드·네트워크의 워크아이템 상태 개수, 진행률, 스케줄러, 노드 에러를 준다. |  |
| [`failed_work_items`](#failed_work_items) | `workitems` | 실패한 워크아이템을 원인별로 묶어 커맨드·종료 코드·로그 꼬리와 함께 준다. |  |
| [`work_item_info`](#work_item_info) | `workitems` | 워크아이템 하나의 어트리뷰트, 출력 파일, 커맨드, 의존, 로그를 준다. |  |
| [`list_schedulers`](#list_schedulers) | `scheduler` | TOP 네트워크의 스케줄러마다 종류, 기본 여부, 슬롯 설정, 지금 도는·대기 작업 수를 준다. |  |

## 모듈별 상세

### `cook`

TOP 네트워크를 쿡하고 상태를 센다.

#### cook_top

```python
cook_top(path: str | None = None, mode: CookMode = 'cook', background: bool = False, wait: bool = True, remove_outputs: bool = False, job: str | None = None)
```

TOP 노드나 TOP 네트워크를 쿡한다 - generate / cook / dirty / cancel.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str \| None` | `None` | TOP 노드 또는 TOP 네트워크 경로. 예: /obj/topnet1, /tasks/topnet1/render_frames. mode=cancel 에 job 을 줄 때만 생략한다. |
| `mode` | `CookMode` | `'cook'` | generate=워크아이템만 만들고 쿡하지 않는다(개수·어트리뷰트 확인용), cook=생성하고 쿡한다, dirty=워크아이템을 지운다(네트워크면 전체, 노드면 그 노드), cancel=도는 쿡을 멈춘다(job 을 주면 그 백그라운드 프로세스를 끝낸다). |
| `background` | `bool` | `False` | True 면 지금 세션의 사본(saveAsBackup)을 잡 디렉토리에 떠 별도 hython 프로세스에서 쿡한다. 사용자 .hip 은 저장하지도 덮어쓰지도 않고 $HIP 은 원래 씬 디렉토리를 가리킨다. 완료를 기다리지 않고 job 을 돌려준다. mode 가 generate / cook 일 때만 쓴다. 한 번도 저장하지 않은 씬은 거절한다(save_scene 먼저). |
| `wait` | `bool` | `True` | False 면 이 세션에서 비동기로 쿡을 걸고 바로 돌아온다. top_status 로 폴링한다. background=False 인 cook / generate 에만 해당한다. |
| `remove_outputs` | `bool` | `False` | mode=dirty 일 때 워크아이템이 디스크에 쓴 출력 파일도 지운다. |
| `job` | `str \| None` | `None` | mode=cancel 에서 끝낼 백그라운드 잡 id(cook_top(background=True) 가 준 것). |

#### top_status

```python
top_status(path: str | None = None, job: str | None = None)
```

TOP 노드·네트워크의 워크아이템 상태 개수, 진행률, 스케줄러, 노드 에러를 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str \| None` | `None` | TOP 노드 또는 TOP 네트워크 경로. job 을 주면 생략한다. |
| `job` | `str \| None` | `None` | cook_top(background=True) 가 돌려준 잡 id. |

### `workitems`

워크아이템을 파고든다 - 왜 실패했는지, 무엇을 받고 무엇을 냈는지.

#### failed_work_items

```python
failed_work_items(path: str | None = None, limit: int = 10, tail_lines: int = 20, job: str | None = None)
```

실패한 워크아이템을 원인별로 묶어 커맨드·종료 코드·로그 꼬리와 함께 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str \| None` | `None` | TOP 노드 또는 TOP 네트워크 경로. 네트워크면 안의 모든 노드를 본다. job 을 주면 생략한다. |
| `limit` | `int` | `10` | 돌려줄 원인 그룹의 최대 수. 많은 순으로 자른다. job 이면 요약에 담긴 20개 안에서만 자를 수 있다. |
| `tail_lines` | `int` | `20` | 대표 항목마다 실을 로그 끝 줄 수(빈 줄 제외). job 이면 요약에 담긴 20줄 안에서만 줄일 수 있다. |
| `job` | `str \| None` | `None` | 백그라운드 잡 id. 주면 그 프로세스가 끝나며 남긴 요약에서 읽는다. |

#### work_item_info

```python
work_item_info(path: str, index: int | None = None, id: int | None = None, tail_lines: int = 30)
```

워크아이템 하나의 어트리뷰트, 출력 파일, 커맨드, 의존, 로그를 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | TOP 노드 경로(index 로 고를 때). id 로 고를 때는 네트워크 경로도 된다. |
| `index` | `int \| None` | `None` | 노드 안의 워크아이템 순번. id 와 둘 중 하나를 준다. |
| `id` | `int \| None` | `None` | 워크아이템 id(그래프 전체에서 유일). |
| `tail_lines` | `int` | `30` | 실을 로그 끝 줄 수(빈 줄 제외). 0 이면 로그를 싣지 않는다. |

### `scheduler`

TOP 네트워크의 스케줄러 - 무엇이 워크아이템을 돌리고, 몇 개를 동시에 돌리는지.

#### list_schedulers

```python
list_schedulers(topnet: str)
```

TOP 네트워크의 스케줄러마다 종류, 기본 여부, 슬롯 설정, 지금 도는·대기 작업 수를 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `topnet` | `str` | 필수 | TOP 네트워크 경로. 안의 TOP 노드 경로를 줘도 그 네트워크를 본다. |
