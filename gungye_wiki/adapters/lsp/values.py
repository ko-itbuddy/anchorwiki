"""Who names a field, and what happens there without a value, asked of a running language server.

The field is made nullable only in the text the server holds in memory. The errors that this brings are
compared with those before, so what the check for null finds anyway is not counted. Then the text is put back.
Nothing here says "safe": what the server cannot see is listed as open, what it did not answer as unread.
"""

from __future__ import annotations

import ast
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from gungye_wiki.adapters.lsp.launch import NULLABLE
from gungye_wiki.adapters.lsp.value_tree import Piece, Spot, Unreadable, leaf_at, tree_of
from gungye_wiki.adapters.lsp.value_words import (
    UNKNOWN, Fault, Reader, built_by_position, handed_on_whole, holder_of, pieces_named, plain_getters,
)
from gungye_wiki.adapters.route_map.syntax import field as child
from gungye_wiki.adapters.route_map.syntax import named, parse_loosely, required, text
from gungye_wiki.ports.lsp import FieldUse, OpenPlace, Place, ServerFailed, ValuePlace

if TYPE_CHECKING:
    from gungye_wiki.adapters.lsp.pool import ServerSession

LANGUAGES = ("typescript", "python", "java")
_MOST_FILES = 2000  # checked for errors twice; beyond it only the files that name the field
_MOST_QUESTIONS = 4000  # about the types of what is handed on
_MOST_HOLDERS = 200

_TS_NULL = frozenset({2531, 2533, 2721, 2723, 18047, 18049})  # "is possibly null", with and without "or undefined"
_JAVA_NULL = frozenset({  # "Potential null pointer access", as the compiler of Eclipse numbers it
    "536871831",  # what a method gives back
    "536871364",  # a local variable
    "536871864",  # a field
})
_PY_NULL = frozenset({"reportOptionalMemberAccess", "reportOptionalSubscript", "reportOptionalCall", "reportOptionalOperand",
                      "reportOptionalIterable", "reportOptionalContextManager"})
_PY_TYPE = frozenset({"reportArgumentType", "reportReturnType", "reportAssignmentType"})
_TS_TYPE = frozenset({2322, 2345})  # not assignable to a type, to a parameter


@dataclass(frozen=True)
class Edit:
    """Text put into the copy in memory. Rows and columns count as the server does, before the edit."""

    text: str  # the whole file afterwards
    puts: tuple[tuple[int, int, int], ...]  # (row, column, how much was put in there), in the order of the text

    def before(self, row: int, character: int) -> tuple[int, int]:
        """Where a place of the edited text is in the original."""
        for at_row, column, added in self.puts:
            if row == at_row and character > column:
                character = max(column, character - added)
        return row, character


Finding = tuple[str, Spot, Spot, str]  # file, from, to, what kind of error it is


class Asking:
    """One question about one field."""

    def __init__(self, session: ServerSession) -> None:
        self.session, self.space, self.language = session, session.space, session.language
        self.unread: dict[str, None] = {}
        self.built: list[OpenPlace] = []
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
            tree = self._tree(file)
            if own is None and here and tree is not None:  # the server of Java leaves out where a part of a record is declared
                leaf = leaf_at(tree, (row, column), (row, column + 1))
                own = (file, leaf.start, leaf.end) if leaf is not None and leaf.parent is not None and leaf.parent.kind == "declares" else None
            if own is None:
                return FieldUse(unread=("the server does not know the field at this place",))
            word = self._said(*own)
            holder = holder_of(tree, *own[1:]) if tree is not None else None
            getters = plain_getters(holder, word) if holder is not None and self.language == "java" else set()
            faults = self._new_errors(own, {f for f, _, _ in here}, getters)
            places = self._places(here, {word, *(self._said(*spot) for spot in here)}, faults, getters)
            found = [OpenPlace(p.file, p.row, p.column, p.because) for p in places if p.because == "claimed-not-null"]
            found += [*self._same_names(word, here), *self._whole_objects(own), *self.built]
        except ServerFailed as error:
            self.unread[f"the server did not answer: {error}"] = None
        if self.session.note:
            self.unread[self.session.note] = None
        return FieldUse(tuple(places), tuple(sorted(set(found), key=lambda o: (o.file, o.row, o.column, o.why))), tuple(self.unread))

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
        return line.encode("utf-8")[start[1]:end[1]].decode("utf-8").partition("(")[0].strip("\"'")

    # ---- the errors ------------------------------------------------------------

    def _new_errors(self, own: tuple[str, Spot, Spot], named: set[str], getters: set[str]) -> dict[str, list[Fault]]:
        file, start, end = own
        edit = _without_value(self.language, self.space.files[file], start, end, getters)
        if edit is None:
            self.unread["the field has no written type, so the server cannot be asked what fails without a value"] = None
            return {}
        files = self._files()
        if self.language == "java":  # its check does not look beyond one method, so no other file gets a new error
            files = [f for f in files if f in named]
        elif len(files) > _MOST_FILES:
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

    def _places(self, here: set[tuple[str, Spot, Spot]], names: set[str], faults: dict[str, list[Fault]], getters: set[str]) -> list[ValuePlace]:
        places = []
        for file in sorted({f for f, _, _ in here} | set(faults)):
            tree, name = self._tree(file), self.session.real_name(file)
            spots = [(start, end) for f, start, end in here if f == file]
            if tree is None:
                places += [ValuePlace(name, *start, end[1], "uses", UNKNOWN, "file-not-read", start[0]) for start, end in sorted(spots)]
                continue
            for fate in Reader(tree, names, faults.get(file, ()), getters if self.language == "java" else None).read(spots):
                places.append(ValuePlace(
                    name, *fate.start, fate.end[1], fate.does, fate.word, fate.because, fate.seen_row, fate.function))
        return places

    # ---- what the server cannot see ----------------------------------------------

    def _same_names(self, word: str, here: set[tuple[str, Spot, Spot]]) -> list[OpenPlace]:
        """Places with the name of the field that lead to no declaration."""
        found = []
        big = word[:1].upper() + word[1:]  # methods that a tool of the build would write, so no server here knows them
        names = [word, *(f"{verb}{big}" for verb in ("get", "is", "set"))] if self.language == "java" else [word]
        used = [(f, start) for f, start, _ in here]
        for file in self._files():
            if not any(name in self.space.files[file] for name in names) or (tree := self._tree(file)) is None:
                continue
            for piece in (one for name in names for one in pieces_named(tree, name)):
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
        if (name, (place.row, place.column)) == (file, piece.start):  # to `self.name = ..` it says so for a field of that class
            return piece.parent is not None and piece.parent.is_the("left", "assign")
        if (tree := self._tree(name)) is None:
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
                for p in self.session.references(self.session.real_name(file), *name.start):
                    if p.file:
                        spot = (self.session.copy_name(p.file), (p.row, p.column), (p.row, p.end_column))
                        waiting.append(spot)
                        if len(found) == 1 and (there := self._tree(spot[0])) is not None and built_by_position(there, *spot[1:]):
                            self.built.append(OpenPlace(p.file, p.row, p.column, "built-by-position"))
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


def _without_value(language: str, code: str, start: Spot, end: Spot, getters: set[str]) -> Edit | None:
    """The text with a field that may be null, or None when no type is written there."""
    if language == "java":
        return _java_without_value(code, start, end, getters)
    return _python_without_value(code, start) if language == "python" else _typescript_without_value(code, start, end)


def _put(data: bytes, begins: int, ends: int, before: str, after: str) -> Edit:
    """`before` and `after` around a piece of the text. What stands behind it in its line is counted from there."""
    after_it = (data[:begins] + before.encode() + data[begins:ends] + after.encode() + data[ends:]).decode("utf-8")
    line = data[:ends].decode("utf-8").replace("\r\n", "\n").rpartition("\n")[2]
    return Edit(after_it, ((data[:ends].count(b"\n"), len(line.encode("utf-16-le")) // 2, len(before) + len(after)),))


def _python_without_value(code: str, start: Spot) -> Edit | None:
    data = code.encode("utf-8")
    lines = data.splitlines(keepends=True)
    for node in ast.walk(ast.parse(code)):
        if isinstance(node, ast.AnnAssign) and node.target.lineno - 1 == start[0] and node.target.end_lineno == node.target.lineno \
                and node.target.col_offset <= start[1] < (node.target.end_col_offset or 0):
            kind = node.annotation
            assert kind.end_lineno is not None and kind.end_col_offset is not None
            begins = sum(map(len, lines[:kind.lineno - 1])) + kind.col_offset
            ends = sum(map(len, lines[:kind.end_lineno - 1])) + kind.end_col_offset
            if isinstance(kind, ast.Constant):  # a type written as a text: `None` goes inside of it
                return _put(data, begins + 1, ends - 1, "", " | None") if data[begins:begins + 1] in (b'"', b"'") else None
            return _put(data, begins, ends, "(", ") | None")
    return None


def _java_without_value(code: str, start: Spot, end: Spot, getters: set[str]) -> Edit | None:
    """The field and the methods that only give it back get the annotation."""
    data = code.encode("utf-8")
    root = parse_loosely("java", data)
    node = root.descendant_for_point_range(start, end)
    while node is not None and node.type not in ("field_declaration", "formal_parameter"):
        node = node.parent
    kind = child(node, "type") if node is not None else None
    if node is None or kind is None:
        return None
    body = child(node.parent.parent, "body") if node.type == "formal_parameter" else node.parent
    kinds = [kind, *(required(one, "type") for one in (body.named_children if body is not None else ())
                     if one.type == "method_declaration" and text(required(one, "name")) in getters
                     and not named(required(one, "parameters")))]
    said, puts = f"@{NULLABLE} ", []
    for one in sorted(kinds, key=lambda k: k.start_byte):
        if one.type in ("integral_type", "floating_point_type", "boolean_type"):
            return None
        at = one
        if one.type == "generic_type":
            at = one.named_children[0]
        if at.type == "scoped_type_identifier":
            at = at.named_children[-1]  # `java.lang.@Nullable String`
        elif at.type == "array_type":
            at = required(at, "dimensions")  # `String @Nullable []`: the list is null, not what is in it
        puts.append((at.start_byte, at.start_point.row))
    counted = tuple((row, len(data[:at].decode("utf-8").rpartition("\n")[2].encode("utf-16-le")) // 2, len(said)) for at, row in puts)
    for at, _ in reversed(puts):
        data = data[:at] + said.encode() + data[at:]
    return Edit(data.decode("utf-8"), counted)


def _typescript_without_value(code: str, start: Spot, end: Spot) -> Edit | None:
    data = code.encode("utf-8")
    node = parse_loosely("typescript", data).descendant_for_point_range(start, end)
    while node is not None and node.type not in ("property_signature", "public_field_definition", "required_parameter"):
        node = node.parent
    written = child(node, "type") if node is not None else None
    if written is None or not written.named_children:
        return None
    kind = written.named_children[0]
    return _put(data, kind.start_byte, kind.end_byte, "(", ") | null")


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
        span = {end: {"line": one[end]["line"] - 1, "character": one[end]["offset"] - 1} for end in ("start", "end")}
        found.append((file, *_spots(session, file, span, edit), kind))
    return found


def _python_errors(session: ServerSession, file: str, edit: Edit | None) -> list[Finding]:
    session.open_file(file)
    answer = session.client.request("textDocument/diagnostic", {"textDocument": {"uri": session.space.uri(file)}})
    items = answer.get("items") if isinstance(answer, dict) and answer.get("kind") == "full" else None
    if not isinstance(items, list):
        raise ServerFailed("it gave no list of errors")
    found: list[Finding] = []
    for one in items:
        code = one.get("code")
        if one.get("severity") == 1:
            kind = "null" if code in _PY_NULL else "type" if code in _PY_TYPE else f"other {code}"
            found.append((file, *_spots(session, file, one["range"], edit), kind))
    return found


def _java_errors(session: ServerSession, file: str, edit: Edit | None) -> list[Finding]:
    """This server sends its errors when it likes. A class put behind the code, with an error of its own that is new
    each time, says which list belongs to this text."""
    client = session.client
    now = edit.text if edit is not None else session.space.files[file]
    session.marks += 1
    mark = f"GungyeWikiNoType{session.marks}x"

    def heard() -> list[dict[str, Any]] | None:
        return next((items for uri, items in list((client.errors or {}).items())
                     if session.space.name_of(uri) == file and any(mark in one["message"] for one in items)), None)

    session.change(file, f"{now}\nclass GungyeWikiMark{session.marks}x {{ {mark} a; }}\n")
    client.wait_until(lambda: heard() is not None, "no errors of a file")
    items = heard() or []
    session.change(file, now)
    found: list[Finding] = []
    for one in items:
        code = str(one.get("code"))
        if mark not in one["message"]:
            kind = "null" if code in _JAVA_NULL else f"other {code}"
            found.append((file, *_spots(session, file, one["range"], edit), kind))
    return found


def _spots(session: ServerSession, file: str, span: dict[str, Any], edit: Edit | None) -> tuple[Spot, Spot]:
    ends = []
    for spot in (span["start"], span["end"]):
        row, character = edit.before(spot["line"], spot["character"]) if edit is not None else (spot["line"], spot["character"])
        ends.append(session.space.from_server(file, {"line": row, "character": character}))
    return ends[0], ends[1]


Errors = Callable[["ServerSession", str, "Edit | None"], list[Finding]]
_errors_of: dict[str, Errors] = {"typescript": _typescript_errors, "python": _python_errors, "java": _java_errors}
