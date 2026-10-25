"""Split a tool docstring into pieces to carry over MCP.

A tool docstring is the source of the information the model needs to pick and call a tool. The server (adapter) and
the README generator (scripts/gen_pack_readmes.py) must use the **same parser** so that what the model sees and
what people see do not diverge. That is why it lives in this one place.

This module imports nothing but the standard library (not even relative imports).
The README generator reads this file by path alone, without Houdini.

How it is split:

    summary      First paragraph. Used for the README table and the i18n catalog summary.
    description  The whole docstring minus the Args: section. Becomes the MCP tool description.
    args         Per-argument descriptions of the Args: section. Become MCP inputSchema.properties.<arg>.description.

Why the Args section is removed from description: argument descriptions are carried next to each argument in
inputSchema, so keeping them in description too would make the same text cost tokens twice. The schema side is
attached 1:1 to the argument, so the model reads it right next to it when filling the argument. Other sections such as
Returns:/Raises: have no place in the schema, so they stay in description as is.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field

ARGS_HEADERS = ("Args:", "Arguments:", "Parameters:")
"""Head of the argument section. Google-style aliases are accepted too."""


@dataclass(frozen=True)
class ParsedDoc:
    """A split docstring."""

    summary: str
    """First paragraph (line breaks turned into spaces)."""

    description: str
    """The whole body minus the Args section. Indentation is normalized."""

    args: dict[str, str] = field(default_factory=dict)
    """Argument name -> description (multiple lines joined with spaces)."""


def clean(doc: str | None) -> str:
    """Normalize the indentation of `fn.__doc__`. Same result as `ast.get_docstring`."""
    return inspect.cleandoc(doc) if doc else ""


def _args_span(lines: list[str]) -> tuple[int, int] | None:
    """Line range [start, end) occupied by the Args section. None if absent.

    The head must be `Args:` alone on its line. An "Args:" inside a body sentence is not mistaken for a section.
    The section runs through the indented lines after the head (and blank lines between them). It ends at a line with zero indentation.
    """
    for start, line in enumerate(lines):
        if line.strip() in ARGS_HEADERS and line == line.lstrip():
            end = start + 1
            last_body = start
            while end < len(lines):
                current = lines[end]
                if current.strip():
                    if current[0] not in " \t":
                        break
                    last_body = end
                end += 1
            return start, last_body + 1
    return None


def parse_args(doc: str) -> dict[str, str]:
    """Extract per-argument descriptions from a Google-style Args section.

    Starts with a `name: description` line, and more deeply indented lines are appended to the previous argument's description.
    Types written in parentheses, like `name (type): description`, are accepted too.
    """
    lines = clean(doc).splitlines()
    span = _args_span(lines)
    if span is None:
        return {}
    docs: dict[str, str] = {}
    current: str | None = None
    base_indent: int | None = None
    for line in lines[span[0] + 1 : span[1]]:
        if not line.strip():
            continue
        indent = len(line) - len(line.lstrip())
        if base_indent is None:
            base_indent = indent
        head, sep, rest = line.strip().partition(":")
        name = head.split("(", 1)[0].strip()
        if sep and indent <= base_indent and name.isidentifier():
            current = name
            docs[current] = rest.strip()
        elif current is not None:
            docs[current] = f"{docs[current]} {line.strip()}".strip()
    return docs


def strip_args(doc: str) -> str:
    """Docstring minus the Args section. Blank lines left before and after the section are reduced to one."""
    lines = clean(doc).splitlines()
    span = _args_span(lines)
    if span is None:
        return "\n".join(lines).strip()
    kept = lines[: span[0]] + lines[span[1] :]
    out: list[str] = []
    for line in kept:
        if not line.strip() and out and not out[-1].strip():
            continue
        out.append(line)
    return "\n".join(out).strip()


def summary(doc: str) -> str:
    """First paragraph as a single line."""
    text = clean(doc)
    return text.split("\n\n", 1)[0].strip().replace("\n", " ") if text else ""


def parse(doc: str | None) -> ParsedDoc:
    text = clean(doc)
    return ParsedDoc(summary=summary(text), description=strip_args(text), args=parse_args(text))
