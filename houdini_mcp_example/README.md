# houdini_mcp_example

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 서버와 팩의 구조는
> [docs/architecture.md](../docs/architecture.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp_example.json.example` |
| requires | `houdini_mcp` |
| 툴 | 1개 |
| 모듈 (`TOOL_MODULES`) | `tools` |

## 개요

```text
툴 팩을 만드는 법을 보여주는 최소 예시 팩. 기본으로는 로드되지 않는다.

패키지 JSON 이 `packages/houdini_mcp_example.json.example` 로 확장자를 비켜 있어
Houdini 가 읽지 않는다. 새 팩을 만들 때 이 팩을 복사하고 JSON 이름의 `.example` 을
떼면 된다. 시험 삼아 켜 보려면 JSON 을 `.json` 으로 복사한다.

TOOL_MODULES 에 툴이 든 모듈 이름을 적으면 register_pack 이 하나씩 읽는다.
모듈을 여기서 import 하지 않는 이유는, 하나가 깨져도 나머지가 등록되게 하기
위해서다.
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`add_sticky_note`](#add_sticky_note) | `tools` | 네트워크에 스티키 노트를 붙인다(예시 팩의 예시 툴). | ✓ |

## 모듈별 상세

### `tools`

툴 팩을 만드는 법을 보여주는 최소 예시.

#### add_sticky_note

```python
add_sticky_note(parent: str, text: str, color: NoteColor = 'yellow')
```

네트워크에 스티키 노트를 붙인다(예시 팩의 예시 툴).

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `parent` | `str` | 필수 | 노트를 붙일 네트워크 경로. 예: /obj/geo1 |
| `text` | `str` | 필수 | 노트에 적을 글(영어). |
| `color` | `NoteColor` | `'yellow'` | 노트 색. yellow, blue, green, red 중 하나. |
