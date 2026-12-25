"""Who names a field, and what happens there without a value, asked of a running language server.

The field is made nullable only in the text the server holds in memory. The errors that this brings are
compared with those before, so what the check for null finds anyway is not counted. Then the text is put back.
Nothing here says "safe": what the server cannot see is listed as open, what it did not answer as unread.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from kagkit.adapters.lsp.value_tree import Piece, Spot, Unreadable, leaf_at, tree_of
from kagkit.adapters.lsp.value_words import UNKNOWN, Fault, Reader, handed_on_whole, holder_of, pieces_named
from kagkit.adapters.route_map.syntax import field as child
from kagkit.adapters.route_map.syntax import parse_loosely
from kagkit.ports.lsp import FieldUse, OpenPlace, Place, ServerFailed, ValuePlace

if TYPE_CHECKING:
    from kagkit.adapters.lsp.pool import ServerSession

LANGUAGES = ("typescript",)
_MOST_FILES = 2000  # checked for errors twice; beyond it only the files that name the field
_MOST_QUESTIONS = 4000  # about the types of what is handed on
_MOST_HOLDERS = 200

_TS_NULL = frozenset({2531, 2533, 2721, 2723, 18047, 18049})  # "is possibly null", with and without "or undefined"
_TS_TYPE = frozenset({2322, 2345})  # not assignable to a type, to a parameter


@dataclass(frozen=True)
class Edit:
    """Text put into one line of the copy in memory; `row` and `column` count as the server does, before the edit."""

    text: str  # the whole file afterwards
    row: int
    column: int
    added: int

    def before(self, row: int, character: int) -> tuple[int, int]:
        """Where a place of the edited text is in the original."""
        if row != self.row or character <= self.column:
            return row, character
        return row, max(self.column, character - self.added)


Finding = tuple[str, Spot, Spot, str]  # file, from, to, what kind of error it is


class Asking:
    """One question about one field."""

    def __init__(self, session: ServerSession) -> None:
        self.session, self.space, self.language = session, session.space, session.language
        self.unread: dict[str, None] = {}
        self._trees: dict[str, Piece | None] = {}

    def ask(self, file: str, row: int, column: int) -> FieldUse:
        if self.language not in LANGUAGES or not self.session.values:
            return FieldUse(unread=(f"no check for an empty value in {self.language}",))
        file = self.session.copy_name(file)
        places: list[ValuePlace] = []
        found: list[OpenPlace] = []
        try:
            self._load_all()
            named = self.session.references(self.session.real_name(file), row, column)
            here = {(self.session.copy_name(p.file), (p.row, p.column), (p.row, p.end_column)) for p in named if p.file}
            own = next((spot for spot in here if spot[0] == file and spot[1][0] == row and spot[1][1] <= column <= spot[2][1]), None)
            if own is None:
                return FieldUse(unread=("the server does not know the field at this place",))
            word = self._said(*own)
            places = self._places(here, word, self._new_errors(own, {f for f, _, _ in here}))
            found = [OpenPlace(p.file, p.row, p.column, p.because) for p in places if p.because == "claimed-not-null"]
            found += [*self._same_names(word, here), *self._whole_objects(own)]
        except ServerFailed as error:
            self.unread[f"the server did not answer: {error}"] = None
        if self.session.note:
            self.unread[self.session.note] = None
        return FieldUse(tuple(places), tuple(sorted(set(found), key=lambda o: (o.file, o.row, o.column))), tuple(self.unread))

    # ---- files ---------------------------------------------------------------

    def _files(self) -> list[str]:
        return self.session.source_files()

    def _load_all(self) -> None:
        """A server searches only the projects it has loaded, and it loads one with the first file of it."""
        for file in self.session.first_files():
            self.session.open_file(file)

    def _tree(self, file: str) -> Piece | None:
        if file not in self._trees:
            try:
                self._trees[file] = tree_of(self.language, file, self.space.files[file])
            except (Unreadable, KeyError):
                self._trees[file] = None
                self.unread[f"{self.session.real_name(file)}: its code cannot be read whole"] = None
        return self._trees[file]

    def _said(self, file: str, start: Spot, end: Spot) -> str:
        line = self.space.files[file].replace("\r\n", "\n").replace("\r", "\n").split("\n")[start[0]]
        return line.encode("utf-8")[start[1]:end[1]].decode("utf-8").strip("\"'")

    # ---- the errors ------------------------------------------------------------

    def _new_errors(self, own: tuple[str, Spot, Spot], named: set[str]) -> dict[str, list[Fault]]:
        file, start, end = own
        edit = _without_value(self.language, self.space.files[file], start, end)
        if edit is None:
            self.unread["the field has no written type, so the server cannot be asked what fails without a value"] = None
            return {}
        files = self._files()
        if len(files) > _MOST_FILES:
            self.unread[f"errors were looked for only in the {len(named)} files that name the field"] = None
            files = [f for f in files if f in named]
        before = self.session.errors(files, _errors_of[self.language])
        try:
            self.session.change(file, edit.text)
            after = self.session.errors(files, _errors_of[self.language], (file, edit))
        finally:
            self.session.change(file, self.space.files[file])
        found: dict[str, list[Fault]] = {}
        for (name, begins, ends, kind), _ in (Counter(after) - Counter(before)).items():
            found.setdefault(name, []).append(Fault(begins, ends, kind))
        return found

    def _places(self, here: set[tuple[str, Spot, Spot]], word: str, faults: dict[str, list[Fault]]) -> list[ValuePlace]:
        places = []
        for file in sorted({f for f, _, _ in here} | set(faults)):
            tree, name = self._tree(file), self.session.real_name(file)
            spots = [(start, end) for f, start, end in here if f == file]
            if tree is None:
                places += [ValuePlace(name, *start, end[1], "uses", UNKNOWN, "file-not-read", start[0]) for start, end in sorted(spots)]
                continue
            for fate in Reader(tree, word, faults.get(file, ())).read(spots):
                places.append(ValuePlace(
                    name, *fate.start, fate.end[1], fate.does, fate.word, fate.because, fate.seen_row, fate.function))
        return places

    # ---- what the server cannot see ----------------------------------------------

    def _same_names(self, word: str, here: set[tuple[str, Spot, Spot]]) -> list[OpenPlace]:
        """Places with the name of the field that lead to no declaration."""
        found = []
        used = [(f, start) for f, start, _ in here]
        for file in self._files():
            if word not in self.space.files[file] or (tree := self._tree(file)) is None:
                continue
            for piece in pieces_named(tree, word):
                up = piece.parent
                if (file, piece.start) in used or (file, _inside(piece).start) in used or up is not None and up.kind == "declares":
                    continue
                value = up.at.get("value") if up is not None and up.kind == "pair" and piece.is_the("key", "pair") else None
                if value is not None and any(f == file and value.start <= start <= value.end for f, start in used):
                    continue  # the field itself is put in here, and that place is listed
                if not any(self._declared(place, file, piece) for place in self._where(file, piece)):
                    found.append(OpenPlace(self.session.real_name(file), *piece.start, "same-name"))
        return found

    def _where(self, file: str, piece: Piece) -> list[Place]:
        row, column = piece.start
        return self.session.definition(self.session.real_name(file), row, column + (piece.kind == "literal"))

    def _declared(self, place: Place, file: str, piece: Piece) -> bool:
        """It leads to a declaration, not to an object that was only written down with this name."""
        if not place.file:
            return True
        name = self.session.copy_name(place.file)
        if (name, (place.row, place.column)) == (file, piece.start) or (tree := self._tree(name)) is None:
            return False
        leaf = leaf_at(tree, (place.row, place.column), (place.row, place.end_column))
        return leaf is None or not leaf.is_the("key", "pair")

    def _holders(self, own: tuple[str, Spot, Spot]) -> dict[tuple[str, Spot], Spot]:
        """(file, from) -> to of the type that declares the field, and of all types that contain or extend it."""
        found: dict[tuple[str, Spot], Spot] = {}
        waiting = [own]
        while waiting:
            file, start, end = waiting.pop()
            tree = self._tree(file)
            holder = holder_of(tree, start, end) if tree is not None else None
            if holder is None or (file, holder.start) in found:
                continue
            if len(found) >= _MOST_HOLDERS:
                self.unread["more types contain the field than were followed"] = None
                break
            found[(file, holder.start)] = holder.end
            if (name := holder.at.get("name")) is not None:
                waiting += [(self.session.copy_name(p.file), (p.row, p.column), (p.row, p.end_column))
                            for p in self.session.references(self.session.real_name(file), *name.start) if p.file]
        return found

    def _whole_objects(self, own: tuple[str, Spot, Spot]) -> list[OpenPlace]:
        holders = self._holders(own)
        if not holders:
            self.unread["the type that declares the field has no name, so objects handed on whole are not known"] = None
            return []
        found: list[OpenPlace] = []
        asked = 0
        for file in self._files():
            tree = self._tree(file)
            for name in handed_on_whole(tree) if tree is not None else ():
                if asked >= _MOST_QUESTIONS:
                    self.unread["not every object that is handed on whole was asked about"] = None
                    return found
                asked += 1
                for place in self.session.type_of(self.session.real_name(file), *name.start):
                    where = (place.row, place.column)
                    if any(self.session.copy_name(place.file) == f and start <= where <= end for (f, start), end in holders.items()):
                        found.append(OpenPlace(self.session.real_name(file), *name.start, "whole-object"))
                        break
        return found


def _inside(piece: Piece) -> Piece:
    """Where a server puts a text: behind its quotation mark."""
    return Piece("", "", (piece.start[0], piece.start[1] + 1), piece.end) if piece.kind == "literal" else piece


# ---- the languages -------------------------------------------------------------


def _without_value(language: str, code: str, start: Spot, end: Spot) -> Edit | None:
    """The text with a field that may be null, or None when no type is written there."""
    data = code.encode("utf-8")
    node = parse_loosely("typescript", data).descendant_for_point_range(start, end)
    while node is not None and node.type not in ("property_signature", "public_field_definition", "required_parameter"):
        node = node.parent
    written = child(node, "type") if node is not None else None
    if written is None or not written.named_children:
        return None
    kind = written.named_children[0]
    text = (data[:kind.start_byte] + b"(" + data[kind.start_byte:kind.end_byte] + b") | null" + data[kind.end_byte:]).decode("utf-8")
    line = data[:kind.end_byte].decode("utf-8").rpartition("\n")[2]
    return Edit(text, kind.end_point.row, len(line.encode("utf-16-le")) // 2, len("() | null"))


def _typescript_errors(session: ServerSession, file: str, edit: Edit | None) -> list[Finding]:
    answer = session.client.request("workspace/executeCommand", {
        "command": "typescript.tsserverRequest",
        "arguments": ["semanticDiagnosticsSync", {"file": (session.space.root / file).as_posix()}]})
    body = answer.get("body") if isinstance(answer, dict) and answer.get("success") is not False else None
    if not isinstance(body, list):
        raise ServerFailed("it gave no list of errors")
    found: list[Finding] = []
    for one in body:
        if one.get("category") != "error" or "start" not in one:
            continue
        code: Any = one.get("code")
        kind = "null" if code in _TS_NULL else "type" if code in _TS_TYPE else f"other {code}"
        ends = []
        for spot in (one["start"], one["end"]):
            row, character = spot["line"] - 1, spot["offset"] - 1
            if edit is not None:
                row, character = edit.before(row, character)
            ends.append(session.space.from_server(file, {"line": row, "character": character}))
        found.append((file, ends[0], ends[1], kind))
    return found


Errors = Callable[["ServerSession", str, "Edit | None"], list[Finding]]
_errors_of: dict[str, Errors] = {"typescript": _typescript_errors}
