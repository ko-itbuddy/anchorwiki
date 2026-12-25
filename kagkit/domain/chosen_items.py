"""The file in which a person reads, corrects and approves the items that go into a new wiki.

It is Markdown with one section for each item and each relation, and it holds every text that goes over, whole. The new wiki is
made of this file and of the pack, so what does not stand here cannot go. Read as plain text it hides nothing: characters that
nobody sees are taken out when it is written and again when it is read.

    ## policy_rule.1

    - type: policy_rule
    - label: Refunds within a day
    - summary: The first line
      > and one more line
"""

from __future__ import annotations

import unicodedata
from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field, replace

FILE = "chosen-items.md"
# The heading above all items, so that the place of each one, which every answer cites, says it.
TITLES = {"ko": "다른 위키에서 옮김, 여기서 확인 안 함", "en": "From another wiki, not checked here"}
RELATION = "relation"  # the first part of the heading of a relation
_TYPE, _LABEL, _SUMMARY = "type", "label", "summary"
_FROM, _REL, _TO = "from", "relation", "to"
FIXED = (_TYPE, _LABEL, _SUMMARY)  # an attribute of such a name has no line of its own
_MORE = "  >"


@dataclass(frozen=True)
class Item:
    id: str
    type: str
    label: str
    summary: str
    attrs: dict[str, str] = field(default_factory=dict)

    def texts(self) -> tuple[str, ...]:
        return self.label, self.summary, *self.attrs.values()


@dataclass(frozen=True)
class Relation:
    src: str
    rel: str
    dst: str


@dataclass(frozen=True)
class Chosen:
    language: str
    packs: tuple[str, ...]  # names of packs that come with the program
    items: tuple[Item, ...]
    relations: tuple[Relation, ...] = ()


# Default_Ignorable_Code_Point of Unicode 16.0.0, 4174 code points: https://www.unicode.org/Public/16.0.0/ucd/DerivedCoreProperties.txt
IGNORABLE = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C), (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180F), (0x200B, 0x200F), (0x202A, 0x202E),
    (0x2060, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F), (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8), (0x1BCA0, 0x1BCA3),
    (0x1D173, 0x1D17A), (0xE0000, 0xE0FFF),
)
_HIDDEN = frozenset(chr(n) for first, last in IGNORABLE for n in range(first, last + 1)) | {"\u2800", "\ufffc"}  # and the Braille sign without a dot, and the place of an object that is not there
_LINE_ENDS = dict.fromkeys(map(ord, "\u2028\u2029\u0085\v\f"), "\n")


def _shown(sign: str) -> str:
    """The sign as a reader sees it: every kind of space is a space, and what has no shape or no meaning is nothing."""
    kind = unicodedata.category(sign)
    if kind == "Zs":
        return " "
    return sign if sign in "\n\t" or kind not in ("Cc", "Cf", "Co", "Cs", "Cn") and sign not in _HIDDEN else ""


def visible(text: str) -> str:
    """The text as a reader sees it, without spaces at the end of a line."""
    text = text.replace("\r\n", "\n").replace("\r", "\n").translate(_LINE_ENDS)
    return "\n".join(line.rstrip() for line in "".join(map(_shown, text)).split("\n")).strip()


def language_of(texts: Iterable[str]) -> str:
    return "ko" if any("\uac00" <= c <= "\ud7a3" for text in texts for c in text) else "en"


def numbered_anew(chosen: Chosen) -> tuple[Chosen, int]:
    """Ids by type and place, so that no number tells of an item that was taken out. The count is of relations that lost an end."""
    count: Counter[str] = Counter()
    new: dict[str, str] = {}
    for item in chosen.items:
        count[item.type] += 1
        new[item.id] = f"{item.type}.{count[item.type]}"
    both = [r for r in chosen.relations if r.src in new and r.dst in new]
    relations = sorted({(new[r.src], r.rel, new[r.dst]) for r in both}, key=lambda r: (_place(r[0]), r[1], _place(r[2])))
    items = tuple(replace(item, id=new[item.id]) for item in chosen.items)
    return replace(chosen, items=items, relations=tuple(Relation(*r) for r in relations)), len(chosen.relations) - len(both)


def _place(item_id: str) -> tuple[str, int]:
    kind, _, number = item_id.rpartition(".")
    return kind, int(number)


def relation_heading(number: int) -> str:
    return f"{RELATION}.{number}"


def section_of(chosen: Chosen, heading: str) -> str:
    """The place of an item or relation as a document source names it."""
    return f"{TITLES[chosen.language]} > {heading}"


def _line(name: str, text: str) -> list[str]:
    first, *more = text.split("\n")
    return [f"- {name}: {first}".rstrip(), *(f"{_MORE} {line}".rstrip() for line in more)]


def written(chosen: Chosen) -> str:
    lines = [f"# {TITLES[chosen.language]}", "", *_line("pack", ", ".join(chosen.packs))]
    for item in chosen.items:
        lines += ["", f"## {item.id}", "", *_line(_TYPE, item.type), *_line(_LABEL, item.label), *_line(_SUMMARY, item.summary)]
        for name, text in item.attrs.items():
            lines += _line(name, text)
    for number, one in enumerate(chosen.relations, 1):
        lines += ["", f"## {relation_heading(number)}", "", *_line(_FROM, one.src), *_line(_REL, one.rel), *_line(_TO, one.dst)]
    return "\n".join(lines) + "\n"


@dataclass
class _Section:
    at: int
    heading: str
    fields: dict[str, list[str]] = field(default_factory=dict)

    def text(self, name: str) -> str:
        return visible("\n".join(self.fields.get(name, [])))


def _sections(lines: Sequence[str]) -> list[_Section]:
    """The first one is what stands above all items. ValueError names the first line that is none of this form."""
    found, last = [_Section(1, "")], ""
    for at, line in enumerate(lines, 1):
        here = found[-1]
        if not line.strip():
            continue
        if line.startswith("# ") and at == 1:
            here.heading = line.removeprefix("# ").strip()
        elif line.startswith("## "):
            found.append(_Section(at, line.removeprefix("## ").strip()))
            last = ""
        elif line.startswith("- ") and ":" in line:
            last, _, text = line.removeprefix("- ").partition(":")
            if last in here.fields:
                raise ValueError(f"line {at}: {last!r} stands twice under {here.heading!r}")
            here.fields[last] = [text.removeprefix(" ")]
        elif line.startswith(_MORE) and last:
            here.fields[last].append(line.removeprefix(_MORE).removeprefix(" "))
        else:
            raise ValueError(f"line {at} belongs to no item: write '- name: text' below a heading '## type.1', and each further line of a text "
                             f"behind '{_MORE} '")
    return found


def _item(section: _Section) -> Item:
    if wanted := [name for name in FIXED if name not in section.fields]:
        raise ValueError(f"line {section.at}: {section.heading!r} has no line '- {wanted[0]}:'")
    kind, label = section.text(_TYPE), section.text(_LABEL)
    if section.heading.rpartition(".")[0] != kind:
        raise ValueError(f"line {section.at}: the heading {section.heading!r} and the type {kind!r} do not go together")
    if not label:
        raise ValueError(f"line {section.at}: {section.heading!r} has no label; to leave the item out, delete its whole section")
    attrs = {name: text for name in section.fields if name not in FIXED and (text := section.text(name))}
    return Item(section.heading, kind, label, section.text(_SUMMARY), attrs)


def read(text: str) -> Chosen:
    """What the file says now, with whatever the person changed. ValueError says which line cannot be read."""
    head, *sections = _sections(text.removeprefix("\ufeff").replace("\r\n", "\n").split("\n"))
    language = next((name for name, title in TITLES.items() if title == head.heading), "")
    if not language:
        raise ValueError(f"line 1 is not '# {TITLES['ko']}' or '# {TITLES['en']}': this is no file of split.py, or its heading was changed")
    if other := set(head.fields) - {"pack"}:
        raise ValueError(f"{min(other)!r} stands above the first item, where only '- pack:' may stand")
    items: list[Item] = []
    relations: list[Relation] = []
    for section in sections:
        if section.heading.startswith(f"{RELATION}."):
            if set(section.fields) != {_FROM, _REL, _TO}:
                raise ValueError(f"line {section.at}: {section.heading!r} needs the lines from, relation and to, and no other")
            relations.append(Relation(section.text(_FROM), section.text(_REL), section.text(_TO)))
        else:
            items.append(_item(section))
    if twice := [i for i, n in Counter(item.id for item in items).items() if n > 1]:
        raise ValueError(f"{twice[0]!r} is the heading of more than one item")
    packs = tuple(name for part in head.text("pack").split(",") if (name := part.strip()))
    if not packs or not items:
        raise ValueError("the file names no pack" if items else "no item is left in the file")
    return Chosen(language, packs, tuple(items), tuple(relations))
