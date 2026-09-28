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

## Claude Code plugins

Skills and subagents that teach when and how to use each pack's tools live in a separate marketplace
repository, [houdini_mcp_marketplace](https://github.com/JuyeongYi/houdini_mcp_marketplace). The common
`houdini-mcp` plugin also provides the MCP server connection.

```text
/plugin marketplace add JuyeongYi/houdini_mcp_marketplace
/plugin install houdini-mcp@houdini-mcp
```

If a project `.mcp.json` also connects the same server, the tools appear twice; use only one.

## Tool packs

| Pack | Contents | Tool list |
|---|---|---|
| `houdini_mcp` | server and registry (no tools) | - |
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
