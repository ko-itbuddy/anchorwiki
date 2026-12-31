"""What a function does where a field has no value, read from its code and from the errors a server gave.

A word is given only when nothing in the function speaks against it. Whatever comes before the place and may
already have looked at the value (a helper, a check of the whole object, a chosen part of a list) makes it
`unconfirmed`: a server warns there too, because it cannot see the test.
"""

from __future__ import annotations

from collections.abc import Collection, Iterator, Sequence
from dataclasses import dataclass

from gungye_wiki.adapters.lsp.value_tree import Piece, Spot, leaf_at

UNKNOWN = "unconfirmed"
_CHOOSING = frozenset(  # these leave out members of a list, so what follows may never see an empty value
    "filter find findLast findFirst findAny reject takeWhile dropWhile flatMap reduce partition removeIf filterfalse".split())
_EACH = frozenset(
    "map forEach flatMap filter some every mapToInt mapToLong mapToDouble mapToObj peek anyMatch allMatch noneMatch".split())  # call the function they get for each member, at once
_CONDITIONS = ("if", "choice", "while", "sieve")
_HARMLESS = ("null-error", "default", "handed-out", "type-error")  # the code goes on to the next place


@dataclass(frozen=True)
class Fault:
    """A new error of the server, there only because the field may be empty."""

    start: Spot
    end: Spot
    kind: str  # null: used without a value | type: not allowed where it is handed on | other


@dataclass(frozen=True)
class Fate:
    start: Spot
    end: Spot
    does: str
    word: str
    because: str
    seen_row: int
    function: tuple[int, int] | None = None


class Reader:
    """The places of one field in one file."""

    def __init__(
        self, root: Piece, names: Collection[str], faults: Sequence[Fault], getters: Collection[str] | None = None,
    ) -> None:
        """`names`: how the field is written, with the methods that read and set it. `getters`: only in a language with
        such methods, the ones that give back the field as it is."""
        self._root, self._names, self._faults, self._getters = root, frozenset(names), list(faults), getters
        self._matched: set[Fault] = set()

    def read(self, places: Collection[tuple[Spot, Spot]]) -> list[Fate]:
        fates: list[Fate] = []
        values: dict[tuple[int, int, str], list[tuple[Piece, tuple[Spot, Spot]]]] = {}
        for start, end in sorted(places):
            leaf = leaf_at(self._root, start, end)
            if leaf is not None and leaf.kind == "call":  # a server of Java marks the call of a setter as a whole
                leaf = leaf_at(self._root, start, (start[0], start[1] + 1))
            does, value, why = _role(leaf, self._getters) if leaf is not None else ("uses", None, "shape-not-known")
            if does == "declares":
                continue
            home = _home(leaf) if leaf is not None else self._root
            if value is None:
                fates.append(Fate(start, end, does, UNKNOWN, why, start[0], self._rows(home)))
            else:
                values.setdefault((id(home), id(_origin(value)), value.text), []).append((value, (start, end)))
        for group in values.values():
            group.sort(key=lambda one: one[0].turn)
            home = _home(group[0][0])
            said = self._decide([value for value, _ in group], home)
            fates += [Fate(start, end, "uses", word, why, row, self._rows(home))
                      for (_, (start, end)), (word, why, row) in zip(group, said, strict=True)]
        for fault in self._faults:  # the value went on, and the server followed it farther than this reader
            if fault not in self._matched:
                leaf = leaf_at(self._root, fault.start, fault.end) or self._root
                fates.append(Fate(fault.start, fault.end, "uses", UNKNOWN, "error-farther-on", fault.start[0], self._rows(_home(leaf))))
        return sorted(fates, key=lambda f: f.start)

    def _rows(self, home: Piece) -> tuple[int, int] | None:
        return None if home is self._root else (home.start[0], home.end[0])

    # ---- one value in one function ------------------------------------------

    def _decide(self, values: Sequence[Piece], home: Piece, source: Piece | None = None) -> list[tuple[str, str, int]]:
        """(word, reason, row) for each place of the same value, in the order of the code. `source`: the field it was taken from."""
        found: list[tuple[str, str, int]] = []
        settled: list[Piece] = [source] if source is not None else []
        shields: list[tuple[Piece, int, tuple[str, str, int]]] = []  # (block, after this turn, what the test before it does)
        for value in values:
            self._match(value)
            shield = next((s for s in shields if value.turn > s[1] and s[0] in (value, *value.above())), None)
            if shield is not None and not self._changed(value, home):
                word, _, row = shield[2]
                if any(fault.kind == "null" and _at(fault, value) for fault in self._faults):
                    found.append((UNKNOWN, "error-behind-a-test", value.start[0]))  # the server and the code say different things
                    continue
                found.append((word, "behind-a-test", row))
                settled.append(value)
                continue
            doubt = self._doubt(value, home, settled)
            one = (UNKNOWN, doubt, value.start[0]) if doubt else self._word(value, home, shields)
            found.append(one)
            if one[1] in _HARMLESS or one[0] != UNKNOWN and any(s[2] is one for s in shields):
                settled.append(value)
        return found

    def _word(self, value: Piece, home: Piece, shields: list[tuple[Piece, int, tuple[str, str, int]]]) -> tuple[str, str, int]:
        row = value.start[0]
        if value.is_the("value", "let") and (carried := self._carried(value, home)) is not None:
            return carried
        tested = _tested(value)
        if tested is not None:
            whole, truth = tested
            return self._test(value, home, whole, truth, shields)
        if value.is_the("left", "or_else", "or"):
            assert value.parent is not None
            fits = value.parent.at["right"].kind == "literal"
            return ("replaced", "default", row) if fits else (UNKNOWN, "default-not-known", row)
        if value.is_the("value", "nonnull"):
            return UNKNOWN, "claimed-not-null", row
        for fault in self._faults:
            if fault.kind == "null" and _at(fault, value):
                if not (value.is_the("object", "member", "index") or value.is_the("function", "call")):
                    return UNKNOWN, "null-in-a-calculation", row  # `null * 2` is 0 and no failure
                return (UNKNOWN, "inside-try", row) if _in_try(value, home) else ("fails", "null-error", fault.start[0])
        for fault in self._faults:
            if fault.kind == "type" and _handed(value) and _at(fault, value):
                return "passed-on", "type-error", row
        return ("passed-on", "handed-out", row) if _handed_out(value, home, self._getters is None) else (UNKNOWN, "not-decided", row)

    def _match(self, value: Piece) -> None:
        self._matched |= {fault for fault in self._faults if _at(fault, value)}

    def _carried(self, value: Piece, home: Piece) -> tuple[str, str, int] | None:
        """What becomes of a local name that holds the value and nothing else."""
        assert value.parent is not None
        name = value.parent.at.get("name")
        if name is None or name.kind != "name" or "type" in value.parent.at:
            return None
        same = [p for p in home.below() if p.kind == "name" and p.text == name.text and p is not name]
        if not same or any(_declares(p) or p.is_the("left", "assign") or p.turn < name.turn for p in same):
            return UNKNOWN, "carried-on", value.start[0]
        said = self._decide(same, home, value)
        words = {word for word, _, _ in said}
        if len(words) == 1 and UNKNOWN not in words:
            return said[0]
        return ("differs", "carried-on", said[0][2]) if UNKNOWN not in words else (UNKNOWN, "carried-on", value.start[0])

    def _test(
        self, value: Piece, home: Piece, whole: Piece, truth: bool | None, shields: list[tuple[Piece, int, tuple[str, str, int]]],
    ) -> tuple[str, str, int]:
        row, up = value.start[0], whole.parent
        if truth is None or up is None:
            return UNKNOWN, "not-decided", row
        taken = up.at.get("yes" if truth else "no")
        if whole.is_the("test", "choice") and taken is not None:
            if taken.kind != "literal":
                return UNKNOWN, "not-decided", row
            one = ("replaced", "test", row)
            other = up.at["no" if truth else "yes"]
            shields.append((other, other.turn - 1, one))
            return one
        if whole.is_the("test", "if") and taken is not None:
            word = _way_out(taken)
            if not word:
                return UNKNOWN, "not-decided", row
            if not _always_reached(up, home):
                return UNKNOWN, "test-not-always-reached", row
            if _in_try(value, home):
                return UNKNOWN, "inside-try", row
            assert up.parent is not None
            one = (word, "test", row)
            shields.append((up.parent, up.last, one))
            shields.append((whole, value.last, one))
            return one
        if not truth and whole.is_the("test", "sieve"):
            one = ("row-left-out", "test", row)
            around = next(p for p in up.above() if p.kind == "listed")
            shields.append((around, value.last, one))
            return one
        if not truth and _in_a_filter(whole):
            return "row-left-out", "test", row
        return UNKNOWN, "not-decided", row

    # ---- what speaks against a word -----------------------------------------

    def _doubt(self, value: Piece, home: Piece, settled: Sequence[Piece]) -> str:
        """Why the code before this place may have looked at the value already; "" when nothing did."""
        inner = next((up for up in value.above() if up.kind == "function"), home)
        nested = inner is not home and not _runs_at_once(value, home)
        roots = {_first_name(one) for one in (value, *settled)}
        if None in roots:
            return "shape-not-known"
        if any(one.kind == "name" and one.text in self._names for one in (value, *settled)):
            roots.add("this")  # a field of the object the code stands in
        own = {id(p) for one in (value, *settled) for p in one.below()}
        for piece in home.below():
            if id(piece) in own:
                continue
            if piece.turn >= value.turn and not (nested and inner not in (piece, *piece.above())):
                continue  # it comes later; a function inside this one may run at a time nobody knows
            if piece.kind == "prop" and piece.text in self._names and not piece.is_the("key", "pair") \
                    and not (piece.parent is not None and piece.parent.kind == "declares"):
                return "looked-at-before"
            if piece.kind == "name" and piece.text in roots and not _plain_look(piece):
                return "object-used-before"
            if piece.kind == "prop" and piece.text in _CHOOSING and value not in _call_of(piece).below():
                return "list-chosen-before"
        return ""

    def _changed(self, value: Piece, home: Piece) -> bool:
        """The value or its object is given anew, or the object is handed to somebody, before this place."""
        root = _first_name(value)
        for piece in home.below():
            if piece.turn < value.turn and piece.kind == "name" and root == piece.text and piece not in value.below():
                target = piece
                while target.is_the("object", "member", "index", "member?", "index?"):
                    assert target.parent is not None
                    target = target.parent
                if target.is_the("left", "assign") or target is piece and not _plain_look(piece):
                    return True
        return False


# ---- shapes -----------------------------------------------------------------


def _at(fault: Fault, value: Piece) -> bool:
    """The error is about this value: a server marks the value, what is asked of it, or the whole it is put into."""
    around = value.parent
    if around is None:
        return False
    if fault.kind == "null":
        return value.start <= fault.start and fault.end <= around.end and not _handed(value) or (fault.start, fault.end) == (value.start, value.end)
    whole = around if value.is_the("value", "return", "pair", "let") or value.is_the("right", "assign") else value
    return whole.start <= fault.start and fault.end <= whole.end


def _role(leaf: Piece, getters: Collection[str] | None) -> tuple[str, Piece | None, str]:
    """(uses, sets or declares; the expression that has the value; why there is none)."""
    up = leaf.parent
    if up is None or leaf.kind not in ("prop", "name"):
        return "uses", None, "shape-not-known"
    if up.kind == "declares":
        return "declares", None, ""
    if leaf.is_the("key", "pair"):
        return "sets", None, "sets-the-field"
    if leaf.is_the("key", "take"):
        return "uses", None, "taken-apart"
    if leaf.kind == "name" and getters is not None and not _declares(leaf):  # a field of the object the code stands in
        return ("sets", None, "sets-the-field") if leaf.is_the("left", "assign") else ("uses", leaf, "")
    if not leaf.is_the("property", "member", "member?"):
        return "uses", None, "shape-not-known"
    if getters is not None and up.is_the("function", "call"):
        call = up.parent
        assert call is not None
        if call.at["arguments"].parts:
            return "sets", None, "sets-the-field"
        return ("uses", call, "") if leaf.text in getters else ("uses", None, "getter-does-more")
    return ("sets", None, "sets-the-field") if up.is_the("left", "assign") else ("uses", up, "")


def _home(piece: Piece) -> Piece:
    """The outermost function around it, or the whole file."""
    found = piece
    for up in piece.above():
        if up.kind == "function" or up.parent is None and found.kind != "function":
            found = up
    return found


def _first_name(value: Piece) -> str | None:
    """`o` of `o.receiver.name`; None when it begins with anything else, as a call."""
    while value.kind in ("member", "nonnull", "call"):
        if value.kind == "call" and value.at["arguments"].parts:
            return None
        value = value.at["object"] if value.kind == "member" else value.at["function"] if value.kind == "call" else value.parts[0]
    return value.text if value.kind == "name" else None


def _declares(name: Piece) -> bool:
    return name.is_the("name", "let", "param", "loop", "each") or name.is_the("value", "take") or name.is_the("parameter", "function") or name.is_the("parameters", "function") \
        or name.parent is not None and name.parent.kind in ("params", "rest", "pattern")


def _origin(value: Piece) -> Piece | None:
    """Where the name at the beginning of the value comes from: the function, loop or block that gives it."""
    root = _first_name(value)
    for up in value.above():
        if up.kind == "each":
            continue  # its name is good for the whole list around it
        if up.kind == "block":
            given = [let for step in up.parts if step.kind == "declaration" for let in step.parts]
        else:
            given = [part for role in ("parameters", "parameter", "name") if (part := up.at.get(role)) is not None] \
                + [each for each in up.parts if each.kind == "each"]
        if any(one.kind == "name" and one.text == root and (_declares(one) or one.parent is up)
               for part in given for one in part.below()):
            return up
    return None


def _plain_look(name: Piece) -> bool:
    """Only another part of the object is read, or it is asked whether there is an object at all."""
    if _declares(name):
        return True
    up = name.parent
    if up is not None and name.is_the("object", "member") and not up.is_the("function", "call") and not up.is_the("left", "assign"):
        return not any(one.is_the("test", *_CONDITIONS) or one.kind in ("and", "or") for one in (up, *up.above()) if one.kind != "function")
    against = up.at.get("right" if name.is_the("left", "is", "is_not") else "left") if up is not None and up.kind in ("is", "is_not") else None
    return name.is_the("value", "not") or against is not None and against.kind in ("null", "undefined")


def _call_of(prop: Piece) -> Piece:
    """The call `list.filter(..)` of its name `filter`, or the name itself."""
    member = prop.parent
    if member is not None and prop.is_the("property", "member", "member?") and member.is_the("function", "call", "call?"):
        assert member.parent is not None
        return member.parent
    return prop


def _in_try(piece: Piece, home: Piece) -> bool:
    for up in (piece, *piece.above()):
        if up is home:
            return False
        if up.is_the("body", "try"):
            return True
    return False


def _tested(value: Piece) -> tuple[Piece, bool | None] | None:
    """(the whole condition the value stands in, whether it holds without a value); None outside of a condition."""
    whole = value
    while whole.parent is not None and whole.parent.kind in ("is", "is_not", "not", "and", "or"):
        whole = whole.parent
    stands = whole.is_the("test", *_CONDITIONS) or _in_a_filter(whole)
    return (whole, _holds(whole, value.text)) if stands else None


def _holds(condition: Piece, value: str) -> bool | None:
    """The condition when `value` is null, as true, false or not known."""
    kind = condition.kind
    if condition.text == value:
        return False
    if kind == "not":
        inner = _holds(condition.at["value"], value)
        return None if inner is None else not inner
    if kind in ("is", "is_not"):
        sides = condition.at["left"], condition.at["right"]
        if not any(side.text == value for side in sides):
            return None
        other = sides[1] if sides[0].text == value else sides[0]
        if other.kind not in ("null", "undefined"):
            return None
        same = other.kind == "null"  # `undefined` stays only where `===` compares with it, and null is not that
        return same if kind == "is" else not same
    if kind in ("and", "or"):
        left, right = (_holds(condition.at[side], value) for side in ("left", "right"))
        ends = kind == "or"  # one side that is true ends an `or`, one that is false an `and`
        if left is ends:
            return ends
        if left is None:
            touched = any(p.text == value for p in condition.at["left"].below())
            return ends if right is ends and not touched else None
        return right
    return None


def _way_out(branch: Piece) -> str:
    """What a branch does that is taken without a value: "" when it does not simply leave."""
    steps = branch.parts if branch.kind == "block" else [branch]
    if not steps or any(step.kind != "say" for step in steps[:-1]):
        return ""
    last = steps[-1]
    if last.kind == "throw":
        return "refused"
    if last.kind == "continue" or last.kind == "return" and "value" not in last.at:
        return "row-left-out"
    return "replaced" if last.kind == "return" and last.at["value"].kind == "literal" else ""


def _always_reached(step: Piece, home: Piece) -> bool:
    """The function comes by here each time, or once for each member of a list."""
    while (block := step.parent) is not None:
        if block is home:
            return True
        around = block.parent
        if block.kind != "block" or around is None:
            return False
        if around is home:
            return True
        if around.kind == "function":
            call = _given_to(around, "forEach") or _given_to(around, "map")
            if call is None:
                return False
            around = call
            while around.parent is not None and around.parent.kind in ("say", "return", "let", "await", "member", "call", "declaration"):
                around = around.parent
        elif around.kind != "loop" or around.at.get("body") is not block:
            return False
        step = around
    return False


def _runs_at_once(value: Piece, home: Piece) -> bool:
    """Every function between the two is given to a list, which calls it there and then."""
    for up in value.above():
        if up is home:
            break
        if up.kind == "function" and not any(_given_to(up, method) for method in _EACH):
            return False
    return True


def _in_a_filter(whole: Piece) -> bool:
    up = whole.parent
    if whole.is_the("value", "return"):
        assert up is not None
        block = up.parent
        if block is None or block.kind != "block" or len(block.parts) != 1:
            return False
        whole = block
    if not whole.is_the("body", "function"):
        return False
    assert whole.parent is not None
    return _given_to(whole.parent, "filter") is not None


def _given_to(function: Piece, method: str) -> Piece | None:
    """The call `list.method(function)`."""
    arguments = function.parent
    if arguments is None or not arguments.is_the("arguments", "call"):
        return None
    call = arguments.parent
    assert call is not None
    called = call.at["function"]
    return call if called.kind == "member" and called.at["property"].text == method else None


def _handed(value: Piece) -> bool:
    return value.is_the("value", "return", "pair", "let") or value.is_the("right", "assign") or value.is_the("body", "function") \
        or value.parent is not None and value.parent.is_the("arguments", "call")


def _handed_out(value: Piece, home: Piece, lists: bool) -> bool:
    """The function gives the value back as it is, alone or as a part of what it gives back.

    `lists`: `map` is asked of lists only. An `Optional` of Java leaves an empty value out there.
    """
    current = value
    while True:
        up = current.parent
        if up is None:
            return False
        if current.is_the("value", "pair") or up.kind in ("object", "array", "cast", "listed"):
            current = up
            continue
        if current.is_the("value", "return"):
            function = next((one for one in up.above() if one.kind == "function"), None)
        elif current.is_the("body", "function") and current.kind != "block":
            function = up
        else:
            return False
        if function is None or function is home:
            return function is home
        call = _given_to(function, "map") if lists else None
        if call is None:
            return False
        current = call


# ---- where the server may not see the value -----------------------------------


def pieces_named(root: Piece, name: str) -> Iterator[Piece]:
    """Every place that writes this name as a part of an object, or as a text of its own."""
    for piece in root.below():
        if piece.kind == "prop" and piece.text == name or piece.kind == "literal" and piece.text[1:-1] == name:
            yield piece


def handed_on_whole(root: Piece) -> Iterator[Piece]:
    """The names of all that is given to somebody as it is; a server can say of which type each one is."""
    for piece in root.below():
        if piece.kind not in ("name", "member", "member?", "call", "call?", "index", "index?"):
            continue
        whole, up = piece, piece.parent
        while up is not None and (up.kind in ("await", "nonnull", "cast", "or", "or_else", "and") or whole.is_the("yes", "choice") or whole.is_the("no", "choice")):
            whole, up = up, up.parent
        given = whole.is_the("value", "return", "pair") or whole.is_the("right", "assign") or whole.is_the("body", "function") \
            or whole.is_the("value", "let") and up is not None and "type" in up.at \
            or up is not None and (up.kind in ("array", "spread") or up.is_the("arguments", "call", "call?") or whole.is_the("arguments", "call", "call?"))
        listed = up is not None and up.is_the("function", "call") and whole.is_the("object", "member") \
            and up.at["property"].text in _EACH and _by_name(up.parent)
        if given or listed:
            name = _name_of(piece)
            if name is not None:
                yield name


def _by_name(call: Piece | None) -> bool:
    """`all.map(send)`: a function that is only named here is given each member."""
    given = call.at.get("arguments") if call is not None else None
    return given is not None and any(p.kind in ("name", "member", "reference") for p in given.parts)


def _name_of(piece: Piece) -> Piece | None:
    while piece.kind not in ("name", "prop"):
        inner = piece.at.get("property") or piece.at.get("function") or piece.at.get("object")
        if inner is None:
            return None
        piece = inner
    return piece


def built_by_position(root: Piece, start: Spot, end: Spot) -> bool:
    """A new object is made here with values that stand there without their names."""
    leaf = leaf_at(root, start, end)
    while leaf is not None and leaf.is_the("property", "member"):
        leaf = leaf.parent
    if leaf is None or not leaf.is_the("function", "call") or leaf.parent is None:
        return False
    given = leaf.parent.at.get("arguments")
    return given is not None and any(one.kind != "pair" for one in given.parts)


def plain_getters(holder: Piece, field: str) -> set[str]:
    """The methods of the type that only give the field back."""
    found, written = set(), set()
    for method in holder.below():
        if method.kind != "function" or "parameters" not in method.at or next((up for up in method.above() if up.kind == "holder"), None) is not holder:
            continue
        name = next((one for one in method.parts if one.kind == "name"), None)
        body = method.at.get("body")
        if name is None or body is None or method.at["parameters"].parts:
            continue
        written.add(name.text)
        if len(body.parts) == 1 and body.parts[0].kind == "return" and "value" in body.parts[0].at:
            given = body.parts[0].at["value"]
            if given.text in (field, f"this.{field}"):
                found.add(name.text)
    return found | ({field} if "components" in holder.at and field not in written else set())


def holder_of(root: Piece, start: Spot, end: Spot) -> Piece | None:
    """The type that is declared around this place, unless the place is in the code of a function."""
    leaf = leaf_at(root, start, end)
    for up in leaf.above() if leaf is not None else ():
        if up.kind == "holder":
            return up
        if up.is_the("body", "function"):
            return None
    return None
