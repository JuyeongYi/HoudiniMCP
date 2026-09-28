# houdini_mcp_jev_judge

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 서버와 팩의 구조는
> [docs/architecture.md](../docs/architecture.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_jev_judge.json` |
| requires | `houdini_mcp`, `houdini_mcp_base` |
| 툴 | 4개 |
| 모듈 (`TOOL_MODULES`) | `query`, `lookup` |

## 개요

```text
판정 팩 - 수치로 못 가르는 것을 TypeSafe(System One) 에 물어본다.

우리 툴은 사실을 수치로 돌려준다. 점 수, NaN 개수, 프레임별 이동 거리 같은
것들이다. 그런데 **그 수치가 문제인지 의도인지**는 수치만으로 갈리지 않는다.
밤 장면은 원래 어둡고, 폭발 프레임은 원래 밝기가 튄다. 지금까지 그 해석은
고정 문턱값이 하거나(오탐) 모델이 문장으로 했다(기록에 안 남는다).

이 팩은 그 해석만 맡는다. 이미 뽑아 둔 수치와 사용자가 말한 의도를 state 로
보내고, 타입이 정해진 답(Noul/Choice/Score)과 확률·신뢰도를 받는다.

    ask        TypeSafe 호출 게이트와 공통 헬퍼 (툴 없음)
    query      ask_noul, ask_choice, ask_score - 답 타입 하나에 툴 하나
    lookup     suggest_node_type - 후보 중에서 고르기

쓰임마다 툴을 두지 않는다. 쓰임별 툴이 하던 일은 질문 문구를 짜는 것뿐이었고,
그것은 맥락을 아는 부르는 쪽이 더 잘한다. 대신 답의 타입이 세 가지뿐이므로
타입마다 툴을 하나씩 두고, 실측에서 배운 질문 작성 규칙을 `query` 모듈과 각
툴의 docstring 에 적어 둔다.

`suggest_node_type` 만 따로 남긴다. 그것은 `hou` 에서 이 설치본의 실제 노드 타입
목록을 읽어 후보로 주는, 범용 툴이 못 하는 일을 한다.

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
| [`ask_noul`](#ask_noul) | `query` | 재 놓은 사실을 근거로 예/아니오를 묻고 "예"의 확률을 받는다. 한 번에 여러 개. |  |
| [`ask_choice`](#ask_choice) | `query` | 재 놓은 사실을 근거로 정해진 선택지 중 하나를 고르게 하고 확률 분포를 받는다. |  |
| [`ask_score`](#ask_score) | `query` | 재 놓은 사실을 근거로 정도를 재고, 단계 위의 위치와 확률 분포를 받는다. |  |
| [`suggest_node_type`](#suggest_node_type) | `lookup` | 하려는 일을 적으면 그 일을 하는 노드 타입을 후보 중에서 골라 준다. |  |

## 모듈별 상세

### `query`

TypeSafe(System One) 의 세 가지 답을 그대로 툴 셋으로 연다.

#### ask_noul

```python
ask_noul(state: dict[str, Any] | str, questions: list[str], model: str | None = None)
```

재 놓은 사실을 근거로 예/아니오를 묻고 "예"의 확률을 받는다. 한 번에 여러 개.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `state` | `dict[str, Any] \| str` | 필수 | 판단의 근거. 우리가 이미 잰 값만 담는다. 부분이 여럿이면 이름 붙인 객체로 주고, 키 이름이 무엇인지 말하게 한다. 예: {"frame_brightness": [...], "shot_intent": "..."} |
| `questions` | `list[str]` | 필수 | 예/아니오로 답할 질문들. 영어로. 최대 16개. 서로를 보지 못하므로 각각이 혼자 읽혀야 한다. 예: ["Compare frame 12 in `frame_brightness` with the frames around it. Is it an unintended flicker: a jump `shot_intent` does not call for?"] |
| `model` | `str \| None` | `None` | 쓸 모델 이름. 생략하면 SDK 기본값. |

#### ask_choice

```python
ask_choice(state: dict[str, Any] | str, questions: list[str], options: dict[str, str], model: str | None = None)
```

재 놓은 사실을 근거로 정해진 선택지 중 하나를 고르게 하고 확률 분포를 받는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `state` | `dict[str, Any] \| str` | 필수 | 판단의 근거. 우리가 이미 잰 값만 담는다. |
| `questions` | `list[str]` | 필수 | 무엇을 고를지. 영어로. 최대 16개. state 의 무엇을 보고 고를지 질문마다 가리킨다. |
| `options` | `dict[str, str]` | 필수 | {"선택지 이름": "그 선택지가 뜻하는 것"} 둘 이상. 영어로 쓰고 질문 전부에 같이 쓰인다. 예: {"looks_intended": "The statistics match the described shot.", "too_dark": "Darker than the shot intends.", "blown_out": "Brighter than the shot intends, up to clipped highlights."} |
| `model` | `str \| None` | `None` | 쓸 모델 이름. 생략하면 SDK 기본값. |

#### ask_score

```python
ask_score(state: dict[str, Any] | str, questions: list[str], levels: list[str], model: str | None = None)
```

재 놓은 사실을 근거로 정도를 재고, 단계 위의 위치와 확률 분포를 받는다.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `state` | `dict[str, Any] \| str` | 필수 | 판단의 근거. 우리가 이미 잰 값만 담는다. |
| `questions` | `list[str]` | 필수 | 무엇의 정도를 잴지. 영어로. 최대 16개. 예: ["How much rework does this render need before a shot review?"] |
| `levels` | `list[str]` | 필수 | 낮은 단계부터 높은 단계 순의 설명. 둘 이상. 영어로 쓰고 질문 전부에 같이 쓰인다. 예: ["Nothing to fix: the frames can be used as they are.", "Cosmetic: one or two frames need a re-render.", "The exposure of the whole sequence has to be redone.", "Unusable: the pixels are broken or nothing was rendered."] |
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
| `candidates` | `list[str] \| None` | `None` | 후보 타입 이름들을 직접 준다. 주면 pattern 은 무시한다. 예: ["scatter", "scatterandalign", "copytopoints"] 버전이 붙은 타입은 밑이름만 줘도 된다(`boolean` -> `boolean::2.0`). 이 설치본에 없는 이름은 버리고 `unknown_candidates` 로 알려 준다. |
| `limit` | `int` | `MAX_CANDIDATES` | 후보 수 상한. 최대 60. |
| `model` | `str \| None` | `None` | 쓸 모델 이름. 생략하면 SDK 기본값. |
