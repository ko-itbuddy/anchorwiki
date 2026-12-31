"""Which keyword a word of a name leads to. A chooser answers small closed questions; here is what
an answer may do, and which new keywords are refused."""

from __future__ import annotations

import re
from hashlib import sha256
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from typing import Any

from gungye_wiki.domain.alignment import NOTHING, OWN_WORDS, shared_pairs, squeeze
from gungye_wiki.domain.keyword_words import Limits as WordLimits
from gungye_wiki.domain.keyword_words import spoken
from gungye_wiki.domain.model import canonical_json
from gungye_wiki.domain.personal_data import find_personal
from gungye_wiki.domain.redaction import holds_value

NONE, UNSURE, SAYS_NOTHING = "none", "unsure", "nothing"  # the fixed answers beside a keyword
_KEY = re.compile(r"[a-z0-9가-힣][a-z0-9가-힣_.\-]{0,59}")
_HANGUL = re.compile(r"[가-힣]")
_LATIN = re.compile(r"[A-Za-z]")
_LONGEST_SENT = 40  # letters


@dataclass(frozen=True)
class Limits(WordLimits):
    node_types: frozenset[str] = frozenset(
        {"module", "class", "function", "route", "queue", "schedule", "table", "policy_rule"})
    least_rows: int = 5  # a word is asked for from here on, and in `least_files` files
    least_files: int = 2
    small_wiki: int = 200  # below so many rows one row in one file is enough
    too_wide: float = 0.05  # the share of the rows that a keyword may cover
    always_allowed: int = 50  # rows that any keyword may cover
    words_per_run: int = 40
    new_per_run: int = 20
    most_keywords: int = 300
    sure: float = 0.8
    tell_from: int = 10  # waiting words from which map.py and update.py say so

    def widest(self, rows: int) -> int:
        return max(self.always_allowed, int(self.too_wide * rows))


@dataclass(frozen=True)
class Question:
    word: str
    rows: int  # how many rows hold the word in their name
    places: tuple[str, ...]  # up to three of their names, from different files
    options: tuple[str, ...]  # keys of keywords


@dataclass(frozen=True)
class Answer:
    word: str
    choice: str  # a key of the options, NONE, SAYS_NOTHING or UNSURE
    sureness: float


@dataclass(frozen=True)
class Verdict:
    kind: str  # join | nothing | waits
    keyword: str = ""
    reason: str = ""


def judged(question: Question, answer: Answer, limits: Limits) -> Verdict:
    if answer.choice == UNSURE or answer.sureness < limits.sure:
        return Verdict("waits", reason="the chooser is not sure")
    if answer.choice == NONE:
        return Verdict("waits", reason="no keyword fits: a new one is needed")
    if answer.choice == SAYS_NOTHING:
        return Verdict("nothing", NOTHING)
    if answer.choice not in question.options:
        return Verdict("waits", reason=f"{answer.choice!r} was not offered")
    return Verdict("join", answer.choice)


def candidate_word(word: str) -> bool:
    """Ignore fragments of a rendered signature."""
    return not any(char in word for char in "()[]{};:")


def keyword_list_hash(keys: Collection[str]) -> str:
    """Jev sees keyword keys. Adding an alias does not change that list."""
    return sha256(canonical_json(sorted(keys)).encode("utf-8")).hexdigest()


def looks_private(text: str, own: tuple[tuple[str, str], ...] = ()) -> bool:
    """Whether a name holds what looks like a key, a password or personal data. `own`: the patterns of kb.toml."""
    return holds_value(text) or bool(find_personal(text, own))


def may_be_sent(word: str, own: tuple[tuple[str, str], ...] = ()) -> bool:
    """Whether a word, or the name of a keyword, may go to a service outside. A long number or a long run may be anything."""
    return len(word) <= _LONGEST_SENT and not re.search(r"\d{3}", word) and not looks_private(word, own)


def plain_form(text: str) -> str:
    """How two names are compared: singular and plural, camel and snake, joined and apart are one."""
    return squeeze(spoken(text.replace("_", " ").replace("-", " ")))


def likeness(one: str, other: str) -> float:
    """The share of the letter pairs that two names have in common."""
    a, b = shared_pairs(one), shared_pairs(other)
    return 2 * len(a & b) / (len(a) + len(b)) if a and b else 0.0


def refused_keyword(
    entry: Mapping[str, Any],
    names: Mapping[str, Collection[str]],
    covered: Mapping[str, int],
    *,
    rows: int,
    keywords: int,
    latin_names: bool,
    limits: Limits,
) -> str:
    """Why this new keyword is not made, as a sentence that helps; empty: it is made.

    `entry`: {"key", "words", "from", "reason"}. `names`: keyword -> the words that lead to it.
    `covered`: word of the entry -> how many rows hold it. `rows`: all rows whose names count.
    """
    key, words, origin = entry.get("key"), entry.get("words"), entry.get("from", [])
    if (not isinstance(key, str) or not _KEY.fullmatch(key) or key.startswith(OWN_WORDS) or key == NOTHING
            or not isinstance(words, list) or not isinstance(origin, list)
            or not all(isinstance(w, str) and squeeze(w) for w in (*words, *origin))):
        return 'a new keyword is {"key": "lower_case", "words": [...], "from": [...], "reason": ""}'
    reason = str(entry.get("reason") or "").strip()
    said = [*words, *origin]
    mine = {plain_form(w) for w in (key, *said)}
    for other, its in sorted(names.items()):
        if plain_form(key) in {plain_form(other)} | {plain_form(w) for w in its}:
            return f"{other!r} is there already; join its words to it"
        if (share := likeness(key, other)) >= 0.8 or share >= 0.5 and not reason:
            more = "" if share >= 0.8 else ", or say in reason why both are needed"
            return f"it looks like {other!r}; join its words to that one{more}"
        for word in said:
            if plain_form(word) in {plain_form(w) for w in (other, *its)}:
                return f"{word!r} leads to {other!r} already, not to {key!r}; take it out or join {other!r}"
    if not mine:
        return "it has no words"
    if not any(_HANGUL.search(w) for w in words):
        return "it needs a word in Korean"
    if latin_names and not any(_LATIN.search(w) for w in said):
        return "it needs a word in the language of the names"
    wide = sum(covered.values())
    if wide > limits.widest(rows):
        most = ", ".join(sorted(covered, key=lambda w: (-covered[w], w))[:3])
        return f"it would cover {wide} rows of {rows}; split it by {most}"
    if not reason and wide == 1:
        return "it would lead to one row only; say in reason why it is needed"
    if not reason and keywords >= limits.most_keywords:
        return f"there are {keywords} keywords already; join one, or say in reason why this one is needed"
    return ""
