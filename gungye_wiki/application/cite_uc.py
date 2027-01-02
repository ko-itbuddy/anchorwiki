"""Evidence as a person or an agent names it: a place in a source. Commit and hash are worked out here."""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.application.fetch_uc import fetch_sources
from gungye_wiki.application.ingest_uc import IngestOutcome, ingest_sources
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.answer_schema import extract_version_and_locator
from gungye_wiki.domain.documents import plain_path as one_spelling
from gungye_wiki.domain.model import Anchor, Locator, Rows, canonical_json
from gungye_wiki.domain.not_seen import INSTEAD, ClosedByName, closed_because, closed_place, why_unreadable
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.proof import plain_path
from gungye_wiki.domain.read_from import read_from, repository_names
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.ports.protocols import Clock, DumpCodec, EvidenceAdapter, VersionControl, WorkspaceFS

_UNIT_NAMES = ("ticket_key", "unit_id", "page_id", "node_id", "file")
_MARK = re.compile(r"^\s*\[(?:heuristic|confirmed)[^\]]*\]\s+")  # how sure an answer is, printed before the place
_LINES = re.compile(r"(\d+)(?:-(\d+))?")
HOW = "<source>:<path>:<line> or <source>:<path>:<first>-<last> in code, <source>:<document>:<heading> in documents (#2 behind it: its second paragraph), <source>:<number or name> for a whole ticket, page or screen; or the place exactly as an answer prints it"


class NotInDocument(ValueError):
    """The document has no such heading or paragraph. The pieces of its source can be older than the document."""

    def __init__(self, source: str, said: str) -> None:
        super().__init__(f"{said}. In a git folder only what is committed, and pushed where it has an origin, is read: "
                         "commit it, push it, then record again; or name a heading the document has")
        self.source = source


def read_again(
    source: str, fs: WorkspaceFS, codec: DumpCodec, clock: Clock, pack: Pack, vcs_by_kind: dict[str, VersionControl],
    adapters: dict[str, EvidenceAdapter], *, kb_dir: str, dump_dir: str,
) -> IngestOutcome:
    """Fetch and ingest this one source. ValueError: it cannot be read now, with the reason and what to do."""
    with codec.look(dump_dir, "source") as look:
        others = [str(s["name"]) for s in own_sources(look.find("source")) if s["name"] != source]
    try:
        errors = fetch_sources(fs, codec, clock, vcs_by_kind, kb_dir=kb_dir, dump_dir=dump_dir, go_on=True, leave=others).errors
        if not errors:
            done = ingest_sources(fs, codec, pack, vcs_by_kind, adapters, kb_dir=kb_dir, dump_dir=dump_dir, source_filter=source)
            if done.ok:
                return done
            errors = done.errors
    except (OSError, RuntimeError) as exc:
        errors = [str(exc)]
    raise ValueError(f"source {source!r} could not be read again: {'; '.join(errors) or 'its rows were refused'}; "
                     "repair that, run update.py for this knowledge base, then record again")


def evidence_at(
    values: Iterable[str], rows: Rows, pack: Pack, fs: WorkspaceFS, kb_dir: str, adapters: Mapping[str, EvidenceAdapter]
) -> list[dict[str, Any]]:
    """The evidence rows for these values. Each is a place (see `HOW`), or JSON as it is stored; there the
    kind and the anchor may be left out. ValueError says what is wrong with one."""
    found: list[dict[str, Any]] = []
    for value in values:
        value = _MARK.sub("", value)
        if value.lstrip()[:1] in ("[", "{"):
            parsed = json.loads(value)
            items = parsed if isinstance(parsed, list) else [parsed]
        else:
            items = [_lines(value, rows, pack) or _printed(value.strip(), rows, pack, adapters) or _place(value, rows, pack)]
        for item in items:
            if not isinstance(item, dict):
                raise ValueError("each evidence item must be a JSON object")
            if missing := {"source", "locator_json"} - item.keys():
                raise ValueError(f"evidence missing column {min(missing)}")
            item = _one_spelling(item)
            if part := closed_place(*(json.loads(v) if isinstance(v, str) else v for v in (item["locator_json"], item.get("anchor_json") or {})), opens=True):
                raise ValueError(f"cannot cite this place of {item['source']}: {closed_because(part)}; {INSTEAD}")
            found.append(item if {"kind", "anchor_json"} <= item.keys() else _anchored(item, rows, pack, fs, kb_dir, adapters))
    return found


def _one_spelling(item: dict[str, Any]) -> dict[str, Any]:
    where = item["locator_json"]
    where = where if isinstance(where, dict) else json.loads(where)
    if not isinstance(where, dict) or "path" not in where or (path := plain_path(str(where["path"]))) == where["path"]:
        return item
    return {**item, "locator_json": Locator("code", {**where, "path": path}).to_json()}


def _source(name: str, rows: Rows) -> dict[str, Any]:
    raw = rows.get("source", (name,))
    if raw is None:
        known = ", ".join(sorted(str(s["name"]) for s in own_sources(rows.table("source"))))
        raise ValueError(f"no source {name!r} is registered; there are: {known or 'none'}")
    return raw


def _lines(value: str, rows: Rows, pack: Pack) -> dict[str, Any] | None:
    """Lines of code in a source that is named: they are cited as they are now."""
    source, _, rest = value.partition(":")
    path, _, where = rest.rpartition(":")
    raw, lines = rows.get("source", (source,)), _LINES.fullmatch(where)
    if raw is None or not path or lines is None or pack.adapter_of(str(raw["kind"])) != "code":
        return None
    first, last = int(lines[1]), int(lines[2] or lines[1])
    if not 1 <= first <= last:
        raise ValueError(f"{value!r}: the lines go from {first} to {last}")
    return {"source": source, "locator_json": {"path": path, "line": first, "line_end": last}}


def _whole(found: dict[tuple[str, str, str], tuple[str, str]]) -> dict[tuple[str, str, str], tuple[str, str]]:
    """A function and its first line are printed alike: of places in one version of one file that begin together, the one that holds the others."""
    beginnings, ends = set(), {}
    for key in found:
        where, anchor = json.loads(key[1]), json.loads(key[2])
        beginnings.add((key[0], where.get("path"), where.get("line"), anchor.get("commit"), anchor.get("blob_sha")))
        ends[key] = where.get("line_end") or 0
    widest = [key for key in found if ends[key] == max(ends.values())]
    if len(beginnings) > 1 or len(widest) > 1 or None in next(iter(beginnings))[1:4]:
        return found
    return {widest[0]: found[widest[0]]}


def _printed(value: str, rows: Rows, pack: Pack, adapters: Mapping[str, EvidenceAdapter]) -> dict[str, Any] | None:
    """The stored piece whose place an answer prints like this, with the hash of what the answer showed."""
    sources = own_sources(rows.table("source"))
    kinds, names = {str(s["name"]): str(s["kind"]) for s in sources}, repository_names(sources)

    def told(row: dict[str, Any]) -> tuple[str, tuple[str, ...]]:
        """The kind of the row, and all that an answer can print for its place: the first two begin with the source."""
        source, kind = str(row["source"]), str(row.get("kind") or kinds.get(str(row["source"]), ""))
        if source not in kinds or (name := pack.adapter_of(kind)) not in adapters:
            return kind, ()
        where, anchor = json.loads(row["locator_json"]), json.loads(row["anchor_json"])
        short, full = extract_version_and_locator(name, where, anchor)[0], adapters[name].format(Locator(name, where), Anchor(name, anchor))
        origin = read_from(source, anchor, names) if name == "code" else ""
        return kind, (f"{source}:{short}", f"{source}:{full}", short, full, *((f"{origin} {short}", f"{origin} {full}") if origin else ()))

    # The answers are kept for as long as the same sources are read in the same way.
    way = ("printed", id(pack), *sorted(adapters), canonical_json(sources))
    for table in ("chunk", "evidence"):  # a chunk is the whole passage, and comes first
        found: dict[tuple[str, str, str], tuple[str, str]] = {}
        kind_at: dict[tuple[str, str, str], str] = {}
        for row in rows.having(table, way, lambda row: told(row)[1], value):
            kind, forms = told(row)
            at = (str(row["source"]), str(row["locator_json"]), str(row["anchor_json"]))
            found.setdefault(at, (forms[0], forms[1]))
            kind_at.setdefault(at, kind)
        if len(found) > 1:
            found = _whole(found)
        if len(found) > 1:
            several = next((choices for i in (0, 1) if len(choices := sorted({f[i] for f in found.values()})) > 1), [])
            raise ValueError(f"{value!r} fits more than one place" + (f"; write one of: {'; '.join(several[:5])}" if several else ""))
        for at in found:
            source, where_json, anchor_json = at
            return {"kind": kind_at[at], "source": source, "locator_json": where_json, "anchor_json": anchor_json}
    return None


def _place(value: str, rows: Rows, pack: Pack) -> dict[str, Any]:
    source, _, rest = value.partition(":")
    path, _, where = rest.rpartition(":")
    if not (source and rest):
        raise ValueError(f"{value!r} names no place; write {HOW}")
    adapter = pack.adapter_of(str(_source(source, rows)["kind"]))
    if adapter == "design":
        return {"source": source, "locator_json": _unit(source, rest.strip(), rows)}
    if not (path and where):
        raise ValueError(f"{value!r} names no place; write {HOW}")
    if adapter == "doc":
        doc, _, heading = rest.partition(":")
        return {"source": source, "locator_json": _paragraph(source, doc, heading, rows)}
    raise ValueError(f"{value!r} names no place in a source of the kind {adapter!r}; write {HOW}")


def _unit(source: str, name: str, rows: Rows) -> dict[str, Any]:
    """The ticket, page or screen that has this number or name. It is cited as a whole, as when it was read."""
    def read() -> dict[str, dict[str, dict[str, Any]]]:
        found: dict[str, dict[str, dict[str, Any]]] = {}
        for c in rows.table("chunk"):
            if (where := json.loads(c["locator_json"])).get("unit_id"):
                found.setdefault(str(c["source"]), {})[str(where["unit_id"])] = where
        return found

    units = rows.once("units of sources", ("chunk",), read).get(source, {})

    def called(text: str) -> list[str]:
        return [u for u, where in units.items() if text.casefold() in {str(where.get(k) or "").casefold() for k in _UNIT_NAMES}]

    if len(fits := called(name)) == 1:
        return units[fits[0]]
    if fits:
        raise ValueError(f"{source} has more than one {name!r}: {'; '.join(sorted(fits))}")
    whole = name.partition(":")[0].strip()
    if len(called(whole)) == 1:
        raise ValueError(f"{whole!r} is cited as a whole, without a heading: write '{source}:{whole}'")
    names = sorted({str(where.get("ticket_key") or unit) for unit, where in units.items()})
    near = ([n for n in names if n[:4].casefold() == name[:4].casefold()] or names)[:3]
    raise ValueError(f"{source} has no {name!r}; it has {len(names)}" + (f", such as {', '.join(near)}" if near else ": read it first with update.py"))


def _paragraph(source: str, doc: str, heading: str, rows: Rows) -> dict[str, Any]:
    """A heading may be given without those above it, when the document has only one of that name."""
    def read() -> dict[tuple[str, Any], set[str]]:
        found: dict[tuple[str, Any], set[str]] = {}
        for c in rows.table("chunk"):
            where = json.loads(c["locator_json"])
            if "section" in where and isinstance(where.get("doc_id"), str):
                found.setdefault((str(c["source"]), where["doc_id"]), set()).add(str(where["section"]))
        return found

    stored = rows.once("sections of documents", ("chunk",), read)
    if (source, doc) not in stored:  # git may hold the letters of the name in the other of two spellings
        doc = next((str(name) for of, name in sorted(stored) if of == source and one_spelling(str(name)) == one_spelling(doc)), doc)
    known = stored.get((source, doc), set())
    heading, number = heading.strip(), re.search(r"\s*#(\d+)\s*$", heading)
    if number and not any(s == heading or s.endswith(f" > {heading}") for s in known):  # else the heading itself ends like that
        heading = heading[: number.start()].strip()
    else:
        number = None
    fits = [s for s in sorted(known) if s.endswith(f" > {heading}")]
    if heading not in known and not fits and (masked := mask_values(heading, words=True)) != heading:
        mfits = [s for s in sorted(known) if s.endswith(f" > {masked}")]
        if masked in known:
            heading = masked
        elif len(mfits) == 1:
            heading, fits = masked, mfits
        elif len(mfits) > 1:
            raise ValueError(f"{doc} has more than one {masked!r}: {'; '.join(mfits)}")
    if heading not in known and len(fits) > 1:
        raise ValueError(f"{doc} has more than one {heading!r}: {'; '.join(fits)}")
    return {"doc_id": doc, "section": fits[0] if heading not in known and fits else heading, "paragraph": int(number[1]) if number else 1}


def _anchored(
    item: dict[str, Any], rows: Rows, pack: Pack, fs: WorkspaceFS, kb_dir: str, adapters: Mapping[str, EvidenceAdapter]
) -> dict[str, Any]:
    raw = _source(str(item["source"]), rows)
    kind = str(item.get("kind") or raw["kind"])
    name = pack.adapter_of(kind)
    where = item["locator_json"] if isinstance(item["locator_json"], dict) else json.loads(item["locator_json"])
    if name not in adapters:
        raise ValueError(f"evidence of the kind {kind!r} needs its anchor_json")
    place, src = Locator(name, where), resolve_source(raw, kb_dir, fs)
    try:
        anchor = item.get("anchor_json") or adapters[name].anchor(src, place).to_json()
        if name == "code" and "line" in where and not adapters[name].read(src, place, adapters[name].anchor(src, place)):
            raise ValueError("there is nothing in these lines")
    except (OSError, RuntimeError, KeyError, ValueError) as exc:
        said = f"cannot cite {raw['name']}:{where.get('path') or where.get('doc_id') or where}: {why_unreadable(exc)}{f'; {INSTEAD}' if isinstance(exc, ClosedByName) else ''}"
        if name == "doc" and isinstance(exc, FileNotFoundError):
            raise NotInDocument(str(raw["name"]), said) from exc
        raise ValueError(said) from exc
    return {**item, "kind": kind, "locator_json": place.to_json(), "anchor_json": anchor}
