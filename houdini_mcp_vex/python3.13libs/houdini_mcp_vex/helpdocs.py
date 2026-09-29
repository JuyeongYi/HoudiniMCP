'''Extracts function summaries and argument names from the installed help zips. No tools.

vcc 의 `--list-context-json` 은 함수 시그니처를 주지만 **이름도 요약도 없다**
(실측: `args` 는 `"const float"` 처럼 타입 문자열뿐이다 - reference.py 의
`_signature` 가 그대로 보여 준다). 목적어로 함수를 찾으려면 다른 자료가
필요하다.

Houdini 는 도움말을 위키 텍스트로 `$HFS/houdini/help/vex.zip` (VEX 함수,
`functions/<name>.txt`) 과 `$HFS/houdini/help/expressions.zip` (HScript 식
함수, `<name>.txt`)에 그대로 갖고 있다. 한 파일의 모양(실측, Houdini
22.0.368):

    = noise =
    #type: vex
    #context: all
    #tags: noise
    #group: noise

    """One-line summary."""

    :usage: `float noise(float pos)`
    :usage: `vector noise(vector pos)`

    본문...

`#type:` / `#context:` / `#tags:` / `#group:` 줄과 `= name =` 제목 줄은 순서가
파일마다 다르다(실측). `"""..."""` 안이 한 줄 요약이고, `:usage:` 줄이 인자
이름이 있는 시그니처다 - vcc 가 주지 않는 바로 그 정보다.

**파일 이름을 정본으로 쓴다.** `= name =` 제목 줄은 가끔 다른 이름을 가리킨다
(실측: `functions/pxnoise.txt` 의 제목은 `xnoise`, `fnv1a_hash.txt` 는
`random_shash` - 별칭·리다이렉트 스텁으로 보인다). vcc 의 함수 이름과 맞아야
찾아지므로 파일 이름을 쓴다.

밑줄로 시작하는 파일(`_bias_variadic.txt` 등)은 여러 함수가 공유하는 옵션
설명 조각이고, `functions/index.txt` 는 목록 페이지다 - 둘 다 함수가 아니므로
색인에서 뺀다.
'''

from __future__ import annotations

import re
import zipfile
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Iterable

from . import _common

_NAME_LINE = re.compile(r"^=\s*(.+?)\s*=\s*$", re.M)
_TAG_LINE = re.compile(r"^#(\w+):\s*(.*)$", re.M)
_SUMMARY = re.compile(r'"""(.*?)"""', re.S)
_USAGE = re.compile(r"^:usage:\s*`?(.*?)`?\s*$", re.M)

_SKIP_STEMS = {"index"}


@dataclass(frozen=True)
class FunctionDoc:
    """함수 도움말 한 편에서 뽑은 것."""

    name: str
    summary: str
    tags: tuple[str, ...]
    group: str | None
    context: str | None
    """vex.zip 전용(`#context:` 값). expressions.zip 엔트리는 None."""
    usages: tuple[str, ...]
    """인자 이름이 있는 사용 예. `float noise(float pos)` 처럼 vcc 시그니처와
    달리 이름이 남아 있다."""


def _parse_entry(name: str, text: str) -> FunctionDoc:
    tags_map = dict(_TAG_LINE.findall(text))
    summary_match = _SUMMARY.search(text)
    summary = " ".join(summary_match.group(1).split()) if summary_match else ""
    raw_tags = tags_map.get("tags", "")
    tags = tuple(t.strip() for t in raw_tags.split(",") if t.strip())
    return FunctionDoc(
        name=name,
        summary=summary,
        tags=tags,
        group=tags_map.get("group") or None,
        context=tags_map.get("context") or None,
        usages=tuple(dict.fromkeys(_USAGE.findall(text))),
    )


def _build_index(zip_name: str, *, prefix: str = "") -> dict[str, FunctionDoc]:
    """도움말 zip 하나를 통째로 읽어 함수 이름 -> FunctionDoc 으로."""
    archive_path = _common.help_zip(zip_name)
    if archive_path is None:
        return {}

    index: dict[str, FunctionDoc] = {}
    with zipfile.ZipFile(archive_path) as archive:
        for entry in archive.namelist():
            if not entry.endswith(".txt") or not entry.startswith(prefix):
                continue
            stem = PurePosixPath(entry).stem
            if stem in _SKIP_STEMS or stem.startswith("_"):
                continue
            text = archive.read(entry).decode("utf-8", "replace")
            index[stem] = _parse_entry(stem, text)
    return index


_vex_index: dict[str, FunctionDoc] | None = None
_expression_index: dict[str, FunctionDoc] | None = None


def vex_docs() -> dict[str, FunctionDoc]:
    """VEX 함수 도움말 색인. 프로세스 수명 동안 한 번만 zip 을 읽는다.

    zip 을 못 찾으면 빈 dict - 예외를 던지지 않는다. 호출한 쪽에서 비었으면
    이유를 알려 준다(설치본이 이상한 것이지 코드가 틀린 게 아니다).
    """
    global _vex_index
    if _vex_index is None:
        _vex_index = _build_index("vex.zip", prefix="functions/")
    return _vex_index


def expression_docs() -> dict[str, FunctionDoc]:
    """HScript 식 함수 도움말 색인. vex_docs 와 같은 캐시 방식."""
    global _expression_index
    if _expression_index is None:
        _expression_index = _build_index("expressions.zip")
    return _expression_index


def _words(text: str) -> list[str]:
    return [w for w in re.split(r"[^a-z0-9]+", text.lower()) if w]


def _matches(words: list[str], doc: FunctionDoc) -> int:
    """관련도 등급. 0 이 가장 관련 있고, 음수면 안 걸린 것이다.

    낱말이 전부(AND) 걸리는 문서를 최상위로 준다. 인자 이름이 있는
    `usages`(`vector noise(vector pos)`)도 검색 대상에 넣는다 - 목적어가
    함수 요약이 아니라 인자 이름과 맞아떨어지는 경우가 있다(예:
    "point cloud" 가 인자 이름에만 나오는 함수).

    전부는 안 걸려도 일부가 걸리면 낮은 순위로나마 포함한다 - 요약이 짧아
    질의 낱말이 전부 들어 있는 문서가 드물기 때문에, AND 만 쓰면 관련
    함수를 통째로 놓친다(예: "random point" 가 인자 이름이 "position" 인
    `random` 을 놓치는 것). 한 낱말도 안 걸리면 그때만 거른다.
    """
    name = doc.name.lower()
    haystack = " ".join(
        (doc.name, doc.summary, " ".join(doc.tags), doc.group or "", " ".join(doc.usages))
    ).lower()
    joined = "".join(words)
    if name == joined or name.replace("_", "") == joined:
        return 0
    if all(word in haystack for word in words):
        if any(word in name for word in words):
            return 1
        return 2
    matched = sum(1 for word in words if word in haystack)
    if matched == 0:
        return -1
    # 일부만 걸림: 걸린 낱말이 많을수록 앞으로, 그래도 전부 걸린 것(0~2)보다는 뒤로.
    return 10 - matched


def search(index: dict[str, FunctionDoc], query: str) -> list[FunctionDoc]:
    """이름 -> 요약/태그/그룹/usages 순으로 걸리는 것을 찾는다.

    여러 낱말이 전부 걸리는 문서를 먼저 주고, 일부만 걸리는 문서도 뒤에
    포함한다(완전히 하나도 안 걸리는 것만 뺀다). 이름이 걸리는 것을 항상
    먼저 준다 - 정확한 이름을 아는 경우가 흔하기 때문이다. 그 안에서는 이름
    알파벳 순.
    """
    words = _words(query)
    if not words:
        return []
    scored: list[tuple[int, FunctionDoc]] = []
    for doc in index.values():
        rank = _matches(words, doc)
        if rank >= 0:
            scored.append((rank, doc))
    scored.sort(key=lambda pair: (pair[0], pair[1].name))
    return [doc for _rank, doc in scored]


def by_names(index: dict[str, FunctionDoc], names: Iterable[str]) -> list[FunctionDoc]:
    """이름 목록 순서 그대로, 도움말이 있는 것만."""
    return [index[name] for name in names if name in index]
