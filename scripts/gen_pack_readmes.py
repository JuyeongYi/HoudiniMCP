"""툴 팩마다 README.md 와 루트 TOOLS.md 를 코드에서 만든다.

툴 docstring 이 영어다(CLAUDE.md "모델이 읽는 텍스트는 영어로") - README 는 그것을 그대로
싣는다. 번역 카탈로그는 없다. 팩 개요는 __init__.py docstring 첫 문단(엔트리 설명과 같은 것)이다.

툴 목록은 import 없이 ast 로 읽는다. Houdini 도 MCP SDK 도 없이 시스템 python 으로 돈다.
모델이 받는 전체 본문은 README 에 싣지 않는다 - 요약과 인자 설명만 싣는다.

    python scripts/gen_pack_readmes.py          # README.md, TOOLS.md 를 쓴다
    python scripts/gen_pack_readmes.py --check  # 어긋났거나 툴 이름이 겹치면 실패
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
"""번역 카탈로그 디렉토리. docs/ 는 로컬 전용이라 없을 수 있다. --i18n-dir 로 바꾼다."""
OPTIONAL_SUFFIX = ".json.example"
CATALOG_PATH = REPO / "TOOLS.md"
CORE_PACKS = ("houdini_mcp_base",)
"""카탈로그 맨 앞에 두는 팩. 나머지 기본 팩은 이름순, 선택 팩은 그 뒤에 이름순."""
RETURNS_HEADERS = ("Returns:", "Return:", "Yields:")


def _load_docstrings():
    """서버의 docstring 파서를 경로로 읽는다. houdini_mcp 패키지 전체를 import 하지 않는다."""
    libs = sorted((REPO / SERVER_PACKAGE).glob("python3.*libs"))
    if not libs:
        raise SystemExit(f"{SERVER_PACKAGE}: python3.*libs 디렉토리가 없습니다.")
    path = libs[-1] / SERVER_PACKAGE / "docstrings.py"
    spec = importlib.util.spec_from_file_location("houdini_mcp_docstrings", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # dataclass 가 문자열 애너테이션을 풀 때 sys.modules[cls.__module__] 를 찾는다.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


docstrings = _load_docstrings()


@dataclass
class ToolArg:
    name: str
    annotation: str
    default: str | None
    doc: str = ""
    expanded: str = ""
    """모듈의 Literal 별칭(`Owner = Literal[...]`)을 풀어 쓴 타입. TOOLS.md 가 쓴다."""


@dataclass
class ToolInfo:
    name: str
    summary: str
    args: list[ToolArg]
    undoable: bool
    returns: str = ""
    """docstring Returns: 절 본문을 한 줄로. 절이 없으면 빈 문자열."""

    def source(self) -> str:
        """번역 대상 원문 전체. 해시로 번역이 낡았는지 본다."""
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
    """packages/ 안의 파일 이름. 선택 팩은 `.json.example` 로 끝난다."""

    @property
    def tool_count(self) -> int:
        return sum(len(m.tools) for m in self.modules)

    @property
    def optional(self) -> bool:
        """`.json.example` 로 둔 선택 팩인가(기본으로 로드되지 않는다)."""
        return self.json_name.endswith(OPTIONAL_SUFFIX)


# --------------------------------------------------------------------------
# 코드 읽기
# --------------------------------------------------------------------------


def _decorator_names(node: ast.FunctionDef) -> list[str]:
    names = []
    for dec in node.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        names.append(getattr(target, "id", None) or getattr(target, "attr", None) or "")
    return names


def _tool_name(node: ast.FunctionDef) -> str:
    """@tool("이름") 이나 @tool(name="이름") 으로 바꾼 이름이 있으면 그것을 쓴다."""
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
    """Google 스타일 Args: 절에서 인자별 설명을 뽑는다. 서버와 같은 파서다."""
    return docstrings.parse_args(doc)


def _returns(doc: str) -> str:
    """Google 스타일 Returns: 절 본문을 한 줄로 잇는다. 머리는 들여쓰기 0 인 줄 전체여야 한다."""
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
    """모듈 최상위의 `Name = Literal[...]` (또는 `Name: TypeAlias = ...`) 별칭."""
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
    """애너테이션의 Literal 별칭을 풀어 쓴다. 원래 트리는 README 가 쓰므로 복사본을 고친다."""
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


def load_pack(pack_json: Path) -> PackInfo:
    name = pack_json.name.removesuffix(OPTIONAL_SUFFIX).removesuffix(".json")
    libs = sorted((REPO / name).glob("python3.*libs"))
    if not libs:
        raise SystemExit(f"{name}: python3.*libs 디렉토리가 없습니다.")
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
    return PackInfo(name, requires, ast.get_docstring(init_tree) or "", modules, pack_json.name)


def load_packs() -> list[PackInfo]:
    # 선택 팩은 `.json.example` 로 끝난다 - Houdini 가 읽지 않도록 확장자를 비켜 둔 것이다.
    # 기본으로 로드되지 않을 뿐 팩이므로 README 는 만든다. 점이 든 이름은 팩이 아니므로 뺀다.
    # 선택 팩을 켜려고 `.json.example` 을 복사해 둔 로컬 `.json`(gitignore 됨)이 있어도 선택 팩으로
    # 한 번만 읽는다. 그래야 켠 사람의 체크아웃에서도 README/TOOLS.md 가 커밋본과 같다.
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
    """서버 패키지(houdini_mcp)가 직접 갖는 툴 - 패키지 엔트리 조회와 올리기·내리기.

    코어는 TOOL_MODULES 를 선언하지 않는다(팩이 아니다). @tool 이 있는 모듈만 싣는다.
    """
    package_dir = sorted((REPO / SERVER_PACKAGE).glob("python3.*libs"))[-1] / SERVER_PACKAGE
    init_tree = ast.parse((package_dir / "__init__.py").read_text(encoding="utf-8"))
    modules = []
    for path in sorted(package_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        tools = _tools_in(tree)
        if tools:
            modules.append(ModuleInfo(path.stem, docstrings.summary(ast.get_docstring(tree) or ""), tools))
    return PackInfo(SERVER_PACKAGE, [], ast.get_docstring(init_tree) or "", modules, f"{SERVER_PACKAGE}.json")

# --------------------------------------------------------------------------
# 렌더 (영어 전용 - 툴 docstring 이 영어다. CLAUDE.md "모델이 읽는 텍스트는 영어로")
# --------------------------------------------------------------------------

LABELS = {
    "banner": [
        "> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change the",
        "> tool docstrings and regenerate. For the full pack list and installation see the",
        "> [repository README](../README.md).",
    ],
    "item": "Item", "value": "Value", "json": "Package JSON", "tools_count": "Tools",
    "modules": "Modules (`TOOL_MODULES`)", "overview": "Overview", "tool_list": "Tools",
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


def render(pack: PackInfo) -> str:
    label = LABELS
    # 개요는 팩 docstring 의 첫 문단만 싣는다. 첫 문단이 엔트리 설명(영어)이고, 그 뒤는 저장소 안의
    # 내부 설명(한국어)이다.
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
# 전체 툴 카탈로그 (TOOLS.md)
# --------------------------------------------------------------------------


def catalog_order(packs: list[PackInfo]) -> list[PackInfo]:
    """코어 팩 먼저, 나머지 기본 팩 이름순, 선택 팩은 맨 뒤 이름순."""

    def key(pack: PackInfo) -> tuple[int, int, str]:
        core = CORE_PACKS.index(pack.name) if pack.name in CORE_PACKS else len(CORE_PACKS)
        return (1 if pack.optional else 0, core, pack.name)

    return sorted(packs, key=key)


def duplicate_tools(packs: list[PackInfo]) -> dict[str, list[str]]:
    """둘 이상 등장하는 툴 이름 -> 그 팩들. 같은 팩 안에서 겹치는 것도 잡는다."""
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
    """TOOLS.md 가 생성 결과와 다르거나 툴 이름이 겹치면 사람이 읽을 문장 목록. 테스트가 쓴다."""
    problems = []
    current = CATALOG_PATH.read_text(encoding="utf-8") if CATALOG_PATH.exists() else None
    if current != render_catalog(packs):
        problems.append("TOOLS.md 가 코드와 어긋났습니다. python scripts/gen_pack_readmes.py 로 다시 생성하세요.")
    for name, where in duplicate_tools(packs).items():
        problems.append(f"툴 이름 '{name}' 이 여러 번 있습니다: {', '.join(where)}. 한 개념에 툴 하나만 남기세요.")
    return problems


# --------------------------------------------------------------------------
# 진입점
# --------------------------------------------------------------------------


def readme_targets(pack: PackInfo) -> list[tuple[Path, str]]:
    """팩의 README 경로와 생성 결과."""
    return [(REPO / pack.name / "README.md", render(pack))]


def main() -> int:
    parser = argparse.ArgumentParser(description="툴 팩마다 README.md 와 루트 TOOLS.md 를 코드에서 만든다.")
    parser.add_argument(
        "--check", action="store_true",
        help="README/TOOLS.md 가 코드와 어긋났거나 툴 이름이 겹치면 1 로 끝낸다",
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
        print("툴 이름이 여러 번 있습니다. 한 개념에 툴 하나만 남기세요(CLAUDE.md 툴 팩 분리 규칙):")
        for name, where in duplicates.items():
            print(f"  {name}: {', '.join(where)}")

    if options.check:
        if stale_files:
            print("README/TOOLS.md 가 코드와 어긋났습니다. python scripts/gen_pack_readmes.py 로 다시 생성하세요:")
            for path in stale_files:
                print(f"  {path}")
        return 1 if (stale_files or duplicates) else 0
    return 1 if duplicates else 0


if __name__ == "__main__":
    sys.exit(main())
