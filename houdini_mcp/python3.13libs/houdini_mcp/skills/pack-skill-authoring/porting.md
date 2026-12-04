# Porting a skill from another DCC

Read this with SKILL.md when the source is a skill written for another application, such as the Blender agent skills
([EL4CTEO/blender-skills](https://github.com/EL4CTEO/blender-skills)) this project ports.

## What those skills do well - keep it

- **A hub and specialists.** One short core skill routes tasks with a task → skill table. Each specialist opens by
  pointing at the hub (how to execute) and at the QA gate. Here the hub is the core workflow skill, and the review
  skills are the gates.
- **The same few shapes.** A decision table ("pick the workflow first"), a numbered procedure, rules with numbers and
  units, and a gotchas list of version traps. Each skill is 47-88 lines; the repo's budget is about 2,500 tokens per
  SKILL.md. Longer material lives in `references/`, which is loaded only on a stated condition ("load it when code
  fails with AttributeError").
- **Keyword-dense descriptions**: domain and version, a comma list of sub-topics, then "Use when/for ...". A heuristic
  trigger check guards edits to them: 37 prompts are scored against every description by IDF-weighted word overlap, and
  the wanted skill must rank in the top 2.
- **A mandatory review gate**: numbers first (triangle counts, z-fighting, floating parts, normals, UVs, weights,
  texture colour spaces), then a look from several angles. A task is "done" only after both. The tests check the gate
  in both directions: what it must flag, and what it must not (touching parts are not "floating").
- **Version awareness**: a section on API changes that break old tutorials and model memory.
- **Production knowledge as numbers**: cylinder segments by on-screen size, bevel width as a percentage of the part,
  texel density baselines.

## What does not carry over

- **Scripts.** Their computation lives in bundled bpy scripts with one contract (`run(**kw) -> dict`, one JSON line
  on the command line), and the skill tells the agent to run scripts, not read them. Here the MCP tools play that role.
  Use the tool that exists (TOOLS.md); where none does, write a node recipe, and report a recipe that keeps coming back
  as a tool candidate. Do not ship scripts in a skill.
- **Script tests.** Their scripts are tested in a real Blender: a fresh scene per test, procedural fixtures instead of
  binary files, and a CI matrix of two Blender versions. Here the tools carry their own tests, and the skill's Houdini
  facts are measured live (SKILL.md, section 5).
- **Unsourced numbers.** Their numbers mostly carry no source: the 28 skills hold one link between them. Here a
  general CG number needs a source, or it stays out.
- **DCC mechanics**: operator contexts, edit mode, add-on registration, modifier stacks, the application's own names.
  Port the work, not the API.

## Procedure

1. List the work the source skill covers, section by section.
2. For each item, find the Houdini-native way: the pack, the existing tools (TOOLS.md), the node types. Documentation
   and search propose; `list_node_types` and `node_type_info` confirm.
3. Decide between extending a skill, a supporting file and a new skill, and pick the pack (SKILL.md, section 1).
4. Write it in Houdini terms. Keep the source's structure where it fits: decision table, finding → fix, gotchas.
5. Measure every Houdini fact and cite every general number. Drop whatever you can do neither for.
6. Run the checks, then try the skill on the same prompts the source skill targets.
