"""툴 팩마다 README.md(한국어)와 README.en.md(영어)를 코드에서 만든다.

툴 정보(이름, 설명, 인자, Undo 여부)는 코드의 docstring 과 시그니처가 원본이다.
README 를 손으로 쓰면 코드와 금방 어긋나므로, 여기서 생성한다. 설명을 고치려면
README 가 아니라 docstring 을 고친 뒤 다시 생성한다.

영어판은 docstring(한국어)을 번역한 카탈로그에서 만든다.

    docs/i18n/en/<팩>.json   팩 개요, 모듈 요약, 툴 설명, 인자 설명의 영어 번역

docs/ 는 로컬에만 두고 커밋하지 않는다(.gitignore). 그래서 카탈로그가 없는 체크아웃이
있다. 그때는 README.en.md 를 건드리지 않고(원문으로 덮어써 번역을 잃지 않도록) 그 사실만
알린다. README.md 와 TOOLS.md 는 카탈로그 없이도 만든다. 다른 worktree 에서 일할 때는
--i18n-dir 로 카탈로그가 있는 체크아웃의 docs/i18n/en 을 가리킨다.

카탈로그 항목마다 원문(source)과 그 해시(source_hash)를 둔다. docstring 이 바뀌면
--sync-i18n 이 원문·해시를 새 것으로 바꾸고 `"stale": true` 를 단다. 영어를 고친 뒤
stale 을 지우면 최신 번역으로 본다. 해시가 원문과 다르거나 stale 이 남아 있으면
--check 가 실패한다. 번역이 없거나 낡은 항목은 README.en.md 에 원문을
그대로 싣고 표시한다.

Houdini 없이 돈다. 코드를 import 하지 않고 AST 로만 읽는다(hou 가 없어도 된다).
docstring 을 나누는 파서만은 서버와 같은 것을 쓴다(`houdini_mcp/docstrings.py` 를 경로로
읽는다). 서버는 Args 절을 뺀 docstring 전체를 MCP description 으로, Args 절을 인자별
스키마 description 으로 싣는다. README 는 그중 첫 문단(요약)과 Args 를 쓴다 - 카탈로그의
"summary" 도 첫 문단의 번역이다. 모델이 받는 전체 본문은 README 에 싣지 않는다.

`packages/*.json.example` 로 둔 선택 팩(기본으로 로드되지 않는 팩)도 README 를 만든다.

같은 실행에서 루트 `TOOLS.md`(전체 툴 카탈로그)도 만든다. 팩끼리 코드를 모르므로 새 툴을
넣기 전에 같은 개념이 있는지 찾는 창구다. 팩마다 툴·모듈·요약·인자(모듈의 Literal 별칭은
풀어서 선택지를 보인다)·Returns 절 요약을 한 표로 싣는다. 툴 이름이 두 팩에 있으면 실패한다.

    python scripts/gen_pack_readmes.py              # README.md, README.en.md, TOOLS.md 를 쓴다
    python scripts/gen_pack_readmes.py --sync-i18n  # 카탈로그에 새 항목을 넣고 낡은 항목을 표시
    python scripts/gen_pack_readmes.py --check      # README/TOOLS.md 가 어긋났거나 번역이 비었으면 실패
    python scripts/gen_pack_readmes.py --i18n-dir ../HoudiniMCP/docs/i18n/en   # 다른 곳의 카탈로그를 쓴다
"""

from __future__ import annotations

import argparse
import ast
import hashlib
import importlib.util
import json
import sys
from dataclasses import dataclass, field
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SERVER_PACKAGE = "houdini_mcp"
PACKAGES_DIR = REPO / "packages"
I18N_DIR = REPO / "docs" / "i18n" / "en"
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
# 번역 카탈로그
# --------------------------------------------------------------------------


def _hash(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]


def i18n_available(i18n_dir: Path | None = None) -> bool:
    """번역 카탈로그 디렉토리가 있는가. 없으면 README.en.md 는 만들지도 검사하지도 않는다."""
    return (i18n_dir or I18N_DIR).is_dir()


def missing_i18n_message(i18n_dir: Path | None = None) -> str:
    return (
        f"번역 카탈로그 디렉토리가 없습니다: {i18n_dir or I18N_DIR}. docs/ 는 로컬 전용이라 이 체크아웃에 "
        "없을 수 있습니다. README.en.md 는 건너뜁니다(README.md 와 TOOLS.md 는 만든다). "
        "카탈로그가 있는 체크아웃을 --i18n-dir 로 가리키세요."
    )


def _display(path: Path) -> str:
    """REPO 안이면 상대 경로로, 밖(--i18n-dir)이면 그대로 보인다."""
    try:
        return path.relative_to(REPO).as_posix()
    except ValueError:
        return str(path)


def catalog_path(pack: PackInfo) -> Path:
    return I18N_DIR / f"{pack.name}.json"


def load_catalog(pack: PackInfo) -> dict:
    path = catalog_path(pack)
    if not path.exists():
        return {"pack": pack.name, "overview": {}, "modules": {}, "tools": {}}
    return json.loads(path.read_text(encoding="utf-8"))


def _entry_ok(entry: dict | None, source: str, keys: tuple[str, ...]) -> bool:
    if not entry or entry.get("stale") or entry.get("source_hash") != _hash(source):
        return False
    return all(str(entry.get(k, "")).strip() for k in keys)


def sync_catalog(pack: PackInfo) -> tuple[dict, list[str]]:
    """새 항목은 빈 번역으로 넣고, 원문이 바뀐 항목은 stale 로 표시한다."""
    catalog = load_catalog(pack)
    problems: list[str] = []

    def upsert(section: dict, key: str, source: str, fields: dict[str, str]) -> dict:
        entry = section.get(key)
        if entry is None:
            entry = {"source": source, "source_hash": _hash(source), **fields}
            section[key] = entry
        elif entry.get("source_hash") != _hash(source):
            # 해시는 바로 새 원문으로 옮기고 stale 로 표시한다. 번역을 고친 사람이
            # stale 을 지우면 최신 번역으로 본다.
            entry["source"] = source
            entry["source_hash"] = _hash(source)
            entry["stale"] = True
            for name, value in fields.items():
                entry.setdefault(name, value)
        return entry

    upsert(catalog.setdefault("overview", {}), "text", pack.doc.strip(), {"en": ""})
    modules = catalog.setdefault("modules", {})
    tools = catalog.setdefault("tools", {})
    for module in pack.modules:
        upsert(modules, module.name, module.summary, {"en": ""})
        for tool in module.tools:
            entry = upsert(tools, tool.name, tool.source(), {"summary": ""})
            args = entry.setdefault("args", {})
            for arg in tool.args:
                args.setdefault(arg.name, "")

    known_modules = {m.name for m in pack.modules}
    known_tools = {t.name for m in pack.modules for t in m.tools}
    for key in [k for k in modules if k not in known_modules]:
        del modules[key]
    for key in [k for k in tools if k not in known_tools]:
        del tools[key]

    for problem in translation_problems(pack, catalog):
        problems.append(problem)
    return catalog, problems


def translation_problems(pack: PackInfo, catalog: dict) -> list[str]:
    problems = []
    if not _entry_ok(catalog.get("overview", {}).get("text"), pack.doc.strip(), ("en",)):
        problems.append(f"{pack.name}: overview")
    for module in pack.modules:
        if not _entry_ok(catalog.get("modules", {}).get(module.name), module.summary, ("en",)) and module.summary:
            problems.append(f"{pack.name}: module {module.name}")
        for tool in module.tools:
            entry = catalog.get("tools", {}).get(tool.name)
            if not _entry_ok(entry, tool.source(), ("summary",)):
                problems.append(f"{pack.name}: tool {tool.name}")
                continue
            missing = [a.name for a in tool.args if a.doc and not str(entry.get("args", {}).get(a.name, "")).strip()]
            if missing:
                problems.append(f"{pack.name}: tool {tool.name} args {', '.join(missing)}")
    return problems


def write_catalog(pack: PackInfo, catalog: dict) -> None:
    I18N_DIR.mkdir(parents=True, exist_ok=True)
    text = json.dumps(catalog, ensure_ascii=False, indent=2) + "\n"
    catalog_path(pack).write_text(text, encoding="utf-8", newline="\n")


# --------------------------------------------------------------------------
# 렌더
# --------------------------------------------------------------------------

LABELS = {
    "ko": {
        "banner": [
            "> 이 파일은 `scripts/gen_pack_readmes.py` 가 코드에서 생성한다. 손으로 고치지 말고",
            "> 툴의 docstring 을 고친 뒤 다시 생성한다. 전체 팩 목록과 설치는",
            "> [저장소 README](../README.md) 를 본다.",
        ],
        "other": "English: [README.en.md](README.en.md)",
        "item": "항목", "value": "값", "json": "패키지 JSON", "tools_count": "툴", "count_suffix": "개",
        "modules": "모듈 (`TOOL_MODULES`)", "overview": "개요", "tool_list": "툴 목록",
        "undo_note": "Undo 열이 ✓ 인 툴은 씬을 바꾸며, 호출 하나가 Undo 하나로 묶인다(`@undoable`).",
        "tool": "툴", "module": "모듈", "description": "설명", "undo": "Undo",
        "details": "모듈별 상세", "no_description": "(설명 없음)",
        "arg": "인자", "type": "타입", "default": "기본값", "required": "필수",
        "untranslated": "",
    },
    "en": {
        "banner": [
            "> Generated from the code by `scripts/gen_pack_readmes.py`. Do not edit by hand: change",
            "> the tool docstrings (Korean) or the English translation catalog and regenerate.",
            "> For the full pack list and installation see the [repository README](../README.en.md).",
        ],
        "other": "한국어: [README.md](README.md)",
        "item": "Item", "value": "Value", "json": "Package JSON", "tools_count": "Tools", "count_suffix": "",
        "modules": "Modules (`TOOL_MODULES`)", "overview": "Overview", "tool_list": "Tools",
        "undo_note": "Tools marked ✓ in the Undo column change the scene; one call is one undo step (`@undoable`).",
        "tool": "Tool", "module": "Module", "description": "Description", "undo": "Undo",
        "details": "Details by module", "no_description": "(no description)",
        "arg": "Argument", "type": "Type", "default": "Default", "required": "required",
        "untranslated": " *(untranslated)*",
    },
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


class Texts:
    """언어별로 설명 문구를 고른다. 영어 번역이 없거나 낡으면 원문에 표시를 붙인다."""

    def __init__(self, pack: PackInfo, lang: str, catalog: dict | None) -> None:
        self.pack = pack
        self.lang = lang
        self.catalog = catalog or {}
        self.mark = LABELS[lang]["untranslated"]

    def overview(self) -> tuple[str, bool]:
        source = self.pack.doc.strip()
        if self.lang == "ko":
            return source, True
        entry = self.catalog.get("overview", {}).get("text")
        if _entry_ok(entry, source, ("en",)):
            return entry["en"].strip(), True
        return source, False

    def module(self, module: ModuleInfo) -> str:
        if self.lang == "ko" or not module.summary:
            return module.summary
        entry = self.catalog.get("modules", {}).get(module.name)
        if _entry_ok(entry, module.summary, ("en",)):
            return entry["en"].strip()
        return module.summary + self.mark

    def tool(self, tool: ToolInfo) -> tuple[str, dict[str, str]]:
        arg_docs = {a.name: a.doc for a in tool.args}
        if self.lang == "ko":
            return tool.summary, arg_docs
        entry = self.catalog.get("tools", {}).get(tool.name)
        if _entry_ok(entry, tool.source(), ("summary",)):
            translated = entry.get("args", {})
            return entry["summary"].strip(), {
                a.name: (str(translated.get(a.name, "")).strip() or (a.doc + self.mark if a.doc else "")) for a in tool.args
            }
        return (tool.summary + self.mark if tool.summary else ""), {
            a.name: (a.doc + self.mark if a.doc else "") for a in tool.args
        }


def render(pack: PackInfo, lang: str = "ko", catalog: dict | None = None) -> str:
    label = LABELS[lang]
    texts = Texts(pack, lang, catalog)
    overview, overview_ok = texts.overview()
    count = f"{pack.tool_count}{label['count_suffix']}"
    lines = [
        f"# {pack.name}",
        "",
        label["other"],
        "",
        *label["banner"],
        "",
        f"| {label['item']} | {label['value']} |",
        "|---|---|",
        f"| {label['json']} | `packages/{pack.json_name or pack.name + '.json'}` |",
        f"| requires | {', '.join(f'`{r}`' for r in pack.requires) or '-'} |",
        f"| {label['tools_count']} | {count} |",
        f"| {label['modules']} | {', '.join(f'`{m.name}`' for m in pack.modules)} |",
        "",
        f"## {label['overview']}",
        "",
    ]
    if not overview_ok:
        lines += [label["untranslated"].strip(), ""]
    lines += ["```text", overview, "```", "", f"## {label['tool_list']}", "", label["undo_note"], ""]
    lines += [f"| {label['tool']} | {label['module']} | {label['description']} | {label['undo']} |", "|---|---|---|---|"]
    resolved = {}
    for module in pack.modules:
        for tool in module.tools:
            summary, arg_docs = texts.tool(tool)
            resolved[tool.name] = (summary, arg_docs)
            mark = "✓" if tool.undoable else ""
            lines.append(f"| [`{tool.name}`](#{tool.name}) | `{module.name}` | {_cell(summary)} | {mark} |")
    lines += ["", f"## {label['details']}", ""]
    for module in pack.modules:
        lines += [f"### `{module.name}`", ""]
        summary = texts.module(module)
        if summary:
            lines += [summary, ""]
        for tool in module.tools:
            tool_summary, arg_docs = resolved[tool.name]
            lines += [f"#### {tool.name}", "", "```python", _signature(tool), "```", "", tool_summary or label["no_description"], ""]
            if tool.args:
                lines += [f"| {label['arg']} | {label['type']} | {label['default']} | {label['description']} |", "|---|---|---|---|"]
                for arg in tool.args:
                    default = f"`{_cell(arg.default)}`" if arg.default is not None else label["required"]
                    annotation = _cell(arg.annotation) or "-"
                    lines.append(f"| `{arg.name}` | `{annotation}` | {default} | {_cell(arg_docs.get(arg.name, ''))} |")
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


def readme_targets(pack: PackInfo, catalog: dict | None, with_english: bool) -> list[tuple[Path, str]]:
    """팩의 README 경로와 생성 결과. 카탈로그가 없으면(with_english=False) README.md 만."""
    langs = [("ko", "README.md")] + ([("en", "README.en.md")] if with_english else [])
    return [(REPO / pack.name / filename, render(pack, lang, catalog)) for lang, filename in langs]


def main() -> int:
    global I18N_DIR
    parser = argparse.ArgumentParser(description="툴 팩마다 README.md / README.en.md 와 루트 TOOLS.md 를 코드에서 만든다.")
    parser.add_argument(
        "--check", action="store_true",
        help="README/TOOLS.md 가 어긋났거나 툴 이름이 겹치거나 번역이 비었거나 낡았으면 1 로 끝낸다",
    )
    parser.add_argument("--sync-i18n", action="store_true", help="번역 카탈로그에 새 항목을 넣고 낡은 항목을 표시한다")
    parser.add_argument(
        "--i18n-dir", type=Path, default=I18N_DIR,
        help="번역 카탈로그 디렉토리 (기본: docs/i18n/en). 다른 worktree 에서 일할 때 카탈로그가 있는 곳을 가리킨다",
    )
    options = parser.parse_args()
    I18N_DIR = options.i18n_dir.resolve()
    with_english = i18n_available()
    if not with_english:
        if options.sync_i18n:
            # --sync-i18n 은 새 카탈로그를 만들 수도 있지만, 경로를 잘못 준 것일 가능성이 크다.
            print(missing_i18n_message())
            print("--sync-i18n 은 카탈로그 디렉토리가 있어야 합니다. 새로 만들려면 먼저 디렉토리를 만드세요.")
            return 1
        print(f"주의: {missing_i18n_message()}")

    stale_files: list[str] = []
    problems: list[str] = []
    packs = load_packs()
    for pack in packs:
        if options.sync_i18n:
            catalog, pack_problems = sync_catalog(pack)
            write_catalog(pack, catalog)
            problems += pack_problems
            print(f"synced {_display(catalog_path(pack))} ({len(pack_problems)} to translate)")
            continue
        catalog = load_catalog(pack) if with_english else None
        if catalog is not None:
            problems += translation_problems(pack, catalog)
        for target, text in readme_targets(pack, catalog, with_english):
            current = target.read_text(encoding="utf-8") if target.exists() else None
            if options.check:
                if current != text:
                    stale_files.append(target.relative_to(REPO).as_posix())
                continue
            if current != text:
                target.write_text(text, encoding="utf-8", newline="\n")
                print(f"wrote {target.relative_to(REPO).as_posix()}")

    if options.sync_i18n:
        return 0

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
        failed = bool(duplicates)
        if stale_files:
            failed = True
            print("README/TOOLS.md 가 코드와 어긋났습니다. python scripts/gen_pack_readmes.py 로 다시 생성하세요:")
            for path in stale_files:
                print(f"  {path}")
        if problems:
            failed = True
            print(f"번역이 없거나 원문이 바뀐 항목 {len(problems)}개 ({_display(I18N_DIR)}). --sync-i18n 후 채우세요:")
            for problem in problems[:40]:
                print(f"  {problem}")
        return 1 if failed else 0
    if problems:
        print(f"주의: 번역이 없거나 낡은 항목 {len(problems)}개는 README.en.md 에 원문으로 실렸습니다.")
    return 1 if duplicates else 0


if __name__ == "__main__":
    sys.exit(main())
