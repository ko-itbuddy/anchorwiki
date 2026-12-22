"""Statements of MyBatis mapper files as plain SQL, with every branch of their dynamic parts."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field, replace
from xml.parsers import expat

from kagkit.adapters.table_access.sql import hole

STATEMENTS = ("select", "insert", "update", "delete")
_MAX_VARIANTS = 40


class XmlUnread(ValueError):
    pass


@dataclass
class Element:
    tag: str
    attrs: dict[str, str]
    line: int
    line_end: int = 0
    parts: list[Element | str] = field(default_factory=list)

    def below(self) -> Iterator[Element]:
        for part in self.parts:
            if isinstance(part, Element):
                yield part
                yield from part.below()


@dataclass(frozen=True)
class Texts:
    """What a statement can send to the database, with `?` for a bound value."""

    full: tuple[str, ...]  # all optional parts on, once for each branch of `<choose>`
    single: tuple[str, ...] = ()  # one optional part at a time: some exclude each other
    unsure: str = ""


@dataclass(frozen=True)
class MapperStatement:
    namespace: str
    id: str
    tag: str
    file: str
    line: int
    line_end: int
    texts: Texts


def parse_xml(source: str) -> Element:
    """Root element. A file that declares its own entities is refused, not expanded."""
    parser = expat.ParserCreate()
    parser.buffer_text = True
    top = Element("", {}, 0)
    open_elements = [top]

    def start(tag: str, attrs: dict[str, str]) -> None:
        made = Element(tag, attrs, parser.CurrentLineNumber)
        open_elements[-1].parts.append(made)
        open_elements.append(made)

    def end(_: str) -> None:
        open_elements.pop().line_end = parser.CurrentLineNumber

    def entity(*_: object) -> None:
        raise XmlUnread("declares entities")

    parser.StartElementHandler, parser.EndElementHandler = start, end
    parser.CharacterDataHandler = lambda text: open_elements[-1].parts.append(text)
    parser.EntityDeclHandler = entity
    try:
        parser.Parse(re.sub(r"^\s*<\?xml[^>]*\?>", lambda m: "\n" * m.group().count("\n"), source), True)
    except expat.ExpatError as error:
        raise XmlUnread("syntax error") from error
    return next(p for p in top.parts if isinstance(p, Element))


class Mappers:
    """All mapper files of one source: a statement may include a fragment of another file."""

    def __init__(self) -> None:
        self._files: list[tuple[str, Element]] = []
        self._fragments: dict[str, list[Element]] = {}

    def add(self, file: str, root: Element) -> None:
        self._files.append((file, root))
        for element in root.below():
            if element.tag == "sql":
                self._fragments.setdefault(f"{root.attrs.get('namespace', '')}.{element.attrs.get('id', '')}", []).append(element)

    def statements(self) -> Iterator[MapperStatement]:
        for file, root in self._files:
            namespace = root.attrs.get("namespace", "")
            nested = {e.attrs.get("id", "") for e in root.below() if e.tag == "resultMap" and any("select" in x.attrs for x in e.below())}
            for element in root.below():
                if element.tag not in STATEMENTS:
                    continue
                name = element.attrs.get("id", "")
                yield self._statement(file, namespace, name, element, element.attrs.get("resultMap", "") in nested and "resultMap" in element.attrs)
                for key in element.below():
                    if key.tag == "selectKey":
                        yield self._statement(file, namespace, name, key, False)

    def _statement(self, file: str, namespace: str, name: str, element: Element, nested: bool) -> MapperStatement:
        texts = self.texts(element, namespace)
        if nested:
            texts = replace(texts, unsure=texts.unsure or "its result map runs other statements")
        tag = "select" if element.tag == "selectKey" else element.tag
        return MapperStatement(namespace, name, tag, file, element.line, element.line_end, texts)

    def texts(self, element: Element, namespace: str) -> Texts:
        renderer = _Renderer(self._fragments, namespace)
        full = [renderer.render(element, None, 0)]
        branches = max(renderer.branches, 1)
        full += [renderer.render(element, None, k) for k in range(1, branches)]
        if renderer.optional * branches > _MAX_VARIANTS:
            return Texts(tuple(dict.fromkeys(full)), (), renderer.unsure)
        single = [renderer.render(element, n, k) for n in range(renderer.optional) for k in range(branches)]
        return Texts(tuple(dict.fromkeys(full)), tuple(dict.fromkeys(single)), renderer.unsure)


class _Renderer:
    def __init__(self, fragments: dict[str, list[Element]], namespace: str) -> None:
        self.fragments, self.namespace = fragments, namespace
        self.unsure = ""
        self.branches = self.optional = self._holes = 0

    def render(self, element: Element, only: int | None, branch: int) -> str:
        """`only`: None = every `<if>` on, -1 = none, n = just the n-th."""
        self.only, self.branch, self._seen = only, branch, 0
        text = self._inside(element, self.namespace, ())
        self.optional = max(self.optional, self._seen)
        return re.sub(r"\s+", " ", text).strip()

    def _values(self, text: str) -> str:
        def variable(_: re.Match[str]) -> str:
            self._holes += 1
            return hole(self._holes)

        return re.sub(r"\$\{[^}]*\}", variable, re.sub(r"#\{[^}]*\}", "?", text))

    def _inside(self, element: Element, namespace: str, opened: tuple[str, ...]) -> str:
        return "".join(
            self._values(p) if isinstance(p, str) else self._element(p, namespace, opened) for p in element.parts
        )

    def _element(self, element: Element, namespace: str, opened: tuple[str, ...]) -> str:
        tag, attrs = element.tag, element.attrs
        if tag in ("selectKey", "bind", "property"):
            return " "
        if tag == "include":
            return self._include(attrs.get("refid", ""), namespace, opened)
        if tag == "if":
            number, self._seen = self._seen, self._seen + 1
            return f" {self._inside(element, namespace, opened)} " if self.only is None or self.only == number else " "
        if tag == "choose":
            cases = [p for p in element.parts if isinstance(p, Element)]
            self.branches = max(self.branches, len(cases))
            return f" {self._inside(cases[min(self.branch, len(cases) - 1)], namespace, opened)} " if cases else " "
        inside = self._inside(element, namespace, opened).strip()
        if tag in ("where", "set", "trim"):
            prefix, before, after = {
                "where": ("WHERE", "AND |OR ", ""), "set": ("SET", "", ","),
            }.get(tag, (attrs.get("prefix", ""), attrs.get("prefixOverrides", ""), attrs.get("suffixOverrides", "")))
            return f" {self._trimmed(inside, prefix, before, after, attrs.get('suffix', ''))} "
        if tag == "foreach":
            return f" {attrs.get('open', '')}{inside}{attrs.get('close', '')} "
        self.unsure = f"unknown element {tag}" if re.fullmatch(r"\w{1,30}", tag) else "unknown element"
        return " "

    @staticmethod
    def _trimmed(text: str, prefix: str, before: str, after: str, suffix: str) -> str:
        for word in filter(None, before.split("|")):
            if re.match(re.escape(word.strip()) + (r"\b" if word.strip()[-1:].isalnum() else ""), text, re.IGNORECASE):
                text = text[len(word.strip()):]
                break
        for word in filter(None, after.split("|")):
            if text.upper().endswith(word.strip().upper()):
                text = text[: -len(word.strip())]
                break
        return f"{prefix} {text} {suffix}" if text.strip() else ""

    def _include(self, name: str, namespace: str, opened: tuple[str, ...]) -> str:
        full = name if name in self.fragments else f"{namespace}.{name}"
        found = self.fragments.get(full, [])
        if len(found) != 1 or full in opened or "${" in name:
            self.unsure = "an included fragment was not found"
            return f" {hole(0)} "
        return f" {self._inside(found[0], full.rpartition('.')[0], (*opened, full))} "
