"""Where a list of relations may be short: places that the map left open, and code files that it cannot read."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass
from functools import cache
from typing import Any, TypedDict

from gungye_wiki.application.index_uc import INDEX
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.code_files import counted, without_reader
from gungye_wiki.domain.crud_table import NOT_KNOWN, in_table
from gungye_wiki.domain.filters import Condition, Where
from gungye_wiki.domain.look_at import leads_on, meanings
from gungye_wiki.domain.model import Rows, SourceUnreachableError
from gungye_wiki.domain.node_id import source_of
from gungye_wiki.domain.code_facts import USES_COMPONENT
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.reach import COUNTED, Thing
from gungye_wiki.domain.redaction import mask_tree
from gungye_wiki.domain.relations import IN, OPENED, OUT
from gungye_wiki.domain.table_access import EITHER, READ, UNBOUND, WRITE, WRITES, asks_for
from gungye_wiki.domain.writer_rules import CALLER_UNKNOWN, FILLED, GAP, MAX_CANDIDATES, NONE, OPEN
from gungye_wiki.ports.protocols import KnowledgeStore, VersionControl, WorkspaceFS

FROM_CODE = frozenset({READ, *WRITES, "requests", "calls", USES_COMPONENT})  # what the map draws from code to another thing
# A list of one of these, towards a part of the code, is where a person reads who uses a component.
_USERS = (USES_COMPONENT, "calls", WRITE)
_PARTS_OF_CODE = ("function", "class")
_CODE = (*_PARTS_OF_CODE, "module")  # what relations are drawn from
_FILES_WITH_TAGS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs", ".vue")  # what a `<X/>` can name is in one
# The name or the address is only known when the program runs, or the file was not read: it may be any.
_MAY_BE_ANY = frozenset({"table-dynamic", "base-unbound", "base-ambiguous", "url-dynamic", "path-not-literal", "parse-error", "library-unread"})
# The code names a handler or a queue, and nothing says which one it is.
_NAMES_NONE = frozenset({"handler-unresolved", "queue-dynamic"})
_PER_SOURCE = frozenset({"call-unresolved", "component-unresolved"})  # one row stands for all of a source
_NAMED = 3  # places that are written out
# Type of the rows of a list -> the relation of an open place that could have given more of them.
_LISTS = {"route": "route", "queue": "publishes", "schedule": "schedule", "table": EITHER}


class _Also(TypedDict, total=False):
    """A kind of relation that has no list of its own: only what is open of it."""

    rel: str
    direction: str
    open: dict[str, object]
    untied: dict[str, object]
    not_read: dict[str, object]
    not_counted: str


def _places(store: KnowledgeStore, gaps: Collection[str]) -> dict[str, str]:
    evidence = store.evidence_of([f"node:{gap}" for gap in gaps]) if gaps else {}
    return {gap: _place(gap, evidence.get(f"node:{gap}", [])) for gap in gaps}


def _place(gap: str, rows: Sequence[Mapping[str, Any]]) -> str:
    if not rows:
        return gap
    where = json.loads(rows[0]["locator_json"])
    line = where.get("line_start") or where.get("line")
    return f"{rows[0]['source']}:{where.get('path', '')}{f':{line}' if line else ''}"


def _may_mean(attrs: Mapping[str, Any], candidates: Collection[str], nodes: Collection[str]) -> bool:
    """Whether an open place that asks for things such as `nodes` may mean one of them."""
    return any(one in nodes for one in candidates) or not candidates and attrs.get("reason") in _MAY_BE_ANY or attrs.get("kind") == "db"


def _open_places(store: KnowledgeStore, rel: str, node: str, direction: str = IN) -> list[str]:
    """`in`: open places that may mean `node`. `out`: open places that stand in it."""
    rels = tuple(asked for asked in (READ, WRITE, EITHER) if asks_for(asked, rel)) or (rel,)
    where = Where(types=(GAP,), conditions=(Condition("rel", "in", rels, (GAP,)), Condition("state", "=", (OPEN,), (GAP,))))
    found = store.matching(where)
    places = set()
    for gap in store.neighbours(sorted(found), depth=0)[0] if found else []:
        attrs = json.loads(gap.get("attrs_json") or "{}")
        candidates = json.loads(attrs.get("candidates") or "[]")
        if direction == OUT:
            meant = attrs.get("from") == node
        else:
            meant = _may_mean(attrs, candidates, (node,))
        if meant:
            places.add(str(gap["id"]))
    return sorted(set(_places(store, places).values()))


class _Declared:
    """The lines that declare these routes; `in` asks for `source:file:line`, as a call names the routes that fit it."""

    def __init__(self, store: KnowledgeStore, routes: Collection[str]) -> None:
        self._lines: dict[str, list[tuple[int, int]]] = {}
        for rows in store.evidence_of([f"node:{route}" for route in routes]).values() if routes else ():
            for row in rows:
                at = json.loads(row["locator_json"])
                start = at.get("line_start") or at.get("line") or 0
                self._lines.setdefault(f"{row['source']}:{at.get('path', '')}", []).append((start, at.get("line_end") or start))

    def __contains__(self, candidate: str) -> bool:
        where, _, line = candidate.rpartition(":")
        return line.isdigit() and any(start <= int(line) <= end for start, end in self._lines.get(where, ()))


def _schema_of(table: str) -> str:
    return "schema." + table.removeprefix("table.").rpartition("/")[0]


def _rules_nothing_out(candidates: Collection[str]) -> bool:
    return not candidates or len(candidates) >= MAX_CANDIDATES  # a list that was cut


def _untied_places(store: KnowledgeStore, rel: str, one: Mapping[str, Any], direction: str) -> tuple[str, list[str]]:
    """(what `one` is to them, one place for each open connection or address that nobody has tied and that may hold a relation
    of it). Towards a table or a route: its schema or itself is a candidate, or the candidates do not rule that out. From a part
    of the code: they stand in its source."""
    node, kind = str(one["id"]), str(one["type"])
    if direction == IN and (kind == "table" and rel in (READ, *WRITES) or kind == "route" and rel in ("requests", "calls")):
        of, database = kind, kind == "table"
    elif direction == OUT and kind in _CODE and rel in (READ, *WRITES, "requests"):
        database = rel != "requests"
        of = "database of source" if database else "address of source"
    else:
        return "", []
    meant = _schema_of(node) if of == "table" else node
    declared = _Declared(store, [node] if of == "route" else ())
    where = Where(types=(GAP,), conditions=(Condition("rel", "in", ("binding",), (GAP,)), Condition("state", "=", (OPEN,), (GAP,))))
    found = store.matching(where)
    places = []
    for gap in store.neighbours(sorted(found), depth=0)[0] if found else []:
        attrs = json.loads(gap.get("attrs_json") or "{}")
        base = str(attrs.get("base") or "")
        if attrs.get("reason") != UNBOUND or not (base.startswith("db:") if database else not base.startswith(("db:", "mq:"))):
            continue
        if direction == OUT:
            holds = source_of(str(gap["id"])) == source_of(node)
        else:
            candidates = json.loads(attrs.get("candidates") or "[]")
            holds = _rules_nothing_out(candidates) or meant in candidates or any(c in declared for c in candidates)
        if holds:
            places.append(str(gap["id"]))
    return of, sorted(_places(store, places).values())


def _open_tags(store: KnowledgeStore) -> tuple[int, list[str]]:
    """(how many `<X/>` could not be decided, where the first one of each source stands). Any of them may show any component:
    one row stands for all of a source, and it names none."""
    where = Where(types=(GAP,), conditions=(Condition("rel", "in", (USES_COMPONENT,), (GAP,)), Condition("state", "=", (OPEN,), (GAP,))))
    found = store.matching(where)
    waits, places = 0, set()
    for gap in store.neighbours(sorted(found), depth=0)[0] if found else []:
        waits += int(json.loads(gap.get("attrs_json") or "{}").get("waits", 1))
        places.add(str(gap["id"]))
    return waits, sorted(set(_places(store, places).values()))


def _open_calls(store: KnowledgeStore, node: str) -> tuple[int, list[str]]:
    """(how many calls in the source of `node` could not be tied to what they call, where the first of them stands). One row stands for
    all of a source; a call that somebody tied, or of which it was said that it calls nothing here, has a row of its own."""
    where = Where(types=(GAP,), conditions=(Condition("rel", "in", ("calls",), (GAP,)), Condition("reason", "in", ("call-unresolved", "call-ambiguous"), (GAP,))))
    found = [one for one in store.matching(where) if source_of(one) == source_of(node)]
    waits, places = 0, []
    for gap in store.neighbours(sorted(found), depth=0)[0] if found else []:
        attrs = json.loads(gap.get("attrs_json") or "{}")
        if attrs.get("reason") == "call-unresolved":
            waits += int(attrs.get("waits", 1))
            places.append(str(gap["id"]))
        elif attrs.get("state") in (FILLED, NONE):
            waits -= int(attrs.get("waits", 1))
    return (waits, sorted(_places(store, places).values())) if waits > 0 else (0, [])


def unread_libraries(store: KnowledgeStore, types: Collection[str], sources: Collection[str]) -> tuple[str, ...]:
    """`name (source:path:line)` of the libraries that no reader knows and that a list of rows of these types could lack rows of."""
    rels = tuple(rel for kind, rel in _LISTS.items() if kind in types)
    if not rels:
        return ()
    where = Where(types=(GAP,), conditions=(
        Condition("rel", "in", rels, (GAP,)), Condition("state", "=", (OPEN,), (GAP,)), Condition("reason", "=", ("library-unread",), (GAP,))))
    found = store.matching(where)
    said = []
    gaps = store.neighbours(sorted(found), depth=0)[0] if found else []
    places = _places(store, [str(gap["id"]) for gap in gaps])
    for gap in gaps:
        place = places[str(gap["id"])]
        if not sources or place.partition(":")[0] in sources:
            said.append(f"{json.loads(gap.get('attrs_json') or '{}').get('raw', '?')} ({place})")
    return tuple(mask_tree(sorted(said)))


def code_not_read(rows: Rows, pack: Pack, vcs: VersionControl, fs: WorkspaceFS, kb_dir: str) -> dict[str, str]:
    """`source:path` -> language, of the code files in the newest state of each code source that no reader understands."""
    found: dict[str, str] = {}
    for raw in own_sources(rows.table("source")):
        if pack.adapter_of(str(raw["kind"])) != "code":
            continue
        src = resolve_source(raw, kb_dir, fs)
        try:
            files = vcs.list_files(src, vcs.head(src))
        except (OSError, RuntimeError, SourceUnreachableError):
            continue  # that it was not checked is said elsewhere
        found |= {f"{src.name}:{path}": language for path, language in without_reader(files).items()}
    return found


@dataclass(frozen=True)
class LeftOpen:
    """Why more may lead to some things than the map has."""

    places: list[str]  # open places that may mean one of them
    untied: list[str]  # connections and addresses that nobody has tied and that may lead to one
    unresolved: dict[str, int]  # source -> its calls and uses of components of which no tool could tell what they mean
    callers: list[str]  # calls of one of them in a function without a name, of which it is not known what starts it


def left_open(store: KnowledgeStore, pack: Pack, things: Mapping[str, Thing]) -> LeftOpen:
    """Of all these things at once. What stands in one of them is told only when it leads on from there: the thing itself is known."""
    of_role: dict[str, set[str]] = {}
    for one, thing in things.items():
        of_role.setdefault(thing.role, set()).add(one)
    types, code = {thing.type for thing in things.values()}, of_role.get("code", set())
    declared = _Declared(store, of_role.get("door", ()))
    schemas = {_schema_of(table) for table in of_role.get("data", ())}
    read_in = {source_of(one) for one in code}

    @cache
    def asked_for(rel: str, way: str) -> bool:
        """Whether an open place with this relation could be one that leads to a thing of these types (IN), or on from it (OUT)."""
        return any(not types.isdisjoint(spec.dst if way == IN else spec.src) for name, spec in pack.rels.items()
                   if asks_for(rel, name) and any(leads_on(meant, way) for meant in meanings(pack, name)))

    def leads_here(attrs: Mapping[str, Any], candidates: Collection[str]) -> bool:
        rel, inside = str(attrs.get("rel")), attrs.get("from") in things
        if inside:
            return asked_for(rel, OUT)
        if rel in pack.node_types:  # an address or a schedule of which it is not known what it starts
            return bool(code) and pack.node_types[rel].part in COUNTED
        return asked_for(rel, IN) and (_may_mean(attrs, candidates, things) or not candidates and attrs.get("reason") in _NAMES_NONE
                                       or any(one in declared for one in candidates))

    def ties_here(base: str, candidates: Collection[str]) -> bool:
        if base.startswith("db:"):
            return bool(schemas) and (_rules_nothing_out(candidates) or not schemas.isdisjoint(candidates))
        if base.startswith("mq:"):
            return "queue" in of_role
        return "door" in of_role and (_rules_nothing_out(candidates) or _may_mean({}, candidates, things) or any(one in declared for one in candidates))

    found = store.matching(Where(types=(GAP,), conditions=(Condition("state", "=", (OPEN,), (GAP,)),)))
    places, untied, unresolved, callers = set[str](), set[str](), dict[str, int](), set[str]()
    for gap in store.neighbours(sorted(found), depth=0)[0] if found else []:
        one, attrs = str(gap["id"]), json.loads(gap.get("attrs_json") or "{}")
        candidates = json.loads(attrs.get("candidates") or "[]")
        if attrs.get("reason") in _PER_SOURCE:
            if (source := source_of(one)) in read_in:
                unresolved[source] = unresolved.get(source, 0) + int(attrs.get("waits", 1))
        elif attrs.get("reason") == CALLER_UNKNOWN:
            if not things.keys().isdisjoint(candidates):
                callers.add(one)
        elif attrs.get("rel") == "binding":
            if ties_here(str(attrs.get("base") or ""), candidates):
                untied.add(one)
        elif leads_here(attrs, candidates):
            places.add(one)
    at = _places(store, places | untied | callers)
    return LeftOpen(sorted(at[i] for i in places), sorted(at[i] for i in untied), unresolved, sorted(at[i] for i in callers))


def _open_in(store: KnowledgeStore, table: str, functions: Collection[str]) -> dict[str, str]:
    """Function -> the cells of the table that an open place in it may belong into: one that names no other table."""
    where = Where(types=(GAP,), conditions=(Condition("rel", "in", (READ, *sorted(WRITES), EITHER), (GAP,)), Condition("state", "=", (OPEN,), (GAP,))))
    found = store.matching(where) if functions else ()
    cells: dict[str, set[str]] = {}
    for gap in store.neighbours(sorted(found), depth=0)[0] if found else []:
        attrs = json.loads(gap.get("attrs_json") or "{}")
        candidates = json.loads(attrs.get("candidates") or "[]")
        if (one := attrs.get("from")) in functions and (not candidates or table in candidates or attrs.get("kind") == "db"):
            cells.setdefault(str(one), set()).update(NOT_KNOWN.get(str(attrs.get("rel")), NOT_KNOWN["reads_or_writes"]))
    return {one: "".join(sorted(those)) for one, those in cells.items()}


def add_open_ends(relations: Sequence[dict[str, Any]], store: KnowledgeStore, pack: Pack, not_read: Callable[[], Mapping[str, str]]) -> None:
    """Puts into each group that the map fills what may be missing from it. An open place that changes a table does not say how, so it
    may belong into every list of changes: it stands in the first of them.

    Of a table: `also_open` is what may be missing of reading or changing it where it has no such list, and `unknown` names the
    functions with an open place of their own, or with a database connection that nobody has tied."""
    if INDEX not in pack.node_types or GAP not in pack.node_types:
        return
    files: Mapping[str, str] | None = None
    for one in relations[:OPENED]:
        changes_told: set[str] = set()  # the directions whose first list of changes has its open places
        tags_told = False
        in_code = one["type"] in _PARTS_OF_CODE
        component = in_code and str(one["id"]).partition("::")[0].endswith(_FILES_WITH_TAGS) \
            and str(one["label"]).rpartition(".")[2][:1].isupper()  # as React writes a component
        calls_listed = any(g["rel"] == "calls" and g["direction"] == IN for g in one["groups"])
        have = {WRITE if g["rel"] in WRITES else g["rel"] for g in one["groups"] if g["direction"] == IN}
        also: list[_Also] = [{"rel": rel, "direction": IN} for rel in (READ, WRITE) if one.get("table") and rel not in have]
        untied_sources: set[str] = set()
        for group in (*one["groups"], *also):
            direction = group["direction"]
            if direction != IN and one["type"] not in _CODE or group["rel"] not in FROM_CODE \
                    or group["rel"] in WRITES and direction in changes_told:
                continue
            if group["rel"] == USES_COMPONENT and not in_code:
                continue  # a design uses the components of a design: the map draws none of those
            if group["rel"] in WRITES:
                changes_told.add(direction)
            if files is None:
                files = not_read()
            places = _open_places(store, group["rel"], one["id"], direction)
            if direction == IN and group["rel"] == USES_COMPONENT and not calls_listed:  # "nobody calls it" is not said beside its users
                places = sorted({*places, *_open_places(store, "calls", one["id"])})
            if direction == IN and group["rel"] == "calls" and one["type"] == "route":  # an address is called by what requests it
                places = sorted({*places, *_open_places(store, "requests", one["id"])})
            total = len(places)
            if direction == IN and not tags_told and group["rel"] in _USERS and (component or group["rel"] == USES_COMPONENT):
                tags_told = True
                waits, tags = _open_tags(store)
                total, places = total + waits, sorted({*places, *tags})
            if direction == IN and group["rel"] == "calls" and in_code:
                group["not_counted"] = "uses as a value"  # no reader of calls looks for them
                waits, calls = _open_calls(store, str(one["id"]))
                total, places = total + waits, sorted({*places, *calls})
            if places:
                group["open"] = {"total": total, "places": places[:_NAMED]}
            of, untied = _untied_places(store, group["rel"], one, direction)
            if of == "table":
                untied_sources.update(place.partition(":")[0] for place in untied)
            if untied:
                group["untied"] = {"of": of, "total": len(untied), "places": untied[:_NAMED]}
            if files and direction == IN:
                group["not_read"] = {"total": len(files), "languages": counted(files.values()), "places": list(files)[:_NAMED]}
            for key in ("open", "untied", "not_read"):
                if key in group:
                    group[key] = mask_tree(group[key])
        if not one.get("table"):
            continue
        rows = {str(item["id"]) for group in one["groups"] if in_table(group) for item in group["items"]}
        unknown = _open_in(store, str(one["id"]), rows)
        unknown.update((row, NOT_KNOWN["reads_or_writes"]) for row in rows if source_of(row) in untied_sources)
        if unknown:
            one["unknown"] = unknown
        if said := [group for group in also if any(key in group for key in ("open", "untied", "not_read"))]:
            one["also_open"] = said


__all__ = ["LeftOpen", "add_open_ends", "code_not_read", "left_open"]
