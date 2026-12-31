"""Few keywords, many words that lead to them. A chooser says from the meaning which word belongs
where; this looks the words up, counts, refuses and writes."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from functools import cached_property
from typing import Any

from gungye_wiki.application.gateway import apply_gateway_changes
from gungye_wiki.application.locking import locks_dumps
from gungye_wiki.domain.alignment import NOTHING, OWN_WORDS, squeeze
from gungye_wiki.domain.common_words import only_common
from gungye_wiki.domain.definition_text import comment_behind, plain_summary
from gungye_wiki.domain.keyword_choice import (
    NONE, SAYS_NOTHING, Answer, Limits, Question, candidate_word, judged, keyword_list_hash, likeness, looks_private,
    may_be_sent, plain_form, refused_keyword,
)
from gungye_wiki.domain.keyword_words import Names, name_words, rows_by_file, spoken
from gungye_wiki.domain.model import Change, Rows
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import Settings as PersonalData
from gungye_wiki.domain.refuted import refuted_directly, refuted_rows
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.row_time import times_of
from gungye_wiki.domain.route_map import SCREEN
from gungye_wiki.domain.screen_titles import TITLES
from gungye_wiki.domain.writer_rules import attrs_of
from gungye_wiki.ports.keyword_choice import KeywordChooser
from gungye_wiki.ports.protocols import DumpCodec, WorkspaceFS, RowChecker
from gungye_wiki.ports.rows import Change as Unit, Why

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
    asked: int = 0  # questions sent to an outside chooser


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
             and plain_form(w) not in self.silent and not only_common(w) and candidate_word(w)),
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
    allowed: Callable[[Rows], Sequence[Question]] | None = None,
) -> Taken:
    """Ask the chooser about the open words of now, make the new keywords, and write it all at once.
    An answer or a keyword that cannot be taken is refused by itself."""
    with codec.look(dump_dir) as unit:
        rows = unit.everything()
        words = _Words(rows, limits)
        has_nothing = unit.get("concept", (NOTHING,)) is not None
    selected = (allowed(rows) if allowed is not None
                else [words.question(w, chooser.most_options) for w in words.open()[:chooser.most_questions]])
    asked = {q.word: q for q in selected}
    try:
        answers = list(chooser.choose(list(asked.values())))
    except Exception as exc:  # noqa: BLE001 - whoever answers may fail; the words wait
        return Taken(error=f"{chooser.name} gave no answer: {type(exc).__name__}")
    return _take_answers(codec, dump_dir, pack, check_rows, chooser.name, words, asked, answers, new, has_nothing)


def _take_answers(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, chooser: str, words: _Words,
    asked: Mapping[str, Question], answers: Sequence[Answer], new: Sequence[Mapping[str, Any]], has_nothing: bool,
) -> Taken:
    limits = words.limits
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
        changes += [_term(w, key, f"made by {chooser}") for w in dict.fromkeys(w.lower() for w in said)]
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
            changes.append(_term(word, NOTHING, f"chosen by {chooser}: {asked[word].rows} rows"))
        else:
            now = set().union(words.covered(word), *(words.covered(w) for w in words.keywords[verdict.keyword]))
            if len(now) > limits.widest(len(words.nodes)):
                waits.append((word, f"{verdict.keyword!r} would cover {len(now)} rows of {len(words.nodes)}"))
                continue
            joined += 1
            words.keywords[verdict.keyword].add(word)
            changes.append(_term(word, verdict.keyword, f"chosen by {chooser}: {asked[word].rows} rows"))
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


_JEV_NOTE = "jev-answers.json"


@dataclass
class JevMemo:
    digest: str
    answers: dict[str, dict[str, Any]] = field(default_factory=dict)
    error: str = ""
    updated_at: str = ""

    @classmethod
    def read(cls, notes: WorkspaceFS, kb_dir: str, digest: str) -> JevMemo:
        memo = cls(digest)
        for saved in notes.read_notes(kb_dir, _JEV_NOTE):
            if not isinstance(saved, dict) or saved.get("keyword_list_hash") != digest:
                continue
            answers = saved.get("answers")
            if not isinstance(answers, list):
                continue
            for item in answers:
                if (isinstance(item, dict) and item.get("keyword_list_hash") == digest
                        and item.get("chooser") == "Jev" and isinstance(item.get("word"), str)
                        and isinstance(item.get("answer"), str) and isinstance(item.get("confidence"), (int, float))
                        and isinstance(item.get("timestamp"), str)):
                    saved_at = memo.answers.get(item["word"], {}).get("timestamp", "")
                    if item["timestamp"] >= saved_at:
                        memo.answers[item["word"]] = item
            updated_at = str(saved.get("updated_at", ""))
            if updated_at >= memo.updated_at:
                memo.error = str(saved.get("error", ""))
                memo.updated_at = updated_at
        return memo

    def keep(self, notes: WorkspaceFS, kb_dir: str) -> None:
        notes.write_note(kb_dir, _JEV_NOTE, {
            "keyword_list_hash": self.digest, "answers": list(self.answers.values()), "error": self.error,
            "updated_at": self.updated_at,
        })

    def add(self, name: str, answers: Sequence[Answer], timestamp: str) -> None:
        for answer in answers:
            self.answers[answer.word] = {
                "word": answer.word, "keyword_list_hash": self.digest, "chooser": name,
                "answer": answer.choice, "confidence": answer.sureness, "timestamp": timestamp,
            }


def _sendable(words: _Words, personal: PersonalData, candidates: Iterable[str] | None = None) -> list[str]:
    own = personal.patterns
    closed = {f"{source}/{document}" for source, document in personal.allowed}
    candidates = words.open() if candidates is None else candidates
    return [
        word for word in candidates if may_be_sent(word, own) and not any(
            file in closed or looks_private(str(node["label"]), own)
            for node_id in words.holds[word] for file, node in (words.nodes[node_id],)
        )
    ]


def model_sources(rows: Rows, limits: Limits, personal: PersonalData) -> tuple[set[str], set[str], set[str]]:
    words = _Words(rows, limits)
    opened = set(words.open())
    covered = set(words.holds)
    singles = (
        word for word in covered - opened - words.leads
        if len(words.holds[word]) == 1
        and plain_form(word) not in words.silent and not only_common(word) and candidate_word(word)
    )
    return opened, covered, set(_sendable(words, personal, singles))


def model_state(
    rows: Rows, limits: Limits, personal: PersonalData, notes: WorkspaceFS, kb_dir: str, *, jev: bool,
) -> tuple[dict[str, list[str]], list[Question], list[str], str]:
    words = _Words(rows, limits)
    own = personal.patterns
    keys = {key: sorted(w for w in said if may_be_sent(w, own)) for key, said in words.keywords.items() if may_be_sent(key, own)}
    memo = JevMemo.read(notes, kb_dir, keyword_list_hash(keys)) if jev else JevMemo("")
    sendable = _sendable(words, personal)
    unasked = [w for w in sendable if w not in memo.answers] if jev else []
    if unasked or memo.error:
        return keys, [], unasked, memo.error
    questions = [
        replace(q, options=tuple(key for key in q.options if key in keys))
        for w in sendable if memo.answers.get(w, {}).get("answer") != SAYS_NOTHING
        for q in (words.question(w, 60),)
    ]
    return keys, questions, [], ""


def _choose_all(chooser: KeywordChooser, questions: Sequence[Question]) -> tuple[list[Answer], str, int]:
    answers: list[Answer] = []
    size = min(200, chooser.most_questions)
    asked = 0
    for at in range(0, len(questions), size):
        batch = questions[at:at + size]
        offered = {q.word: q.options for q in batch}
        asked += len(batch)
        try:
            given = chooser.choose(batch)
            for answer in given:
                if answer.word in offered and answer.choice in (*offered[answer.word], NONE, SAYS_NOTHING):
                    answers.append(answer)
        except Exception as exc:  # noqa: BLE001 - a service may fail and must not disclose headers
            return answers, f"{chooser.name} gave no answer: {type(exc).__name__}", asked
        if (problem := getattr(chooser, "problem", "")):
            return answers, str(problem), asked
    problem = f"{chooser.name} left questions unanswered" if {a.word for a in answers} != {q.word for q in questions} else ""
    return answers, problem, asked


def ask_outside(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, chooser: KeywordChooser, personal: PersonalData, *,
    limits: Limits, notes: WorkspaceFS | None = None, kb_dir: str = "", timestamp: str = "",
) -> Taken:
    """Ask all eligible words in batches. Memoize decisions only after their links have been stored."""
    with codec.look(dump_dir) as unit:
        words = _Words(unit.everything(), limits)
    keys = {key for key in words.keywords if may_be_sent(key, personal.patterns)}
    digest = keyword_list_hash(keys)
    memo = JevMemo.read(notes, kb_dir, digest) if notes is not None else JevMemo(digest)
    questions = [
        replace(q, options=tuple(k for k in q.options if k in keys), places=())
        for w in _sendable(words, personal) if w not in memo.answers
        for q in (words.question(w, chooser.most_options),)
    ]
    answers, problem, count = _choose_all(chooser, questions)
    return _keep_jev(codec, dump_dir, pack, check_rows, chooser.name, personal, words.limits,
                     notes, kb_dir, memo, {q.word: q for q in questions}, answers, problem, count, timestamp)


@locks_dumps
def _keep_jev(
    codec: DumpCodec, dump_dir: str, pack: Pack, check_rows: RowChecker, chooser: str, personal: PersonalData, limits: Limits,
    notes: WorkspaceFS | None, kb_dir: str, memo: JevMemo, questions: Mapping[str, Question], answers: Sequence[Answer],
    problem: str, count: int, timestamp: str,
) -> Taken:
    with codec.look(dump_dir) as unit:
        words = _Words(unit.everything(), limits)
    keys = {key for key in words.keywords if may_be_sent(key, personal.patterns)}
    if keyword_list_hash(keys) != memo.digest:
        return Taken(error="the keyword list changed while Jev was answering", asked=count)
    approved = questions.keys() & set(_sendable(words, personal))
    joins = [a for a in answers if a.word in approved and a.choice not in (NONE, SAYS_NOTHING)]
    done = _take_answers(codec, dump_dir, pack, check_rows, chooser, words, questions, joins, (), False)
    if done.error:
        return replace(done, asked=count)
    if notes is not None and (count or memo.error):
        latest = JevMemo.read(notes, kb_dir, memo.digest)
        latest.add(chooser, [a for a in answers if a.word in approved], timestamp)
        latest.error = problem
        latest.updated_at = timestamp
        latest.keep(notes, kb_dir)
    return replace(done, error=problem, asked=count)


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
