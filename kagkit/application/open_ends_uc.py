"""Where a list of relations may be short: places that the map left open, and code files that it cannot read."""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Mapping, Sequence
from typing import Any, TypedDict

from kagkit.application.index_uc import INDEX
from kagkit.application.sources import own_sources, resolve_source
from kagkit.domain.code_files import counted, without_reader
from kagkit.domain.crud_table import NOT_KNOWN, in_table
from kagkit.domain.filters import Condition, Where
from kagkit.domain.model import Rows, SourceUnreachableError
from kagkit.domain.node_id import source_of
from kagkit.domain.code_facts import USES_COMPONENT
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import mask_tree
from kagkit.domain.relations import IN, OPENED, OUT
from kagkit.domain.table_access import EITHER, READ, UNBOUND, WRITE, WRITES, asks_for
from kagkit.domain.writer_rules import GAP, MAX_CANDIDATES, OPEN
from kagkit.ports.protocols import KnowledgeStore, VersionControl, WorkspaceFS

FROM_CODE = frozenset({READ, *WRITES, "requests", "calls", USES_COMPONENT})  # what the map draws from code to another thing
# A list of one of these, towards a part of the code, is where a person reads who uses a component.
_USERS = (USES_COMPONENT, "calls", WRITE)
_PARTS_OF_CODE = ("function", "class")
_CODE = (*_PARTS_OF_CODE, "module")  # what relations are drawn from
_FILES_WITH_TAGS = (".ts", ".tsx", ".js", ".jsx", ".mts", ".cts", ".mjs", ".cjs", ".vue")  # what a `<X/>` can name is in one
# The name or the address is only known when the program runs, or the file was not read: it may be any.
_MAY_BE_ANY = frozenset({"table-dynamic", "base-unbound", "base-ambiguous", "url-dynamic", "path-not-literal", "parse-error", "library-unread"})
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


def _place(store: KnowledgeStore, gap: str) -> str:
    rows = store.evidence(f"node:{gap}")
    if not rows:
        return gap
    where = json.loads(rows[0]["locator_json"])
    line = where.get("line_start") or where.get("line")
    return f"{rows[0]['source']}:{where.get('path', '')}{f':{line}' if line else ''}"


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
            meant = node in candidates or not candidates and attrs.get("reason") in _MAY_BE_ANY or attrs.get("kind") == "db"
        if meant:
            places.add(_place(store, str(gap["id"])))
    return sorted(places)


def _declared_at(store: KnowledgeStore, route: str, candidate: str) -> bool:
    """Whether `source:file:line`, as a call names the routes that fit it, stands in the lines that declare `route`."""
    where, _, line = candidate.rpartition(":")
    for row in store.evidence(f"node:{route}"):
        at = json.loads(row["locator_json"])
        start = at.get("line_start") or at.get("line") or 0
        if where == f"{row['source']}:{at.get('path', '')}" and line.isdigit() and start <= int(line) <= (at.get("line_end") or start):
            return True
    return False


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
    meant = "schema." + node.removeprefix("table.").rpartition("/")[0] if of == "table" else node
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
            holds = (not candidates or meant in candidates or len(candidates) >= MAX_CANDIDATES  # a list that was cut rules nothing out
                     or of == "route" and any(_declared_at(store, node, c) for c in candidates))
        if holds:
            places.append(_place(store, str(gap["id"])))
    return of, sorted(places)


def _open_tags(store: KnowledgeStore) -> tuple[int, list[str]]:
    """(how many `<X/>` could not be decided, where the first one of each source stands). Any of them may show any component:
    one row stands for all of a source, and it names none."""
    where = Where(types=(GAP,), conditions=(Condition("rel", "in", (USES_COMPONENT,), (GAP,)), Condition("state", "=", (OPEN,), (GAP,))))
    found = store.matching(where)
    waits, places = 0, set()
    for gap in store.neighbours(sorted(found), depth=0)[0] if found else []:
        waits += int(json.loads(gap.get("attrs_json") or "{}").get("waits", 1))
        places.add(_place(store, str(gap["id"])))
    return waits, sorted(places)


def unread_libraries(store: KnowledgeStore, types: Collection[str], sources: Collection[str]) -> tuple[str, ...]:
    """`name (source:path:line)` of the libraries that no reader knows and that a list of rows of these types could lack rows of."""
    rels = tuple(rel for kind, rel in _LISTS.items() if kind in types)
    if not rels:
        return ()
    where = Where(types=(GAP,), conditions=(
        Condition("rel", "in", rels, (GAP,)), Condition("state", "=", (OPEN,), (GAP,)), Condition("reason", "=", ("library-unread",), (GAP,))))
    found = store.matching(where)
    said = []
    for gap in store.neighbours(sorted(found), depth=0)[0] if found else []:
        place = _place(store, str(gap["id"]))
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


__all__ = ["add_open_ends", "code_not_read"]
