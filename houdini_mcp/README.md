# houdini_mcp

English: [README.en.md](README.en.md)

> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고
> 툴의 docstring 을 고친 뒤 다시 생성한다. 전체 팩 목록과 설치는
> [저장소 README](../README.md) 를 본다.

| 항목 | 값 |
|---|---|
| 패키지 JSON | `packages/houdini_mcp.json` |
| requires | - |
| 툴 | 4개 |
| 모듈 (`TOOL_MODULES`) | `entries` |

## 개요

```text
Houdini MCP - Houdini 안에서 도는 MCP 서버와 툴 레지스트리.

툴 패키지는 이 모듈에서 `tool` 데코레이터와 레지스트리만 가져다 쓰면 된다.
서버 구현을 알 필요는 없다.

    from houdini_mcp import tool

    @tool()
    def scene_path() -> str:
        "현재 씬 파일 경로."
        import hou
        return hou.hipFile.path()

서버 자체(`houdini_mcp.server`)는 여기서 import 하지 않는다. 툴 패키지가
pythonrc.py 에서 이 모듈을 건드릴 때 MCP SDK 까지 끌려오면, SDK 가 없는 환경에서
툴 등록이 통째로 실패해버린다. 서버는 uiready.py 가 따로 가져간다.
```

## 툴 목록

Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).

| 툴 | 모듈 | 설명 | Undo |
|---|---|---|---|
| [`get_entries`](#get_entries) | `entries` | List the tool packages: key, description, whether loaded, and the tools each one contains. |  |
| [`load_package`](#load_package) | `entries` | Load a tool package so its tools become callable. Returns the tools that were added. |  |
| [`unload_package`](#unload_package) | `entries` | Unload a tool package to free a slot and shrink the tool list. Its tools stop being callable. |  |
| [`describe_tool`](#describe_tool) | `entries` | Show one loaded tool's full description, argument schema, package and undo behaviour. |  |

## 모듈별 상세

### `entries`

코어가 직접 갖는 툴 - 패키지 엔트리 조회와 올리기·내리기.

#### get_entries

```python
get_entries(package: str | None = None)
```

List the tool packages: key, description, whether loaded, and the tools each one contains.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `package` | `str \| None` | `None` | Show only this package (key such as "sop", or full name). Omit for all. |

#### load_package

```python
load_package(package: str)
```

Load a tool package so its tools become callable. Returns the tools that were added.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `package` | `str` | 필수 | Package key from get_entries, such as "sop", "dop", "lop". The full name (houdini_mcp_sop) is accepted too. |

#### unload_package

```python
unload_package(package: str)
```

Unload a tool package to free a slot and shrink the tool list. Its tools stop being callable.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `package` | `str` | 필수 | Package key from get_entries, such as "sop". |

#### describe_tool

```python
describe_tool(name: str)
```

Show one loaded tool's full description, argument schema, package and undo behaviour.

| 인자 | 타입 | 기본값 | 설명 |
|---|---|---|---|
| `name` | `str` | 필수 | Tool name, such as "create_node". |
