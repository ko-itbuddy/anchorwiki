"""Names that are written as one piece: `word-word`, `a.b`, `a/b`, `a::b`, `a_b`, `CamelCase`, and quoted words.

Such a name is one word of a question. A text that holds its parts here and there does not hold the name.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property, lru_cache

from gungye_wiki.domain.alignment import content_words, names_in, squeeze, strip_korean_particle
from gungye_wiki.domain.qualified_name import id_without_types, without_types

_WORD = "[A-Za-z0-9가-힣_]+"
# A place in an address that takes any value: `{orderId}`, `${id}`, `<name>`, `[slug]`, `:id`, and `{}` as the map writes it.
_ANY_VALUE = r"(?:\$?\{[^{}\s]{0,99}\}|<[^<>\s]{1,99}>|\[{1,2}[^\[\]\s]{1,99}\]{1,2}|:[A-Za-z_][A-Za-z0-9_]{0,99})"
# A word is read from its beginning and whole. A Korean one may follow a place such as `/:id` without a space.
_WHOLE = r"(?:(?<![A-Za-z0-9가-힣_])|(?<=[A-Za-z0-9_])(?=[가-힣]))" + _WORD + "+"
_JOINED = re.compile(rf"(?:{_WHOLE}|(?<=/){_ANY_VALUE})(?:(?:::|->|[-‐‑./\\#]){_WORD}+|/{_ANY_VALUE})+")
_PIECE = re.compile(rf"(?:(?<=/)|^){_ANY_VALUE}|::|->|[-‐‑./\\#_]|[A-Za-z0-9가-힣]+")
_PLACE = re.compile(_ANY_VALUE)
_IN_ADDRESS = re.compile(rf"(?<=/){_ANY_VALUE}")
# What was typed goes on right behind the name that was read, or began before it: that name is not what was asked for.
_GOES_ON = re.compile(r"/(?!\*\*)(?:\.\w|[^\s/.,;!?)\]}>\"'`’”」』])|[-.,;:~+]?\$?\{|<[A-Za-z]|\[[^\s\]]|:[A-Za-z]")
_BEGAN_BEFORE = re.compile(r"[}\]>]/$|[~$%]$")
_HUMP = re.compile(r"(?<=[a-z0-9])(?=[A-Z])")
_KEY = re.compile("([A-Za-z]+)([0-9][A-Za-z0-9]*)")  # `v2`, `C3`, `utf8`, also written `utf-8`
# An apostrophe inside a word opens and closes nothing.
_QUOTED = re.compile(r"\"([^\"\n]+)\"|“([^”\n]+)”|`([^`\n]+)`|‘([^’\n]+)’|(?<!\w)'([^'\n]+)'(?![A-Za-z0-9])|「([^」\n]+)」|『([^』\n]+)』")
_EITHER = re.compile("(?:[A-Za-z]+|[가-힣]+)/(?:[A-Za-z]+|[가-힣]+)")
# A slash at the start of the question or behind a space, a quote or a bracket begins an address: `/api/cart` is no "api or cart".
_STARTS_PATH = r"(?<![^\s\"'`(\[“‘「『])/"
_SLASH_AHEAD = re.compile(_STARTS_PATH + "$")
_ONE_PART_PATH = re.compile(_STARTS_PATH + r"([A-Za-z][A-Za-z0-9_]*)(?![A-Za-z0-9_/]|[.\-]\w)")
_HANGUL_END = re.compile("(?<=[A-Za-z0-9])[가-힣]+$")
_ENDINGS = frozenset(
    "이었습니다 이었다 이므로 이지만 인데 마다 하고 에서 에게 으로 까지 부터 처럼 보다 이라 이고 이며 이나 입니다 이다 라고 라는 은 는 이 가 을 를 의 에 로 와 과 도 만 다 란 인 임".split()
)
_LONGEST = max(map(len, _ENDINGS))
_IN_NAME = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")
# Behind a name these go on with it: another name. Behind a number only digits do: `fix/AB-12-oven` is about AB-12.
_GOES_ON_JOINED = re.compile(r"(?:-[A-Za-z0-9_]+)+")
_GOES_ON_NUMBER = re.compile(r"(?:-[0-9]+)+(?![A-Za-z0-9_])")
# A number asked for by itself: behind `#` or the word of what it numbers, before such a word, or as all that is asked.
_ASKED_NUMBER = re.compile(
    r"#(\d+)(?![A-Za-z0-9_])"
    r"|(?:(?<![A-Za-z])(?:page|ticket|issue|pr|mr)|티켓|페이지|이슈)\s*(?:번호\s*)?#?(\d{2,})(?![A-Za-z0-9_]|[.,-]\d|%|원|개|명|건|일|월|년|시|분|초|회|배)"
    r"|(?<![A-Za-z0-9_.,#-])(\d{3,})\s*번\s*(?:티켓|페이지|이슈|글|문서)"
    r"|^\s*(\d{3,})[\s?.]*$",
    re.IGNORECASE,
)
# What may stand between two parts. People write `real-time`, `real time` and `realtime`, or `Node.js` and `NodeJS`: side by
# side is held, here and there is not. Beside a single letter a space is too little: `a 1 day` is no `A-1`.
_SIGNS = r"[-‐‑_/:\#.>]{0,2}"
_BETWEEN = {"joined": rf"(?:{_SIGNS}|\s)", "letter": _SIGNS, "/": r"[/\\]", "quoted": r"[\W_]{1,4}", "apart": r"\s?"}
_KIND = {"‐": "-", "‑": "-", "::": ".", "->": ".", "#": ".", "\\": "/"}


@dataclass(frozen=True)
class Name:
    typed: str  # without a particle behind it
    start: int
    end: int
    parts: tuple[str, ...]  # small letters, those that stand side by side
    pieces: tuple[str, ...]
    between: tuple[str, ...]
    cut: bool = False  # more was typed than this

    @property
    def goes_beyond_words(self) -> bool:
        """The words in it are not things of their own: `/orders/{id}` is no `orders`."""
        return self.cut or any(_PLACE.fullmatch(piece) for piece in self.pieces)

    @property
    def key(self) -> str:
        return self.typed.lower()

    @cached_property
    def pattern(self) -> re.Pattern[str]:
        return _pattern(self.pieces, self.between)

    @property
    def is_number(self) -> bool:
        """A ticket, page or such number: digits alone, or a word and digits joined by `-`."""
        return self.pieces[-1].isdigit() and (len(self.pieces) == 1 or self.between[-1] == "-")

    def in_text(self, text: str) -> str:
        """How `text` writes this name: by itself, or else inside a longer name that only holds it; "" when not at all."""
        text = unicodedata.normalize("NFC", text)
        longer = ""
        for found in self.pattern.finditer(text) if len(text) >= len(self.pieces) else ():
            if not (around := self._longer(text, *found.span())):
                return found.group()
            longer = longer or around
        return longer

    def is_other(self, written: str) -> bool:
        """Whether `written`, a result of `in_text`, is another name that holds this one."""
        spans = [found.span() for found in self.pattern.finditer(written)]
        return bool(spans) and all(self._longer(written, *span) for span in spans)

    def _longer(self, text: str, start: int, end: int) -> str:
        """The longer name of which `text[start:end]` is only a part, or ""."""
        if not set(self.between) <= {"-", ".", "/", "_", "hump"}:  # quoted words and words written together
            return ""
        first = start
        if not (self.is_number and len(self.pieces) > 1) and text[start - 1 : start] == "-" and text[max(0, start - 2) : start - 1] in _IN_NAME:
            while first and text[first - 1] in _IN_NAME:
                first -= 1
        behind = (_GOES_ON_NUMBER if self.is_number else _GOES_ON_JOINED).match(text, end)
        return text[first : behind.end() if behind else end] if behind or first < start else ""

    def other_number(self, text: str) -> str:
        """Another number of the same kind that `text` writes where it does not write this one: `AB-13` for `AB-12`."""
        if not self.is_number or (written := self.in_text(text)) and not self.is_other(written):
            return ""
        if len(self.pieces) < 2:  # written as a number is asked: `#12`, `page 4411`
            return next((n.typed for n in asked_numbers(text, ()) if n.typed != self.typed), "")
        head = self.typed[: -len(self.pieces[-1])]
        found = re.finditer(rf"(?<![A-Za-z0-9_]){re.escape(head)}([0-9]+)(?![A-Za-z0-9_])", text, re.IGNORECASE)
        return next((m.group() for m in found if m[1] != self.pieces[-1]), "")


def another_number(numbers: Collection[Name], text: str) -> str:
    """Another number that `text` writes, of the kind of one asked for; none where it writes one of those asked for."""
    if any((written := number.in_text(text)) and not number.is_other(written) for number in numbers):
        return ""
    return next(filter(None, (number.other_number(text) for number in numbers)), "")


def _name(typed: str, start: int, end: int, pieces: Sequence[str], between: Sequence[str], cut: bool = False) -> Name:
    runs: list[list[str]] = [[]]
    for piece in pieces:
        if _PLACE.fullmatch(piece):
            runs.append([])
        else:
            runs[-1].append(piece.lower())
    longest = max(runs, key=len)
    return Name(typed, start, end, tuple(longest), tuple(pieces), tuple(between), cut)


def _pattern(pieces: Sequence[str], between: Sequence[str]) -> re.Pattern[str]:
    between = [
        kind if kind in _BETWEEN else "letter" if any(len(p) == 1 and p.isalpha() for p in pieces[n : n + 2]) else "joined" for n, kind in enumerate(between)]
    written = [_ANY_VALUE if _PLACE.fullmatch(piece) else re.escape(piece) for piece in pieces]
    body = written[0] + "".join(_BETWEEN[kind] + piece for kind, piece in zip(between, written[1:]))
    if len(pieces) == 1 and pieces[0].isdigit():  # an amount, a time or a part of a longer figure is not the number
        return re.compile(rf"(?<![A-Za-z0-9_])(?<![0-9][.,:]){body}(?![A-Za-z0-9_]|[.,:][0-9]|\s?%|원|개|명|건|일|월|년|시|분|초|회|배)")
    before = "(?<=/)" if _PLACE.fullmatch(pieces[0]) else "(?<![A-Za-z0-9_])" if pieces[0][0].isascii() else ""
    last = pieces[-1][-1]
    after = "" if _PLACE.fullmatch(pieces[-1]) else r"(?![A-Za-z0-9_]|\.[0-9])" if last.isdigit() else "(?:e?s)?(?![A-Za-z0-9_])" if last.isascii() else ""
    return re.compile(before + body + after, re.IGNORECASE)


def _split(typed: str) -> tuple[list[str], list[str]]:
    """The parts of a joined name and what stands between them."""
    parts: list[str] = []
    between: list[str] = []
    sign = ""
    for piece in _PIECE.findall(typed):
        if _PLACE.fullmatch(piece):
            if parts:
                between.append(sign or "/")
            parts.append(piece)
            sign = ""
            continue
        if not piece[0].isalnum():
            sign = sign or _KIND.get(piece, piece)
            continue
        for n, part in enumerate(_HUMP.split(piece)):
            if parts:
                between.append("hump" if n else sign or "-")
            parts.append(part)
        sign = ""
    return parts, between


def _without_particle(typed: str) -> str:
    if typed[-1] in "}]>":
        return typed
    if (bare := _HANGUL_END.sub("", typed)) != typed:
        return bare  # `word-word는`
    last = re.split(r"[-‐‑./\\#:>_]", typed)[-1]
    return typed[: len(typed) - len(last) + len(strip_korean_particle(last))]


def exact_names(question: str) -> list[Name]:
    """The names in a question, in its order. Numbers, dates and amounts are none, and no sign with a space beside it joins."""
    return [name for name in _names(question) if not _EITHER.fullmatch(name.typed)]


def asked_numbers(question: str, names: Collection[Name]) -> list[Name]:
    """The numbers without a word joined to them that a question asks for: `#12`, `page 4411`, `4411 티켓`."""
    found = []
    for m in _ASKED_NUMBER.finditer(question):
        start, end = m.span(m.lastindex or 0)
        if not any(name.start < end and start < name.end for name in names):
            found.append(_name(m[m.lastindex or 0], start, end, [m[m.lastindex or 0]], []))
    return found


def either_or(question: str) -> list[Name]:
    """`A/B` of plain words in a question: A or B, two words, though a text that has it as typed holds them best."""
    return [name for name in _names(question) if _EITHER.fullmatch(name.typed)]


def _names(question: str) -> list[Name]:
    found: list[Name] = []
    taken: list[tuple[int, int]] = []
    for m in _QUOTED.finditer(question):
        inside = next(g for g in m.groups() if g is not None)
        words = re.findall(rf"(?<=/){_ANY_VALUE}|[A-Za-z0-9가-힣]+", inside)
        if len(inside.split()) > 1 and len(words) > 1:
            found.append(_name(inside.strip(), m.start(), m.end(), words, ["quoted"] * (len(words) - 1)))
            taken.append(m.span())
    for m in re.finditer(rf"{_JOINED.pattern}|{_WORD}", question):
        if any(start < m.end() and m.start() < end for start, end in taken):
            continue
        # The end of a sentence without a space behind it joins nothing.
        at = m.start()
        for typed in re.split(r"(?<=[가-힣])\.(?=[가-힣])", m.group()):
            start, at = at, at + len(typed) + 1
            name = _without_particle(typed)
            parts, between = _split(name)
            if key := _KEY.fullmatch(name):
                parts, between = list(key.groups()), ["hump"]
            words = [part for part in parts if not _PLACE.fullmatch(part)]
            path = _SLASH_AHEAD.search(question[max(0, start - 2) : start])
            if len(parts) < 2 or not words or not (path or re.search("[A-Za-z가-힣]", words[0])) or set(between) == {"."} and all(len(p) == 1 for p in parts):
                continue
            # Only an address goes on: `getOrders<Order>`, `$order_items` and `rows_of[0]` mean the thing itself.
            address = "/" in name or "/" in (question[start - 1 : start], question[m.end() : m.end() + 1])
            behind, before = at > m.end() and _GOES_ON.match(question, m.end()), start == m.start() and _BEGAN_BEFORE.search(question[max(0, start - 2) : start])
            cut = address and bool(behind or before)
            end = start + len(typed)
            if path:
                name, start = f"/{name}", start - 1
            found.append(_name(name, start, end, parts, between, cut))
    for m in _ONE_PART_PATH.finditer(question):  # `/cart`: one word, which no sign joins to another
        if not any(one.start < m.end() and m.start() < one.end for one in found) and not any(a < m.end() and m.start() < b for a, b in taken):
            found.append(_name(m.group(), m.start(), m.end(), [m[1]], []))
    return sorted(found, key=lambda name: name.start)


def together(question: str) -> list[Name]:
    """The Korean words of a question that may be several words written together: `예약서버` is `예약 서버` too."""
    found: list[Name] = []
    for word in names_in(question):
        if re.fullmatch("[가-힣]{4,10}", word) and (m := re.search(rf"(?<![A-Za-z0-9가-힣_]){word}[가-힣]*", question)):
            found.append(_name(word, m.start(), m.end(), list(word), ["apart"] * (len(word) - 1)))
    return found


def cuts(word: str) -> list[tuple[str, ...]]:
    """Every way to cut a word into two or more parts of two or more syllables."""
    return [(word[:n], *more) for n in range(2, len(word) - 1) for more in [(word[n:],), *cuts(word[n:])]]


def rest_of(question: str, names: Collection[Name]) -> str:
    """The question with a gap of the same length where these names stand."""
    for name in names:
        question = question[: name.start] + " " * (name.end - name.start) + question[name.end :]
    return question


def words_with(question: str, names: Sequence[Name]) -> list[str]:
    """The content words of a question in which each of these names is one word."""
    out: list[str] = []
    at = 0
    for name in names:
        out += [*content_words(question[at : name.start]), name.key]
        at = name.end
    return list(dict.fromkeys([*out, *content_words(question[at:])]))


@lru_cache(maxsize=64)
def _address(name: str) -> str:
    return _IN_ADDRESS.sub("{}", f"/{name}")[1:]


_PARTS_AN_ID = "./:#"


def keys_of_name(name: str) -> set[str]:
    """Under which of `keys_of_row` the rows stand that `is_called` finds for this name (small letters)."""
    if "{}" in (address := _address(name)):
        return {address, address.removeprefix("/")}  # older indexes kept the suffix without its slash
    return {name, name.removeprefix("/"), _last_piece(name)} - {""}


def _route_title(end: str) -> str:
    """The method and path in either route.source/METHOD /path or route.source.METHOD:/path."""
    head, sep, tail = end.partition(":/")
    return head.rpartition(".")[2] + " /" + tail if sep else end.partition("/")[2]


def exact_title(row_id: str, label: str, text: str) -> bool:
    """Whether the whole question names this label or route, including its method."""
    return _address(text) == _address(label.lower()) or (
        row_id.startswith("route.") and _address(text) == _address(_route_title(row_id.lower())))


def keys_of_row(row_id: str, label: str) -> set[str]:
    """What a row can be looked up by: its label, the last piece of its id, and every end of an address."""
    end, label = row_id.lower(), label.lower()
    keys = {label, _last_piece(end), _IN_ADDRESS.sub("{}", label)}
    if end.startswith("route."):
        for title in (label, _route_title(end)):
            keys.add(_address(title.partition(" ")[2] or title))
    if "{}" in (address := _IN_ADDRESS.sub("{}", end)):
        keys |= {address[at:] for at in range(len(address)) if at == 0 or address[at - 1] in _PARTS_AN_ID}
    return keys - {""}


def _plain(name: str) -> str:
    """An id or a name with no types behind its names; a bracket in a path holds none."""
    if "::" in name:
        return id_without_types(name)
    typed = name.endswith(")") and "/" not in name and " " not in name.partition("(")[0]
    return without_types(name) if typed else name


def _last_piece(name: str) -> str:
    name = _plain(name).rstrip(_PARTS_AN_ID)
    return name[max(map(name.rfind, _PARTS_AN_ID)) + 1:]


def written_alike(name: str, ways: Iterable[str]) -> list[str]:
    """Those of `ways` that write this name with other signs, blanks or capitals only: `fetch_order` is `fetchOrder`, `fetchOrders` is not."""
    def letters(text: str) -> str:
        return "".join(filter(str.isalnum, text)).casefold()
    return [way for way in ways if letters(way) == letters(name)]


def is_called(row_id: str, label: str, name: str) -> bool:
    """Whether `name` (small letters) is the whole label of a row, its id, or the last part of its id.

    An address is the same one whatever its places are called: `/orders/{id}` is `/orders/{orderId}` and `/orders/{}`.
    A name that begins with "/" calls a route by its whole path, whatever its method, and no route that only ends so."""
    end, label = row_id.lower(), label.lower()
    if "{}" in (address := _address(name)):
        name, end, label = address, _IN_ADDRESS.sub("{}", end), _IN_ADDRESS.sub("{}", label)
    if name.startswith("/"):
        if end.startswith("route."):
            return name in (label, label.partition(" ")[2], _route_title(end).partition(" ")[2])
        if end.startswith("description."):
            return False
        # A module may record the relative filename in its label or after its source id.
        if "." in name.rpartition("/")[2] and name[1:] in (label, end.partition("/")[2]):
            return True
    if label == name:
        return True
    return any(e.endswith(name) and e[: len(e) - len(name)][-1:] in ("", *_PARTS_AN_ID) for e in (end, _plain(end)))


def _only_endings(run: str) -> bool:
    """Whether endings alone, one behind the other, make up all of it.

    Some endings are made of others, so a pattern that repeats them tries every way to cut a long run and does not end.
    Here each place is looked at once.
    """
    reached = {0}
    for at in range(len(run)):
        if at in reached:
            reached.update(at + size for size in range(1, _LONGEST + 1) if run[at : at + size] in _ENDINGS)
    return len(run) in reached


def is_written_in(name: str, text: str) -> bool:
    """Whether a text has this id, also with a Korean particle right behind it, and not only a longer id that begins or ends with it."""
    for m in re.finditer(rf"(?<![\w.]){re.escape(name)}([가-힣]*+)(?![^\W가-힣]|[.-]\w)", text):
        if not m[1] or not re.search("[가-힣]$", name) or _only_endings(m[1]):
            return True
    return False


def joined_to(name: Name, typed: str) -> bool:
    """Whether these words of a question, which name a concept, hold the whole name."""
    return squeeze(name.typed).replace("_", "") in squeeze(typed).replace("_", "")
