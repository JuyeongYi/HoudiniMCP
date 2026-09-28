"""툴 docstring 을 MCP 에 실을 조각으로 나눈다.

툴 docstring 은 모델이 툴을 고르고 부르는 데 필요한 정보의 원본이다. 서버(adapter)와
README 생성기(scripts/gen_pack_readmes.py)가 **같은 파서**를 써야 모델이 보는 것과
사람이 보는 것이 어긋나지 않는다. 그래서 여기 한 곳에 둔다.

이 모듈은 표준 라이브러리 말고는 아무것도 import 하지 않는다(상대 import 도 없다).
README 생성기가 Houdini 없이 이 파일만 경로로 읽어 쓰기 때문이다.

나누는 방식:

    summary      첫 문단. README 표와 i18n 카탈로그의 요약에 쓴다.
    description  Args: 절을 뺀 docstring 전체. MCP 툴 description 이 된다.
    args         Args: 절의 인자별 설명. MCP inputSchema.properties.<인자>.description 이 된다.

Args 절을 description 에서 빼는 이유: 인자 설명은 inputSchema 의 각 인자 옆에 실리므로
description 에도 두면 같은 글이 두 번 토큰을 먹는다. 스키마 쪽이 인자와 1:1 로 붙어
있어 모델이 인자를 채울 때 바로 옆에서 읽는다. Returns:/Raises: 같은 다른 절은
스키마에 자리가 없으므로 description 에 그대로 남긴다.
"""

from __future__ import annotations

import inspect
from dataclasses import dataclass, field

ARGS_HEADERS = ("Args:", "Arguments:", "Parameters:")
"""인자 절의 머리. Google 스타일의 별칭까지 받는다."""


@dataclass(frozen=True)
class ParsedDoc:
    """나눈 docstring."""

    summary: str
    """첫 문단(줄바꿈은 공백으로)."""

    description: str
    """Args 절을 뺀 전체 본문. 들여쓰기는 정리돼 있다."""

    args: dict[str, str] = field(default_factory=dict)
    """인자 이름 -> 설명(여러 줄은 공백으로 이었다)."""


def clean(doc: str | None) -> str:
    """`fn.__doc__` 의 들여쓰기를 정리한다. `ast.get_docstring` 과 같은 결과다."""
    return inspect.cleandoc(doc) if doc else ""


def _args_span(lines: list[str]) -> tuple[int, int] | None:
    """Args 절이 차지하는 줄 범위 [start, end). 없으면 None.

    머리는 줄 전체가 `Args:` 여야 한다. 본문 문장 속의 "Args:" 를 절로 오인하지 않는다.
    절은 머리 다음의 들여쓴 줄(과 그 사이 빈 줄)까지다. 들여쓰기 0 인 줄이 나오면 끝난다.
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
    """Google 스타일 Args 절에서 인자별 설명을 뽑는다.

    `name: 설명` 한 줄로 시작하고, 더 깊게 들여쓴 줄은 앞 인자의 설명에 이어 붙인다.
    `name (type): 설명` 처럼 타입을 괄호로 적은 것도 받는다.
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
    """Args 절을 뺀 docstring. 절 앞뒤로 남는 빈 줄은 하나로 줄인다."""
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
    """첫 문단을 한 줄로."""
    text = clean(doc)
    return text.split("\n\n", 1)[0].strip().replace("\n", " ") if text else ""


def parse(doc: str | None) -> ParsedDoc:
    text = clean(doc)
    return ParsedDoc(summary=summary(text), description=strip_args(text), args=parse_args(text))
