"""One row for each document of a source of documents, and what a document certainly names.

The type and its relations are built in, as those of links to other knowledge bases are: a pack that a user made
need not know them, and one that has a type of this name keeps its own. Pure: the text comes from the caller.
"""

from __future__ import annotations

import itertools
import unicodedata
import urllib.parse
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from gungye_wiki.domain.chunking import chunk_markdown_sections, chunk_markdown_titles
from gungye_wiki.domain.markdown import outline_of
from gungye_wiki.domain.pack_schema import FOLLOW, NodeTypeSpec, Pack, RelationMeaning, RelSpec, TermRuleSpec

DOCUMENT, NAMES = "document", "references"
ADAPTER = "doc"
FILE_HASH = "document"  # in the anchor of the row of a document: the hash of the whole file
_CODE, _DATA, _WORK, _TEXT = "code", "data", "work", "text"
NAMED_PARTS = (_CODE, _DATA)  # what a name in backticks may mean
_ANY_TYPE = "*"

_CAPITALS, _DIGITS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ", "0123456789"
_KEY = frozenset(_CAPITALS + _DIGITS + "_")
_KEY_CHARACTERS = _KEY | frozenset(_CAPITALS.lower() + "-")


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
    """One passage: the id that it is stored under, its heading path, its text, and what the grammar finds in it."""

    chunk_id: str
    section: str
    text: str
    links: tuple[str, ...]  # where its links and link definitions lead, as they are written
    spans: tuple[str, ...]  # what stands in backticks
    said: str  # its lines without blocks of code and comments


def blocks_of(source: str, path: str, text: str, *, titles_only: bool = False) -> list[Block]:
    """The passages of a document in its order, as `chunk_markdown_sections` cuts them."""
    if titles_only:
        return [Block(c.chunk_id, str(c.locator["section"]), c.text, (), (), c.text) for c in chunk_markdown_titles(source, path, text)]
    outline = outline_of(text, inline=True)
    links: defaultdict[int, list[tuple[int, str]]] = defaultdict(list)
    spans: defaultdict[int, list[str]] = defaultdict(list)
    for order, (number, target) in enumerate(outline.links):
        links[number].append((order, target))
    for number, content in outline.spans:
        spans[number].append(content)
    return [Block(c.chunk_id, str(c.locator["section"]), c.text,
                  tuple(target for _, target in sorted(found for n in c.lines for found in links.get(n, ()))),
                  tuple(content for n in c.lines for content in spans.get(n, ())),
                  "\n".join(outline.said[n - 1] for n in c.lines))
            for c in chunk_markdown_sections(source, path, text, outline)]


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


def linked_paths(links: Iterable[str], folder: str) -> list[str]:
    """The files that links lead to; `folder` is the full path of the folder that the document is in."""
    found = []
    for target in links:
        try:
            address = urllib.parse.urlsplit(target)
        except ValueError:  # an address with a host that is none
            continue
        path = urllib.parse.unquote(address.path)
        if path and not (address.scheme or address.netloc or path.startswith(("/", "\\"))):  # what `/` starts from, only a web server knows
            found.append(path_below(folder, path))
    return found


def ticket_keys(said: str) -> list[str]:
    """Each `KEY-12` that no letter, digit, `_` or `-` stands before. A key has no grammar: it is a form of characters.

    Korean puts its endings right behind a key, so only the letters of a key end it.
    """
    found = []
    for inside, characters in itertools.groupby(said, _KEY_CHARACTERS.__contains__):
        if not inside:
            continue
        key, _, rest = "".join(characters).partition("-")
        tail = rest.lstrip(_DIGITS)
        number = rest[:len(rest) - len(tail)]
        if (number and key and key[0] in _CAPITALS and _KEY.issuperset(key)
                and (not tail or tail[0] == "-" and not tail[1:2].isalnum())):
            found.append(f"{key}-{number}")
    return found


def quoted_names(spans: Iterable[str]) -> list[str]:
    """What stands in backticks and can be a name; `save()` means `save`."""
    found = []
    for span in spans:
        name = span.strip().removesuffix("()")
        if len(name) > 2 and (name[0].isalnum() or name[0] == "_") and not name[0].isdecimal() and all(
                c.isalnum() or c in "_.$:/-" for c in name):
            found.append(name)
    return found


def names_of(node: Mapping[str, Any], attrs: Mapping[str, Any]) -> Collection[str]:
    """The names that a row of code or a table is called by."""
    return {str(name) for name in (node["label"], attrs.get("symbol")) if name}
