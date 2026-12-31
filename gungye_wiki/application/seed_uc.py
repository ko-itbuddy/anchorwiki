"""The search step of a plan: which rows and passages hold the question, and which of them are shown."""

from __future__ import annotations

from collections.abc import Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from itertools import islice
from typing import Any

from gungye_wiki.application.findings import Found
from gungye_wiki.application.open_ends_uc import unread_libraries
from gungye_wiki.application.wiki_reads import Search, SoFar, Wiki
from gungye_wiki.domain.alignment import (
    LONGER,
    OWN_WORDS,
    WEAK_ROWS,
    Expansion,
    all_sides,
    content_words,
    expand,
    forms,
    held_words,
    judge_each,
    letter_pairs,
    names_in, words_to_tell,
    rank,
    said_words,
    standing_for,
    telling,
    tokenize_question,
)
from gungye_wiki.domain.decision import arranged, not_in_force
from gungye_wiki.domain.filters import TIMES, FilterError, Filtered, Page, Where, parse_condition, settled
from gungye_wiki.domain.found_rows import by_name_first
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.names import Name, asked_numbers, cuts, either_or, exact_names, exact_title, is_called, joined_to, keys_of_name, rest_of, together, words_with, written_alike
from gungye_wiki.domain.passages import Hit, beside_rows, best_first, document_of, in_different_places, more_in_file, one_for_each_heading, spread
from gungye_wiki.domain.relations import TABLE_WORDS, beside_its_type
from gungye_wiki.domain.row_hash import format_row_key
from gungye_wiki.domain.writer_rules import attrs_of

Row = dict[str, Any]
Scores = dict[str, float]


@dataclass(frozen=True)
class Question:
    text: str
    where: Where
    page: Page | None
    start: tuple[Any, str] | None  # the value and the id behind which the page begins
    listing: bool  # no words: all that the filter leaves
    align: bool

    def words(self, wiki: Wiki, text: str) -> tuple[Expansion, list[Rows]]:
        """(the words to search for, the concepts that were read for them)."""
        if not self.align:
            return Expansion(tokenize_question(text)), []
        concepts = wiki.store.concepts_in(text)
        return expand(text, concepts, wiki.store.term_rules), [concepts]


@dataclass(frozen=True)
class _Names:
    """The names a question writes in one piece. What holds the parts of one here and there does not hold it."""

    written: list[Name] = field(default_factory=list)
    holders: dict[str, dict[str, str]] = field(default_factory=dict)  # name -> row or passage that holds it -> how it is written there
    longer: dict[str, str] = field(default_factory=dict)  # row or passage that has it only inside a longer one -> that one
    either: list[tuple[Name, set[str]]] = field(default_factory=list)  # words that may be a name -> where they stand side by side
    in_pieces: dict[str, tuple[str, ...]] = field(default_factory=dict)  # a Korean word written together -> its parts, when they stand here only one without the other
    known: dict[str, Name] = field(default_factory=dict)
    lost: list[Name] = field(default_factory=list)


@dataclass(frozen=True)
class _Rows:
    """Rows that a search found, each with its score."""

    typed: Scores
    added: Scores  # by other words of the concepts of the question
    by_added: set[str]  # the passages with these words
    named: Scores  # by a concept of the question
    called: set[str]  # just what the question names
    tables: dict[str, str]  # those of them that are a table -> the word for it
    ends: list[str]  # where a sorted search stopped at its limit: what comes behind is not known yet


def sort_value(wiki: Wiki, by: str, nid: str) -> Any:
    """The value that rows are sorted by; true and false as the numbers a store makes of them."""
    if by in TIMES.values():
        return wiki.time_of(by, nid)
    given = attrs_of(wiki.nodes[nid]).get(by) if by else None
    return int(given) if isinstance(given, bool) else given


def in_order(wiki: Wiki, so_far: SoFar, items: list[Row], types: list[str] | None = None, allowed: Collection[str] | None = None, apart: Collection[str] = ()) -> list[Row]:
    """What holds first, then what is open, then what was replaced; with the successors the store has.

    A weak row never comes before one that is an answer. A decision that is added counts like the
    row that led to it: a better row may lead to one that is weak by itself. What a search found
    out about a row is never made worse here.
    """
    known, given = wiki.decisions, {n["id"]: n for n in items}
    if callable(read_dec := getattr(known, "read", None)):
        read_dec(given)
    near, todo = set(), [i for i in given if i in known]  # the decisions that may be added, and what they lead to
    if not todo:
        return items
    while todo:
        if (one := todo.pop()) not in near:
            near.add(one)
            todo += [i for i in (*known[one]["conflicts_with"], known[one]["replaced_by"]) if i in known]
    if callable(read_ref := getattr(wiki.refuted, "read", None)):
        read_ref(format_row_key("node", (i,)) for i in near)
    there = {i for i, n in wiki.nodes.of(near).items() if format_row_key("node", (i,)) not in wiki.refuted and i not in apart
             and (not types or n["type"] in types) and (allowed is None or i in allowed)}
    out: list[str] = []
    for faint in (False, True):
        group = [i for i in given if (i in so_far.weak) is faint and i not in out]
        listed = arranged(group, known, there - set(out))
        added = {*listed} - {*group}
        if faint:
            so_far.weak |= added - so_far.answers
        else:
            so_far.answers |= added
            so_far.weak -= added
        out += listed
    so_far.left_out.difference_update(out)
    return [given.get(i) or dict(wiki.nodes[i], score=0.0) for i in out]


def _search(wiki: Wiki, question: Question, out: str, types: list[str] | None, limit: int, given: Any) -> Search:
    """The search with its own conditions and those of the whole question, worked out as rows."""
    if not isinstance(given, list):
        raise FilterError(f"Seed {out!r}: `where` is a list of conditions, such as [\"decided_on >= 2026-12-01\"]")
    where, page, store, known = question.where, question.page, wiki.store, wiki.decisions
    asked = replace(where, conditions=(*where.conditions, *(parse_condition(str(c), wiki.pack, types or where.types, where.calendar) for c in given)))
    if not asked:
        return Search(wiki, types=types, limit=limit)
    by_state = [c for c in asked.conditions if c.field == "state"]
    # only a question about states is about every decision
    about = (known.every() if isinstance(known, Found) else known) if by_state or asked.states or asked.in_force else {}
    holds, states = [i for i, item in about.items() if not not_in_force(item)], {i: str(item["state"]) for i, item in about.items()}
    # what the tools note for themselves is found only by its type
    only = asked if (asked.types or asked.impossible) else replace(asked, types=tuple(k for k, spec in wiki.pack.node_types.items() if spec.writer != "tool-only"))
    with_state: dict[str, Row] = {}
    if by_state:  # the rows that have a state, and those that could have one
        with_state = wiki.nodes.of({*about, *store.values("state"), *(store.matching(Where(types=by_state[0].types)) if only.include_unknown else ())})

    def for_store(one: Where) -> Where:
        return settled(one, with_state, states, holds, wiki.recorded)

    leaves = for_store(only)
    allowed = store.matching(leaves)
    missing = {k.removeprefix("@"): n for k, n in store.unknown(leaves).items()}
    if by_state:
        rest = wiki.nodes.of(store.matching(for_store(replace(only, conditions=tuple(c for c in only.conditions if c.field != "state")))))
        missing["state"] = sum(n["type"] in by_state[0].types and wiki.recorded(n, "state") is None for n in rest.values())
    order = page.by.removeprefix("@") + " desc" * page.desc if page and page.by else "id" if question.listing else "rank"
    did = Filtered(asked.said(), len(allowed), missing, only.include_unknown, order, short=unread_libraries(store, (*(types or ()), *asked.types), asked.sources), undated=asked.fits_passages)
    return Search(wiki, asked, types, limit, allowed, {"where": leaves}, did)


def _listed(search: Search, page: Page, start: tuple[Any, str] | None, so_far: SoFar) -> Row:
    """Without words: one page of what the filter leaves."""
    store, sources = search.wiki.store, search.where.sources
    listed = store.list_nodes(search.filters["where"], page, start)
    more, listed = len(listed) > search.limit, listed[: search.limit]
    # no rows, and perhaps text: that is not "nothing"
    texts = search.free and not listed and any(not sources or s["source"] in sources for s in store.sources_read())
    search.note(next=listed[-1] if more else "", texts=texts)
    so_far.answers.update(listed)
    return {"kind": "nodes", "items": [dict(n, score=0.0) for n in search.wiki.nodes.of(listed).values()], "chunk_hits": []}


def _names(search: Search, text: str, words: Expansion, so_far: SoFar) -> _Names:
    wiki, store = search.wiki, search.wiki.store
    written = exact_names(text)
    written = sorted([*written, *asked_numbers(text, written)], key=lambda n: n.start)
    joined, two_ways = together(rest_of(text, written)), either_or(text)
    lookups = [*(([n.parts], n.in_text) for n in written), *((cuts(n.typed), n.in_text) for n in joined), *(([n.parts], n.in_text) for n in two_ways)]
    looked_up = iter(store.holding(lookups) if lookups else [])  # all in one go: it reads the path of every passage
    held, joined_held, two_held = (list(islice(looked_up, len(names))) for names in (written, joined, two_ways))
    holders = {name.key: {i: way for i, way in ways.items() if not name.is_other(way)} for name, ways in zip(written, held)}
    for typed, holds_it in holders.items():  # an id is in no search index, so `shop.orders` is looked up here
        holds_it.update({nid: typed for nid, node in wiki.under(keys_of_name(typed)).items() if nid not in holds_it and search.may(nid) and is_called(nid, str(node["label"]), typed)})
    exactly = set().union(*holders.values())
    longer = {i: way for name, ways in zip(written, held) for i, way in ways.items() if name.is_other(way) and i not in exactly}
    so_far.numbers.update({n.key: n for n in written if n.is_number})
    so_far.exactly |= exactly
    so_far.another.update(longer)

    def means(name: Name) -> bool:
        return any(joined_to(name, group.words) for group in words.means)

    in_pieces: dict[str, tuple[str, ...]] = {}
    as_typed = store.holders([w for n in joined for w in (n.typed, n.typed[:-1])], [])[1] if joined else {}
    for name, side_by_side in zip(joined, joined_held):
        # The last syllable of a longer one may be an ending that is not known.
        if any(as_typed.get(w, (0,))[0] for w in {name.typed, name.typed[: max(4, len(name.typed) - 1)]}) or means(name):
            continue
        if side_by_side:
            written, holders[name.key] = sorted([*written, name], key=lambda n: n.start), side_by_side
            continue
        pairs = [cut for cut in cuts(name.typed) if len(cut) == 2]
        has_part = store.holders(sorted({part for pair in pairs for part in pair}), [])[1]
        if pair := next((pair for pair in pairs if all(has_part.get(part, (0,))[0] for part in pair)), None):
            in_pieces[name.typed] = pair
    lost = [n for n in written if not holders[n.key] and not means(n)]
    known = {n.key: n for n in written if n not in lost}
    for key, name in known.items():
        if (ways_of := sorted(set(holders[key].values()))) and key not in {w.lower() for w in ways_of}:
            if alike := written_alike(name.typed, ways_of):
                so_far.outcome.spelled[name.typed] = alike[:3]
            else:
                so_far.outcome.similar[name.typed] = ways_of[:3]
    return _Names(written, holders, longer, [(n, set(ways)) for n, ways in zip(two_ways, two_held) if ways], in_pieces, known, lost)


def _passages(search: Search, words: Expansion, names: _Names) -> tuple[list[Row], list[Row]]:
    """(passages that hold a word or a name, those that match and that the filter cannot judge)."""
    store, most = search.wiki.store, search.wiki.pack.max_rows
    # With a filter no bound: the only one that fits may rank last.
    own = store.search_chunks([*words.typed, *words.added], limit=-1 if search.where else most, where=Where(sources=search.where.sources, exclude_sources=search.where.exclude_sources, passages=True))
    meet, blank = search.sift(own)
    hits = meet[:most]
    if not search.where or search.free and not search.where.times:  # by a path alone, or behind the limit of the search
        there = {c["chunk_id"] for c in hits}
        named_here = dict.fromkeys(i for ids in (*(names.holders[key] for key in names.known), *(ids for _, ids in names.either), names.longer) for i in sorted(ids))
        hits += search.sift(store.chunks([i for i in named_here if i not in there]) if named_here else [])[0][:most]
    return hits, [c for c in own if c["chunk_id"] in blank]


def _note_missing(wiki: Wiki, text: str, names: _Names, words: Expansion, so_far: SoFar) -> None:
    """The words of the question that can be a name and that nothing here holds, and the other words that stand nowhere."""
    missing = so_far.outcome.missing
    missing += [n.typed for n in names.lost if n.typed not in missing]
    rest = rest_of(text, names.written)
    asks = {w: forms(w) for w in names_in(rest)}
    plain = {w: forms(w) for w in words_to_tell(rest) if w not in asks and w not in missing}
    covered = {w for group in words.means for w in standing_for([*asks, *plain], group.words)}
    for of_words, told in ((asks, missing), (plain, so_far.outcome.nowhere)):
        if not of_words:
            continue
        # Without the unreviewed everyday words: they change no answer, and what it says of its own words is part of it.
        counts = wiki.store.holders(sorted({f for of_one in of_words.values() for f in of_one}), [])[1]
        told += [
            w for w, of_one in of_words.items()
            if w not in covered and w not in told and (w in names.in_pieces or not any(counts.get(f, (0,))[0] for f in of_one))
        ]
    so_far.outcome.only_parts |= {w: list(pair) for w, pair in names.in_pieces.items() if w in missing}


class _Scale:
    """What of the question a row must hold, and which rows and passages hold enough of it, themselves or by the concepts it names."""

    def __init__(self, wiki: Wiki, text: str, words: Expansion, names: _Names) -> None:
        self._wiki, self._words, self._names = wiki, words, names
        self._holders_cache: dict[tuple[tuple[str, ...], tuple[str, ...], bool, bool], tuple[int, dict[str, tuple[int, set[str]]]]] = {}
        self.holding: dict[str, Scores] = {}  # row or passage -> the words of the question that it holds
        gone, known = [n for n in names.lost if n.is_number], names.known  # its parts say nothing: `AB-99` is not asked by `AB`
        heard = rest_of(text, gone)
        self.subject = words_with(heard, list(known.values())) if known else content_words(heard)
        self._numbers = [key for key, name in known.items() if key in self.subject and name.is_number]
        self._nameless = len(names.lost) > len(gone) or bool(gone) and not self._numbers  # it names something that this KB does not have
        self.none_there = bool(gone) and not self._numbers  # no number that it asks for is here
        if (tell := telling(self.subject)) and tell != self.subject:
            others = [w for w in tell if w not in known]
            if len(others) < len(tell) or any(n for n, _ in wiki.store.holders(others, [])[1].values()) or any(standing_for(others, group.words) for group in words.means):
                self.subject = tell
            else:  # the KB knows nothing of what the question names: a row that holds the rest is no answer
                self._nameless = True
        self.long = len(self.subject) >= LONGER

    def fit(self, ids: Collection[str], named: Collection[str] = (), said: bool = False) -> tuple[Scores, dict[str, list[str]]]:
        linked = {c for found in self._wiki.links.passages_of(ids).values() for c in found}
        asked = sorted({*ids, *linked})
        strong, weak = self._weigh(ids, named, said, asked, whole=True)
        if any(len(w) == 1 for w in self.subject):
            # `비` in `배송비` may still be what was meant, so such a row is shown, but as a weak one.
            loose, faint = self._weigh(ids, named, said, asked, whole=False)
            weak = {i: words for i, words in {**dict.fromkeys(loose, []), **faint, **weak}.items() if i not in strong}
            strong = {i: loose.get(i, much) for i, much in strong.items()}  # only the mark changes, not the order
        return strong, weak

    def _with_rows(self, holding: Collection[str]) -> set[str]:
        return {*holding, *(n for found in self._wiki.links.rows_of(holding).values() for n in found)}

    def _holders(self, words: Sequence[str], asked: Sequence[str], said: bool = False, whole: bool = False) -> tuple[int, dict[str, tuple[int, set[str]]]]:
        key = (tuple(sorted(words)), tuple(sorted(asked)), said, whole)
        if key not in self._holders_cache:
            self._holders_cache[key] = self._wiki.store.holders(list(key[0]), list(key[1]), said, whole)
        return self._holders_cache[key]

    def _weigh(self, ids: Collection[str], named: Collection[str], said: bool, asked: list[str], whole: bool) -> tuple[Scores, dict[str, list[str]]]:
        subject, plain, known = self.subject, [w for w in self.subject if w not in self._names.known], self._names.known
        total, held = self._holders(plain, asked, said, whole)
        ways: dict[str, list[tuple[int, Collection[str]]]] = {w: [(n, self._with_rows(ids_of))] for w, (n, ids_of) in held.items()}
        for name in known:
            if name in subject and (holders := self._names.holders[name]):
                typed = {i for i, way in holders.items() if name in way.lower()}  # fewer, so it counts more
                ways[name] = [(len(of_way), self._with_rows(of_way & {*asked})) for of_way in (typed, {*holders}) if of_way]
        for either, here in self._names.either:
            for word in {*content_words(either.typed)} & {*plain}:
                ways.setdefault(word, []).append((len(here), self._with_rows(here & {*asked})))
        for group in self._words.means:
            parts = self._holders(sorted({w for phrase in group.phrases for w in phrase}), asked, whole=whole)[1]
            means = set(group.nodes)
            for phrase in group.phrases:
                means |= self._with_rows(set.intersection(*(parts.get(w, (0, set()))[1] for w in phrase)))
            for word in (*standing_for(plain, group.words), *(w for w, name in known.items() if w in subject and joined_to(name, group.words))):
                ways.setdefault(word, []).append((len(means), means))
        if said:
            for nid, phrases in self._words.said.items():
                for word in (w for phrase in phrases for w in standing_for(plain, phrase)):
                    ways.setdefault(word, []).append((max(1, held.get(word, (0, ()))[0]), {nid}))  # no rarer than the word is
        else:
            self.holding = held_words(subject, total, ways) | self.holding
        strong, weak = judge_each(self._numbers, subject, total, ways, ids, named, both=not said)
        if not self._nameless or said:
            return strong, weak
        faint = {**{i: list(self.holding.get(i, ())) for i in strong}, **weak}
        # A text that shares only the front of a number that is nowhere holds nothing of the question.
        return {}, {i: held for i, held in faint.items() if self.holding.get(i) or not self.none_there}

    def much_of(self, one: str) -> float:
        return sum(self.holding.get(one, {}).values())


def _by_words(search: Search, terms: list[str], sorting: Mapping[str, Any], ends: list[str]) -> tuple[Scores, set[str]]:
    """(rows found by their own words, or by a chunk that is linked to them; these chunks)."""
    wiki, most = search.wiki, search.wiki.pack.max_rows
    hits = wiki.store.search_nodes(terms, types=search.types, limit=most, **search.filters, **sorting)
    if sorting and len(hits) == most:
        ends.append(str(hits[-1]["id"]))
    found = {str(n["id"]): float(n["score"]) for n in hits}
    passages = wiki.store.search_chunks(terms, limit=search.limit, **search.filters)
    rows_of = wiki.links.rows_of([hit["chunk_id"] for hit in passages])
    wiki.nodes.read(nid for linked in rows_of.values() for nid in linked)
    for hit in passages:
        for nid in filter(search.may, rows_of[hit["chunk_id"]]):
            found[nid] = max(found.get(nid, 0.0), float(hit["score"]) * 0.8)
    return found, {*rows_of}


def _called(search: Search, text: str, names: _Names, align: bool) -> tuple[set[str], dict[str, str], list[str]]:
    """(the rows that are called just what the question names, the tables among them -> the word, the rows that an everyday word may mean).

    A search takes the best rows only, and a long row that is called just so may stand behind hundreds of short ones with the same words.
    """
    wiki, may = search.wiki, search.may
    whole = {name.key for name in names.written if not name.cut}  # of a longer name that was typed, what could be read is not the thing asked for
    alone = text.strip(" \t\n?!.,\"'`").lower()
    may_be = wiki.under({alone}.union(*(keys_of_name(name) for name in (alone, *names.known)))) if alone or names.known else {}
    called = {nid for nid, node in may_be.items() if may(nid) and (
        align and alone in (str(node["label"]).lower(), nid.lower()) or any(is_called(nid, str(node["label"]), name) for name in names.known if name in whole))}
    # `order` in a sentence may be the table or just the word: beside the word of its type it is the table, and else such a row is
    # looked at and stands where it fits.
    words_alone = rest_of(text, [name for name in names.written if name.goes_beyond_words])
    everyday = {w.lower() for w in content_words(words_alone)} if align else set()
    just_so = {nid: node for nid, node in wiki.under(everyday).items() if may(nid)}

    def beside(word: str, kind: str) -> bool:
        label = wiki.pack.node_types[kind].label_ko if kind in wiki.pack.node_types else ""
        return beside_its_type(words_alone, word, (kind, label, *(TABLE_WORDS if kind == "table" else ())))

    meant = [nid for nid, node in just_so.items() if str(node["label"]).lower() in everyday]
    called |= {nid for nid in meant if beside(str(just_so[nid]["label"]), str(just_so[nid]["type"]))}
    # A table with such a name, which its label does not say alone: only beside the word of its kind, or asked by the word alone.
    tables = {nid: word for word in everyday for nid, node in just_so.items() if node["type"] == "table"
              and is_called(nid, str(node["label"]), word) and (word == alone or beside(word, "table"))}
    called |= set(tables)
    if any(key.startswith("/") or " /" in key for key in whole):
        called = {nid for nid in called if not nid.startswith("description.") or nid.lower() == alone}
    if len(whole_id := {nid for nid in called if nid.lower() == alone}) == 1 and any(sign in alone for sign in "./:#"):
        called = whole_id  # who asks for one of several by its full id wants that one
    return called, tables, meant[: search.limit]


def _rows(search: Search, question: Question, text: str, words: Expansion, names: _Names) -> _Rows:
    page, ends = question.page, list[str]()
    sorting = {"page": page, "start": question.start} if page and page.by else {}
    search.wiki.nodes.read(words.nodes)
    named = {nid: weight for nid, weight in words.nodes.items() if search.may(nid)}
    typed, _ = _by_words(search, words.typed, sorting, ends)
    added, by_added = _by_words(search, words.added, sorting, ends) if words.added else ({}, set())
    called, tables, meant = _called(search, text, names, question.align)
    typed.update(dict.fromkeys(called, max(typed.values(), default=1.0)))
    for nid in meant:
        typed.setdefault(nid, min(typed.values(), default=1.0))
    return _Rows(typed, added, by_added, named, called, tables, ends)


def _scored(wiki: Wiki, rows: _Rows, looks_alike: Scores, keep: Collection[str]) -> Scores:
    there = wiki.nodes.of({*rows.typed, *rows.added, *rows.named, *looks_alike})
    confirmed = {nid for nid, node in there.items() if node["confidence"] == "confirmed"}
    return {nid: score for nid, score in rank(rows.typed, rows.added, rows.named, confirmed, looks_alike).items() if nid in keep}


def _judged(search: Search, words: Expansion, names: _Names, scale: _Scale, rows: _Rows, hits: list[Row], withheld: list[Row]) -> tuple[set[str], Scores, dict[str, list[str]], Any]:
    """(all that was found, what is an answer, what is weak -> the words it holds, the two sides of `by_name_first`). What the filter cannot judge is noted."""
    offered, by_added = {*rows.typed, *rows.added, *rows.named, *(c["chunk_id"] for c in hits)}, rows.by_added
    if search.free and words.added:
        by_added = by_added | {c["chunk_id"] for c in search.wiki.store.search_chunks(words.added, limit=search.limit, where=Where(sources=search.where.sources, passages=True)) if c["chunk_id"] in offered}
    strong, faint = scale.fit(offered, {*rows.named, *rows.added, *by_added})
    strong, faint, halves = by_name_first(strong, faint, scale.holding, scale.subject, offered, names=names.known, longer=names.longer, called=rows.called, led_to=rows.named)
    if withheld:
        search.left.update(*scale.fit({c["chunk_id"] for c in withheld}))
    return offered, strong, faint, halves


def _note_leads(search: Search, words: Expansion, scale: _Scale, strong: Collection[str], alike: Callable[[Any], Scores], so_far: SoFar) -> None:
    """Unreviewed words change nothing of the answer; the rows they lead to are kept apart."""
    store = search.wiki.store
    hits = {str(n["id"]): float(n["score"]) for n in store.search_said(words.typed, types=search.types, limit=search.wiki.pack.max_rows, **search.filters)}
    whole = {nid: 1.0 for nid in words.said if search.may(nid)}
    led = scale.fit({*hits, *whole}, said=True)[0]
    for nid, score in rank(hits, {}, whole, alike=alike(store.search_said)).items():
        if nid in led and nid not in strong and score * led[nid] > so_far.leads.get(nid, (0.0, []))[0]:
            own = [str(t["term"]) for t in store.terms_of(OWN_WORDS + nid) if t["confidence"] != "confirmed"]
            so_far.leads[nid] = score * led[nid], said_words(scale.subject, own) or words.said.get(nid, [])


def _places(ids: Collection[str], passages: Mapping[str, Hit], wiki: Wiki, scored: Scores) -> list[str]:
    """The first few places of these rows and passages: documents and ids, not every paragraph."""
    rows = sorted((i for i in ids if i in wiki.nodes), key=lambda i: (-scored.get(i, 0.0), i))
    return list(dict.fromkeys([*rows, *(document_of(c["locator_json"]) or str(c["source"]) for i, c in passages.items() if i in ids)]))[:3]


def _on_this_page(page: Page, search: Search, shown: list[str], ends: list[str]) -> tuple[list[str], str]:
    """(the rows of `shown` from where this page begins, where the next one begins)."""
    following = ""
    if page.by:
        line = page.order({*shown, *(i for i in (page.after, *ends) if i)}, lambda nid: sort_value(search.wiki, page.by, nid))
        line = line[line.index(page.after) + 1:] if page.after else line
        stop = min((line.index(i) + 1 for i in ends), default=len(line))
        following = line[stop - 1] if ends else ""
        here = [nid for nid in line[:stop] if nid in shown and nid != page.after]
    else:
        if page.after and page.after not in shown:
            raise FilterError(f"--after {page.after!r}: this search did not show that row; start again without --after")
        here = shown[shown.index(page.after) + 1:] if page.after else shown
    return here, here[search.limit - 1] if len(here) > search.limit else following


def _shown_passages(
    wiki: Wiki, hits: Sequence[Hit], strong: Scores, faint: Mapping[str, list[str]], scale: _Scale, limit: int, *,
    halves: Any, longer: Collection[str], beside: list[str], so_far: SoFar,
) -> tuple[Sequence[Hit], Sequence[Hit]]:
    """(the passages that are shown, all in their order). Of the rows `beside` them the first bring their text, and a passage is shown only when it answers too."""
    hits, below = one_for_each_heading(best_first(hits, strong, {i: scale.much_of(i) for i in scale.holding} if scale.long else {}))
    so_far.same_heading.update(below)
    ordered = spread(hits, strong, scale.holding, limit, halves[0] if halves else ())
    if beside:  # a weak one does not take a passage along that answers
        cited = {(str(ev["source"]), str(ev["locator_json"])) for nid in beside[:5] if nid in strong for ev in wiki.evidence_of(nid)}
        return beside_rows([c for c in ordered if wiki.adapter_of_source(c["source"]) != "code"], strong, cited), ordered
    by_id = {c["chunk_id"]: c for c in ordered}
    firm = [i for i in by_id if i in strong][:limit]
    if scale.long:  # these are often the right ones in other words
        firm += [i for i in by_id if i not in strong][: limit - len(firm)]
    return sorted((by_id[i] for i in firm or all_sides(list(by_id), {} if scale.long else faint, WEAK_ROWS)), key=lambda c: c["chunk_id"] in longer), ordered


def _targets_first(wiki: Wiki, shown: list[str], strong: Collection[str]) -> list[str]:
    """Move a target to its first description, within the same strength of match only."""
    if len(shown) < 2:
        return shown
    positions = {nid: n for n, nid in enumerate(shown)}
    kinds = {kind for rel in ("describes", "documents") if rel in wiki.pack.rels for kind in wiki.pack.rels[rel].src}
    descriptions = [nid for nid in shown if nid.startswith("description.") or wiki.nodes[nid]["type"] in kinds]
    if not descriptions:
        return shown
    edges = wiki.store.edges_of(descriptions, rel=("describes", "documents"), direction="out")
    before = positions.copy()
    for edge in edges:
        src, dst = edge["src"], edge["dst"]
        if src in positions and dst in positions and (src in strong) == (dst in strong) and positions[src] < before[dst]:
            if format_row_key("edge", (src, edge["rel"], dst)) not in wiki.refuted:
                before[dst] = positions[src]
    return sorted(shown, key=lambda nid: (before[nid], before[nid] == positions[nid]))


def seed(wiki: Wiki, so_far: SoFar, question: Question, args: Mapping[str, Any], out: str) -> Row:
    text, page, outcome = str(args.get("text", question.text)), question.page, so_far.outcome
    limit = page.limit if page else min(int(args.get("limit", 10)), wiki.pack.max_rows)
    search = _search(wiki, question, out, [str(t) for t in args["types"]] if args.get("types") else None, limit, args.get("where") or [])
    so_far.searches.append(search)
    so_far.behind[out] = search
    if question.listing and page:
        return _listed(search, page, question.start, so_far)
    so_far.searched.append(text)
    words, concepts = question.words(wiki, text)
    so_far.named += words.named
    so_far.concepts += concepts
    names = _names(search, text, words, so_far) if question.align else _Names()
    if question.align:
        _note_missing(wiki, text, names, words, so_far)
    scale = _Scale(wiki, text, words, names)
    hits, withheld = _passages(search, words, names)
    rows = _rows(search, question, text, words, names)
    if withheld:  # what a row that was found cites meets the conditions all the same
        cited = wiki.cited_by(filter(search.may, {*rows.typed, *rows.added, *rows.named}))
        hits += [c for c in withheld if (c["source"], c["locator_json"]) in cited]
        withheld = [c for c in withheld if (c["source"], c["locator_json"]) not in cited]
    offered, strong, faint, halves = _judged(search, words, names, scale, rows, hits, withheld)
    keep, pairs = {*strong, *faint}, letter_pairs(words.typed) if question.align else []

    def alike(find: Callable[..., list[Row]]) -> Scores:
        return {str(n["id"]): float(n["score"]) for n in find(pairs, types=search.types, limit=wiki.pack.max_rows, **search.filters)} if pairs else {}

    scored = _scored(wiki, rows, alike(wiki.store.search_nodes), keep)
    if question.align:
        most = max(strong.values(), default=0.0) or 1.0
        scored = {nid: score * strong.get(nid, scale.much_of(nid) if scale.long else most) / most for nid, score in scored.items()}
        _note_leads(search, words, scale, strong, alike, so_far)
    so_far.answers.update(() if halves else strong)
    so_far.weak = (so_far.weak | faint.keys() | (strong.keys() if halves else set())) - so_far.answers  # one search of the plan is enough
    alone = text.strip(" \t\n?!.,\"'`").lower()
    exact = {nid for nid in rows.called if exact_title(nid, str(wiki.nodes[nid]["label"]), alone)}
    order = sorted((nid for nid in scored if nid in wiki.nodes), key=lambda nid: (nid in names.longer, nid not in rows.called, nid not in exact, nid not in strong, -scored[nid], nid))
    for nid in filter(rows.called.__contains__, order):
        label = str(wiki.nodes[nid]["label"])
        outcome.called[nid] = next((name.typed for key, name in names.known.items() if is_called(nid, label, key)), rows.tables.get(nid) or label)
    shown = [nid for nid in order if nid in strong]
    shown += all_sides([nid for nid in order if nid not in strong], {} if scale.long else faint, max(0, WEAK_ROWS - len(shown)))
    if not page or not page.by:
        shown = _targets_first(wiki, shown, strong)
    passages, ordered = _shown_passages(  # who filters by what only a row has asks for rows
        wiki, [c for c in hits if c["chunk_id"] in keep], strong, faint, scale, limit, halves=halves, longer=names.longer,
        beside=shown if search.free or not search.where else [], so_far=so_far)
    if halves:
        by_id = {c["chunk_id"]: c for c in ordered}
        outcome.stands += [{"words": [w for w in scale.subject if (w in names.known) == mine], "in": _places(side, by_id, wiki, scored)} for mine, side in zip((True, False), halves)]
    elif passages and not shown:
        outcome.stands += in_different_places(passages[0], ordered, scale.holding)
    for key in keep:
        mine = scale.holding.get(key, {})
        so_far.parts.setdefault(key, ([w for w in scale.subject if w in mine], [*(w for w in scale.subject if w not in mine), *(n.typed for n in names.lost)]))
    seen_here = {i for c in passages for i in (c["chunk_id"], *so_far.same_heading.get(c["chunk_id"], ()))} | {c for found in wiki.links.passages_of(shown[:limit]).values() for c in found}
    so_far.same_file.update(more_in_file(passages, ordered, strong, seen_here))
    so_far.left_out |= {i for i in offered - set(shown) - seen_here if not scale.none_there or i in scale.holding}
    so_far.no_place |= {c["chunk_id"] for c in ordered if c["chunk_id"] in strong} - seen_here
    elsewhere: set[str] = set()  # they have a place on another page
    if page:
        here, following = _on_this_page(page, search, shown, rows.ends)
        elsewhere, shown = set(shown) - set(here[:limit]), here
        passages = [] if page.after else passages
        search.note(next=following)
    else:
        so_far.called_left_out |= rows.called - set(shown[:limit])
    ranked: list[Row] = [dict(wiki.nodes[nid], score=round(scored[nid], 6)) for nid in shown[:limit]]
    # What is in force comes before what is superseded or refuted.
    wiki.read_standing([n["id"] for n in ranked])
    in_force = [n for n in ranked if wiki.is_in_force(n["id"])]
    so_far.best += [str(n["id"]) for n in in_force[:1]]
    if not (page and page.by):
        others = [n for n in ranked if n not in in_force]
        in_force = in_order(wiki, so_far, in_force, search.types, search.allowed, elsewhere)
        taken = {n["id"] for n in in_force}
        ranked = in_force + [n for n in others if n["id"] not in taken]
    return {"kind": "nodes", "items": ranked, "chunk_hits": passages}
