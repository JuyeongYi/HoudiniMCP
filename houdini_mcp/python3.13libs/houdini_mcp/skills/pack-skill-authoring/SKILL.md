---
name: pack-skill-authoring
description: "For developers of the HoudiniMCP repository, not for scene work: write, extend or port a skill that a pack serves over MCP (SKILL.md inside the pack's Python package) - placement and extend-vs-new, the description that makes the model pick it, the body layout, measuring every Houdini fact in a live session, citing general CG knowledge, and the checks. Use when adding or revising a pack skill, or porting one from another DCC such as the Blender agent skills."
compatibility: "Needs a checkout of the HoudiniMCP repository and a GUI Houdini 22+ session running the HoudiniMCP server."
---

# Writing a pack skill

A pack skill tells the model when and how to use a pack's tools. The server serves it to every client over the MCP
Skills extension, so a wrong fact reaches every session: measure before you write. The rules every skill must follow
are in CLAUDE.md (the skills section); this skill is about how to write a good one.

## 1. Place it

| Situation | Do |
|---|---|
| An existing skill's description already covers the words of the request | extend that skill |
| A sub-topic only some tasks need (one solver, one engine, one format) | a supporting file beside SKILL.md, linked with when to read it (`dop-simulation-setup/vellum-cloth.md`) |
| A request with different trigger words and a different procedure | a new skill |

- The pack is the one whose tools do the work - the same context boundary as for tools. A skill may name another
  pack's tool together with its key: "use `merge_sops` (sop package)".
- Read every existing `description:` line first (`houdini_mcp*/python3.13libs/*/skills/*/SKILL.md`). One concept, one
  skill; names are unique across packs.
- Location: `<pack>/python3.13libs/<pack>/skills/<name>/SKILL.md`; the core's skills are under
  `houdini_mcp/python3.13libs/houdini_mcp/skills/`. Never at the pack root - Houdini would scan it through HOUDINI_PATH.
- If the core skill (`houdini-mcp-workflow`) routes tasks to skills, add the new skill there as well.

## 2. Frontmatter

Only `name`, `description`, `license` and `compatibility`, one per line, as `key: "double-quoted string"` (`name` may
be bare). `houdini_mcp/skills.py` refuses anything else - `metadata`, `allowed-tools`, `when_to_use`, folded or
multi-line values - because the client compares the frontmatter with its own YAML parse of the file.

- `name`: lowercase words joined by hyphens, equal to the directory name, a domain noun (`terrain-heightfields`), not
  a tool name.
- `compatibility`: `"Needs a GUI Houdini 22+ session running the HoudiniMCP server. Uses the <key> package (load_package)."`

## 3. Description: the trigger

Until it loads a skill, the model sees only names and descriptions. The description decides whether the skill is used.

Shape: `<what> with the <key> package tools - <concrete sub-topics, comma separated>. Use when <requests and symptoms>.`

- Use the words a user types as well as Houdini's: "bevel", "LOD", "black frames", "pieces fall apart at frame one"
  next to `polybevel` or heightfield.
- Name the symptoms that should bring the skill in, not only the happy path.
- About 400 characters; the limit is 1024.
- Trigger check: write three to five prompts the skill must win and one that belongs to a neighbouring skill. Each
  wanted prompt should share more of its key words with this description than with any neighbour's. Reword until it
  does.

## 4. Body

Keep SKILL.md under about 2,500 tokens (characters / 4) and about 100 lines. Move the rest into supporting files that
SKILL.md links, saying when to read each one. These shapes work:

- `# Title`. For a pack other than core and base, the load note follows, as the existing skills write it (the test
  looks for the `load_package("<key>")` text):

  ```markdown
  > These tools are in the `<key>` package, which is not loaded by default. If they are not in your tool list, call `load_package("<key>")` first (`get_entries` shows every package).
  ```

- **Pick the approach first**: a table of approaches, when each fits and what it produces, before any procedure.
- **Procedure**: numbered steps, each one a tool call or a node recipe. Say what to read in the result before the next
  step.
- **Rules**: one bullet each, bold lead, the reason, numbers with units.
- **Finding → cause → fix** table, for skills that diagnose.
- **Gotchas**: traps of this Houdini version, above all the ones model memory gets wrong - old node versions,
  Mantra-era parameters, legacy COPs, pre-KineFX rigs, SOP-level solvers where the tools need a dopnet.
- **Verify before done**: numbers, not adjectives (counts from `geometry_stats`, a report tool's verdict), then look
  (`viewport_snapshot`, the visual-review skill).

Leave out:

- Argument lists and defaults (the pack README is generated from the docstrings), and anything a tool result already
  says (its next steps, hints, error messages).
- What the tools already enforce (node comments, English strings in the scene, undo grouping).
- Python that computes heavy data or writes files: that is the tools', VEX's and the ROPs' job.
- MCP prefixes: tool names are bare (`make_video`).

## 5. Facts

| Kind | Rule |
|---|---|
| Houdini behaviour: node type names with their version (`polybevel::3.0`), parameter names, menu tokens, defaults, output indices, what a node does | measure it in a live GUI Houdini through the MCP tools before writing it |
| General CG knowledge: PBR value ranges, engine budgets, texel density, naming conventions | allowed with a source linked inline (engine documentation, a standard, a paper) |
| Tool behaviour | what the tool's docstring or result says - read it with `describe_tool`, don't restate it |

Measure in a scratch network and remove it afterwards:

1. `scene_info`: note the Houdini build. The commit message says what was measured on which build.
2. `list_node_types` with a `query` → `node_type_info` with `detailed=True`: the exact type name, parameters, menu
   tokens and inputs.
3. `create_network` with `dry_run=True` validates a recipe without touching the scene. Then build it in a scratch
   network and cook it.
4. Read the result: `node_errors`, `geometry_stats`, `list_attributes`, and `measure_geometry` for anything that is not
   stored as an attribute. Look with `viewport_snapshot`.
5. Delete the scratch network (`delete_node`), or `undo` your steps.

Documentation and web search propose candidates; Houdini decides. Leave out of the skill whatever you could not
measure or source. If a task needs the same long node recipe every time, that is a tool candidate: tell the user
instead of growing the skill.

## 6. Check

- `python -m pytest tests/core/test_skills.py -q`: the frontmatter equals a YAML parse, names are unique,
  `load_package("<key>")` is stated, links resolve, and every backticked snake_case name is a tool, an argument or a
  pack key. A node type or example node name with an underscore that is not a tool goes into `NOT_TOOLS` in that file.
  Keep that list short: prefer example names without underscores.
- `python scripts/gen_pack_readmes.py` regenerates the Skills section of the pack README. Commit it with the skill;
  `--check` fails when it is stale.
- Live: the server reads skills from disk on every request. List them again (a client may cache a listing for about a
  minute) and read `skill://<key>/<name>/SKILL.md`.
- Try it: start a fresh session with a realistic prompt. Does the model pick the skill, load the package and follow the
  procedure? Where it does not, fix the description or the steps.

Porting a skill written for another DCC: read [porting.md](porting.md).
