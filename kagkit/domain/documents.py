"""One row for each document of a source of documents, and what a document certainly names.

The type and its relations are built in, as those of links to other knowledge bases are: a pack that a user made
need not know them, and one that has a type of this name keeps its own. Pure: the text comes from the caller.
"""

from __future__ import annotations

import re
import unicodedata
import urllib.parse
from collections.abc import Collection, Iterator, Mapping
from dataclasses import dataclass, replace
from typing import Any

from kagkit.domain.chunking import chunk_markdown_sections
from kagkit.domain.markdown import outline_of
from kagkit.domain.pack_schema import FOLLOW, NodeTypeSpec, Pack, RelationMeaning, RelSpec, TermRuleSpec

DOCUMENT, NAMES = "document", "references"
ADAPTER = "doc"
FILE_HASH = "document"  # in the anchor of the row of a document: the hash of the whole file
_CODE, _DATA, _WORK, _TEXT = "code", "data", "work", "text"
NAMED_PARTS = (_CODE, _DATA)  # what a name in backticks may mean
_ANY_TYPE = "*"

_FENCE = re.compile(r"^\s*(`{3,}|~{3,})")
_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_SPAN = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
_LINK = re.compile(r"(?<!!)\[[^\[\]]*\]\(\s*(?:<([^<>\n]+)>|([^()\s<>]+))(?:\s+(?:\"[^\"]*\"|'[^']*'))?\s*\)")
_DEFINED = re.compile(r"^ {0,3}\[[^\[\]^][^\[\]]*\]:\s+(?:<([^<>\n]+)>|(\S+))")
_SCHEME = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
# Korean puts its endings right behind a key, so only the letters of a key end it.
_TICKET = re.compile(r"(?<![A-Za-z0-9_-])[A-Z][A-Z0-9_]*-[0-9]+(?![A-Za-z0-9_]|-[A-Za-z0-9])")
_NAME = re.compile(r"[^\W\d][\w.$:/-]{2,}(?:\(\))?")


def with_documents(pack: Pack, shared: tuple[tuple[str, RelationMeaning], ...] = ()) -> Pack:
    """`pack` with the type of a document and what it may name; `shared` is what the catalogue says of that relation.

    A pack without a source of documents stays as it is.
    """
    kinds = {k for k, spec in pack.evidence_kinds.items() if spec.adapter == ADAPTER}
    if not (kinds and pack.node_types and pack.rels):
        return pack
    own = pack.node_types.get(DOCUMENT) or NodeTypeSpec(DOCUMENT, "문서", {}, writer="tool", part=_TEXT, original=FOLLOW)
    types = {**pack.node_types, DOCUMENT: own}
    ends = [t for t, spec in types.items() if t == DOCUMENT or spec.part in (*NAMED_PARTS, _WORK)]
    rel = pack.rels.get(NAMES) or RelSpec(NAMES, "참조", (), (), shared=shared)
    known = rel.pairs if rel.pairs is not None else {(a, b): rel.writer for a in rel.src for b in rel.dst}
    pairs = {**{(DOCUMENT, end): "tool" for end in ends}, **known}
    rel = replace(rel, src=tuple(dict.fromkeys(a for a, _ in pairs)), dst=tuple(dict.fromkeys(b for _, b in pairs)), pairs=pairs)
    allowed = {
        k: replace(spec, node_types=(*spec.node_types, DOCUMENT))
        if k in kinds and spec.node_types and not {_ANY_TYPE, DOCUMENT} & set(spec.node_types) else spec
        for k, spec in pack.evidence_kinds.items()}
    titled = any(rule.kind == "title_words" and (not rule.node_types or {_ANY_TYPE, DOCUMENT} & set(rule.node_types)) for rule in pack.term_rules)
    rules = pack.term_rules if titled else (*pack.term_rules, TermRuleSpec("title_words", (DOCUMENT,)))  # found by the words of its title
    return replace(pack, node_types=types, rels={**pack.rels, NAMES: rel}, evidence_kinds=allowed, term_rules=rules)


def is_mention(table: str, row: Mapping[str, Any]) -> bool:
    """A relation that the program read from the text of a document. It holds nothing: it goes with what it names."""
    return table == "edge" and row["rel"] == NAMES and row["origin"] == "extract" and row["confidence"] != "confirmed" and (
        str(row["src"]).startswith(f"{DOCUMENT}."))


@dataclass(frozen=True)
class Block:
    """One passage: the id that it is stored under, its heading path, its text, and the text without examples and comments."""

    chunk_id: str
    section: str
    text: str
    said: str


def _hidden(lines: list[str]) -> Iterator[str]:
    """The lines with those of a block of code made unreadable. A line stays empty, a heading or neither: the cut stays the same."""
    fence = ""
    for line in lines:
        mark = _FENCE.match(line)
        inside = bool(fence or mark)
        yield "." if inside and line.strip() and not _HEADING.match(line) else line
        if mark and not fence:
            fence = mark[1]
        elif mark and mark[1].startswith(fence) and not line.strip().strip(fence[0]):
            fence = ""


def blocks_of(source: str, path: str, text: str) -> list[Block]:
    """The passages of a document in its order, as `chunk_markdown_sections` cuts them."""
    lines = text.replace("\r\n", "\n").split("\n")
    quiet = "\n".join(_hidden(lines))
    quiet = _COMMENT.sub(
        lambda found: "\n".join("." * max(1, len(line)) if line.strip() and not _HEADING.match(line) else line for line in found[0].split("\n")), quiet)
    whole, said = (chunk_markdown_sections(source, path, t) for t in (text, quiet))
    if len(whole) != len(said):
        return [Block(c.chunk_id, str(c.locator["section"]), c.text, "") for c in whole]
    return [Block(c.chunk_id, str(c.locator["section"]), c.text, q.text) for c, q in zip(whole, said, strict=True)]


def title_of(text: str) -> str:
    """The first heading, "" without one."""
    return next((heading.title for _, heading in sorted(outline_of(text.replace("\r\n", "\n").removeprefix("\ufeff")).headings.items())), "")


def below(section: str, title: str) -> bool:
    return section == title or section.startswith(f"{title} > ")


def plain_path(path: str) -> str:
    """One spelling for one file: two computers may write the same letters differently."""
    return unicodedata.normalize("NFC", path)


def path_below(folder: str, path: str) -> str:
    """`path` as it is written in `folder`, without `.` and `..`; both with `/`."""
    parts: list[str] = []
    for part in f"{folder}/{path}".split("/"):
        if part == ".." and parts and parts[-1] != "..":
            parts.pop()
        elif part not in ("", "."):
            parts.append(part)
    return plain_path(("/" if folder.startswith("/") else "") + "/".join(parts))


def linked_paths(said: str, folder: str) -> list[str]:
    """The files that the links of a passage lead to; `folder` is the full path of the folder that the document is in."""
    plain = _SPAN.sub(lambda m: "." * len(m[0]), said)
    given = [m[1] or m[2] for m in _LINK.finditer(plain)]
    given += [m[1] or m[2] for line in plain.split("\n") if (m := _DEFINED.match(line))]
    found = []
    for target in given:
        path = urllib.parse.unquote(re.split(r"[?#]", target, maxsplit=1)[0])
        if path and not _SCHEME.match(target) and not path.startswith(("/", "\\")):  # what `/` starts from, only a web server knows
            found.append(path_below(folder, path))
    return found


def ticket_keys(said: str) -> list[str]:
    return _TICKET.findall(said)


def quoted_names(said: str) -> list[str]:
    """What stands in backticks and can be a name; `save()` means `save`."""
    return [name.removesuffix("()") for m in _SPAN.finditer(said) if _NAME.fullmatch(name := m[2].strip())]


def names_of(node: Mapping[str, Any], attrs: Mapping[str, Any]) -> Collection[str]:
    """The names that a row of code or a table is called by."""
    return {str(name) for name in (node["label"], attrs.get("symbol")) if name}
