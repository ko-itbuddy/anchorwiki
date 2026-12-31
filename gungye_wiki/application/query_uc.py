"""Deterministic logical-form query executor: runs the steps of a plan one after the other and puts the answer together."""

from __future__ import annotations

import functools
import hashlib
import json
from collections import Counter
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from dataclasses import replace
from datetime import datetime
from itertools import groupby
from typing import Any

from gungye_wiki.application.cache_uc import prune_unservable
from gungye_wiki.application.cut_files import _clean_detail, original_notice
from gungye_wiki.application.fetch_uc import load_fetch_stamp
from gungye_wiki.application.findings import Made, read_ahead
from gungye_wiki.application.query_text import PASSAGES, ROWS, ResultText, lines_of_dates, lines_of_filter, lines_of_what_is_missing
from gungye_wiki.application.running_uc import beside_rows
from gungye_wiki.application.same_name_uc import names_with_several
from gungye_wiki.application.seed_uc import Question, in_order, seed, sort_value
from gungye_wiki.application.snapshot_uc import folders_away
from gungye_wiki.application.passage_dates_uc import passage_dates
from gungye_wiki.application.source_dates_uc import Cited, chunk_as_cited
from gungye_wiki.application.sources import registered_sources, resolve_source
from gungye_wiki.application.stated_links_uc import documents_of, stated_links
from gungye_wiki.application.texts_uc import personal_rules
from gungye_wiki.application.wiki_reads import Search, SoFar, Wiki
from gungye_wiki.domain.addresses import Address
from gungye_wiki.domain.alignment import LEADS, WEAK, asks_for_code, content_words, nearest
from gungye_wiki.domain.answer_lines import DOC_FIRST, search_notes
from gungye_wiki.domain.answer_schema import passages_in_answer
from gungye_wiki.domain.chunking import TITLES_MODE
from gungye_wiki.domain.decision import Standing, is_open, place
from gungye_wiki.domain.decision import describe as describe_decision
from gungye_wiki.domain.derived import compute_fingerprint
from gungye_wiki.domain.documents import DOCUMENT
from gungye_wiki.domain.filters import STEP_TIMES, TIMES, FilterError, Page, Where, argument, check_field, declared_for, in_order_of, in_time, matches
from gungye_wiki.domain.found_rows import NOTHING, UNDECIDED, QueryOutcome, graded, shortest_path, widened
from gungye_wiki.domain.freshness import require_fresh_fetch
from gungye_wiki.domain.korean_stem import asks_for_method, negated_terms, predicate_matches, search_text
from gungye_wiki.domain.logical_form import QueryPlan, default_plan, list_plan
from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Source
from gungye_wiki.domain.names import another_number
from gungye_wiki.domain.not_seen import NO_TEXT
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import Settings, find_personal
from gungye_wiki.domain.pieces import new_personal_data
from gungye_wiki.domain.read_from import repository_names
from gungye_wiki.domain.record_date import RecordDate
from gungye_wiki.domain.redaction import mask_tree, mask_values
from gungye_wiki.domain.row_hash import format_row_key, row_key_for_row
from gungye_wiki.domain.same_name import SEVERAL
from gungye_wiki.domain.told import in_text
from gungye_wiki.ports.protocols import Clock, DumpCodec, EvidenceAdapter, KnowledgeStore, SourceCache, WorkspaceFS
from gungye_wiki.ports.running_branch import FilesOnBranch

Row = dict[str, Any]
Args = Mapping[str, Any]
Original = tuple[EvidenceAdapter, Source, Locator, Anchor]
_NO_GUIDE = "방법을 적은 곳을 찾지 못했습니다"
_DOC_ADAPTERS = frozenset(("doc", "doc_lines"))
_FILE_SUFFIXES = frozenset(("py", "sql", "ts", "js", "rs", "go", "java", "kt", "md"))


def path_between(store: KnowledgeStore, a_ids: list[str], b_ids: set[str], max_hops: int, refuted: Collection[str]) -> list[Row]:
    """The shortest path; the relations are read step by step from `a_ids`, until one of `b_ids` is reached."""
    edges: dict[tuple[str, str, str], Row] = {}
    reached, ring = set(a_ids), set(a_ids)
    for _ in range(max_hops):
        if not ring or reached & b_ids:
            break
        new = [e for e in store.edges_of(sorted(ring), depth=1) if row_key_for_row("edge", e) not in refuted]
        edges |= {(e["src"], e["rel"], e["dst"]): e for e in new}
        ring = {end for e in new for end in (e["src"], e["dst"])} - reached
        reached |= ring
    return shortest_path([edges[key] for key in sorted(edges)], a_ids, b_ids, max_hops)


def _expand(wiki: Wiki, so_far: SoFar, args: Args) -> Row:
    data, most, weak, called = so_far.results[str(args["var"])], wiki.pack.max_rows, so_far.weak, so_far.outcome.called
    seed_ids = [r["id"] for r in data.get("items", []) if "id" in r]
    depth = min(int(args.get("depth", 1)), 2)
    around = functools.partial(wiki.store.neighbours, rel=str(args["rel"]) if args.get("rel") else None, direction=str(args.get("dir", "both")))
    nodes, edges = around(seed_ids, depth=depth)
    if weak.intersection(seed_ids):  # what is only beside weak rows is no better than they are
        sound = [i for i in seed_ids if i not in weak]
        near_by = min(depth, 1) if called.keys() & {*sound} else depth  # two steps from a named row stands much that it has nothing to do with
        apart = {n["id"] for n in around(sound, depth=near_by)[0]} if sound else set()
        weak |= {n["id"] for n in nodes} - apart
    if written := [i for i in seed_ids if i in so_far.exactly and i not in weak] if so_far.numbers else []:  # asked by a number: two steps away is another one's
        weak |= {n["id"] for n in nodes} - {*written, *(n["id"] for n in around(written, depth=min(depth, 1))[0])}
    first = called.keys() & {*seed_ids}
    own = [e for e in edges if first & {e["src"], e["dst"]}]
    seed_rank = {sid: idx for idx, sid in enumerate(seed_ids)}
    rest = [e for e in edges if not first & {e["src"], e["dst"]}]
    rest.sort(key=lambda e: min(seed_rank.get(e["src"], len(seed_ids)), seed_rank.get(e["dst"], len(seed_ids))))
    edges = own + rest
    if first:  # its own relations are not cut off by those of other rows
        near = {end for e in own for end in (e["src"], e["dst"])}
        nodes.sort(key=lambda n: (n["id"] not in first, n["id"] not in near))
    so_far.outcome.edges_left_out += max(0, len(edges) - most)
    so_far.edges_of_others += max(0, len(edges) - max(most, len(own)))
    return {"kind": "graph", "items": in_order(wiki, so_far, nodes[:most]), "edges": edges[:most],
            "chunk_hits": [ch for ch in data.get("chunk_hits", []) if not seed_ids or ch.get("beside")]}


def _path(wiki: Wiki, so_far: SoFar, args: Args) -> Row:
    def ends(ref: str) -> list[str]:
        if ref in so_far.results:
            return [r["id"] for r in so_far.results[ref].get("items", []) if "id" in r]
        return [ref] if ref in wiki.nodes else []

    found = path_between(wiki.store, ends(str(args["a"])), set(ends(str(args["b"]))), min(int(args.get("max", 4)), 4), wiki.refuted)
    return {"kind": "edges", "items": found[: wiki.pack.max_rows]}


def _chunks(wiki: Wiki, so_far: SoFar, args: Args, question: Question) -> Row:
    var, most = str(args["var"]), wiki.pack.max_rows
    items, hits = so_far.results[var].get("items", []), so_far.results[var].get("chunk_hits", [])
    search = so_far.behind.get(var, so_far.searches[-1])
    # A row of the source asked for is linked to every passage that names it, also to those of other sources.
    of_source = Where(sources=question.where.sources, exclude_sources=question.where.exclude_sources, passages=True)
    at_hand = [str(item["id"]) for item in items if item.get("id")]
    linked: dict[str, None] = {}
    for nid, passages in wiki.links.passages_of(at_hand).items():
        for cid in passages:
            so_far.linked_by.setdefault(cid, set()).add(nid)
            linked[cid] = None
    meet, blank = search.sift(list(wiki.passages.of(linked).values()), at_hand)
    search.left.update(blank)
    collected: dict[str, Row] = {}

    def collect(found: Iterable[Row]) -> None:
        for ch in found:
            collected.setdefault(ch["chunk_id"], ch)

    collect([*(ch for ch in hits if ch.get("beside")), *meet])
    labels = [str(r["label"]) for r in items if r.get("label")]
    if not collected and labels:
        collect(search.best_of(labels, 10, at_hand, of_source))
    collect(hits)
    if not collected and question.text.strip() and question.text not in so_far.searched:  # nothing to start from: the words of the plan's question
        words = question.words(wiki, question.text)[0]
        collect(search.best_of([*words.typed, *words.added], min(int(args.get("limit", 10)), most), at_hand, of_source))
    return {"kind": "chunks", "items": list(collected.values())[:most]}


def _heading(chunk: Row) -> str:
    locator = json.loads(chunk["locator_json"])
    return " ".join(str(locator.get(key, "")) for key in ("doc_id", "section", "title"))


def passage_rank(chunk: Row, terms: set[str], negative: set[str], document: bool) -> tuple[bool, int]:
    """Give a named heading more weight than incidental occurrences in prose."""
    title = _heading(chunk)
    heading = set(content_words(search_text(title.replace("_", " ").replace("-", " "))))
    text = str(chunk.get("text") or "")
    body = set(content_words(search_text(text)))
    polarity = negated_terms(text + " " + title)
    wrong = bool(terms & (negative ^ polarity))
    return document and not wrong, (8 * len(terms & heading) + len(terms & body)) if not wrong else -1


def _has_code_reference(question: str) -> bool:
    if any(question.split("`")[1:-1:2]):
        return True
    for is_path, chars in groupby(question, key=lambda ch: ch.isalnum() or ch in "_./-"):
        if is_path and "/" in "".join(chars)[1:-1]:
            return True
    parts = ["".join(chars) for _, chars in groupby(question, key=lambda ch: ch.isalnum() or ch == "_")]
    for index, (left, separator) in enumerate(zip(parts, parts[1:])):
        if left[-1].isalnum() or left[-1] == "_":
            if separator.startswith("()") or (separator == "." and parts[index + 2:index + 3] and parts[index + 2] in _FILE_SUFFIXES):
                return True
    return False


def _readable_docs(
    wiki: Wiki, fs: WorkspaceFS, kb_dir: str, sources: Collection[Mapping[str, Any]],
) -> list[str]:
    docs = [s for s in sources if wiki.adapter_of_source(s["name"]) in _DOC_ADAPTERS]
    away = set(folders_away(fs, docs, kb_dir, lambda table: wiki.store.sources_read() if table == "chunk" else ()))
    return sorted(s["name"] for s in docs if s["name"] not in away)


def _document_order(wiki: Wiki, out: QueryOutcome, bundle: Mapping[str, Row], checked: Callable[[], list[str]]) -> None:
    question = out.question
    registered_guides = {
        name for name, source in wiki.sources.items()
        if wiki.adapter_of_source(name) == "doc" and source.settings.get("mode") == TITLES_MODE
    }
    code_sources = {name for name in wiki.sources if wiki.adapter_of_source(name) == "code"}
    if not question or not (registered_guides or code_sources):
        return
    wiki.nodes.read(out.called)
    named_code = any(wiki.nodes[nid].get("type") in {"table", "class", "function", "method", "symbol", "view"}
                     for nid in out.called if nid in wiki.nodes)
    prefer_docs = out.result != WEAK and not (named_code or asks_for_code(question) or _has_code_reference(question))
    terms = set(content_words(search_text(question)))
    negative = negated_terms(question)

    shown = passages_in_answer(bundle)
    strong = {ch["chunk_id"] for ch in shown if not ch.get("weak") and out.result != WEAK}
    doc_nodes = [n for data in bundle.values() if data.get("kind") in ("nodes", "graph")
                 for n in data.get("items", ()) if n.get("type") == DOCUMENT and not n.get("weak") and out.result != WEAK]
    sections = [data for data in bundle.values() if data.get("kind") == "chunks"]
    notes = next(iter(sections or bundle.values()), None)
    if prefer_docs and doc_nodes and notes is not None:
        for node in doc_nodes:
            node["document_first"] = True
        notes.setdefault("search_notes", []).append(DOC_FIRST)
    for data in sections if prefer_docs else ():
        chunks = data["items"]
        for ch in chunks:
            if ch["chunk_id"] in strong and wiki.adapter_of_source(ch["source"]) in _DOC_ADAPTERS:
                document, score = passage_rank(ch, terms, negative, True)
                if document and score > 0:
                    ch["document_first"] = True
        if any(ch.get("document_first") for ch in chunks):
            chunks.sort(key=lambda ch: (
                not (ch.get("document_first") and ch["source"] in registered_guides), ch["source"] in code_sources,
            ))
            data.setdefault("search_notes", []).append(DOC_FIRST)
    if notes is not None and registered_guides and asks_for_method(question):
        guide_prefixes = tuple(f"{DOCUMENT}.{name}/" for name in registered_guides)
        if not (any(str(n.get("id", "")).startswith(guide_prefixes) for n in doc_nodes)
                or any(ch["source"] in registered_guides and ch["chunk_id"] in strong for ch in shown)):
            readable_guides = [name for name in checked() if name in registered_guides]
            notes.setdefault("search_notes", []).append(f"{_NO_GUIDE}. 확인한 원본: {', '.join(readable_guides) or '없음'}")


def _note_stem_matches(bundle: Mapping[str, Row], question: str) -> None:
    matches = predicate_matches(question)
    if not matches:
        return
    for data in bundle.values():
        kind = data.get("kind")
        rows = data.get("items", ()) if kind in ("nodes", "graph", "chunks") else ()
        if not rows:
            continue
        matched: set[str] = set()
        for row in rows:
            passage = kind == "chunks"
            text = f'{_heading(row)} {row.get("text") or ""}' if passage else f'{row.get("label") or ""} {row.get("summary") or ""}'
            original = set(content_words(text.replace("_", " ").replace("-", " ")))
            terms = original | set(content_words(search_text(text)))
            matched.update(word for word, stem in matches.items() if stem in terms and word not in original)
        if matched:
            data.setdefault("search_notes", []).extend(
                f"{in_text(word)} → {in_text(stem)}로 찾음" for word, stem in matches.items() if word in matched
            )


def _stem_plan(store: KnowledgeStore, plan: QueryPlan) -> QueryPlan | None:
    """Retry with Korean predicate stems only when that keeps all indexed words."""
    question = plan.question
    candidate = search_text(question)
    typed, normalized = set(content_words(question)), set(content_words(candidate))
    if not normalized - typed:
        return None
    _, counts = store.holders(sorted(typed ^ normalized), [])
    if any(counts.get(word, (0,))[0] for word in typed - normalized):
        return None
    if not any(counts.get(word, (0,))[0] for word in normalized - typed):
        return None
    first, *tail = plan.steps
    return replace(plan, steps=(replace(first, args={**first.args, "text": candidate}), *tail))


def _table(wiki: Wiki, so_far: SoFar, question: Question, known_fields: bool, op: str, args: Args, out: str) -> Row:
    """Filter, Sort and Count."""
    data, named, most = so_far.results[str(argument(op, out, args, "var"))], f"{op} {out!r}", wiki.pack.max_rows
    items = data.get("items", [])
    name = str(args.get("by") or "") if op == "Count" else str(argument(op, out, args, "field"))
    of_time = name in STEP_TIMES and any("attrs_json" in r for r in items)
    if name and known_fields and not of_time:
        check_field(named, items, name, wiki.value, wiki.pack)
    if op == "Count":
        groups = sorted(Counter(str(wiki.value(r, name)) for r in items).items()) if name else ()
        return {"kind": "counts", "items": [{"group": k, "count": v} for k, v in groups] if name else [{"count": len(items)}]}
    if op == "Sort":
        items = in_order_of(named, items, name, wiki.value, bool(args.get("desc", False)))
    else:
        cmp_op, target = str(argument(op, out, args, "op")), argument(op, out, args, "value")
        fits = in_time(named, question.where.calendar, name, cmp_op, target) if of_time else None
        items = [r for r in items if (fits(wiki.value(r, name)) if fits else matches(named, r, name, wiki.value(r, name), cmp_op, target, declared_for(r, name, wiki.pack)))]
    return {"kind": data.get("kind", "items"), "items": items[:most]}


def _personal_notice(original: Original, wiki: Wiki | None, personal: Settings, full: str, text: str) -> str:
    adapter, src, loc, gye = original

    def check(name: str, doc: str, content: str) -> list[tuple[str, str, int, str]]:
        if (name, doc) in personal.allowed or not find_personal(content, personal.patterns):
            return []
        stored = wiki.store.passages_in([(name, doc)]) if wiki is not None and doc else []
        return new_personal_data(personal, name, doc, content, stored)

    return original_notice(src, loc, gye, full, text, personal, check, adapter=adapter)


def _matches_anchor(loc: Locator, gye: Anchor, full: str, text: str) -> bool:
    expected = str(gye.data.get("sha256", ""))
    if not expected:
        return False
    if loc.kind == "web":
        candidates = (full, full.replace("\r\n", "\n").strip(), text.strip())
    else:
        candidates = (text, text.strip(), full.strip())
    return any(hashlib.sha256(value.encode("utf-8")).hexdigest() == expected for value in candidates)


def _text_of(
    original: Original, cache: SourceCache | None, wiki: Wiki | None = None, personal: Settings = Settings(),
    ensure_pruned: Callable[[], None] = lambda: None,
) -> tuple[str, str]:
    """(the text of the original at this place, why it could not be read)."""
    adapter, src, loc, gye = original
    key = f"{src.name}|{loc.kind}|{gye.anchor_id()}|{gye.data.get('blob_sha') or gye.data.get('sha256', '')}|{loc.key()}"
    path = next((str(loc.data[k]) for k in ("path", "doc_id", "file", "url") if loc.data.get(k)), "")
    keep = cache if cache is not None and adapter.cache_policy(src, loc).allowed else None
    screen = loc.kind not in ("code", "kb")
    try:
        if keep is not None:
            ensure_pruned()
        if not screen and keep is not None and (kept := keep.get(key, path)):
            return kept, ""
        same = adapter.is_current(src, loc, gye).status == DriftStatus.SAME
        cached = ""
        if screen and same and keep is not None and (kept := keep.get(key, path)) and _matches_anchor(loc, gye, kept, kept):
            if notice := _personal_notice(original, wiki, personal, kept, kept):
                return "", notice
            cached = kept
        # A matching excerpt says nothing about new personal data elsewhere in the document.
        full_text, text = adapter.read_full(src, loc, gye)
        if screen:
            same = same and _matches_anchor(loc, gye, full_text, text)
            if notice := _personal_notice(original, wiki, personal, full_text, text):
                return "", notice
            if cached and same:
                return cached, ""
        if keep is not None and same:
            keep.put(key, path, text, {"source": src.name, "kind": loc.kind, "anchor_json": gye.to_json(), "locator_path": path}, full_text=full_text)
    except Exception as exc:  # noqa: BLE001
        return "", _clean_detail(str(exc), personal.patterns) if screen else str(exc)
    return text, ""


def _readable(wiki: Wiki, items: Iterable[Row]) -> Iterator[tuple[Row, str, int, Row, Original]]:
    """(row, its key, number, evidence, original) for all evidence of these rows whose original something here can read."""
    items = [item for item in items if "id" in item]
    wiki.evidence.read(format_row_key("node", (item["id"],)) for item in items)
    for item in items:
        for n, ev in enumerate(wiki.evidence_of(item["id"])):
            adapter, src, loc, gye = wiki.original(ev)
            if adapter is not None and src is not None:
                yield item, format_row_key("node", (item["id"],)), n, ev, (adapter, src, loc, gye)


def _source(
    wiki: Wiki, so_far: SoFar, args: Args, cache: SourceCache | None, personal: Settings,
    ensure_pruned: Callable[[], None] = lambda: None,
) -> Row:
    from contextlib import nullcontext

    data, limit = so_far.results[str(args["var"])], min(int(args.get("context", 5)), wiki.pack.max_rows)
    items, hits, excerpts = data.get("items", []), data.get("chunk_hits", []), []
    ctx = cache.reading() if cache is not None and hasattr(cache, "reading") else nullcontext()
    with ctx:
        for item, key, n, ev, original in _readable(wiki, items[:limit]):
            if n < limit:
                text, error = _text_of(original, cache, wiki, personal, ensure_pruned)
                excerpts.append({"id": item["id"], "row_key": key, "seq": int(ev["seq"]), "label": item.get("label", ""), "confidence": item.get("confidence", "heuristic"),
                                 "citation": wiki.citation(ev), "text": text, "read_error": error})
    # Passages: beside rows those that answer too, without any row all that were found.
    passages = [ch for ch in hits if ch.get("beside")] if excerpts else ([it for it in items if "chunk_id" in it] or hits)[:limit]
    excerpts += [{"id": ch["chunk_id"], "label": str(ch["source"]), "confidence": "heuristic", "citation": wiki.place_of(ch) or str(ch["chunk_id"]),
                  "text": ch["text"] or "", **({"read_error": NO_TEXT} if ch["text"] is None else {})} for ch in passages]
    so_far.citations |= dict.fromkeys(one["citation"] for one in excerpts)
    return {"kind": "sources", "items": excerpts}


def _drift(wiki: Wiki, so_far: SoFar, args: Args) -> Row:
    drifts = []
    for _, key, _, _, (adapter, src, loc, gye) in _readable(wiki, so_far.results[str(args["var"])].get("items", [])):
        found = wiki.checked_drift(adapter, src, loc, gye)
        drifts.append({"row_key": key, "citation": adapter.format(loc, gye), "status": found.status.value, "detail": found.detail,
                       "new_anchor": adapter.format(found.new_locator or loc, found.new_anchor) if found.new_anchor is not None else ""})
    return {"kind": "drifts", "items": drifts}


def _relations(data: Mapping[str, Any]) -> list[Row]:
    return list(data["items"] if data.get("kind") == "edges" else data.get("edges", ()))


def _rows_in_hand(so_far: SoFar) -> set[str]:
    """Every row that the results name: listed, at an end of a relation, shown as a source or behind a passage."""
    data = so_far.results.values()
    listed = {str(one["id"]) for d in data for one in d.get("items", ()) if "id" in one}
    ends = {str(e[end]) for d in data for e in _relations(d) for end in ("src", "dst")}
    return listed | ends | {i for ids in so_far.linked_by.values() for i in ids}


def _say_what_is_known(wiki: Wiki, so_far: SoFar, where: Where) -> None:
    """Put at each row, passage and relation of all steps what the searches found out about it."""
    weak, linked_by = so_far.weak, so_far.linked_by

    def relation(e: Row) -> Row:
        ends = wiki.open_among({e["src"], e["dst"]})
        types = [str(wiki.nodes.get(e[end], {}).get("type", "")) for end in ("src", "dst")]
        meant = wiki.pack.meaning(e["rel"], *types)
        said = {"two_way": wiki.pack.two_way(e["rel"], *types), "no_reason": meant is not None and meant.weak}
        return dict(e, **({"undecided": ends} if ends else {}), **{name: True for name, holds in said.items() if holds})

    def node(n: Row) -> Row:
        unknown = [c.field.removeprefix("@") for c in where.conditions if where.include_unknown and n["type"] in c.types and wiki.recorded(n, c.field) is None]
        return dict(n, found_by=[], weak=n["id"] in weak, decision=wiki.decisions.get(n["id"]), unknown=unknown, **so_far.found_how(n["id"]))

    def passage(c: Row) -> Row:
        by = linked_by.get(c["chunk_id"], set())
        return dict(c, **so_far.found_how(c["chunk_id"]), weak=c["chunk_id"] in weak or bool(by) and by <= weak, undecided=wiki.open_among(by))

    def excerpt(s: Row) -> Row:
        return dict(s, **so_far.found_how(s["id"]), weak=s["id"] in weak, decision=wiki.decisions.get(s["id"]), undecided=wiki.open_among(linked_by.get(s["id"], set())))

    wiki.nodes.read(e[end] for e in (e for data in so_far.results.values() for e in _relations(data)) for end in ("src", "dst"))
    read_ahead(wiki.decisions, _rows_in_hand(so_far))
    says = {"nodes": node, "graph": node, "chunks": passage, "sources": excerpt, "edges": relation}
    for data in so_far.results.values():
        if say := says.get(str(data.get("kind"))):
            data["items"] = [say(one) for one in data["items"]]
        if "edges" in data:
            data["edges"] = [relation(e) for e in data["edges"]]
        if say and say is not relation:
            for item in data["items"]:
                key, text = str(item.get("chunk_id") or item.get("id")), str(item.get("text") or item.get("label") or "")
                if key not in so_far.exactly and (other := so_far.another.get(key) or another_number(so_far.numbers.values(), text)):
                    item.update(weak=True, another=other)


def _cite(wiki: Wiki, so_far: SoFar) -> None:
    """Every row and passage in the results is cited, also one whose text no step has read."""
    wiki.evidence.read_for(so_far.results.values())
    wiki.read_newer([
        *(ev for d in so_far.results.values() if d.get("kind") in ("nodes", "graph") for n in d["items"] for ev in wiki.evidence_of(n["id"])),
        *(chunk_as_cited(c, wiki.sources) for d in so_far.results.values() if d.get("kind") == "chunks" for c in d["items"]),
    ])
    for data in so_far.results.values():
        if data.get("kind") in ("nodes", "graph"):
            so_far.citations |= dict.fromkeys(wiki.citation(ev) for n in data["items"] for ev in wiki.evidence_of(n["id"]))
        elif data.get("kind") == "chunks":
            so_far.citations |= dict.fromkeys(wiki.citation(chunk_as_cited(ch, wiki.sources)) for ch in data["items"] if wiki.place_of(ch))


def _how_good(wiki: Wiki, so_far: SoFar, seeds: list[Row], listing: bool) -> list[str]:
    """Sets the result of the whole search, and says it."""
    out, found = so_far.outcome, {key for d in seeds for key in (*(n["id"] for n in d["items"]), *(c["chunk_id"] for c in d["chunk_hits"]))}
    if seeds and not found and any(one.passages or one.texts for one in out.filtered):  # not "nothing": what matches was not judged
        out.result = WEAK
        return ["RESULT weak: no row matches the filter, but there are passages of the originals, see above"]
    if seeds and not found:
        alike = nearest(" ".join(so_far.searched), wiki.store.sharing, limit=20)  # more than are said, for some may be left out
        out.result, out.near = NOTHING, mask_tree([w for w in alike if not another_number(so_far.numbers.values(), w)][:5])
        if listing:
            return ["RESULT nothing: no row matches the filter"]
        return [f"RESULT nothing: {'no row that the filter leaves' if out.filtered else 'no recorded row or passage'} holds enough of this question",
                f"  known words that look alike: {', '.join(map(in_text, out.near))}; ask again with one of them" if out.near else "  no known word looks alike"]
    if seeds and found <= so_far.weak:
        out.result = WEAK
        return ["RESULT weak: no row holds enough of this question; these hold only a part of it and may be about something else"]
    if any(is_open(wiki.decisions.get(one)) and one not in so_far.weak for one in so_far.best):
        out.result = UNDECIDED
        return ["RESULT undecided: this is recorded, and what it asks is not decided yet"]
    return []


def _leads(wiki: Wiki, so_far: SoFar, bundle: Mapping[str, Row], shown: Collection[str]) -> list[Row]:
    """Where unreviewed everyday words lead, behind the answer, which is complete by now."""
    leads = so_far.leads
    wiki.nodes.read(leads)
    wiki.read_standing([nid for nid in leads if nid not in shown])
    read_ahead(wiki.decisions, leads)
    behind = sorted(
        (nid for nid in leads if nid in wiki.nodes and nid not in shown and format_row_key("node", (nid,)) not in wiki.refuted),
        key=lambda nid: (not wiki.is_in_force(nid) or place(wiki.decisions.get(nid)) > 1, -leads[nid][0], nid))
    so_far.outcome.leads_left_out = len(behind[LEADS:])
    in_answer = {n["id"] for d in bundle.values() if d.get("kind") in ("nodes", "graph") for n in d["items"]}  # there beside another row
    return [dict(wiki.nodes[nid], found_by=leads[nid][1], weak=False, decision=wiki.decisions.get(nid), in_answer=nid in in_answer) for nid in behind[:LEADS]]


def _run(
    wiki: Wiki, so_far: SoFar, question: Question, plan: QueryPlan, cache: SourceCache | None, known_fields: bool,
    personal: Settings, ensure_pruned: Callable[[], None] = lambda: None,
) -> None:
    steps: dict[str, Callable[[Args, str], Row]] = {
        "Seed": lambda args, out: seed(wiki, so_far, question, args, out),
        "Expand": lambda args, _: _expand(wiki, so_far, args),
        "Path": lambda args, _: _path(wiki, so_far, args),
        "Chunks": lambda args, _: _chunks(wiki, so_far, args, question),
        **{op: functools.partial(_table, wiki, so_far, question, known_fields, op) for op in ("Filter", "Sort", "Count")},
        "Source": lambda args, _: _source(wiki, so_far, args, cache, personal, ensure_pruned),
        "Drift": lambda args, _: _drift(wiki, so_far, args),
        "Output": lambda args, _: {"kind": "bundle", "bundle": {v: so_far.results[v] for v in map(str, args.get("vars", [])) if v in so_far.results}},
    }
    for step in plan.steps:
        if behind := so_far.behind.get(str(step.args.get("var") or step.args.get("a") or "")):
            so_far.behind[step.out] = behind
        so_far.results[step.out] = steps[step.op](step.args, step.out)


def _reads_in_one_go(search: Callable[..., QueryOutcome]) -> Callable[..., QueryOutcome]:
    @functools.wraps(search)
    def run(*, store: KnowledgeStore, **given: Any) -> QueryOutcome:
        try:
            with store.reading():
                return search(store=store, **given)
        except FilterError as exc:
            asked = given["plan"].question if given.get("plan") else given.get("question")
            return QueryOutcome(ok=False, exit_code=2, question=str(asked or ""), errors=[str(exc)])

    return run


def _check_plan(wiki: Wiki, asked: QueryPlan, where: Where, page: Page | None) -> tuple[Any, str] | None:
    if where and not any(s.op == "Seed" for s in asked.steps):
        raise FilterError("a filter works on a search, and this plan has no Seed step")
    if wrong := [s for s in where.sources if s not in wiki.sources]:
        raise FilterError(f"unknown source {', '.join(map(repr, wrong))}; there are: {', '.join(map(in_text, sorted(wiki.sources))) or 'none'}")
    start = None
    if page and page.after:
        if page.after not in wiki.nodes:
            raise FilterError(f"--after {page.after!r}: there is no such row any more; start again without --after")
        start = sort_value(wiki, page.by, page.after), page.after
    return start


def _source_fresh(
    wiki: Wiki, asked: QueryPlan, fs: WorkspaceFS, kb_dir: str, sources: Collection[Mapping[str, Any]], stamp: dict[str, str] | None,
) -> QueryOutcome | None:
    if any(s.op in ("Source", "Drift") for s in asked.steps):
        # Nothing is read from a folder that is away, and its facts are said to be unchecked: its age stops no question.
        away = folders_away(fs, sources, kb_dir, lambda table: wiki.store.sources_read() if table == "chunk" else ())
        if there := sorted(name for name in wiki.sources if name not in away):
            fresh = require_fresh_fetch(there, stamp, wiki.clock.now())
            if not fresh.ok:
                return QueryOutcome(False, 4, asked.question, errors=[fresh.message])
    return None


@_reads_in_one_go
def execute_query(
    *,
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore,
    clock: Clock,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    kb_dir: str,
    dump_dir: str,
    question: str | None = None,
    plan: QueryPlan | None = None,
    use_alignment: bool = True,
    cache: SourceCache | None = None,
    check_store_fresh: bool = True,
    item_labels: Mapping[str, str] = {},
    superseded: Mapping[Cited, str] | None = None,
    with_dates: bool = False,
    dates_of: Callable[[Collection[str], datetime], dict[str, RecordDate]] | None = None,
    drift: Mapping[Cited, str] = {},
    refuted: Collection[str] = (),
    by_person: Collection[str] = (),
    addresses: Collection[Address] = (),
    decisions: Mapping[str, Standing],
    known_fields: bool = True,
    where: Where = Where(),
    page: Page | None = None,
    files_on: FilesOnBranch | None = None,  # None: nothing is said of running branches and ended services
) -> QueryOutcome:
    """`refuted` rows that the store still holds are marked, come last and join no path.

    `decisions` is how every decision of the base stands (`decision.standing`): one question cannot work that out
    without reading all rows, so who made the store hands it over.

    With `known_fields`, a plan that names a field which no row in hand has fails. Every search of the
    plan finds only rows that `where` leaves; what it adds as their neighbours may be others. A passage
    comes out only if it meets the conditions of the search behind it.
    """
    if check_store_fresh and store.fingerprint() != compute_fingerprint(pack.raw_fingerprint, codec.fingerprint(dump_dir)):
        return QueryOutcome(False, 1, question or (plan.question if plan else ""), errors=["store is missing or stale; run build.py first"])
    listing = plan is None and not (question or "").strip() and bool(where)  # without a question: all that the filter leaves
    if page and plan is not None:
        raise FilterError("--sort, --limit and --after work without --plan: a plan has its own Sort step and limit")
    page = page or (Page() if where and plan is None else None)
    if listing and page and not page.by:
        page = replace(page, by=TIMES["updated"], desc=True)
    asked = plan or (list_plan() if listing else default_plan(question or ""))
    sources = registered_sources(store)
    personal = personal_rules(fs, kb_dir)
    wiki = Wiki(store, pack, {s["name"]: resolve_source(s, kb_dir, fs) for s in sources}, evidence_adapters, clock, decisions, refuted, superseded, drift,
                lambda ids: passage_dates(codec, dump_dir, ids, clock.now()), personal=personal)
    stamp = load_fetch_stamp(fs, kb_dir, clock.now())
    ensure_pruned = _prune_before_using_cache(cache, stamp, wiki.sources, evidence_adapters)
    start = _check_plan(wiki, asked, where, page)
    if error := _source_fresh(wiki, asked, fs, kb_dir, sources, stamp):
        return error
    automatic = plan is None and not listing and use_alignment
    asked_question = Question(asked.question, where, page, start, listing, use_alignment)
    so_far = SoFar(QueryOutcome(True, 0, asked.question), [Search(wiki, where, allowed=())])
    _run(wiki, so_far, asked_question, asked, cache, known_fields, personal, ensure_pruned)
    if automatic and not so_far.answers and (stemmed := _stem_plan(store, asked)):
        fallback = SoFar(QueryOutcome(True, 0, asked.question), [Search(wiki, where, allowed=())])
        _run(wiki, fallback, asked_question, stemmed, cache, known_fields, personal, ensure_pruned)
        if fallback.answers:
            so_far = fallback
    _say_what_is_known(wiki, so_far, where)
    _cite(wiki, so_far)

    def mark_of(key: str) -> str | None:
        """What stands beside a row: how its decision stands, then what is wrong with its evidence or review."""
        table, _, one = key.partition(":")
        return (describe_decision(decisions.get(one)) if table == "node" else "") + item_labels.get(key, "") or None

    def marks_ahead(keys: list[str]) -> None:
        read_ahead(decisions, [key.partition(":")[2] for key in keys if key.startswith("node:")])
        read_ahead(item_labels, keys)

    def as_shown(results: Mapping[str, Row]) -> dict[str, Row]:
        shown = mask_tree(results)
        keys = _graded_keys(shown)
        read_ahead(refuted, keys)
        read_ahead(by_person, keys)
        wiki.evidence.read(key for key in keys if key.startswith(("node:", "edge:")))
        return graded(shown, refuted, by_person, addresses, wiki.evidence)

    def recorded(keys: list[str]) -> dict[str, RecordDate]:
        return {} if not with_dates else dates_of(keys, clock.now()) if dates_of else codec.record_dates(dump_dir, keys, clock.now())

    row_limit = max(ROWS, page.limit) if page is not None else ROWS
    return _answer(wiki, so_far, asked, listing, plan is None, as_shown, Made(mark_of, marks_ahead), repository_names(sources), recorded, with_dates,
                   files_on, row_limit, stemmed=automatic,
                   checked_docs=(lambda: _readable_docs(wiki, fs, kb_dir, sources)) if automatic and page is None else None)


def _prune_before_using_cache(
    cache: SourceCache | None, stamp: Mapping[str, str] | None, sources: Mapping[str, Source],
    adapters: Mapping[str, EvidenceAdapter],
) -> Callable[[], None]:
    checked = False

    def ensure_pruned() -> None:
        nonlocal checked
        if checked or cache is None or not stamp:
            return
        checked = True
        newest, last = max(stamp.values()), cache.last_pruned()
        if last is None or newest > last:
            prune_unservable(cache, sources, adapters)
            cache.mark_pruned(newest)

    return ensure_pruned


def _graded_keys(results: Mapping[str, Row]) -> list[str]:
    """The row keys that `graded` asks about."""
    keys: list[str] = []
    for data in results.values():
        kind = data.get("kind")
        if kind in ("nodes", "graph", "edges"):
            table = "edge" if kind == "edges" else "node"
            keys += [row_key_for_row(table, one) for one in data["items"]]
            keys += [row_key_for_row("edge", e) for e in data.get("edges", ())]
        elif kind == "sources":
            keys += [str(one.get("row_key") or "") for one in data["items"]]
    return keys


def _answer(
    wiki: Wiki, so_far: SoFar, plan: QueryPlan, listing: bool, by_words: bool, as_shown: Callable[[Mapping[str, Row]], dict[str, Row]],
    marks: Mapping[str, str], names: Mapping[str, str], recorded: Callable[[list[str]], dict[str, RecordDate]], with_dates: bool,
    files_on: FilesOnBranch | None, row_limit: int = ROWS, *, stemmed: bool, checked_docs: Callable[[], list[str]] | None,
) -> QueryOutcome:
    """The outcome with all that the reader is told. `by_words`: asked with a question and not with a plan."""
    out, results = so_far.outcome, so_far.results
    # A passage that a later step shows was not left out.
    shown = {c["chunk_id"] for data in results.values() for c in (*data.get("chunk_hits", ()), *data.get("items", ())) if "chunk_id" in c}
    out.filtered = [replace(one.did, passages=len(one.left - shown)) for one in so_far.searches if one.did]
    seeds = [results[s.out] for s in plan.steps if s.op == "Seed"]
    lines = [f"Q: {plan.question}", *(line for one in out.filtered for line in lines_of_filter(one, listing)), *_how_good(wiki, so_far, seeds, listing)]
    out.citations, out.widened = [*so_far.citations], widened(so_far.named, so_far.concepts)
    out.left_out, out.no_place, out.called_left_out = len(so_far.left_out), len(so_far.no_place), len(so_far.called_left_out)
    direct = wiki.store.edges_of(list(out.called)) if out.called and by_words else []  # `relations_uc` lists them all
    lines += lines_of_what_is_missing(so_far, bool(direct))
    last = results[plan.steps[-1].out]
    bundle = last.get("bundle", {plan.steps[-1].out: last})
    if checked_docs is not None:
        _document_order(wiki, out, bundle, checked_docs)
    out.bundle = as_shown(bundle)
    if stemmed:
        _note_stem_matches(out.bundle, mask_values(plan.question))
    if not any(s.op == "Filter" for s in plan.steps):  # a plan that filters asked for other rows
        out.leads = as_shown({"leads": {"kind": "nodes", "items": _leads(wiki, so_far, out.bundle, {n["id"] for d in seeds for n in d["items"]})}})["leads"]["items"]
    parts = [*out.bundle.values(), {"kind": "nodes", "items": out.leads}]
    nodes = [n for data in parts if data.get("kind") in ("nodes", "graph") for n in data["items"]]
    edges = [e for data in parts for e in (data["items"] if data.get("kind") == "edges" else data.get("edges", []))]
    may_be_several = [*out.called, *(str(n["id"]) for n in nodes), *(str(e["dst"]) for e in (*edges, *direct))]
    wiki.evidence.read(format_row_key("node", (i,)) for i in may_be_several)
    wiki.nodes.read(may_be_several)
    out.several, out.several_unread = names_with_several(may_be_several, wiki.nodes, wiki.pack, wiki.sources, wiki.adapters, wiki.evidence)
    for item, end in (*((n, "id") for n in nodes), *((e, "dst") for e in edges)):
        if item[end] in out.several:
            item[SEVERAL] = out.several[item[end]]
    if out.several_unread:
        lines.append(f"not checked in {out.several_unread} file(s): whether a name has several definitions there; no parser (extra `map`), or the file is too large or too deeply nested")
    text = ResultText(wiki, marks, bool(direct), names, max_rows=row_limit)
    cited = text.cited(parts)
    wiki.read_newer(cited)
    lines += text.read_from(cited)
    drawn = [ev for e in edges if files_on for ev in wiki.evidence.get(f"edge:{e['src']}|{e['rel']}|{e['dst']}", [])[:1]]
    text.beside = beside_rows([*cited, *drawn], wiki.sources, wiki.pack, files_on)
    lines += text.beside.lines([*cited, *drawn], lambda value: in_text(mask_values(value)))
    stated: Mapping[Cited, str] = {}
    if with_dates:
        stated, text.dates = stated_links(cited, wiki.store.passages_in(documents_of(cited)), wiki.drift), wiki.dates_of(cited)
        text.written = recorded([format_row_key("node", (n["id"],)) for data in parts if data.get("kind") in ("nodes", "graph") for n in data["items"][:row_limit]])
        text.written = {**text.written, **wiki.passage_dates([ch["chunk_id"] for data in parts if data.get("kind") == "chunks" for ch in data["items"][:PASSAGES]])}
    lines.extend(search_notes(out))
    out.body_at = len(lines)
    for name, data in out.bundle.items():
        lines += text.step(name, data)
    if out.leads:
        lines.append(f"[leads] {len(out.leads)} of {len(out.leads) + out.leads_left_out} row(s) that only unreviewed everyday words lead to; no part of the answer unless marked, check what they are about")
        lines += map(text.node, out.leads)
    lines += lines_of_dates(stated, text.dates)
    out.rendered_text = "\n".join(" ".join(line.splitlines()) for line in lines)  # a name with a line end forges no line
    return out
