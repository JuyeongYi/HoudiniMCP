# houdini_mcp_jev_judge

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 서버와 팩의 구조는
> [docs/architecture.md](../docs/architecture.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_jev_judge.json` |
| requires | `houdini_mcp`, `houdini_mcp_base` |
| 툴 | 3개 |
| 모듈 (`TOOL_MODULES`) | `review`, `lookup` |

## 개요

```text
판정 팩 - 수치로 못 가르는 것을 TypeSafe(System One) 에 물어본다.

우리 툴은 사실을 수치로 돌려준다. 점 수, NaN 개수, 프레임별 이동 거리 같은
것들이다. 그런데 **그 수치가 문제인지 의도인지**는 수치만으로 갈리지 않는다.
밤 장면은 원래 어둡고, 폭발 프레임은 원래 밝기가 튄다. 지금까지 그 해석은
고정 문턱값이 하거나(오탐) 모델이 문장으로 했다(기록에 안 남는다).

이 팩은 그 해석만 맡는다. 이미 뽑아 둔 수치와 사용자가 말한 의도를 state 로
보내고, 타입이 정해진 답(Choice/Score/Noul)과 확률·신뢰도를 받는다.

    ask        TypeSafe 호출 게이트와 공통 헬퍼 (툴 없음)
    review     judge_render, judge_flicker - 결과물 해석
    lookup     suggest_node_type - 후보 중에서 고르기

쓰려면 둘이 필요하다. `ENABLE_TYPESAFE_API=1` 과 `TYPESAFE_API_KEY`. 없으면
툴은 아무것도 보내지 않고 설정 방법을 알려 준다. 외부 API 를 쓰는 팩은 이것
하나뿐이라, 네트워크를 쓰지 않으려면 이 팩만 빼면 된다.

판정에 쓰는 사실은 **우리가 이미 측정한 값**이어야 한다. 모델에게 사실을
만들게 하지 않는다. 질문과 state 는 영어로 쓴다(Jev 의 주 훈련 언어).

여기서 모듈을 import 하지 않는다. register_pack 이 TOOL_MODULES 를 읽어 하나씩
격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은 등록된다.
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`judge_render`](#judge_render) | `review` | 렌더 결과 통계가 의도한 그림인지 판정한다. 고정 문턱값 대신 샷 의도로 가른다. |  |
| [`judge_flicker`](#judge_flicker) | `review` | 밝기가 튄 프레임이 깜빡임인지, 샷에서 의도한 변화인지 프레임마다 판정한다. |  |
| [`suggest_node_type`](#suggest_node_type) | `lookup` | 하려는 일을 적으면 그 일을 하는 노드 타입을 후보 중에서 골라 준다. |  |

## 모듈별 상세

### `review`

결과물을 해석하는 툴 - 수치는 우리가 재고, 의도인지 문제인지는 물어본다.

#### judge_render

```python
judge_render(stats: dict[str, Any], intent: str, model: str | None = None)
```

렌더 결과 통계가 의도한 그림인지 판정한다. 고정 문턱값 대신 샷 의도로 가른다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `stats` | `dict[str, Any]` | 필수 | `image_info` 의 응답(또는 같은 모양의 dict). 채널별 min/max/평균, NaN·Inf 개수, 해상도가 들어 있으면 된다. |
| `intent` | `str` | 필수 | 이 샷이 어떤 그림이어야 하는지. 영어로 쓴다. 예: "Night shot of a castle lit only by moonlight; the silhouette should read." |
| `model` | `str \| None` | `None` | 쓸 모델 이름. 생략하면 SDK 기본값. |

#### judge_flicker

```python
judge_flicker(frames: list[dict[str, Any]], suspects: list[float], intent: str, model: str | None = None)
```

밝기가 튄 프레임이 깜빡임인지, 샷에서 의도한 변화인지 프레임마다 판정한다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `frames` | `list[dict[str, Any]]` | 필수 | 프레임별 밝기. [{"frame": 12, "mean": 0.31}, ...] 모양이면 된다. `image_sequence_report` 의 frames 를 그대로 넣어도 된다. |
| `suspects` | `list[float]` | 필수 | 판정할 프레임 번호들. 최대 16개. |
| `intent` | `str` | 필수 | 이 구간에서 무엇이 일어나야 하는지. 영어로. 예: "The castle explodes at frame 24; dust rises afterwards." |
| `model` | `str \| None` | `None` | 쓸 모델 이름. 생략하면 SDK 기본값. |

### `lookup`

후보 중에서 고르는 툴 - Houdini 노드 타입 이름은 짐작으로 못 맞힌다.

#### suggest_node_type

```python
suggest_node_type(description: str, category: str = 'Sop', pattern: str | None = None, candidates: list[str] | None = None, limit: int = MAX_CANDIDATES, model: str | None = None)
```

하려는 일을 적으면 그 일을 하는 노드 타입을 후보 중에서 골라 준다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `description` | `str` | 필수 | 하려는 일. 영어로 쓴다. 예: "break a mesh into pieces for a rigid body destruction" |
| `category` | `str` | `'Sop'` | 노드 카테고리. Sop / Object / Dop / Cop / Lop / Chop / Vop / Driver / Top. |
| `pattern` | `str \| None` | `None` | 후보를 좁히는 문자열. 이름이나 라벨에 들어 있으면 남는다. 예: "fracture" |
| `candidates` | `list[str] \| None` | `None` | 후보 타입 이름들을 직접 준다. 주면 pattern 은 무시한다. 예: ["scatter", "scatterandalign", "copytopoints"] |
| `limit` | `int` | `MAX_CANDIDATES` | 후보 수 상한. 최대 60. |
| `model` | `str \| None` | `None` | 쓸 모델 이름. 생략하면 SDK 기본값. |
