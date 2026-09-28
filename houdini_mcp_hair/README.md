# houdini_mcp_hair

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 서버와 팩의 구조는
> [docs/architecture.md](../docs/architecture.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_hair.json` |
| requires | `houdini_mcp` |
| 툴 | 3개 |
| 모듈 (`TOOL_MODULES`) | `cards`, `groom`, `strands` |

## 개요

```text
헤어·그룸 범용 검사 팩 - 스트랜드 통계, 그룸 체인 배선 검증, 카드 적합도.

컨텍스트를 가리지 않는 그룸 범용 툴만 둔다. 특정 논문의 파이프라인을 단계별 툴로
굳히지 않는다 — 헤어 카드 추출 파이프라인(Zheng 외, ACM TOG 44(6), 2025,
arXiv:2505.18805)은 HDA 로 굽고, 이 팩은 그 결과를 수치로 검사한다.
팩 루트의 `ocl/*.cl` 커널은 그 HDA 가 쓸 원본이다.

TOOL_MODULES 에 모듈 이름만 적는다. register_pack 이 하나씩 격리해서 읽으므로
모듈 하나가 깨져도 나머지 툴은 등록된다.
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`card_fit_report`](#card_fit_report) | `cards` | 헤어 카드 메시가 원본 스트랜드를 얼마나 덮는지(거리 통계·커버리지)를 잰다. |  |
| [`groom_chain_info`](#groom_chain_info) | `groom` | 그룸 체인의 Guides/Skin/Skin VDB 3스트림 배선을 검증하고 위반 지점을 리포트한다. |  |
| [`strand_stats`](#strand_stats) | `strands` | 가이드·헤어 커브의 수, 길이 분포, 점 수, 폭 범위, 루트 퍼짐, 이상치를 요약한다. |  |

## 모듈별 상세

### `cards`

헤어 카드가 원본 스트랜드를 얼마나 덮는지 잰다.

#### card_fit_report

```python
card_fit_report(cards_path: str, strands_path: str, tolerance: float | None = None, card_attrib: str | None = None, skin_path: str | None = None)
```

헤어 카드 메시가 원본 스트랜드를 얼마나 덮는지(거리 통계·커버리지)를 잰다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `cards_path` | `str` | 필수 | 카드 폴리곤 메시를 내는 SOP 경로. 예: /obj/haircard/cards_out |
| `strands_path` | `str` | 필수 | 원본 스트랜드(커브)를 내는 SOP 경로. |
| `tolerance` | `float \| None` | `None` | 이 거리 안이면 덮였다고 본다(씬 단위). 생략하면 스트랜드 bbox 대각선의 1%. |
| `card_attrib` | `str \| None` | `None` | 카드 번호가 든 int 프림 어트리뷰트. 생략하면 연결된 폴리곤 덩어리 하나를 카드 하나로 본다. |
| `skin_path` | `str \| None` | `None` | 두상(스킨) 메시 SOP 경로. 주면 스킨 쪽을 향한 카드를 센다. |

### `groom`

그룸 체인의 3스트림(Guides / Skin / Skin VDB) 배선 검증.

#### groom_chain_info

```python
groom_chain_info(path: str)
```

그룸 체인의 Guides/Skin/Skin VDB 3스트림 배선을 검증하고 위반 지점을 리포트한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 그룸 노드 경로(그 노드와 상류 체인 전체를 본다) 또는 그룸 노드가 든 네트워크 경로(/obj/groom 처럼 — 안의 그룸 노드를 전부 본다). |

### `strands`

스트랜드(가이드·헤어 커브) 통계.

#### strand_stats

```python
strand_stats(path: str, output: int = 0, group: str | None = None, width_attribs: Sequence[str] = DEFAULT_WIDTH_ATTRIBS)
```

가이드·헤어 커브의 수, 길이 분포, 점 수, 폭 범위, 루트 퍼짐, 이상치를 요약한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `path` | `str` | 필수 | 커브를 내는 SOP 노드 경로. 예: /obj/groom/guide_groom |
| `output` | `int` | `0` | 몇 번째 출력을 볼지. 그룸 노드는 0=Guides, 1=Skin, 2=Skin VDB. |
| `group` | `str \| None` | `None` | 이 프림 그룹의 가닥만 본다. 생략하면 전부. |
| `width_attribs` | `Sequence[str]` | `DEFAULT_WIDTH_ATTRIBS` | 폭·두께로 볼 float 어트리뷰트 이름들(점 또는 프림). 없는 이름은 건너뛴다. group 과 무관하게 지오메트리 전체 기준이다. |
