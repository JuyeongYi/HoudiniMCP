"""Tell whether a value given by the model can be executed as code (security S3).

If `HOUDINI_MCP_ALLOW_CODE=0`, every path that executes code is closed at once. Tools like run_python are
marked `@tool(code=True)` and are not loaded at all (policy.tool_block_reason), and the rest are rejected
per value here. Blocking only run_python does not close it:

- Script parameters: `python` of a Python SOP, prerender/postframe etc. of a ROP (language menu `l<name>`),
  Unix SOP `cmd`, Shell ROP `command`, command lines of TOP, pick/menu/callback scripts, Python executable paths -
  once a value is set, it runs as is at cook, render or click time.
- Language selection parameters: hscript/python menus like ROP's `lprerender`. Changing one makes a script a person wrote be read
  and run as another language. It also changes through the menu index (integer), so the value's type is not filtered.
- Backticks: an HScript expression inside backticks of a string parameter runs when evaluated. HScript expressions have
  `system()`, which runs shell commands, and functions that run HScript and Python (measured, `exhelp` in 22.0).
- Expressions: whole Python expressions, and the functions above in HScript expressions.

Detection is by template tag and name (measured: Python code parameters have the `editorlang` tag set to python.
ROP script and command line parameters have no tag, so they are identified by name and language menu). It does not import hou
and looks only at the objects passed in - packs use this module (the policy is decided by the core).
"""

from __future__ import annotations

import re
from typing import Any

from .policy import ALLOW_CODE_ENV, code_allowed

SCRIPT_LANGUAGES = frozenset({"python", "hscript"})

_COMMAND_NAME = re.compile(r"(?:command|commandprefix|cmd|cmdline|preshell|postshell)$")
"""Parameter names holding a command line (name suffix). Full survey (22.0): basecommand, cmd (Unix SOP), command (Shell ROP),
commandprefix, customcommand, ffmpegcommand, hq_rendercommand, linuxcommand, maccommand, windowscommand,
pdg_command, rendercommand, soho_pipecmd, startupcmdline, *_preshell, *_postshell. Matches only at the end -
does not catch settings like command_control (Lop/renderpass)."""

_SCRIPT_WORD = re.compile(r"^(?:script\w*|\w*(?<!vex)script|\w*callback\d*|python\w*|lua\w*)$")
"""Whether an underscore-separated name segment means a script. Full survey (22.0): pickscript (203 types), menuscript,
callback(Parameter VOP), fld_callback, vm_tilecallback, scriptfile·pythonargs·pythonvenv(Python Script TOP),
pythonexe, deadline_*script, luascript, scripton/off (Logic CHOP). Things where script is inside a word, like description/descriptive,
and VEX paths (vexscript, cvexscript) are not caught."""

HSCRIPT_RUNNERS = re.compile(
    r"\b(?:system|systemES|systemRAW|run|runb|rune|execute|executeb|executee|pythonexprf|pythonexprs"
    r"|eval|evals)\s*\("
)
"""HScript expression functions that execute code. eval/evals re-evaluate a string as an expression, so one can assemble a name
to bypass the rest - blocked together."""


def _tags(parm: Any) -> dict[str, str]:
    try:
        return dict(parm.parmTemplate().tags())
    except Exception:  # noqa: BLE001 - if the template cannot be read, treat it as having no tag
        return {}


def _is_language_menu(parm: Any) -> bool:
    """Whether it is a menu that picks python or hscript. Measured (22.0): the items are exactly (hscript, python)."""
    try:
        items = {str(item).lower() for item in (parm.menuItems() or ())}
    except Exception:  # noqa: BLE001 - the menu is missing or cannot be read
        return False
    return SCRIPT_LANGUAGES <= items


def _has_language_menu(parm: Any) -> bool:
    """Whether there is a language menu counterpart. The counterpart name is `l<name>` (prerender <-> lprerender), and when there is a prefix,
    an l is put before the last segment (dopio_prerender <-> dopio_lprerender, measured on Object/guidesim)."""
    name = parm.name()
    prefix, _, last = name.rpartition("_")
    candidates = ["l" + name] + ([f"{prefix}_l{last}"] if prefix else [])
    try:
        node = parm.node()
        siblings = [node.parm(candidate) for candidate in candidates]
    except Exception:  # noqa: BLE001
        return False
    return any(sibling is not None and _is_language_menu(sibling) for sibling in siblings)


def language_selector_reason(parm: Any) -> str | None:
    """If it is a parameter that selects a script's language, the reason."""
    if _is_language_menu(parm):
        return "it selects whether a script runs as HScript or Python"
    return None


def script_parm_reason(parm: Any) -> str | None:
    """If it is a parameter whose value is executed as code, the reason. Otherwise None."""
    language = _tags(parm).get("editorlang", "").lower()
    if language in SCRIPT_LANGUAGES:
        return f"it holds {language} code"
    name = parm.name()
    if _has_language_menu(parm):
        return "it holds a script run around the cook or render"
    if _COMMAND_NAME.search(name):
        return "it holds a command line"
    if any(_SCRIPT_WORD.match(word) for word in name.lower().split("_") if word):
        return "it holds a script, a callback or a path to an interpreter"
    return None


def text_reason(text: str) -> str | None:
    """If the string value itself can be executed, the reason."""
    if "`" in text:
        return "it contains backticks, which Houdini evaluates as an HScript expression"
    return None


def expression_reason(expression: str, language: str) -> str | None:
    """If the expression can execute code, the reason."""
    if language.lower() == "python":
        return "Python expressions run arbitrary code"
    if "`" in expression:
        return "it contains backticks"
    match = HSCRIPT_RUNNERS.search(expression)
    if match:
        return f"{match.group(0).rstrip('( ')}() runs commands or code"
    return None


def parm_value_reason(parm: Any, value: Any) -> str | None:
    """The reason code could run if this value is set on this parameter. Language selection regardless of the value; for the rest only strings are examined."""
    reason = language_selector_reason(parm)
    if reason:
        return reason
    values = value if isinstance(value, (list, tuple)) else [value]
    if not any(isinstance(item, str) for item in values):
        return None
    reason = script_parm_reason(parm)
    if reason:
        return reason
    for item in values:
        if isinstance(item, str):
            reason = text_reason(item)
            if reason:
                return reason
    return None


def _switched_off(subject: str, reason: str) -> ValueError:
    return ValueError(
        f"{subject} was refused: {reason}. Running code is switched off in this session "
        f"({ALLOW_CODE_ENV}=0); ask the user to make this change by hand."
    )


def check_parm_value(parm: Any, value: Any) -> None:
    """Reject values that would become code in a session with code execution off."""
    if code_allowed():
        return
    reason = parm_value_reason(parm, value)
    if reason:
        raise _switched_off(f"Setting {parm.path()}", reason)


def check_expression(where: str, expression: str, language: str) -> None:
    if code_allowed():
        return
    reason = expression_reason(expression, language)
    if reason:
        raise _switched_off(f"The expression on {where}", reason)


def check_text(subject: str, text: str) -> None:
    """Examine a string that goes into a parameter (path, default value, code)."""
    if code_allowed():
        return
    reason = text_reason(text)
    if reason:
        raise _switched_off(subject, reason)


def check_code(subject: str, what: str) -> None:
    """When the argument itself is code (parameter callback script, etc.). Reject if code execution is off."""
    if code_allowed():
        return
    raise _switched_off(subject, what)
