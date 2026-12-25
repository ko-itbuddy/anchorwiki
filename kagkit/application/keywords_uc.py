"""Few keywords, many words that lead to them. A chooser says from the meaning which word belongs
where; this looks the words up, counts, refuses and writes."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from functools import cached_property
from typing import Any

from kagkit.application.gateway import apply_gateway_changes
from kagkit.application.locking import locks_dumps
from kagkit.domain.alignment import NOTHING, OWN_WORDS, squeeze
from kagkit.domain.common_words import only_common
from kagkit.domain.definition_text import comment_behind, plain_summary
from kagkit.domain.keyword_choice import (
    Answer, Limits, Question, judged, likeness, looks_private, may_be_sent, plain_form, refused_keyword,
)
from kagkit.domain.keyword_words import Names, name_words, rows_by_file, spoken
from kagkit.domain.model import Change, Rows
from kagkit.domain.pack_schema import Pack
from kagkit.domain.personal_data import Settings as PersonalData
from kagkit.domain.refuted import refuted_directly, refuted_rows
from kagkit.domain.row_hash import row_key_for_row
from kagkit.domain.row_time import times_of
from kagkit.domain.route_map import SCREEN
from kagkit.domain.screen_titles import TITLES
from kagkit.domain.writer_rules import attrs_of
from kagkit.ports.keyword_choice import KeywordChooser
from kagkit.ports.protocols import DumpCodec, RowChecker
from kagkit.ports.rows import Change as Unit, Why

_HANGUL = re.compile(r"[가-힣]")
_PLACES = 3


@dataclass(frozen=True)
class Taken:
    joined: int = 0  # words that now lead to a keyword
    nothing: int = 0  # words that say nothing about the subject
    made: tuple[str, ...] = ()  # new keywords
    refused: tuple[str, ...] = ()  # sentences
    waits: tuple[tuple[str, str], ...] = ()  # (word, why)
    error: str = ""  # nothing was written


class _Said:
    """The words of the names of the rows whose names count, and which keywords a name leads to."""

    def __init__(self, rows: Rows, limits: Limits, names: Names) -> None:
        self.holds: dict[str, set[str]] = defaultdict(set)  # word -> rows
        self.files: dict[str, set[str]] = defaultdict(set)  # word -> files
        self.of_keyword: dict[str, set[str]] = defaultdict(set)  # keyword -> files
        self.nodes: dict[str, tuple[str, Mapping[str, Any]]] = {}
        self.named: set[str] = set()  # rows whose name a keyword leads to
        self.leads: set[str] = set()
        for file, some in rows_by_file(rows, limits).items():
            for node in some:
                self.nodes[node["id"]] = file, node
                for keyword in names.in_text(" ".join(name_words(node))):
                    self.of_keyword[keyword].add(file)
                    self.named.add(node["id"])
                for word in name_words(node):
                    if len(word) >= 2 and not word.isdigit():
                        if word not in self.holds and names.in_text(word):
                            self.leads.add(word)
                        self.holds[word].add(node["id"])
                        self.files[word].add(file)


class _Words:
    """The words of the names of the rows whose names count, and what leads where."""

    def __init__(self, rows: Rows, limits: Limits) -> None:
        self.limits = limits
        refuted = refuted_rows(rows)
        terms = [t for t in rows.table("term") if not t["concept"].startswith(OWN_WORDS)]
        self.refused = {(plain_form(t["term"]), t["concept"]) for t in terms if row_key_for_row("term", t) in refuted}
        self.silent = {
            plain_form(t["term"]) for t in terms
            if t["concept"] == NOTHING and row_key_for_row("term", t) not in refuted
        }
        self.keywords: dict[str, set[str]] = {
            c["key"]: {c["key"], str(c["phrase"])} for c in rows.table("concept")
            if c["key"] != NOTHING and not c["key"].startswith(OWN_WORDS) and row_key_for_row("concept", c) not in refuted
        }
        for term in terms:
            if term["concept"] in self.keywords and row_key_for_row("term", term) not in refuted:
                self.keywords[term["concept"]].add(term["term"])
        self._rows = rows

    @cached_property
    def names(self) -> Names:
        return Names(self._rows)

    @cached_property
    def _said(self) -> _Said:
        """What the names of the rows say; who asks only for the keywords does not walk them."""
        return _Said(self._rows, self.limits, self.names)

    holds = property(lambda self: self._said.holds)
    files = property(lambda self: self._said.files)
    of_keyword = property(lambda self: self._said.of_keyword)
    nodes = property(lambda self: self._said.nodes)
    named = property(lambda self: self._said.named)
    leads = property(lambda self: self._said.leads)

    def covered(self, word: str) -> set[str]:
        return self.holds.get(spoken(word), set())

    def _often(self) -> list[str]:
        """The words that stand often enough and can name a subject, those in the most files first."""
        small = len(self.nodes) < self.limits.small_wiki
        rows, files = (2, 1) if small else (self.limits.least_rows, self.limits.least_files)
        return sorted(
            (w for w in self.holds
             if len(self.holds[w]) >= rows and len(self.files[w]) >= files
             and plain_form(w) not in self.silent and not only_common(w)),
            key=lambda w: (-len(self.files[w]), -len(self.holds[w]), w),
        )

    def open(self) -> list[str]:
        """Those of them that lead to no keyword."""
        return [w for w in self._often() if w not in self.leads]

    def sure(self) -> list[tuple[str, str]]:
        """(word, keyword) where the dictionary holds the same word in another form only, and for one keyword."""
        written = {squeeze(said.replace("_", " ")) for its in self.keywords.values() for said in its}
        return [
            (w, key) for w in self._often()
            if (key := self.names.only(w)) and squeeze(w) not in written and (plain_form(w), key) not in self.refused
        ]

    def question(self, word: str, most_options: int) -> Question:
        places: dict[str, str] = {}
        for node_id in sorted(self.holds[word]):
            file, node = self.nodes[node_id]
            places.setdefault(file, f"{node['label']} ({file})" if file != node_id else str(node["label"]))
        options = sorted(self.keywords, key=lambda k: (
            -len(self.files[word] & self.of_keyword.get(k, set())),
            -max(likeness(word, name) for name in self.keywords[k]), k,
        ))[:most_options]
        return Question(word, len(self.holds[word]), tuple(places[f] for f in sorted(places)[:_PLACES]), tuple(sorted(options)))


def open_questions(rows: Rows, limits: Limits, most_options: int = 60) -> list[Question]:
    words = _Words(rows, limits)
    return [words.question(word, most_options) for word in words.open()]


def keywords_of(rows: Rows, limits: Limits) -> dict[str, list[str]]:
    """Keyword -> the words that lead to it."""
    return {key: sorted(said) for key, said in sorted(_Words(rows, limits).keywords.items())}


def _speaks(node: Mapping[str, Any]) -> bool:
    """Whether the row holds words of people besides its name: a title, a comment, a summary of their own."""
    attrs = attrs_of(node)
    if node["type"] == "function" and {"symbol", "path"} <= attrs.keys():
        return comment_behind(plain_summary("function", attrs["symbol"], attrs["path"]), str(node["summary"] or "")) != ""
    return bool(attrs.get(TITLES))


def _unreached(words: _Words) -> str:
    """How many functions, APIs and screens neither a keyword nor words of their own lead to, as `3 of 9 functions`."""
    every, without = Counter[str](), Counter[str]()
    for node_id, (_, node) in words.nodes.items():
        kind = {"function": "functions", "route": "APIs"}.get(node["type"], "")
        if node["type"] == "module" and attrs_of(node).get(TITLES) or kind == "APIs" and attrs_of(node).get("method") == SCREEN:
            kind = "screens"
        if kind:
            every[kind] += 1
            without[kind] += node_id not in words.named and not _speaks(node)
    return ", ".join(f"{without[kind]} of {every[kind]} {kind}" for kind in ("functions", "APIs", "screens") if without[kind])


def waiting_line(rows: Rows, limits: Limits, shown: int = 5) -> str:
    """What map.py and update.py end with; empty below `tell_from` waiting words."""
    words = _Words(rows, limits)
    waiting = words.open()
    if len(waiting) < limits.tell_from:
        return ""
    some = ", ".join(f"{w} ({len(words.holds[w])} rows)" for w in waiting[:shown])
    more = ", ..." if len(waiting) > shown else ""
    unreached = f"; no word of people leads to {found}" if (found := _unreached(words)) else ""
    return f"words: {len(waiting)} words stand in many names and lead to no keyword: {some}{more}{unreached} -> skill build-terms"


def _term(word: str, concept: str, evidence: str) -> Change:
    return Change("upsert", "term", {
        "term": word, "concept": concept, "origin": "agent", "evidence": evidence, "confidence": "heuristic"})


def _write(unit: Unit, pack: Pack, check_rows: RowChecker, changes: list[Change]) -> str:
    """Why nothing was written, or ""."""
    updated, result = apply_gateway_changes(unit.everything(), changes, pack, check_rows)
    if not result.ok:
        return result.error
    unit.become(updated, of=unit.mark())
    return "; ".join(r.format() for r in unit.keep(Why(whole=True)))


def _concept(key: str, phrase: str) -> Change:
    return Change("upsert", "concept", {"key": key, "phrase": phrase, "confidence": "heuristic"})


@locks_dumps
def take_in(
    codec: DumpCodec,
    dump_dir: str,
    pack: Pack, check_rows: RowChecker,
    chooser: KeywordChooser,
    new: Sequence[Mapping[str, Any]] = (),
    *,
    limits: Limits,
) -> Taken:
    """Ask the chooser about the open words of now, make the new keywords, and write it all at once.
    An answer or a keyword that cannot be taken is refused by itself."""
    with codec.look(dump_dir) as unit:
        words = _Words(unit.everything(), limits)
        has_nothing = unit.get("concept", (NOTHING,)) is not None
    asked = {w: words.question(w, chooser.most_options) for w in words.open()[:chooser.most_questions]}
    try:
        answers = list(chooser.choose(list(asked.values())))
    except Exception as exc:  # noqa: BLE001 - whoever answers may fail; the words wait
        return Taken(error=f"{chooser.name} gave no answer: {type(exc).__name__}")
    changes: list[Change] = []
    refused: list[str] = []
    made: list[str] = []
    taken: set[str] = set()  # words that a new keyword took
    latin = sum(not _HANGUL.search(w) for w in words.holds) * 2 >= len(words.holds)
    for place, entry in enumerate(new):
        said = [w for field in ("words", "from") if isinstance(entry.get(field, []), list)
                for w in entry.get(field, []) if isinstance(w, str)]
        if len(made) >= limits.new_per_run:
            refused.append(f"{len(new) - place} new keyword(s) wait for the next run: at most {limits.new_per_run} in one")
            break
        covered = {w: len(words.covered(w)) for w in dict.fromkeys(map(spoken, said)) if words.covered(w)}
        why = refused_keyword(
            entry, words.keywords, covered, rows=len(words.nodes), keywords=len(words.keywords),
            latin_names=latin, limits=limits)
        if why:
            refused.append(f"new keyword {entry.get('key')!r}: {why}")
            continue
        key = entry["key"]
        made.append(key)
        phrase = entry["words"][0]
        words.keywords[key] = {key, phrase, *said}
        changes.append(_concept(key, phrase))
        changes += [_term(w, key, f"made by {chooser.name}") for w in dict.fromkeys(w.lower() for w in said)]
        taken.update(map(spoken, said))

    joined, silent, waits, seen = 0, 0, [], set()
    for answer in answers:
        word = answer.word
        if word not in asked or word in seen:
            refused.append(f"{word!r}: {'answered twice' if word in seen else 'was not asked'}")
            continue
        seen.add(word)
        options = tuple(asked[word].options) + tuple(made)
        verdict = judged(Question(word, asked[word].rows, asked[word].places, options), answer, limits)
        if word in taken:
            if verdict.kind != "waits":
                refused.append(f"{word!r}: a new keyword has this word already")
            continue
        if verdict.kind != "waits" and (plain_form(word), verdict.keyword) in words.refused:
            waits.append((word, f"a review refuted this word for {verdict.keyword!r}"))
        elif verdict.kind == "waits":
            waits.append((word, verdict.reason))
        elif verdict.kind == "nothing":
            silent += 1
            changes.append(_term(word, NOTHING, f"chosen by {chooser.name}: {asked[word].rows} rows"))
        else:
            now = set().union(words.covered(word), *(words.covered(w) for w in words.keywords[verdict.keyword]))
            if len(now) > limits.widest(len(words.nodes)):
                waits.append((word, f"{verdict.keyword!r} would cover {len(now)} rows of {len(words.nodes)}"))
                continue
            joined += 1
            words.keywords[verdict.keyword].add(word)
            changes.append(_term(word, verdict.keyword, f"chosen by {chooser.name}: {asked[word].rows} rows"))
    done = Taken(refused=tuple(refused), waits=tuple(waits))
    if not changes:
        return done
    if silent and not has_nothing:
        changes.append(_concept(NOTHING, "says nothing about the subject"))
    with codec.change(dump_dir) as unit:
        error = _write(unit, pack, check_rows, changes)
    if error:
        return Taken(error=error)
    return Taken(joined, silent, tuple(made), done.refused, done.waits)


def join_sure(codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, *, limits: Limits) -> Taken:
    """The program itself joins the words that are certain, so that a question finds them in this form too."""
    with codec.look(dump_dir) as unit:
        if not _Words(unit.everything(), limits).sure():
            return Taken()  # a KB that cannot be written can still be asked
    return _join_sure(codec, dump_dir, pack, check_rows, limits=limits)


def _join_sure(codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, *, limits: Limits) -> Taken:
    with codec.change(dump_dir) as unit:
        words = _Words(unit.everything(), limits)
        changes = [_term(w, key, f"chosen by program: {len(words.holds[w])} rows") for w, key in words.sure()]
        error = _write(unit, pack, check_rows, changes) if changes else ""
    return Taken(error=error) if error else Taken(joined=len(changes))


@dataclass
class _Answered:
    """A chooser whose answers are there already."""

    name: str
    most_options: int
    most_questions: int
    answers: tuple[Answer, ...]

    def choose(self, questions: Sequence[Question]) -> Sequence[Answer]:
        return self.answers


def ask_outside(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, chooser: KeywordChooser, personal: PersonalData, *, limits: Limits
) -> Taken:
    """Let a service outside choose among the keywords that are there. It gets no word and no keyword that looks
    private, and the files are not locked while it is asked."""
    with codec.look(dump_dir) as unit:
        words = _Words(unit.everything(), limits)
    own, closed = personal.patterns, {f"{source}/{document}" for source, document in personal.allowed}
    questions = []
    for word in words.open()[:chooser.most_questions]:
        held = [words.nodes[node_id] for node_id in words.holds[word]]
        if may_be_sent(word, own) and not any(file in closed or looks_private(str(n["label"]), own) for file, n in held):
            asked = words.question(word, chooser.most_options)
            questions.append(replace(asked, options=tuple(k for k in asked.options if may_be_sent(k, own))))
    questions = [q for q in questions if q.options]
    if not questions:
        return Taken()
    answers = tuple(chooser.choose(questions))
    given = _Answered(chooser.name, chooser.most_options, chooser.most_questions, answers)
    return take_in(codec, dump_dir, pack, check_rows, given, limits=limits)


def decisions(codec: DumpCodec, dump_dir: str, last: int = 20) -> list[dict[str, str]]:
    """The latest words that a chooser gave a place, from the rows of the words and their dates."""
    with codec.look(dump_dir) as seen:
        rows = seen.everything()
        chosen = {row_key_for_row("term", t): t for t in rows.table("term") if str(t["evidence"]).startswith(("chosen by ", "made by "))}
        times = times_of(rows, seen.times(chosen), chosen)
    refuted = refuted_rows(rows)
    found = [
        {
            "word": t["term"], "keyword": t["concept"],
            "by": str(t["evidence"]).partition(" by ")[2].partition(":")[0],
            "when": str((times.get(key) or {}).get("created_at") or ""),
            "verdict": "refuted" if key in refuted else "passed" if t["confidence"] == "confirmed" else "not reviewed",
        }
        for key, t in chosen.items()
    ]
    return sorted(found, key=lambda d: (d["when"], d["keyword"], d["word"]), reverse=True)[:max(last, 0)]


def _dictionary(rows: Rows, limits: Limits) -> _Words:
    """`_Words` for who asks for the keywords alone and changes nothing in it: made once for as long as they stay the same."""
    wrong = frozenset(key for key in refuted_directly(rows) if key.startswith(("concept:", "term:")))
    return rows.once(("dictionary", limits, wrong), ("concept", "term"), lambda: _Words(rows, limits))


GIVEN = "agent: given when saved"  # the evidence of a link that was said together with its row


def given_when_saved(
    rows: Rows, node: Mapping[str, Any], keywords: str, new: Mapping[str, Any] | None, *, limits: Limits
) -> tuple[list[Change], str]:
    """The changes that go into the same write as a row: its links to `keywords` (separated by ','),
    and to a new keyword. (changes, why nothing may be written)."""
    words = _Words(rows, limits) if new is not None else _dictionary(rows, limits)
    called = {plain_form(word): key for key, said in words.keywords.items() for word in said}
    called |= {plain_form(key): key for key in words.keywords}
    changes: list[Change] = []
    wanted: list[str] = []
    for given in filter(None, (part.strip() for part in keywords.split(","))):
        if key := called.get(plain_form(given)):
            wanted.append(key)
            continue
        near = sorted(words.keywords, key=lambda k: (-max(likeness(given, w) for w in words.keywords[k]), k))[:3]
        return [], f"unknown keyword {given!r}" + (f"; the nearest: {', '.join(near)}" if near else "; there is none yet")
    if new is not None:
        if not str(new.get("reason") or "").strip():
            return [], "a keyword made with a row needs a reason"
        said = [w for field in ("words", "from") if isinstance(new.get(field, []), list)
                for w in new.get(field, []) if isinstance(w, str)]
        covered = {w: len(words.covered(w)) for w in map(spoken, said) if words.covered(w)}
        latin = sum(not _HANGUL.search(w) for w in words.holds) * 2 >= len(words.holds)
        if why := refused_keyword(
            new, words.keywords, covered, rows=len(words.nodes), keywords=len(words.keywords),
            latin_names=latin, limits=limits):
            return [], f"new keyword {new.get('key')!r}: {why}"
        changes.append(_concept(new["key"], new["words"][0]))
        changes += [_term(w, new["key"], "made by session") for w in dict.fromkeys(w.lower() for w in said)]
        wanted.append(new["key"])
    changes += [
        Change("upsert", "node_concept", {"node_id": node["id"], "concept": key, "evidence": GIVEN, "confidence": "heuristic"})
        for key in dict.fromkeys(wanted) if rows.get("node_concept", (node["id"], key)) is None
    ]
    return changes, ""


def words_leading_nowhere(rows: Rows, node: Mapping[str, Any], limits: Limits, most: int = 5) -> list[str]:
    """The words of the name of this row that lead to no keyword and were not found to say nothing."""
    if node.get("type") not in limits.node_types:
        return []
    words = _dictionary(rows, limits)
    names = words.names
    return [
        w for w in dict.fromkeys(name_words(node))
        if len(w) >= 2 and not w.isdigit() and not only_common(w)
        and not names.in_text(w) and plain_form(w) not in words.silent
    ][:most]
