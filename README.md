# Houdini MCP

English: [README.en.md](README.en.md)

SideFX Houdini **안에서** 도는 [MCP](https://modelcontextprotocol.io) 서버와, 거기에 툴을 공급하는
도메인별 툴 팩 모음이다. Claude Code 같은 MCP 클라이언트가 실행 중인 Houdini 세션에 붙어 씬을
조회하고, 노드를 만들고, 시뮬레이션·렌더·텍스처를 다루고, 결과를 그림으로 확인한다.

- **Houdini 프로세스 안의 서버** — streamable-http `http://127.0.0.1:22926/mcp`. 따로 띄울 서버가 없다.
- **도메인별 툴 팩** — SOP, DOP, LOP, 머티리얼, 렌더, HDA, 리깅, CHOP, VEX, COP 등.
  필요한 팩만 설치할 수 있다.
- **메인 스레드 안전** — `hou` 를 만지는 툴은 자동으로 Houdini 메인 스레드에서 실행된다.
- **Undo 한 번** — 씬을 바꾸는 툴 호출 하나가 Undo 하나로 묶인다.
- **고칠 수 있는 오류** — 툴의 오류 메시지가 그대로 모델에 전달되고, 다음에 무엇을 할지 알려 준다.
- **눈으로 확인** — 뷰포트 캡처, 프레임 시퀀스, COP 이미지 미리보기를 이미지로 돌려준다.

## 요구사항

| 항목 | 버전 |
|---|---|
| Houdini | 22.0 이상 (GUI 세션) |
| Python | Houdini 에 들어 있는 3.13 |
| MCP Python SDK | `mcp>=2.2,<3` (Houdini 의 파이썬에 설치) |
| ffmpeg (선택) | 영상 툴에만 필요. ffmpeg·ffprobe 가 든 bin 디렉토리를 `FFMPEG_BIN_PATH` 로 지정한다. drawtext·libx264 가 든 빌드를 권한다 |
| TypeSafe (선택) | 판정 팩에만 필요. `hython -m pip install typesafe-sdk` 후 `ENABLE_TYPESAFE_API=1` 과 `TYPESAFE_API_KEY` 를 패키지 JSON 에 선언한다(`packages/houdini_mcp_jev_judge.json.example` 참고) |

개발과 검증은 Houdini 22.0.368 / Windows 11 에서 했다. 코드는 Windows·Linux·macOS 를 모두
지원하도록 쓴다.

## 설치

1. 저장소를 받는다.

   ```bash
   git clone <this repository> HoudiniMCP
   ```

2. MCP SDK 를 **Houdini 의 파이썬**에 설치한다(시스템 파이썬이 아니다).

   ```bash
   # Windows
   "%HFS%\bin\hython.exe" -m pip install -r requirements.txt
   # Linux / macOS
   "$HFS/bin/hython" -m pip install -r requirements.txt
   ```

3. 저장소의 `packages/` 를 Houdini 패키지 디렉토리에 **더한다**. 기존 값을 덮어쓰면 다른
   플러그인 패키지가 빠지므로 앞에 붙인다. 팩 JSON 은 자기 위치(`$HOUDINI_PACKAGE_PATH`)에서
   한 단계 위의 팩 디렉토리를 찾으므로, JSON 파일만 다른 곳으로 복사하지 않는다.

   ```bash
   # Windows (PowerShell) — 개발용 실행 스크립트가 이 설정을 대신한다
   .\scripts\run-houdini.ps1
   # Linux / macOS
   HOUDINI_PACKAGE_DIR="/path/to/HoudiniMCP/packages${HOUDINI_PACKAGE_DIR:+:$HOUDINI_PACKAGE_DIR}" houdini
   ```

   필요 없는 팩은 `packages/` 에서 해당 `houdini_mcp_<도메인>.json` 을 지운다.
   `houdini_mcp.json`(서버)은 반드시 있어야 한다.

4. Houdini UI 가 뜨면 서버가 시작된다. 로그는 `$HOUDINI_USER_PREF_DIR/log/houdini_mcp.jsonl`
   (`ENABLE_HOUDINI_MCP_LOG`, 서버 패키지 JSON 이 켠다). 툴 사용 통계는
   `python scripts/tool_stats.py` — 호출·실패·스키마 거부와 한 번도 안 불린 툴을 팩별로 낸다.

## MCP 클라이언트 연결

Claude Code:

```bash
claude mcp add --transport http houdini http://127.0.0.1:22926/mcp
```

또는 프로젝트의 `.mcp.json`:

```json
{
  "mcpServers": {
    "houdini": { "type": "http", "url": "http://127.0.0.1:22926/mcp" }
  }
}
```

Houdini 를 두 개 띄울 때는 두 번째에 다른 포트를 준다(`HOUDINI_MCP_PORT`,
`scripts/run-houdini.ps1 -Port 22927`). 같은 포트면 먼저 뜬 쪽만 서버를 연다.

서버는 **이 컴퓨터에서 온 요청만** 받는다. `127.0.0.1` 에만 열고(바꾸는 설정이 없다), 다른 주소에서 온
요청과 다른 Host·Origin(브라우저를 거친 요청)은 거절한다. 인증 토큰은 없다 - 같은 PC 의 다른 사용자
계정은 막지 않으니 여러 사람이 쓰는 PC 에서는 켜지 않는다. 다른 PC 에서 써야 하면 SSH 터널로 붙는다
(`ssh -L 22926:127.0.0.1:22926 <Houdini 가 도는 PC>`).

## 환경변수

값은 Houdini 패키지 JSON(`packages/houdini_mcp.json` 의 `env`)에서 정한다. 기본값이 있는 변수는 거기에
기본값으로 적혀 있으니 고쳐 쓰면 된다. 패키지 JSON 의 값은 셸에서 넣은 같은 이름의 변수를 덮어쓰고, 빈
문자열("")은 변수를 지운다. 그래서 두 부류는 일부러 JSON 에 두지 않았다 - 필요할 때 항목을 추가한다.

- 표에서 "셸 권장"인 것(`HOUDINI_MCP_PORT`, `HOUDINI_MCP_PRELOAD`, `HOUDINI_MCP_MAX_PACKAGES`,
  `HOUDINI_MCP_LOG_DIR`, `HOUDINI_MCP_LOG_CONSOLE`): Houdini 를 띄울 때마다(인스턴스마다) 달라지는 값이라
  셸에서 정한다 - 예: 두 번째 Houdini 의 포트, 작업마다 미리 올릴 팩. `scripts/run-houdini.ps1` 의 `-Port`,
  `-Packs` 등이 이것을 넘긴다. JSON 에 넣으면 셸 값을 덮어써서 그 옵션이 먹지 않는다.
- 기본값이 "없음"인 것: 빈 값으로 두면 변수가 지워진다.

켬/끔 변수는 `0`(끔)·`1`(켬)만 받는다. 그 밖의 값은 기본값으로 읽고 서버가 시작할 때 경고한다.

| 변수 | 필수 | 유효값 | 기본값 | 설명 |
|---|---|---|---|---|
| `HOUDINI_MCP` | 예 (패키지 JSON 이 정함) | 디렉토리 경로 | `$HOUDINI_PACKAGE_PATH/../houdini_mcp` | 서버 패키지 위치. `hpath` 가 쓴다 - 고치지 않는다 |
| `CRYPTOGRAPHY_OPENSSL_NO_LEGACY` | 예 (패키지 JSON 이 정함) | `1` | `1` | Houdini 파이썬의 `cryptography` 가 OpenSSL legacy provider 를 읽다 실패하지 않게 한다 - 고치지 않는다 |
| `AUTO_ENABLE_HOUDINI_MCP` | 아니오 | `0`·`1` | `1` | Houdini 가 뜰 때 서버를 자동으로 띄울지. 끄면 쉘프 "Houdini MCP" 로 켠다 |
| `HOUDINI_MCP_PORT` | 아니오 (셸 권장) | 정수 1–65535 | `22926` | 서버 포트. Houdini 를 여럿 띄우면 서로 다르게 준다. 정수가 아니면 기본값 |
| `HOUDINI_MCP_PATH` | 아니오 | `/` 로 시작하는 URL 경로 | `/mcp` | MCP 엔드포인트 경로 |
| `HOUDINI_MCP_MAX_PACKAGES` | 아니오 (셸 권장) | 0 이상의 정수 | `3` | 동시에 올릴 수 있는 팩 수(base 제외). `0` 이면 base 만 쓴다 |
| `HOUDINI_MCP_PRELOAD` | 아니오 (셸 권장) | 쉼표로 가른 glob. 전체 이름과 키 양쪽에 맞추고 대소문자를 가린다 | 없음 | 시작할 때 올릴 팩. 이름 순으로 상한 안에서. 예: `sop,dop*` |
| `HOUDINI_MCP_DISABLE_PACKAGES` | 아니오 | `HOUDINI_MCP_PRELOAD` 와 같음 | 없음 | 올리지 못하게 막을 팩. 미리 올리기보다 우선하고 base 는 막지 않는다 |
| `HOUDINI_MCP_DISABLE_TOOLS` | 아니오 | 쉼표로 가른 툴 이름 glob | 없음 | 올리지 않을 툴. 예: `run_python,*_hda*`. 코어 툴은 막지 않는다 |
| `HOUDINI_MCP_READ_ONLY` | 아니오 | `0`·`1` | `0` | 씬을 바꾸거나 파일·프로세스·세션 상태를 바꾸는 툴, 코드를 실행하는 툴을 올리지 않는다 |
| `HOUDINI_MCP_ALLOW_CODE` | 아니오 | `0`·`1` | `1` | 끄면 코드를 실행하는 길을 모두 닫는다: `run_python`·HDA 스크립트 섹션 툴을 올리지 않고, 스크립트·명령줄 파라미터(Python SOP `python`, ROP pre/post 스크립트, Unix SOP `cmd` ...)와 백틱이 든 값, 파이썬 식과 HScript 의 `system()`·`run()` 같은 실행 함수, HDA 파라미터 콜백을 거절한다 |
| `HOUDINI_MCP_MAIN_THREAD_TIMEOUT` | 아니오 | 0 보다 큰 수(초) | `120` | 툴이 메인 스레드를 기다리는 한도. 클라이언트의 툴 타임아웃보다 짧게 준다 |
| `HOUDINI_MCP_EXTRA_INSTRUCTIONS` | 아니오 | UTF-8 텍스트 파일 경로 | 없음 | 서버 안내 뒤에 붙일 내용(스튜디오 규칙, 캐시 경로 등). 8000자까지 |
| `HOUDINI_MCP_JOB_DIR` | 아니오 | 디렉토리 경로 | 임시 폴더/`houdini_mcp_jobs` | 백그라운드 잡 파일 위치 |
| `HOUDINI_MCP_SHOW_ACTIVITY` | 아니오 | `0`·`1` | `0` | 툴이 끝날 때마다 Houdini 상태바에 무엇을 했는지 띄운다 |
| `ENABLE_HOUDINI_MCP_LOG` | 아니오 | `0`·`1` | `1` (패키지 JSON. 변수가 없으면 끔) | 툴 호출 로그(JSONL). 끄면 `report_issue` 보고도 남지 않는다 |
| `HOUDINI_MCP_LOG_DIR` | 아니오 (셸 권장) | 디렉토리 경로 | `$HOUDINI_USER_PREF_DIR/log` | 로그 위치 |
| `HOUDINI_MCP_LOG_LEVEL` | 아니오 | `DEBUG`·`INFO`·`WARNING`·`ERROR` | `INFO` | 로그 수준. 모르는 값이면 `INFO` |
| `HOUDINI_MCP_LOG_CONSOLE` | 아니오 (셸 권장) | `0`·`1` | `0` | Houdini 콘솔에도 로그를 낸다(툴을 부를 때마다 콘솔 창이 뜬다) |
| `HOUDINI_MCP_LOG_VALUES` | 아니오 | `0`·`1` | `0` | 인자 값도 앞 200자까지 남긴다(씬 경로·코드가 로그에 남는다) |
| `FFMPEG_BIN_PATH` | 영상 툴을 쓸 때 | ffmpeg·ffprobe 가 든 디렉토리 | 없음 | `make_video` / `compare_videos` 가 쓴다 |

예 - 리뷰용 읽기 전용 세션에서 sop 팩을 미리 올리고 `run_python` 을 막는다:

```json
"env": [
    {"HOUDINI_MCP_READ_ONLY": "1"},
    {"HOUDINI_MCP_PRELOAD": "sop"},
    {"HOUDINI_MCP_DISABLE_TOOLS": "run_python"}
]
```

## 스킬

팩마다 툴을 언제·어떻게 쓰는지 알려 주는 스킬을 서버가 MCP Skills 확장(`io.modelcontextprotocol/skills`)으로
제공한다. 서버에 연결하면 되고 따로 설치할 것은 없다. 팩별 목록은 각 팩의 README 에 있다.

- Claude Code 는 2.1.331 이상에서 `<서버 이름>:<스킬>` 로 보인다(`.mcp.json` 의 서버 이름이 `houdini` 면
  `houdini:render-and-verify`). `claude -p`·Agent SDK·클라우드 세션에서는 지원하지 않고, Team·Enterprise 는
  조직이 켜야 한다.
- 지원하지 않는 클라이언트는 `get_entries` 나 `load_package` 결과의 `skills` URI 를 리소스로 읽는다.
- 올리지 않은 팩의 스킬도 보인다(스킬이 어느 팩을 올릴지 알려 준다). `HOUDINI_MCP_DISABLE_PACKAGES` 로 막은
  팩의 스킬은 보이지 않는다.

## Claude Code 플러그인

서브에이전트는 별도 마켓플레이스 저장소
[houdini_mcp_marketplace](https://github.com/JuyeongYi/houdini_mcp_marketplace) 에 있다. 공통
플러그인 `houdini-mcp` 가 MCP 서버 연결도 맡는다.

```text
/plugin marketplace add JuyeongYi/houdini_mcp_marketplace
/plugin install houdini-mcp@houdini-mcp
```

프로젝트 `.mcp.json` 에도 같은 서버가 있으면 툴과 스킬이 두 번 보이므로 한쪽만 쓴다.

## 툴 팩

| 팩 | 담는 것 | 툴 목록 |
|---|---|---|
| `houdini_mcp` | 서버·레지스트리·패키지 엔트리와 그것을 다루는 코어 툴(get_entries, load_package ...) | [README](houdini_mcp/README.md) |
| `houdini_mcp_base` | 컨텍스트를 가리지 않는 조회·편집·파라미터·지오메트리·뷰포트·캐시·씬 | [README](houdini_mcp_base/README.md) |
| `houdini_mcp_sop` | SOP 모델링·어트리뷰트·그룹·UV | [README](houdini_mcp_sop/README.md) |
| `houdini_mcp_lop` | USD 스테이지·레이어·컴포지션·라이트 | [README](houdini_mcp_lop/README.md) |
| `houdini_mcp_mat` | 머티리얼 생성·할당·텍스처·색공간 | [README](houdini_mcp_mat/README.md) |
| `houdini_mcp_hda` | HDA 생성·인터페이스·섹션·버전 관리 | [README](houdini_mcp_hda/README.md) |
| `houdini_mcp_rig` | KineFX 스켈레톤·스킨·APEX 그래프 | [README](houdini_mcp_rig/README.md) |
| `houdini_mcp_dop` | DOP 네트워크 구성·실행·캐시·검사 | [README](houdini_mcp_dop/README.md) |
| `houdini_mcp_dop_rbd` | RBD 조각·시뮬 진단 | [README](houdini_mcp_dop_rbd/README.md) |
| `houdini_mcp_chop` | CHOP 채널·필터·오디오·베이크 | [README](houdini_mcp_chop/README.md) |
| `houdini_mcp_render` | 렌더 설정·검사·실행·결과 이미지 | [README](houdini_mcp_render/README.md) |
| `houdini_mcp_io` | 내보내기(USD·Alembic·FBX)·가져오기 | [README](houdini_mcp_io/README.md) |
| `houdini_mcp_vex` | VEXpression 컴파일 검증·wrangle | [README](houdini_mcp_vex/README.md) |
| `houdini_mcp_cop` | COP(Copernicus) 이미지 확인 | [README](houdini_mcp_cop/README.md) |
| `houdini_mcp_top` | TOP(PDG) 네트워크 실행·작업 항목 검사 | [README](houdini_mcp_top/README.md) |
| `houdini_mcp_groom` | 헤어·그룸 검사 — 스트랜드 통계, 그룸 체인 배선, 카드 적합도 | [README](houdini_mcp_groom/README.md) |
| `houdini_mcp_jev_judge` | 수치로 못 가르는 것을 TypeSafe 에 물어 판정 (외부 API) | [README](houdini_mcp_jev_judge/README.md) |
| `houdini_mcp_example` | 새 팩을 만드는 최소 예시 | [README](houdini_mcp_example/README.md) |

각 팩 README 는 `scripts/gen_pack_readmes.py` 가 코드에서 만든다. 툴 이름·설명·인자는
거기서 본다.

## 구조

서버 패키지 `houdini_mcp` 는 MCP 서버와 툴 레지스트리만 갖고 툴은 없다. 툴 팩은 저마다 Houdini
패키지로, 기동 때 `pythonrc.py` 에서 레지스트리에 툴을 등록하고, 서버는 UI 가 뜬 뒤 등록된 툴을
그대로 내보낸다. 팩 하나가 깨져도 그 팩의 툴만 빠진다. 코드와 툴 작성 규칙은 `CLAUDE.md` 에 있다.

## 개발

| 할 일 | 명령 |
|---|---|
| 개발용 Houdini 실행 | `.\scripts\run-houdini.ps1` (`-Port`, `-IsolatePrefs`, `-NoTools`, `-ConsoleLog`) |
| 테스트 (hython 서브프로세스) | `python -m pytest tests -q` |
| 린트 | `ruff check .` |
| 팩 README 생성 | `python scripts/gen_pack_readmes.py` |
| 팩 README·번역이 최신인지 | `python scripts/gen_pack_readmes.py --check` |

새 툴 팩은 `houdini_mcp_example` 과 그 패키지 JSON 을 복사해 이름을 `houdini_mcp_<도메인>` 으로
바꾸고(JSON 파일명·디렉토리·파이썬 패키지), 모듈에 `@tool` 함수를 쓴 뒤 `TOOL_MODULES` 에 모듈
이름을 적는다. 그다음 팩 README 를 생성하고 GUI Houdini 에서 MCP 로 불러 확인한다.

뷰포트·렌더처럼 UI 가 필요한 툴은 hython 에서 검증할 수 없다. 툴을 고친 뒤에는 GUI Houdini 에
핫 리로드해 MCP 로 불러 확인한다.
