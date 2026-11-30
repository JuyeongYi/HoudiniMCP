"""Build README.md for each tool pack and the root TOOLS.md from the code.

Tool docstrings are in English (CLAUDE.md "text the model reads is in English") - the README carries them
as is. There is no translation catalog. The pack overview is the first paragraph of the __init__.py docstring (the same as the entry description).

The tool list is read with ast without importing. Runs with the system python, without Houdini or the MCP SDK.
The full body the model receives is not put in the README - only the summary and argument descriptions are.

    python scripts/gen_pack_readmes.py          # write README.md and TOOLS.md
    python scripts/gen_pack_readmes.py --check  # fail if out of sync or tool names collide
"""

from __future__ import annotations

import argparse
import ast
import importlib.util
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SERVER_PACKAGE = "houdini_mcp"
PACKAGES_DIR = REPO / "packages"
"""Translation catalog directory. docs/ is local only, so it may be absent. Change it with --i18n-dir."""
OPTIONAL_SUFFIX = ".json.example"
CATALOG_PATH = REPO / "TOOLS.md"
CORE_PACKS = ("houdini_mcp_base",)
"""Packs placed first in the catalog. The other default packs follow in name order, then optional packs in name order."""
RETURNS_HEADERS = ("Returns:", "Return:", "Yields:")


def _load_core_module(name: str):
    """Read one of the server's standard-library-only modules by path. Does not import the whole houdini_mcp package."""
    libs = sorted((REPO / SERVER_PACKAGE).glob("python3.*libs"))
    if not libs:
        raise SystemExit(f"{SERVER_PACKAGE}: no python3.*libs directory.")
    path = libs[-1] / SERVER_PACKAGE / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"houdini_mcp_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclass looks up sys.modules[cls.__module__] when resolving string annotations.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


docstrings = _load_core_module("docstrings")
skills = _load_core_module("skills")


@dataclass
class ToolArg:
    name: str
    annotation: str
    default: str | None
    doc: str = ""
    expanded: str = ""
    """The type with the module's Literal alias (`Owner = Literal[...]`) spelled out. Used by TOOLS.md."""


@dataclass
class ToolInfo:
    name: str
    summary: str
    args: list[ToolArg]
    undoable: bool
    returns: str = ""
    """The docstring Returns: section body as one line. Empty string if there is no section."""

    def source(self) -> str:
        """The whole source text subject to translation. The hash shows whether a translation is stale."""
        parts = [self.summary] + [f"{a.name}: {a.doc}" for a in self.args]
        return "\n".join(parts)


@dataclass
class ModuleInfo:
    name: str
    summary: str
    tools: list[ToolInfo] = field(default_factory=list)


@dataclass
class PackInfo:
    name: str
    requires: list[str]
    doc: str
    modules: list[ModuleInfo]
    json_name: str = ""
    """File names inside packages/. Optional packs end with `.json.example`."""

    skills: list = field(default_factory=list)
    """The skills the server serves for this pack (houdini_mcp/skills.py Skill)."""

    @property
    def tool_count(self) -> int:
        return sum(len(m.tools) for m in self.modules)

    @property
    def optional(self) -> bool:
        """Whether it is an optional pack kept as `.json.example` (not loaded by default)."""
        return self.json_name.endswith(OPTIONAL_SUFFIX)


# --------------------------------------------------------------------------
# Reading code
# --------------------------------------------------------------------------


def _decorator_names(node: ast.FunctionDef) -> list[str]:
    names = []
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        names.append(getattr(target, "id", None) or getattr(target, "attr", None) or "")
    return names


def _tool_name(node: ast.FunctionDef) -> str:
    """If there is a name changed with @tool("name") or @tool(name="name"), use it."""
    for dec in node.decorator_list:
        if not isinstance(dec, ast.Call):
            continue
        target = dec.func
        if (getattr(target, "id", None) or getattr(target, "attr", None)) != "tool":
            continue
        if dec.args and isinstance(dec.args[0], ast.Constant) and isinstance(dec.args[0].value, str):
            return dec.args[0].value
        for kw in dec.keywords:
            if kw.arg == "name" and isinstance(kw.value, ast.Constant) and isinstance(kw.value.value, str):
                return kw.value.value
    return node.name


def _arg_docs(doc: str) -> dict[str, str]:
    """Extract per-argument descriptions from a Google-style Args: section. The same parser as the server."""
    return docstrings.parse_args(doc)


def _returns(doc: str) -> str:
    """Join the Google-style Returns: section body into one line. The head must be a whole line with indentation 0."""
    lines = doc.splitlines()
    for start, line in enumerate(lines):
        if line.strip() in RETURNS_HEADERS and line == line.lstrip():
            body = []
            for current in lines[start + 1 :]:
                if current.strip() and current[0] not in " \t":
                    break
                if current.strip():
                    body.append(current.strip())
            return " ".join(body)
    return ""


def _literal_aliases(tree: ast.Module) -> dict[str, ast.expr]:
    """Module top-level `Name = Literal[...]` (or `Name: TypeAlias = ...`) aliases."""
    aliases: dict[str, ast.expr] = {}
    for node in tree.body:
        if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
            name, value = node.targets[0].id, node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name) and node.value is not None:
            name, value = node.target.id, node.value
        else:
            continue
        if "Literal[" in ast.unparse(value):
            aliases[name] = value
    return aliases


class _ExpandAliases(ast.NodeTransformer):
    def __init__(self, aliases: dict[str, ast.expr]) -> None:
        self.aliases = aliases

    def visit_Name(self, node: ast.Name) -> ast.expr:
        return self.aliases.get(node.id, node)


def _expand(annotation: ast.expr | None, aliases: dict[str, ast.expr]) -> str:
    """Spell out the annotation's Literal aliases. The README uses the original tree, so a copy is modified."""
    if annotation is None:
        return ""
    copied = ast.parse(ast.unparse(annotation), mode="eval").body
    return ast.unparse(_ExpandAliases(aliases).visit(copied))


def _tools_in(tree: ast.Module) -> list[ToolInfo]:
    tools = []
    aliases = _literal_aliases(tree)
    for node in tree.body:
        if not isinstance(node, ast.FunctionDef):
            continue
        decorators = _decorator_names(node)
        if "tool" not in decorators:
            continue
        doc = ast.get_docstring(node) or ""
        arg_docs = _arg_docs(doc)
        positional = node.args.posonlyargs + node.args.args
        defaults = [None] * (len(positional) - len(node.args.defaults)) + list(node.args.defaults)
        pairs = list(zip(positional, defaults)) + list(zip(node.args.kwonlyargs, node.args.kw_defaults))
        args = [
            ToolArg(
                name=arg.arg,
                annotation=ast.unparse(arg.annotation) if arg.annotation else "",
                default=ast.unparse(default) if default is not None else None,
                doc=arg_docs.get(arg.arg, ""),
                expanded=_expand(arg.annotation, aliases),
            )
            for arg, default in pairs
        ]
        summary = docstrings.summary(doc)
        tools.append(ToolInfo(_tool_name(node), summary, args, "undoable" in decorators, _returns(doc)))
    return tools


def _pack_skills(package_dir: Path, key: str) -> list:
    """The pack's skills. A skill the server would skip stops the generator - the README must not hide it."""
    found, problems = skills.read_skills(key, package_dir / skills.SKILLS_DIR)
    if problems:
        raise SystemExit("; ".join(["Skills that cannot be served", *problems]))
    return found


def load_pack(pack_json: Path) -> PackInfo:
    name = pack_json.name.removesuffix(OPTIONAL_SUFFIX).removesuffix(".json")
    libs = sorted((REPO / name).glob("python3.*libs"))
    if not libs:
        raise SystemExit(f"{name}: no python3.*libs directory.")
    package_dir = libs[-1] / name
    init_tree = ast.parse((package_dir / "__init__.py").read_text(encoding="utf-8"))
    declared: list[str] = []
    for node in init_tree.body:
        if (
            isinstance(node, ast.Assign)
            and any(getattr(t, "id", None) == "TOOL_MODULES" for t in node.targets)
            and isinstance(node.value, (ast.Tuple, ast.List))
        ):
            declared = [ast.literal_eval(element) for element in node.value.elts]
    if not declared:
        declared = sorted(p.stem for p in package_dir.glob("*.py") if not p.stem.startswith("_"))
    modules = []
    for module in declared:
        tree = ast.parse((package_dir / f"{module}.py").read_text(encoding="utf-8"))
        doc = ast.get_docstring(tree) or ""
        modules.append(ModuleInfo(module, docstrings.summary(doc), _tools_in(tree)))
    requires = json.loads(pack_json.read_text(encoding="utf-8")).get("requires", [])
    pack_skills = _pack_skills(package_dir, name.removeprefix(f"{SERVER_PACKAGE}_"))
    return PackInfo(name, requires, ast.get_docstring(init_tree) or "", modules, pack_json.name, pack_skills)


def load_packs() -> list[PackInfo]:
    # Optional packs end with `.json.example` - the extension is kept out of the way so Houdini does not read them.
    # They are packs that are merely not loaded by default, so a README is made. Names containing a dot are not packs, so they are left out.
    # Even if there is a local `.json` (gitignored) copied from `.json.example` to turn on an optional pack, it is
    # read only once, as an optional pack. That way README/TOOLS.md equal the committed ones on the checkout of whoever turned it on.
    optional = sorted(PACKAGES_DIR.glob(f"{SERVER_PACKAGE}_*{OPTIONAL_SUFFIX}"))
    optional_names = {path.name.removesuffix(OPTIONAL_SUFFIX) for path in optional}
    found = [p for p in sorted(PACKAGES_DIR.glob(f"{SERVER_PACKAGE}_*.json")) if p.stem not in optional_names]
    found += optional
    packs = [load_core()]
    for path in found:
        name = path.name.removesuffix(OPTIONAL_SUFFIX).removesuffix(".json")
        if "." not in name and (REPO / name).is_dir():
            packs.append(load_pack(path))
    return sorted(packs, key=lambda pack: pack.name)


def load_core() -> PackInfo:
    """Tools the server package (houdini_mcp) owns directly - listing package entries and loading/unloading packs.

    The core does not declare TOOL_MODULES (it is not a pack). Only modules with @tool are included.
    """
    package_dir = sorted((REPO / SERVER_PACKAGE).glob("python3.*libs"))[-1] / SERVER_PACKAGE
    init_tree = ast.parse((package_dir / "__init__.py").read_text(encoding="utf-8"))
    modules = []
    for path in sorted(package_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        tools = _tools_in(tree)
        if tools:
            modules.append(ModuleInfo(path.stem, docstrings.summary(ast.get_docstring(tree) or ""), tools))
    return PackInfo(SERVER_PACKAGE, [], ast.get_docstring(init_tree) or "", modules, f"{SERVER_PACKAGE}.json",
                    _pack_skills(package_dir, "core"))


# --------------------------------------------------------------------------
# Rendering (English only - tool docstrings are in English. CLAUDE.md "text the model reads is in English")
# --------------------------------------------------------------------------

LABELS = {
    "banner": [
        "> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the",
        "> tool docstrings and regenerate. For the full pack list and installation see the",
        "> [repository README](../README.md).",
    ],
    "item": "Item", "value": "Value", "json": "Package JSON", "tools_count": "Tools",
    "modules": "Modules (`TOOL_MODULES`)", "overview": "Overview", "tool_list": "Tools",
    "skill_list": "Skills", "skill": "Skill",
    "skill_note": "Served to clients over MCP (Skills extension). They teach when and how to use the tools.",
    "undo_note": "Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).",
    "tool": "Tool", "module": "Module", "description": "Description", "undo": "Undo",
    "details": "Details by module", "no_description": "(no description)",
    "arg": "Argument", "type": "Type", "default": "Default", "required": "required",
}


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def _signature(tool: ToolInfo) -> str:
    parts = []
    for arg in tool.args:
        piece = arg.name
        if arg.annotation:
            piece += f": {arg.annotation}"
        if arg.default is not None:
            piece += f" = {arg.default}"
        parts.append(piece)
    return f"{tool.name}({', '.join(parts)})"


def _render_skills(pack: PackInfo) -> list[str]:
    if not pack.skills:
        return []
    lines = [f"## {LABELS['skill_list']}", "", LABELS["skill_note"], "",
             f"| {LABELS['skill']} | {LABELS['description']} |", "|---|---|"]
    for skill in pack.skills:
        link = (skill.directory / skills.SKILL_FILE).relative_to(REPO / pack.name).as_posix()
        lines.append(f"| [`{skill.name}`]({link}) | {_cell(skill.description)} |")
    return [*lines, ""]


def render(pack: PackInfo) -> str:
    label = LABELS
    # The overview carries only the first paragraph of the pack docstring. The first paragraph is the entry description (English), and what follows is
    # internal notes inside the repository.
    overview = docstrings.summary(pack.doc) or pack.doc.strip()
    lines = [
        f"# {pack.name}",
        "",
        *label["banner"],
        "",
        f"| {label['item']} | {label['value']} |",
        "|---|---|",
        f"| {label['json']} | `packages/{pack.json_name or pack.name + '.json'}` |",
        f"| requires | {', '.join(f'`{r}`' for r in pack.requires) or '-'} |",
        f"| {label['tools_count']} | {pack.tool_count} |",
        f"| {label['modules']} | {', '.join(f'`{m.name}`' for m in pack.modules)} |",
        "",
        f"## {label['overview']}",
        "",
        overview,
        "",
        *_render_skills(pack),
        f"## {label['tool_list']}",
        "",
        label["undo_note"],
        "",
        f"| {label['tool']} | {label['module']} | {label['description']} | {label['undo']} |",
        "|---|---|---|---|",
    ]
    for module in pack.modules:
        for tool in module.tools:
            mark = "✓" if tool.undoable else ""
            lines.append(f"| [`{tool.name}`](#{tool.name}) | `{module.name}` | {_cell(tool.summary)} | {mark} |")
    lines += ["", f"## {label['details']}", ""]
    for module in pack.modules:
        lines += [f"### `{module.name}`", ""]
        if module.summary:
            lines += [module.summary, ""]
        for tool in module.tools:
            lines += [f"#### {tool.name}", "", "```python", _signature(tool), "```", "", tool.summary or label["no_description"], ""]
            if tool.args:
                lines += [f"| {label['arg']} | {label['type']} | {label['default']} | {label['description']} |", "|---|---|---|---|"]
                for arg in tool.args:
                    default = f"`{_cell(arg.default)}`" if arg.default is not None else label["required"]
                    annotation = _cell(arg.annotation) or "-"
                    lines.append(f"| `{arg.name}` | `{annotation}` | {default} | {_cell(arg.doc or '')} |")
                lines.append("")
    return "\n".join(lines).rstrip() + "\n"



# --------------------------------------------------------------------------
# Full tool catalog (TOOLS.md)
# --------------------------------------------------------------------------


def catalog_order(packs: list[PackInfo]) -> list[PackInfo]:
    """Core pack first, the other default packs in name order, optional packs last in name order."""

    def key(pack: PackInfo) -> tuple[int, int, str]:
        core = CORE_PACKS.index(pack.name) if pack.name in CORE_PACKS else len(CORE_PACKS)
        return (1 if pack.optional else 0, core, pack.name)

    return sorted(packs, key=key)


def duplicate_tools(packs: list[PackInfo]) -> dict[str, list[str]]:
    """Tool names that appear more than once -> those packs. Also catches overlaps within the same pack."""
    owners: dict[str, list[str]] = {}
    for pack in packs:
        for module in pack.modules:
            for tool in module.tools:
                owners.setdefault(tool.name, []).append(pack.name)
    return {name: where for name, where in sorted(owners.items()) if len(where) > 1}


def _catalog_args(tool: ToolInfo) -> str:
    parts = []
    for arg in tool.args:
        annotation = arg.expanded or arg.annotation
        parts.append(f"`{_cell(f'{arg.name}: {annotation}' if annotation else arg.name)}`")
    return "<br>".join(parts)


def render_catalog(packs: list[PackInfo]) -> str:
    ordered = catalog_order(packs)
    lines = [
        "# Houdini MCP tool catalog",
        "",
        "> Generated from the tool docstrings and signatures by `scripts/gen_pack_readmes.py`.",
        "> Do not edit by hand: regenerate with `python scripts/gen_pack_readmes.py`.",
        "> `--check` (and `tests/core/test_tools_catalog.py`) fail when this file is stale or a tool",
        "> name appears twice.",
        ">",
        "> **Before adding a tool, search this file for the same concept.** Packs do not know each",
        "> other's code, so this catalog is where duplicates show up. One concept, one tool.",
        "",
        "Summaries are the first docstring paragraph. Argument docs and signatures with defaults are",
        "in each pack README.",
        "",
        "| Pack | Tools | Load |",
        "|---|---|---|",
    ]
    for pack in ordered:
        load = "optional (`.json.example`)" if pack.optional else "default"
        lines.append(f"| [{pack.name}](#{pack.name}) | {pack.tool_count} | {load} |")
    lines.append("")
    for pack in ordered:
        suffix = " · optional" if pack.optional else ""
        lines += [
            f"## {pack.name}",
            "",
            f"[README]({pack.name}/README.md) · {pack.tool_count} tools{suffix}",
            "",
            "| Tool | Module | Summary | Args | Returns |",
            "|---|---|---|---|---|",
        ]
        for module in pack.modules:
            for tool in module.tools:
                lines.append(
                    f"| `{tool.name}` | `{module.name}` | {_cell(tool.summary)} "
                    f"| {_catalog_args(tool)} | {_cell(tool.returns)} |"
                )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"


def catalog_problems(packs: list[PackInfo]) -> list[str]:
    """A list of human-readable sentences if TOOLS.md differs from the generated result or tool names collide. Used by tests."""
    problems = []
    current = CATALOG_PATH.read_text(encoding="utf-8") if CATALOG_PATH.exists() else None
    if current != render_catalog(packs):
        problems.append("TOOLS.md is out of sync with the code. Regenerate it with python scripts/gen_pack_readmes.py.")
    for name, where in duplicate_tools(packs).items():
        problems.append(f"Tool name '{name}' appears more than once: {', '.join(where)}. Keep only one tool per concept.")
    return problems


# --------------------------------------------------------------------------
# Entry point
# --------------------------------------------------------------------------


def readme_targets(pack: PackInfo) -> list[tuple[Path, str]]:
    """The pack's README path and the generated result."""
    return [(REPO / pack.name / "README.md", render(pack))]


def main() -> int:
    parser = argparse.ArgumentParser(description="Build README.md for each tool pack and the root TOOLS.md from the code.")
    parser.add_argument(
        "--check", action="store_true",
        help="exit with 1 if README/TOOLS.md is out of sync with the code or tool names collide",
    )
    options = parser.parse_args()

    stale_files: list[str] = []
    packs = load_packs()
    for pack in packs:
        for target, text in readme_targets(pack):
            current = target.read_text(encoding="utf-8") if target.exists() else None
            if options.check:
                if current != text:
                    stale_files.append(target.relative_to(REPO).as_posix())
                continue
            if current != text:
                target.write_text(text, encoding="utf-8", newline="\n")
                print(f"wrote {target.relative_to(REPO).as_posix()}")

    duplicates = duplicate_tools(packs)
    catalog_text = render_catalog(packs)
    catalog_current = CATALOG_PATH.read_text(encoding="utf-8") if CATALOG_PATH.exists() else None
    if catalog_current != catalog_text:
        if options.check:
            stale_files.append(CATALOG_PATH.relative_to(REPO).as_posix())
        else:
            CATALOG_PATH.write_text(catalog_text, encoding="utf-8", newline="\n")
            print(f"wrote {CATALOG_PATH.relative_to(REPO).as_posix()}")
    if duplicates:
        print("Tool names appear more than once. Keep only one tool per concept (tool pack separation rule in CLAUDE.md):")
        for name, where in duplicates.items():
            print(f"  {name}: {', '.join(where)}")

    if options.check:
        if stale_files:
            print("README/TOOLS.md is out of sync with the code. Regenerate it with python scripts/gen_pack_readmes.py:")
            for path in stale_files:
                print(f"  {path}")
        return 1 if (stale_files or duplicates) else 0
    return 1 if duplicates else 0


if __name__ == "__main__":
    sys.exit(main())
