"""Compares two answers about one ticket or page: the one to a token and the one to a sign-in in the browser.

The first holds the document as the service keeps it (ADF, storage format), the second only html made from it.
What is told are kinds and counts, never a word of the content, so that somebody can run it on real answers.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from typing import Any

from kagkit.domain.confluence_md import is_struck, storage_elements
from kagkit.domain.given_and_stored import Given, bare
from kagkit.domain.whole_html import WholeHtml

DONE, OPEN, STRUCK, PICTURE, TABLE, HEADING, CODE = SIGNS = (
    "done task", "open task", "struck text", "picture", "table", "heading", "code block",
)
_ADF = {"media": PICTURE, "mediaInline": PICTURE, "table": TABLE, "heading": HEADING, "codeBlock": CODE}
_HTML = {"s": STRUCK, "del": STRUCK, "strike": STRUCK, "img": PICTURE, "table": TABLE, "pre": CODE,
         **{f"h{level}": HEADING for level in range(1, 7)}}
_STORAGE = {"ac:image": PICTURE, "table": TABLE, **{f"h{level}": HEADING for level in range(1, 7)}}
_TASKS = {"complete": DONE, "incomplete": OPEN}
_SHOWN = ("href", "alt", "title", "datetime")


def adf_signs(node: Any) -> Counter[str]:
    found: Counter[str] = Counter()
    if isinstance(node, list):
        for one in node:
            found += adf_signs(one)
    if not isinstance(node, dict):
        return found
    kind = node.get("type")
    if kind == "taskItem":
        found[DONE if (node.get("attrs") or {}).get("state") == "DONE" else OPEN] += 1
    elif kind in _ADF:
        found[_ADF[kind]] += 1
    found[STRUCK] += any(mark.get("type") == "strike" for mark in node.get("marks") or [])
    return found + adf_signs(node.get("content"))


def storage_signs(xhtml: str) -> Counter[str]:
    found: Counter[str] = Counter()
    for element in storage_elements(xhtml):
        if element.name in _STORAGE:
            found[_STORAGE[element.name]] += 1
        elif element.name == "ac:task-status" and (state := element.text().strip()) in _TASKS:
            found[_TASKS[state]] += 1
        elif element.name == "ac:structured-macro" and element.attrs.get("ac:name") in ("code", "noformat"):
            found[CODE] += 1
        found[STRUCK] += is_struck(element)
    return found


class _Html(WholeHtml):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.said: list[str] = []
        self.signs: Counter[str] = Counter()

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        own = dict(attrs)
        self.said += [value for name in _SHOWN if (value := own.get(name))]
        if tag in _HTML:
            self.signs[_HTML[tag]] += 1
        elif tag == "input" and own.get("type") == "checkbox":
            self.signs[DONE if "checked" in own else OPEN] += 1

    def handle_data(self, data: str) -> None:
        self.said.append(data)


@dataclass(frozen=True)
class Both:
    texts: int  # in the answer to the token
    lost: Counter[str]  # kind of place -> texts that the other answer does not hold
    signs: tuple[tuple[str, int, int], ...]  # kind, by token, by sign-in; only where they differ

    @property
    def same(self) -> bool:
        return not self.lost and not self.signs

    def lines(self) -> Iterator[str]:
        yield f"texts: {self.texts} by token, {self.lost.total()} of them not in the answer to the sign-in"
        yield from (f"  lost, {kind}: {count}" for kind, count in sorted(self.lost.items()))
        yield from (f"  {kind}: {token} by token, {sign_in} by sign-in" for kind, token, sign_in in self.signs)


def both(texts: Iterable[Given], signs: Counter[str], html: str) -> Both:
    """`texts` and `signs` of the answer to the token, `html` of the one to the sign-in."""
    page = _Html()
    page.feed(html)
    page.close()
    rest = bare("\0".join(page.said))
    given = [(bare(text), kind) for text, kind, hidden in texts if not hidden and bare(text)]
    lost: Counter[str] = Counter()
    # The longest first, and each place counts once: a short text must not be found inside a long one that is still
    # to come, and a text that stands there twice has to be there twice.
    for text, kind in sorted(given, key=lambda one: -len(one[0])):
        at = rest.find(text)
        if at < 0:
            lost[kind] += 1
        else:
            rest = f"{rest[:at]}\0{rest[at + len(text):]}"
    return Both(len(given), lost, tuple(
        (kind, signs[kind], page.signs[kind]) for kind in SIGNS if signs[kind] != page.signs[kind]
    ))
