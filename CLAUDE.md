# HoudiniMCP 소스 작성 규칙

## 멀티플랫폼

이 프로젝트는 **Windows / Linux / macOS 를 모두 지원한다.** 개발은 Windows 에서
하지만, 플랫폼에 묶인 코드를 쓰지 않는다.

### 경로와 구분자는 하드코딩하지 않는다

경로 문자열을 손으로 조립하지 말고 표준 라이브러리에서 얻어온다.

| 필요한 것 | 쓸 것 | 쓰지 말 것 |
|---|---|---|
| 경로 결합·조작 | `pathlib.Path` | `"a" + "\\" + "b"`, `"a/b"` 문자열 |
| 경로 구분자 | `os.sep` | `"\\"`, `"/"` |
| PATH 류 목록 구분자 | `os.pathsep` | `";"`, `":"` |
| 줄바꿈 | `os.linesep` (파일 출력 시) | `"\r\n"` |
| 임시 디렉토리 | `tempfile` | `"C:\\Temp"`, `"/tmp"` |
| 사용자 홈 | `Path.home()` | `"C:\\Users\\..."` |

`HOUDINI_PATH` 나 `HOUDINI_PACKAGE_DIR` 처럼 여러 경로를 담는 환경변수를 가를
때는 반드시 `os.pathsep` 을 쓴다. Windows 는 `;`, 나머지는 `:` 다.

```python
# 나쁘다
for entry in hou.text.expandString("$HOUDINI_PATH").split(";"):

# 좋다
for entry in hou.text.expandString("$HOUDINI_PATH").split(os.pathsep):
```

경로의 마지막 요소를 꺼낼 때도 문자열을 자르지 않는다.

```python
name = path.split("/")[-1]   # 나쁘다
name = Path(path).name       # 좋다
```

### 플랫폼 분기는 명시적으로

분기가 정말 필요하면 `sys.platform` 으로 드러내고 이유를 주석으로 남긴다.
암묵적으로 한 플랫폼을 가정하지 않는다.

```python
if sys.platform == "win32":
    return asyncio.ProactorEventLoop()
return asyncio.SelectorEventLoop()
```

### 예외: Houdini 패키지 JSON

Houdini 패키지 JSON(`*.json`) 의 `hpath` / `env` 값은 **모든 플랫폼에서 슬래시**를
쓴다. Houdini 자체 규약이므로 여기서만 `str(path).replace(os.sep, "/")` 로 바꿔
넣고, 그 이유를 주석에 남긴다.

### Houdini 파이썬 버전

`python3.13libs` 디렉토리 이름은 Houdini 가 쓰는 파이썬 버전에 묶인다.
코드에서 이 이름이 필요하면 설치본에서 유도한다(`tests/package_order/harness.py`
의 `python_tag()` 참고). 하드코딩하면 Houdini 가 파이썬을 올릴 때 조용히 깨진다.

---

## 툴 팩 분리 규칙

**관련 있는 툴끼리 묶어 별도 패키지로 분리한다.** 팩 하나에 이것저것 담지
않는다. 경계는 Houdini 의 컨텍스트·도메인 계층을 따른다.

```
houdini_mcp                  서버 + 레지스트리 + 패키지 엔트리 (코어 툴만)
├─ houdini_mcp_base          모든 작업의 토대 (아래 참고)
├─ houdini_mcp_sop           SOP 전문
├─ houdini_mcp_dop           DOP 공통
│  └─ houdini_mcp_dop_rbd    솔버별 전문 (pyro·flip 도 필요해지면 같은 모양으로 늘린다)
├─ houdini_mcp_groom         헤어·그룸 검사
├─ houdini_mcp_example       툴 팩 만드는 법을 보여주는 최소 예시
└─ ...
```

`houdini_mcp_base` 는 예외다. **어떤 컨텍스트에서 무엇을 하든 쓰이는 것**을 모두
담고, 팩이 아니라 모듈로만 나눈다.

대표 모듈은 아래와 같다. 전체 모듈과 툴은 `houdini_mcp_base/README.md`(생성물)를 본다.

| 모듈 | 담는 것 |
|---|---|
| `info` | 씬·노드·그래프 조회 |
| `edit` | 네트워크 종류를 가리지 않는 노드 생성·조작·연결 |
| `parms` / `nodetypes` | 파라미터·노드 타입 조회와 도움말 — 모델이 무엇이 있는지 툴로 찾는 창구 |
| `geometry` | 지오메트리 통계·어트리뷰트 — SOP 뿐 아니라 DOP 등에서도 필요하다 |
| `viewport` | 뷰포트 캡처와 프레이밍 — 만든 결과를 눈으로 확인한다 |
| `rop` | ROP 실행과 백그라운드 잡 상태 |

컨텍스트를 가리지 않는지가 기준이다. 어느 하나에서만 의미가 있으면 전용 팩으로
분리한다.

### 팩은 엔트리로 등록되고, 필요할 때 올린다

`register_pack` 은 툴을 바로 올리지 않는다. 팩의 키(`houdini_mcp_sop` → `sop`), 설명
(`__init__.py` docstring 첫 문단), 툴 이름과 요약(소스를 import 없이 읽은 것)을 **엔트리**로
남긴다. 모델은 `get_entries` 로 무엇이 있는지 보고 `load_package` / `unload_package` 로 필요한
팩만 올리고 내린다. 한꺼번에 수백 개가 떠 컨텍스트를 먹고 비슷한 툴끼리 헷갈리는 것을 막는다.

- `houdini_mcp_base` 는 상시 로드다. 내릴 수 없고 상한에 세지 않는다.
- 동시에 올릴 수 있는 팩 수는 `HOUDINI_MCP_MAX_PACKAGES`(기본 3)다. 상한을 넘으면 거절하고 무엇을
  내릴지 알려 준다.
- 시작할 때 미리 올릴 팩(`HOUDINI_MCP_PRELOAD`)과 아예 막을 팩(`HOUDINI_MCP_DISABLE_PACKAGES`)은
  쉼표로 가른 **glob** 패턴이다(정규식이 아니다 - 패키지 JSON 이 `$` 를 변수로 전개한다). 전체 이름과
  짧은 키 양쪽에 맞추고 대소문자를 구분한다. 거부가 미리 올리기보다 우선하고, 상시 로드 팩과 코어 툴은
  막지 않는다. 미리 올리기는 모든 팩이 등록된 뒤(uiready) 이름 순으로 상한 안에서 한다. 어디에도 맞지
  않는 패턴은 로그에 경고한다. 규칙은 `houdini_mcp/policy.py` 에 있다.
- 패키지 정보와 올리기·내리기는 코어(`houdini_mcp`)에 직접 둔다(`pack.py`, `entries.py`). 모델이 툴
  자체의 문제(예외 없이 지나간 이상한 결과, 헷갈린 설명, 없는 툴, 우회)를 알리는 `report_issue` 도
  코어에 둔다(`feedback.py` - 로그에 `event=feedback` 으로 남고 `scripts/tool_stats.py` 가 모은다).
  코어가 툴을 갖는 예외는 이것뿐이다: `get_entries`, `load_package`, `unload_package`, `describe_tool`,
  `report_issue`.
- 툴 목록이 바뀌면 서버가 `notifications/tools/list_changed` 를 보낸다.
- 다른 팩의 툴을 안내할 때는 그 팩이 안 올라가 있을 수 있다는 것을 전제로, 툴 이름과 함께
  팩 키를 적는다(예: "use merge_sops (sop package)").

규칙:

- 이름은 `houdini_mcp_<도메인>` 이고, 계층이 깊어지면 밑줄로 잇는다
  (`houdini_mcp_dop_pyro`). Houdini 패키지 JSON 파일명, 디렉토리명, Python
  패키지명이 **모두 같아야** 한다. `requires` 와 로그 `category` 가 이 이름을
  그대로 쓴다.
- 모든 툴 팩은 `"requires": ["houdini_mcp"]` 를 넣는다. 계층상 하위 전문 팩은
  상위 팩도 함께 넣는다: `"requires": ["houdini_mcp", "houdini_mcp_dop"]`.
  순서 보장이 아니라 **존재 보장**이 목적이다. `houdini_mcp_base` 는 다른 팩의
  상위 팩이 아니다.
- 툴 팩은 서버를 import 하지 않는다. `houdini_mcp` 의 레지스트리와 정책 헬퍼(`codeguard`)만 안다.
- **팩은 서로 완전히 독립이다.** 다른 툴 팩(`houdini_mcp_base` 포함)을 import
  하지 않는다. 팩 하나만 설치해도 동작해야 하고, 한 팩을 고칠 때 다른 팩이 깨지면 안
  된다. 필요한 헬퍼는 팩 안(`_common.py` 등)에 둔다. **코드 중복은 허용한다.**
- **MCP 툴은 중복을 허용하지 않는다.** 한 개념에 진입점은 하나다. 같은 일을 하는
  툴이 두 팩에 있으면 컨텍스트에 맞는 쪽 하나만 남긴다.
- **툴을 추가하기 전에 루트 `TOOLS.md`(전체 툴 카탈로그)에서 같은 개념이 이미 있는지
  찾는다.** 팩끼리 코드를 모르므로, 카탈로그가 중복을 막는 유일한 창구다. `TOOLS.md` 는
  `scripts/gen_pack_readmes.py` 가 팩 README 와 함께 생성한다 — 손으로 고치지 않는다.
  툴을 추가·삭제·개명하면 생성기를 다시 돌려 함께 커밋한다. 커밋본이 생성 결과와
  다르거나 툴 이름이 팩 사이에서 겹치면 테스트가 실패한다.
- 팩이 커지면 도메인을 더 쪼갠다. 다만 크기 경계는 파일 단위로 본다(전역 규칙).
  `houdini_mcp_base` 처럼 모듈이 여럿인 팩은 합계가 아니라 모듈 하나의 크기를 본다.

새 팩을 만들 때 필요한 파일은 넷뿐이다. 패키지 JSON 은 `packages/` 에 모으고,
`$HOUDINI_PACKAGE_PATH/../houdini_mcp_<도메인>` 으로 루트의 팩 디렉토리를 가리킨다:

```
packages/houdini_mcp_<도메인>.json                       패키지 정의
houdini_mcp_<도메인>/python3.13libs/pythonrc.py          등록 진입점
houdini_mcp_<도메인>/python3.13libs/houdini_mcp_<도메인>/__init__.py
houdini_mcp_<도메인>/python3.13libs/houdini_mcp_<도메인>/<모듈>.py
```

### 스킬은 팩 안에 두고 서버가 제공한다

툴을 언제·어떻게 쓰는지 알려 주는 스킬은 팩의 파이썬 패키지 안에 두고, 서버가 MCP Skills 확장
(`io.modelcontextprotocol/skills`, SEP-2640)으로 제공한다. 팩 루트가 아니라 파이썬 패키지 안인 것은
Houdini 가 `HOUDINI_PATH` 로 스캔하지 않게 하려는 것이다.

```
houdini_mcp_<도메인>/python3.13libs/houdini_mcp_<도메인>/skills/<스킬>/SKILL.md
```

- 파일 읽기는 코어 `skills.py`(표준 라이브러리만), 프로토콜은 `skillserver.py`(MCP SDK)가 맡는다. 팩은 파일만
  두면 되고 등록 코드가 없다. URI 는 `skill://<팩 키>/<스킬>/<파일>`, 코어는 `skill://core/...` 다.
- 팩을 올렸는지와 상관없이 제공한다 - 어느 팩을 올릴지 알려 주는 것이 스킬이다. 그래서 base 를 뺀 팩의
  스킬은 앞머리에 `load_package("<키>")` 를 적는다. 거부된 팩의 스킬은 제공하지 않는다.
- 프론트매터는 Agent Skills 표준 필드(`name`, `description`, `license`, `compatibility`)만, 한 줄에 큰따옴표
  문자열로 적는다. 언제 쓰는지도 `description` 에 넣는다(`when_to_use` 는 Claude 전용 필드다). `name` 은 폴더
  이름과 같고 팩 사이에서 겹치지 않는다.
- Houdini 동작(노드 타입·파라미터 이름, 기본값, 결과)은 Houdini 에서 실측한 것이나 툴이 스스로 말하는 것만
  적는다. 일반 CG 지식(PBR 값 범위, 엔진 예산, 텍셀 밀도 등)은 출처를 링크로 달면 적어도 된다(사용자 결정
  2026-12-05). 툴 이름은 접두사 없이 맨 이름으로 적고, 인자를 나열하지 않는다(팩 README 가 있다).
- 스킬을 쓰는 방법(배치, 설명문, 본문 모양, 실측 절차, 점검)은 코어 스킬 `pack-skill-authoring`
  (`houdini_mcp/python3.13libs/houdini_mcp/skills/`)에 있다. 서버가 함께 제공하므로 설명문에 저장소 개발자용임을 밝혀 둔다.
- **툴 이름이나 인자를 바꾸면 스킬도 같이 고친다.** `tests/core/test_skills.py` 가 스킬이 백틱으로 적은 이름을 툴
  목록과 대조한다. 툴이 아닌 이름은 그 파일의 `NOT_TOOLS` 에 적는다.
- 스킬을 고치면 생성기를 다시 돌린다(팩 README 의 Skills 절).

Claude Code 플러그인은 이 저장소에 두지 않는다. 서버 연결과 서브에이전트는 별도 마켓플레이스 저장소
[houdini_mcp_marketplace](https://github.com/JuyeongYi/houdini_mcp_marketplace) 에 있다. 툴 이름을 바꾸면 그쪽
`scripts/check_tools.py` 를 돌려 서브에이전트를 맞추고, 고친 플러그인의 `version` 을 올린다.

## 툴 작성 규칙

### 씬을 바꾸는 툴은 `@undoable` 로 감싼다

툴 호출 하나가 Undo 하나가 되어야 한다. 사용자가 Ctrl+Z 한 번으로 모델이 한 일을
되돌릴 수 있어야 하기 때문이다. 툴 안에서 노드를 만들고 파라미터를 걸고 연결까지
했더라도 마찬가지다.

```python
@tool()
@undoable("노드 생성")
def create_node(...):
    ...
```

데코레이터 순서가 중요하다. `@undoable` 이 아래(먼저 적용)에 와야 레지스트리에
등록되는 것이 Undo 로 감싼 함수가 된다. 함수 안에서 `with hou.undos.group(...)` 을
직접 쓰지 않는다.

### 되돌릴 수 없는 부작용은 `@tool(writes=True)` 로 표시한다

`@undoable` 로 되돌릴 수 없는 일을 하는 툴 - 파일 쓰기·지우기, 프로세스 띄우기·끊기, 씬 열기·저장·
비우기, 시뮬 캐시·업데이트 모드 같은 세션 상태 - 은 `@tool(writes=True)` 로 표시한다. 읽기 전용
세션(`HOUDINI_MCP_READ_ONLY`)은 `@undoable` 툴과 이 표시가 붙은 툴을 올리지 않는다. 씬만 바꾸는 툴은
`@undoable` 로 충분하다. 표시가 빠지면 읽기 전용 세션에서 파일을 쓰는 툴이 그대로 보인다.

### 코드가 실행되는 길은 codeguard 로 막는다

`HOUDINI_MCP_ALLOW_CODE=0` 이면 코드를 실행하는 길을 모두 닫는다. run_python 만 막아서는 닫히지 않는다.

- 모델이 준 코드를 그대로 실행하는 툴(run_python, set_hda_section)은 `@tool(code=True)` 로 표시한다.
  코드 실행을 끈 세션과 읽기 전용 세션에서 올라가지 않는다.
- 값에 코드가 실릴 수 있는 길은 코어 `houdini_mcp.codeguard` 의 `check_*` 로 값을 본다: 임의의 파라미터를
  거는 setter(스크립트·명령줄 파라미터, 백틱), 식(파이썬 전체, HScript 의 `system()`·`run()`·`eval()`
  등), 경로를 파라미터 값으로 바꾸는 `to_parm`, 파라미터 콜백·문자열 기본값, wrangle 코드. 새 setter 를
  만들면 같은 검사를 넣는다.
- 모델이 준 문자열을 `hou.text.expandString` 에 통째로 넣지 않는다. 백틱 속 HScript 가 `system()` 으로
  셸까지 닿는다(실측). 변수 토큰만 하나씩 푼다(각 팩의 `_expand_vars`).
- 읽기 전용에도 보이는 툴이 파라미터를 잠시 거는 경우(`measure_geometry` overrides)는 정책과 상관없이
  `codeguard.parm_value_reason` 으로 거절한다.

### wrangle 코드는 vex 팩으로만 쓴다

wrangle 의 `snippet` 은 `create_wrangle` / `update_wrangle`(vex 팩)로만 넣는다. 그 둘이 코드를 먼저
컴파일하고, 새로 만든 위치·방향류 어트리뷰트에 type info 가 빠졌는지 본다. base 의 `create_node` /
`create_network` / `set_parms` 는 `snippet` 을 거절하고 그 툴로 안내한다(진입점은 하나).

### 새 어트리뷰트는 type info 를 정한다

type info(`setattribtypeinfo` 의 의미 정보 - point, vector, normal, color, quaternion, matrix,
texturecoord ...)는 Transform SOP 등이 어트리뷰트를 어떻게 바꿀지와 USD 로 나갈 때의 역할을 정한다.
VEX 로 만든 사용자 이름(`rest`, `dir` 등)에는 Houdini 가 아무것도 붙이지 않는다(실측).

- 원칙: **어트리뷰트를 만드는 쪽이 type info 도 정한다.** `create_attributes`(sop)는 데이터로 정한다 -
  원소마다 (class, type, typeinfo)를 받고, typeinfo 를 생략하면 Houdini 기본이다(표준 이름만 자동, 나머지
  none). wrangle 은 자기 코드의 `setattribtypeinfo` 로 정한다.
- wrangle 은 어트리뷰트를 자유롭게 만든다. `create_wrangle` / `update_wrangle` 이 막는 것은 이름이 위치·
  방향·법선·회전·변환을 뜻하는 새 float 벡터·행렬(rest, center, dir, aim, offset, restN, xform ...)이 type
  info 없이 생기는 것뿐이다. 노드를 만들지 않거나 이전 코드로 되돌리고, 코드에 넣을 `setattribtypeinfo`
  줄을 준다. 코드의 리터럴 호출은 `"none"` 까지 선언으로 친다(HOM 에서 none 은 안 정한 것과 같아 보인다).
  고치는 일은 그 wrangle 안에서 끝나게 한다 - 앞에 노드를 끼우고 입력 노드의 연결을 통째로 옮기게 하면
  같은 입력을 읽던 다른 가지까지 바뀐다. 색·UV·스칼라·int·문자열·배열과 뜻을 짐작할 수 없는 이름은
  막지 않는다(다 막으면 모델이 돌아가다 더 많이 틀린다). 따라 움직이면 안 되는 이름(pivot, rot, local
  이 든 것)은 짐작하지 않는다.
- 다른 노드가 이미 만든 것의 뜻은 `set_attrib_typeinfo` 로 고친다.

값을 **설정**하는 일은 노드로 한다 - detail 로 도는 wrangle 에서 어트리뷰트마다 `{ }` 블록으로 `addattrib` + `setattribtypeinfo`
(attribcreate 는 행렬·int type info 를 못 건다). **읽어서 돌려주는** 것은 HOM(`attrib.options()["type"]`)으로
해도 된다. wrangle 스니펫은 VEX 에 닿기 전에 Houdini 문자열 전개(`$VAR`, 백틱, `\\`)를 거치므로(실측)
코드에 넣는 문자열 값은 VEX 와 그 층을 둘 다 이스케이프한다. 어휘는 VEX 의 이름을 쓴다(HOM 의
`nonarithmetic_integer` 는 `integer`, `arithmetic_integer` 는 `integer-blend`).

### 노드를 만들 때 코멘트를 강제한다

`comment` 를 **기본값 없는 인자**로 둔다. 그래야 MCP 입력 스키마에서 required 가
되어 빠뜨릴 수 없다. 나중에 이 씬을 여는 사람이 노드가 왜 있는지 알 수 있어야
한다.

```python
def create_node(parent: str, node_type: str, comment: str, name: str | None = None):
```

코멘트는 `setComment` 로 달고 `hou.nodeFlag.DisplayComment` 를 켜서 네트워크
뷰에도 보이게 한다. 노드 생성 시점에는 넣을 수 없으므로 만든 직후에 지정한다.

### 노드를 읽는 툴은 코멘트를 함께 준다

`node_info`, `list_children`, `network_graph`, `find_nodes`, `get_parms`,
`list_parms`, `parm_info` 처럼 노드를 돌려주는 것은 전부 `comment` 를 포함한다.
이름과 타입만으로는 그 노드가 왜 있는지 알 수 없다. 같은 이유로 `network_graph` /
`network_overview` 는 사람이 남긴 네트워크 박스(제목과 담긴 노드)와 스티키 노트(텍스트와
가장 가까운 노드)도 준다.

### 노드 이름은 역할이 드러나게

`box1`, `geo2` 같은 기본 이름을 쓰지 않는다. `wall_body`, `merlon_points`,
`copy_merlons` 처럼 무엇을 하는지 드러나게 짓는다. 툴 docstring 에 이 지침을
적어 두어 모델이 읽게 한다.

### Houdini 로 들어가는 문자열은 영어로

씬 파일에 저장되거나 Houdini UI 에 뜨는 문자열은 영어로 쓴다. 노드 이름, 노드
코멘트, `@undoable` 레이블, 상태바·대화상자 문구가 여기 해당한다. 씬을 여는 사람의
로케일과 무관해야 하고, 다른 도구에서도 읽히기 때문이다.

### 코드 안의 텍스트는 전부 영어로

코드에 들어가는 텍스트는 전부 영어로 쓴다(사용자 결정 2026-10-22). 영어가 토큰을 덜 먹고, 모델이 더
정확히 읽으며, 이 저장소를 여는 누구나 읽을 수 있다. 특히 모델에게 가는 것은 빠뜨리지 않는다:

- `@tool` 함수의 docstring 전체 — 요약, 본문, `Args:`, `Returns:`. MCP 툴 설명과 인자
  설명이 이것에서 만들어진다.
- 툴이 올리는 예외 메시지(`adapter` 가 그대로 모델에게 넘긴다)와 결과에 싣는 안내
  문구(`note`, `hint`, `next_steps`, 경고 등).
- 서버 instructions(`server.py`), 팩 `__init__.py` docstring 첫 문단(엔트리 설명이 된다).

그 밖의 코드 주석, 툴이 아닌 함수·모듈의 docstring, 로그 메시지, 테스트, 스크립트·커널 주석도 영어로 쓴다.
예외는 한국어 처리를 시험하는 테스트 데이터처럼 한국어 자체가 값인 경우뿐이다. 팩 README 는 영어 docstring 에서
생성한다. 사람이 읽는 문서 가운데 한국어판 `README.md`(영어판은 `README.en.md`)와 이 파일은 한국어로 둔다.

### 실패는 다음에 무엇을 할지 알려 준다

툴 예외 메시지는 그대로 모델에게 간다(`adapter` 가 `ToolError` 로 감싼다).
무엇이 잘못됐는지만이 아니라 어떻게 고치는지까지 적는다.

```
't' is a vector parameter. Set its components instead: tx, ty, tz
```

### 디스크로 나가는 결과물은 ROP 으로 만든다

캐시·렌더·익스포트처럼 파일을 남기는 툴은 씬에 ROP 을 만들거나 기존 것을 재사용해서
쿡한다. 파이썬으로 직접 쓰지 않는다. ROP 은 씬에 남으므로 사람이 나중에 같은 출력을
그대로 다시 돌릴 수 있고, 파이썬 직접 쓰기는 흔적이 남지 않는다.

- 쓸 것: filecache SOP, ROP Geometry / Alembic / FBX, USD ROP, USD Render ROP(Karma),
  OpenGL ROP, COP `rop_image`, Channel ROP, Dynamics ROP. 만들기·재사용은
  `base/rop.py` 의 `ensure_rop`, 실행은 `press` / `launch` 를 거친다.
- 쓰지 말 것: `geo.saveToFile`, `hou.setFrame` + 저장 루프, pxr `Export` / `Save`,
  PIL·numpy 이미지 쓰기, ROP 없이 `subprocess` 로 husk 를 띄우기, 결과물용
  `SceneViewer.flipbook`.
- 포그라운드와 백그라운드는 같은 ROP 으로 가고 실행 방식만 다르게 한다. 한쪽만 ROP 을
  쓰고 다른 쪽은 파이썬 루프로 두지 않는다.
- ROP 은 이름과 코멘트를 달아 남긴다. 임시로 만들고 `destroy()` 하지 않는다.
- 프레임 범위는 `set_range` 로 건다. `f1`/`f2` 에 남은 `$FSTART`/`$FEND` 식을 먼저
  지우지 않으면 넣은 범위가 무시된다. 범위를 받지 않았는데 식이 걸려 있으면
  전체 범위를 포그라운드로 돌리지 말고 범위를 달라고 되묻는다.

예외는 셋이다: 모델이 보려고 임시 폴더(`tempfile`)에 찍는 캡처, 검증용으로 다시
읽기, ROP 이 이미 쓴 프레임을 ffmpeg 로 인코딩하기. 이 셋 말고 ROP 이 없는 형식이라
어쩔 수 없이 직접 쓸 때는 그 이유를 `docs/design/decisions.md` 에 적는다.

### 팩은 서버가 없어도 Houdini 를 막지 않는다

- `pythonrc.py` 는 `except Exception` 으로 받는다. `ImportError` 만 잡으면 서버
  패키지가 다른 이유로 깨졌을 때 Houdini 기동이 막힌다.
- 팩의 `__init__.py` 는 모듈을 import 하지 않고 `TOOL_MODULES` 로 선언만 한다.
  `register_pack` 이 하나씩 격리해서 읽으므로, 모듈 하나가 깨져도 나머지 툴은
  등록된다.

## 서버는 로컬 전용이다

서버는 `127.0.0.1` 에만 열고, 주소를 바꾸는 설정을 두지 않는다. 루프백이 아닌 주소에서 온 요청은 거절하고
(`LocalOnlyGate`), 다른 Host·Origin 은 SDK 가 거절한다(`houdini_mcp/localonly.py`). 인증 토큰은 두지 않는다 -
같은 OS 계정의 프로그램은 토큰 파일을 읽을 수 있어 어차피 막지 못하고, 다른 계정은 "여러 사람이 쓰는 PC
에서는 켜지 않는다"로 다룬다. 원격으로 여는 기능을 넣지 않는다. 다른 PC 에서는 SSH 터널로 붙는다.

## 환경변수

서버와 팩의 설정은 환경변수로 하고, 값은 Houdini 패키지 JSON(`packages/houdini_mcp.json` 의 `env`)에서
정한다. 목록은 루트 README 의 "환경변수" 절에 있다. 패키지 JSON 의 값은 셸에서 넣은 같은 이름의
변수를 덮어쓰고, 빈 문자열("")은 변수를 아예 지운다(실측, Houdini 22.0.368). 그래서 기본값이 있는
변수는 JSON 에 기본값으로 적어 두되(어디서 무엇을 바꾸는지 보이게), 두 부류는 넣지 않는다.

- 셸 권장 변수(`HOUDINI_MCP_PORT`, `_PRELOAD`, `_MAX_PACKAGES`, `_LOG_DIR`, `_LOG_CONSOLE`) - 띄울
  때마다(인스턴스마다) 달라지는 값이라 셸에서 정한다(`scripts/run-houdini.ps1` 의 `-Port`·`-Packs` 등).
  JSON 에 넣으면 셸 값을 덮어쓴다. README 표의 필수 칸에 "셸 권장"으로 표시한다.
- 기본이 "없음"인 변수 - 빈 값으로 두면 셸로 넘긴 값까지 지운다.

새 환경변수를 만들면 기본값이 있으면 JSON 에도 적고, README 두 개의 표에 넣는다. 켬/끔 변수는 `0`/`1` 만
받는다 - `houdini_mcp/envflag.py` 의 `env_flag` 로 읽는다(true/on/yes 같은 철자는 받지 않고, 잘못된 값은 서버
시작 때 경고한다). 팩은 코어 헬퍼를 import 하지 않으므로 같은 규칙을 자기 안에 둔다.

## 그 밖의 규칙

전역 규칙(파일 크기 경계, 코드 스멜 감지, 주기적 리팩토링)은 사용자 전역
`CLAUDE.md` 를 따른다.

`docs/` 는 로컬 전용이다(`.gitignore`). 커밋하지 않고, 추적 파일(README, 코드 주석, 생성
스크립트)에서 그 안을 링크하지 않는다. 팩 README 는 영어 docstring 에서 곧바로 생성하므로 번역
카탈로그가 필요 없다.

설계 결정과 그 근거는 `docs/design/decisions.md` 에 있다. 구조를 바꾸기 전에
먼저 읽는다 — 대부분 실측으로 확인한 Houdini 동작에 기대고 있고,
`tests/package_order/` 의 회귀 테스트가 그것을 고정하고 있다.
