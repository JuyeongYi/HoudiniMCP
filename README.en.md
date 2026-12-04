# Houdini MCP

한국어: [README.md](README.md)

An [MCP](https://modelcontextprotocol.io) server that runs **inside** SideFX Houdini, plus a set
of domain tool packs that supply its tools. An MCP client such as Claude Code attaches to a running
Houdini session to inspect the scene, build nodes, work with simulations, renders and textures, and
check the results as images.

- **Server inside the Houdini process** — streamable-http at `http://127.0.0.1:22926/mcp`. There is
  no separate server to run.
- **Domain tool packs** — SOP, DOP, LOP, materials, rendering, HDAs, rigging, CHOP, VEX, COP and
  more. Install only the packs you need.
- **Main-thread safe** — tools that touch `hou` run on Houdini's main thread automatically.
- **One undo step** — each scene-changing tool call is grouped into a single undo step.
- **Actionable errors** — a tool's error message reaches the model unchanged and says what to do next.
- **Visual checks** — viewport captures, frame sequences and COP image previews come back as images.

## Requirements

| Item | Version |
|---|---|
| Houdini | 22.0 or later (GUI session) |
| Python | 3.13 as shipped with Houdini |
| MCP Python SDK | `mcp>=2.2,<3` (installed into Houdini's Python) |
| ffmpeg (optional) | Needed only by the video tools. Set `FFMPEG_BIN_PATH` to the bin directory containing ffmpeg and ffprobe. A build with drawtext and libx264 is recommended |
| TypeSafe (optional) | Needed only by the judgement pack. `hython -m pip install typesafe-sdk`, then declare `ENABLE_TYPESAFE_API=1` and `TYPESAFE_API_KEY` in a package JSON (see `packages/houdini_mcp_jev_judge.json.example`) |

Development and verification were done on Houdini 22.0.368 / Windows 11. The code is written to
support Windows, Linux and macOS.

## Installation

1. Get the repository.

   ```bash
   git clone <this repository> HoudiniMCP
   ```

2. Install the MCP SDK into **Houdini's Python** (not the system Python).

   ```bash
   # Windows
   "%HFS%\bin\hython.exe" -m pip install -r requirements.txt
   # Linux / macOS
   "$HFS/bin/hython" -m pip install -r requirements.txt
   ```

3. **Add** the repository's `packages/` to Houdini's package directories. Prepend it rather than
   overwrite the variable, or other plugin packages disappear. Each pack JSON looks for its pack
   directory one level above its own location (`$HOUDINI_PACKAGE_PATH`), so do not copy the JSON
   files elsewhere.

   ```bash
   # Windows (PowerShell) — the development launch script sets this for you
   .\scripts\run-houdini.ps1
   # Linux / macOS
   HOUDINI_PACKAGE_DIR="/path/to/HoudiniMCP/packages${HOUDINI_PACKAGE_DIR:+:$HOUDINI_PACKAGE_DIR}" houdini
   ```

   To leave a pack out, delete its `houdini_mcp_<domain>.json` from `packages/`.
   `houdini_mcp.json` (the server) is required.

4. The server starts once the Houdini UI is up. Logs go to
   `$HOUDINI_USER_PREF_DIR/log/houdini_mcp.jsonl` (`ENABLE_HOUDINI_MCP_LOG`, set by the server
   package JSON). `python scripts/tool_stats.py` reports calls, failures, schema rejections and
   never-called tools per pack.

## Connecting an MCP client

Claude Code:

```bash
claude mcp add --transport http houdini http://127.0.0.1:22926/mcp
```

Or in a project's `.mcp.json`:

```json
{
  "mcpServers": {
    "houdini": { "type": "http", "url": "http://127.0.0.1:22926/mcp" }
  }
}
```

When running two Houdini instances, give the second one a different port (`HOUDINI_MCP_PORT`, or
`scripts/run-houdini.ps1 -Port 22927`). On the same port only the first instance opens a server.

The server **only accepts requests from this computer**. It listens on `127.0.0.1` only (there is no
setting to change that) and refuses requests from other addresses and with a foreign Host or Origin
(requests sent through a browser). There is no token - other user accounts on the same PC are not kept
out, so do not run it on a shared PC. To use it from another PC, connect through an SSH tunnel
(`ssh -L 22926:127.0.0.1:22926 <the PC running Houdini>`).

## Environment variables

Set values in the Houdini package JSON (`env` in `packages/houdini_mcp.json`). Variables that have a default
are already listed there with it; edit them in place. A value in the package JSON overrides a variable of the
same name set in the shell, and an empty string ("") removes the variable, so two groups are left out on
purpose - add an entry when you need one:

- Variables marked "shell recommended" (`HOUDINI_MCP_PORT`, `HOUDINI_MCP_PRELOAD`, `HOUDINI_MCP_MAX_PACKAGES`,
  `HOUDINI_MCP_LOG_DIR`, `HOUDINI_MCP_LOG_CONSOLE`): they change with each launch or Houdini instance (the
  port of a second Houdini, the packages to preload for a task), so set them in the shell.
  `scripts/run-houdini.ps1` passes them through `-Port`, `-Packs` and friends; in the JSON they would
  override the shell value and those options would stop working.
- Variables whose default is "unset": an empty value would remove the variable.

On/off variables take only `0` (off) and `1` (on). Any other value is read as the default, and the server
warns about it when it starts.

| Variable | Required | Valid values | Default | Description |
|---|---|---|---|---|
| `HOUDINI_MCP` | yes (set by the package JSON) | directory path | `$HOUDINI_PACKAGE_PATH/../houdini_mcp` | Server package location, used by `hpath` - leave it as is |
| `CRYPTOGRAPHY_OPENSSL_NO_LEGACY` | yes (set by the package JSON) | `1` | `1` | Keeps `cryptography` in Houdini's Python from failing on the OpenSSL legacy provider - leave it as is |
| `AUTO_ENABLE_HOUDINI_MCP` | no | `0`, `1` | `1` | Start the server when Houdini starts. When off, start it from the "Houdini MCP" shelf |
| `HOUDINI_MCP_PORT` | no (shell recommended) | integer 1-65535 | `22926` | Server port; give each Houdini instance its own. A non-integer falls back to the default |
| `HOUDINI_MCP_PATH` | no | URL path starting with `/` | `/mcp` | MCP endpoint path |
| `HOUDINI_MCP_MAX_PACKAGES` | no (shell recommended) | integer >= 0 | `3` | Packages that can be loaded at once (base excluded). `0` means base only |
| `HOUDINI_MCP_PRELOAD` | no (shell recommended) | comma-separated globs, matched case-sensitively against the full name and the key | unset | Packages loaded at start, in name order within the limit. E.g. `sop,dop*` |
| `HOUDINI_MCP_DISABLE_PACKAGES` | no | same as `HOUDINI_MCP_PRELOAD` | unset | Packages that cannot be loaded. Wins over preload; base is never disabled |
| `HOUDINI_MCP_DISABLE_TOOLS` | no | comma-separated globs of tool names | unset | Tools not exposed, e.g. `run_python,*_hda*`. Core tools are never disabled |
| `HOUDINI_MCP_READ_ONLY` | no | `0`, `1` | `0` | Hides tools that change the scene, write files, processes or session state, or run code |
| `HOUDINI_MCP_ALLOW_CODE` | no | `0`, `1` | `1` | Turning it off closes every way to run code: `run_python` and the HDA script section tool are not loaded, and script or command-line parameters (Python SOP `python`, ROP pre/post scripts, Unix SOP `cmd` ...), values with backticks, Python expressions, HScript runners such as `system()` / `run()` and HDA parameter callbacks are refused |
| `HOUDINI_MCP_MAIN_THREAD_TIMEOUT` | no | number > 0 (seconds) | `120` | How long a tool waits for Houdini's main thread. Keep it below the client's tool timeout |
| `HOUDINI_MCP_EXTRA_INSTRUCTIONS` | no | path of a UTF-8 text file | unset | Appended to the server instructions (studio rules, cache paths ...). Up to 8000 characters |
| `HOUDINI_MCP_JOB_DIR` | no | directory path | temp dir/`houdini_mcp_jobs` | Where background job files go |
| `HOUDINI_MCP_SHOW_ACTIVITY` | no | `0`, `1` | `0` | Shows each finished tool call in Houdini's status bar |
| `ENABLE_HOUDINI_MCP_LOG` | no | `0`, `1` | `1` (package JSON; off when unset) | Tool call log (JSONL). When off, `report_issue` reports are not stored either |
| `HOUDINI_MCP_LOG_DIR` | no (shell recommended) | directory path | `$HOUDINI_USER_PREF_DIR/log` | Log location |
| `HOUDINI_MCP_LOG_LEVEL` | no | `DEBUG`, `INFO`, `WARNING`, `ERROR` | `INFO` | Log level. Unknown values mean `INFO` |
| `HOUDINI_MCP_LOG_CONSOLE` | no (shell recommended) | `0`, `1` | `0` | Also log to Houdini's console (a console window pops up on every tool call) |
| `HOUDINI_MCP_LOG_VALUES` | no | `0`, `1` | `0` | Also logs argument values, first 200 characters (scene paths and code end up in the log) |
| `FFMPEG_BIN_PATH` | for the video tools | directory with ffmpeg and ffprobe | unset | Used by `make_video` / `compare_videos` |

Example - a read-only review session that preloads the sop package and hides `run_python`:

```json
"env": [
    {"HOUDINI_MCP_READ_ONLY": "1"},
    {"HOUDINI_MCP_PRELOAD": "sop"},
    {"HOUDINI_MCP_DISABLE_TOOLS": "run_python"}
]
```

## Skills

The server provides skills that teach when and how to use each pack's tools, through the MCP Skills extension
(`io.modelcontextprotocol/skills`). Connecting to the server is enough; there is nothing to install. Each
pack's README lists its skills.

- Claude Code 2.1.331 or later shows them as `<server name>:<skill>` (`houdini:render-and-verify` when the
  server is named `houdini` in `.mcp.json`). `claude -p`, the Agent SDK and cloud sessions do not support
  them, and on Team and Enterprise the organization has to turn them on.
- Other clients can read the `skills` URIs in the `get_entries` and `load_package` results as resources.
- Skills of packages that are not loaded are visible too (a skill says which package to load). Skills of
  packages disabled with `HOUDINI_MCP_DISABLE_PACKAGES` are not.

## Claude Code plugins

Subagents live in a separate marketplace repository,
[houdini_mcp_marketplace](https://github.com/JuyeongYi/houdini_mcp_marketplace). The common
`houdini-mcp` plugin also provides the MCP server connection.

```text
/plugin marketplace add JuyeongYi/houdini_mcp_marketplace
/plugin install houdini-mcp@houdini-mcp
```

If a project `.mcp.json` also connects the same server, the tools and skills appear twice; use only one.

## Tool packs

| Pack | Contents | Tool list |
|---|---|---|
| `houdini_mcp` | server, registry, package entries and the core tools that manage them (get_entries, load_package ...) | [README](houdini_mcp/README.md) |
| `houdini_mcp_base` | context-independent inspection, editing, parameters, geometry, viewport, caches, scene | [README](houdini_mcp_base/README.en.md) |
| `houdini_mcp_sop` | SOP modelling, attributes, groups, UVs | [README](houdini_mcp_sop/README.en.md) |
| `houdini_mcp_lop` | USD stage, layers, composition, lights | [README](houdini_mcp_lop/README.en.md) |
| `houdini_mcp_mat` | material creation, assignment, textures, colour spaces | [README](houdini_mcp_mat/README.en.md) |
| `houdini_mcp_hda` | HDA creation, interface, sections, version control | [README](houdini_mcp_hda/README.en.md) |
| `houdini_mcp_rig` | KineFX skeletons, skinning, APEX graphs | [README](houdini_mcp_rig/README.en.md) |
| `houdini_mcp_dop` | DOP network setup, running, caching, checks | [README](houdini_mcp_dop/README.en.md) |
| `houdini_mcp_dop_rbd` | RBD piece and simulation diagnostics | [README](houdini_mcp_dop_rbd/README.en.md) |
| `houdini_mcp_chop` | CHOP channels, filters, audio, baking | [README](houdini_mcp_chop/README.en.md) |
| `houdini_mcp_render` | render settings, checks, running, result images | [README](houdini_mcp_render/README.en.md) |
| `houdini_mcp_io` | export (USD, Alembic, FBX) and import | [README](houdini_mcp_io/README.en.md) |
| `houdini_mcp_vex` | VEXpression compile validation, wrangles | [README](houdini_mcp_vex/README.en.md) |
| `houdini_mcp_cop` | checking COP (Copernicus) images | [README](houdini_mcp_cop/README.en.md) |
| `houdini_mcp_top` | running TOP (PDG) networks, inspecting work items | [README](houdini_mcp_top/README.en.md) |
| `houdini_mcp_groom` | hair and groom checks: strand statistics, groom chain wiring, card fit | [README](houdini_mcp_groom/README.en.md) |
| `houdini_mcp_jev_judge` | asks TypeSafe what numbers cannot settle (external API) | [README](houdini_mcp_jev_judge/README.en.md) |
| `houdini_mcp_example` | minimal example for writing a new pack | [README](houdini_mcp_example/README.en.md) |

Each pack README is generated from the code by `scripts/gen_pack_readmes.py`; the English versions
use an English translation catalog that is kept locally, outside the repository. Tool names,
descriptions and arguments are listed there.

## Structure

The server package `houdini_mcp` holds only the MCP server and the tool registry; it has no tools.
Each tool pack is its own Houdini package that registers its tools from `pythonrc.py` at startup,
and the server exposes whatever was registered once the UI is up. A broken pack only loses its own
tools. Code and tool writing rules are in `CLAUDE.md` (Korean).

## Development

| Task | Command |
|---|---|
| Launch Houdini for development | `.\scripts\run-houdini.ps1` (`-Port`, `-IsolatePrefs`, `-NoTools`, `-ConsoleLog`) |
| Tests (hython subprocesses) | `python -m pytest tests -q` |
| Lint | `ruff check .` |
| Generate pack READMEs | `python scripts/gen_pack_readmes.py` |
| Check pack READMEs and translations are current | `python scripts/gen_pack_readmes.py --check` |

Start a new tool pack by copying `houdini_mcp_example` and its package JSON and renaming them to
`houdini_mcp_<domain>` (JSON file name, directory, Python package), then write `@tool` functions in a
module and list the module in `TOOL_MODULES`. Generate the pack README and check the tools over MCP
in GUI Houdini.

Tools that need the UI, such as viewport and render tools, cannot be verified in hython. After
changing a tool, hot-reload it into GUI Houdini and call it over MCP.
