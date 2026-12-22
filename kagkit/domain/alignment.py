"""Word groups: which concepts a question names, and the words and rows they add (no vectors)."""

from __future__ import annotations

import math
import re
from collections import defaultdict
from collections.abc import Collection, Iterator
from dataclasses import dataclass, field

from kagkit.domain.model import Rows

# Ordered longest-first so multi-syllable particles strip before single-syllable ones.
KOREAN_PARTICLES: tuple[str, ...] = (
    "에서",
    "으로",
    "까지",
    "부터",
    "처럼",
    "보다",
    "라면",
    "이면",
    "하면",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "에",
    "로",
    "와",
    "과",
    "의",
    "도",
    "만",
    "서",
    "야",
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9가-힣_]+")


_HANGUL_RE = re.compile(r"[가-힣]{2,}")


def strip_korean_particle(token: str) -> str:
    """Strip one trailing Korean particle when the stem stays at least 2 chars."""
    low = token.lower()
    for p in KOREAN_PARTICLES:
        if low.endswith(p) and len(low) - len(p) >= 2:
            return low[: -len(p)]
    return low


def tokenize_question(question: str) -> list[str]:
    """Extract normalized lowercase tokens with trailing Korean particles stripped."""
    tokens: list[str] = []
    seen: set[str] = set()
    for m in _TOKEN_RE.finditer(question):
        raw = m.group(0).lower()
        stem = strip_korean_particle(raw)
        for cand in (raw, stem):
            if cand and cand not in seen:
                seen.add(cand)
                tokens.append(cand)
    return tokens


# How much a concept counts that the question does not name itself, for each step away from a named one.
_STEP = {"synonym": 0.6, "isA": 0.5}
# Words of asking: they say nothing about the subject, so they never make a row an answer.
_ASKING = frozenset(
    "어디 어디서 어디예요 어디야 어디인가요 어떻게 어떤 어느 얼마 얼마나 얼마예요 언제 누가 누구 무엇 무슨 뭐 뭐야 뭐예요 뭘 왜 몇 "
    "있어 있어요 있나요 있을 있는 있는지 없어요 없나요 해 해요 하나요 하면 할 하는 한 되나요 돼요 되는 되는지 된 될까요 인가요 예요 이야 "
    "수 것 거 게 데 때 좀 저 제 이 그 이거 그거 이번 그런 이런 다 더 또 안 못 알려줘 알려주세요 알고 싶어요 싶은데 궁금해요 보통 대체 혹시 "
    "the a an is are do does how what where when who why which can to of in for".split()
)
ENOUGH = 1.5  # what a row must hold of the question, see `fitting`
UNDECIDED = "undecided"  # the concept that marks a row as recorded, with the decision still open
OWN_WORDS = "say."  # before a node id: the concept that holds the everyday words of this one row
RULE_WEIGHT = 0.1  # a row whose name holds one of the words
# Shares of a score: words of the question, words that a group added, rows that a concept names, confirmed rows.
TYPED, ADDED, LIFT, CONFIRMED = 1.0, 0.7, 0.4, 0.1
ALIKE = 1.0  # letter pairs shared with the question, rare ones more (the index weighs them)


@dataclass(frozen=True)
class Token:
    raw: str
    stem: str
    start: int


@dataclass(frozen=True)
class Named:
    """Words of the question that name a concept."""

    words: str  # as typed
    phrase: str  # the term of the group they stand for
    concepts: frozenset[str]


@dataclass
class Expansion:
    typed: list[str]  # the words of the question
    added: list[str] = field(default_factory=list)  # other words of the concepts it names
    nodes: dict[str, float] = field(default_factory=dict)  # rows that the concepts point at -> weight up to 1
    named: list[Named] = field(default_factory=list)


def _tokens(text: str) -> list[Token]:
    found = _TOKEN_RE.finditer(text.lower())
    return [Token(m.group(), strip_korean_particle(m.group()), m.start()) for m in found]


def _hangul(text: str) -> bool:
    return bool(text) and all("가" <= c <= "힣" for c in text)


def _ends(tokens: list[Token], at: int, rest: str, whole: str) -> Iterator[tuple[int, int]]:
    """Where `rest`, the open part of the phrase `whole`, ends: (index of the last token, length in it).

    Spaces do not count, a word inside the phrase may carry a particle, and the last one any ending.
    """
    if at >= len(tokens):
        return
    word = tokens[at]
    if word.raw == rest or word.stem == rest:
        yield at, len(rest)
        return
    # Korean endings and compounds go on without a space: `환불받고`, `refund는`.
    if word.raw.startswith(rest) and len(whole) > 1 and _hangul(word.raw[len(rest) :]):
        yield at, len(rest)
        return
    for form in {word.raw, word.stem}:
        if rest.startswith(form):
            yield from _ends(tokens, at + 1, rest[len(form) :], whole)


def find_named(question: str, phrases: dict[str, set[str]]) -> list[Named]:
    """The terms that the question holds, longest first; a word names only the longest one it is part of."""
    tokens = _tokens(question)
    taken: set[int] = set()
    found: list[tuple[int, Named]] = []
    squeezed: dict[str, tuple[str, set[str]]] = {}
    for phrase, concepts in sorted(phrases.items()):
        if key := "".join(t.raw for t in _tokens(phrase)):
            squeezed.setdefault(key, (phrase, set()))[1].update(concepts)
    for key, (phrase, concepts) in sorted(squeezed.items(), key=lambda item: (-len(item[0]), item[0])):
        for i, word in enumerate(tokens):
            spans = [(word.start, tokens[last].start + length) for last, length in _ends(tokens, i, key, key)]
            # The tail of a compound: `자동환불` is a kind of `환불`.
            at = word.stem.rfind(key)
            if not spans and len(key) > 1 and at > 1 and word.stem.endswith(key) and _hangul(word.stem):
                spans = [(word.start + at, word.start + at + len(key))]
            for start, end in spans[:1]:
                if not taken & set(range(start, end)):
                    taken.update(range(start, end))
                    found.append((start, Named(question[start:end], phrase, frozenset(concepts))))
    return [named for _, named in sorted(found, key=lambda item: (item[0], item[1].phrase))]


def content_words(question: str) -> list[str]:
    """The words that say what a question is about, without particles, endings of asking and such."""
    return list(dict.fromkeys(t.stem for t in _tokens(question) if t.raw not in _ASKING and t.stem not in _ASKING))


def fitting(words: list[str], total: int, holders: dict[str, tuple[int, set[str]]], ids: Collection[str]) -> set[str]:
    """Those of `ids` that hold enough of the question to be an answer.

    Enough is about one word that few rows hold, or two common ones, or every word there is. In a
    KB of a few rows no word is rare, so less is asked there.
    """
    if not total:
        return set()
    enough = min(ENOUGH, 0.8 * math.log(1 + total / 1.5))
    held: dict[str, list[float]] = {}
    for word in words:
        count, holding = holders.get(word, (0, set()))
        for key in holding:
            held.setdefault(key, []).append(math.log(1 + total / (count + 0.5)))
    return {key for key in ids if key in held and (sum(held[key]) >= enough or len(held[key]) == len(words))}


def letter_pairs(words: list[str]) -> list[str]:
    """Every two neighbouring syllables of the Korean words, so that `반납일` and `반납한` have one in common."""
    return list(dict.fromkeys(w[i : i + 2] for word in words for w in _HANGUL_RE.findall(word) for i in range(len(w) - 1)))


def nearest(question: str, known: Collection[str], limit: int = 5) -> list[str]:
    """Known words that look most like the words of the question, by the letter pairs they share."""

    def pairs(text: str) -> set[str]:
        text = "".join(_TOKEN_RE.findall(text.lower()))
        return {text[i : i + 2] for i in range(len(text) - 1)}

    asked = [p for p in map(pairs, content_words(question)) if p]
    scored: dict[str, float] = {}
    for word in known:
        if mine := pairs(word):
            score = max((2 * len(mine & p) / (len(mine) + len(p)) for p in asked), default=0.0)
            if score >= 0.3:
                scored[word] = score
    return sorted(scored, key=lambda w: (-scored[w], len(w), w))[:limit]


def expand(question: str, rows: Rows, term_rules: list[dict[str, str]] | None = None) -> Expansion:
    """The words of a question, the words its concepts add, and the rows the concepts name."""
    result = Expansion(tokenize_question(question))
    if not result.typed:
        return result
    phrases: dict[str, set[str]] = defaultdict(set)
    words_of: dict[str, set[str]] = defaultdict(set)
    for concept in rows.table("concept"):
        own = concept["key"].startswith(OWN_WORDS)  # its key is an id, and its words are of no other row
        for phrase in (str(concept["phrase"]), "" if own else str(concept["key"]).replace("_", " ")):
            if phrase.strip():
                phrases[phrase.lower().strip()].add(concept["key"])
                words_of[concept["key"]].add(phrase.lower().strip())
    for term in rows.table("term"):
        phrases[term["term"].lower()].add(term["concept"])
        words_of[term["concept"]].add(term["term"].lower())

    next_to: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for relation in rows.table("concept_rel"):
        if relation["rel"] == "synonym":
            next_to[relation["src"]].append((relation["dst"], _STEP["synonym"]))
            next_to[relation["dst"]].append((relation["src"], _STEP["synonym"]))
        elif relation["rel"] == "isA":  # a question about the general thing also means its kinds
            next_to[relation["dst"]].append((relation["src"], _STEP["isA"]))

    result.named = find_named(question, phrases)
    weights: dict[str, float] = {concept: 1.0 for named in result.named for concept in named.concepts}
    todo = sorted(weights)
    while todo:
        concept = todo.pop(0)
        for other, step in next_to[concept]:
            if weights[concept] * step > weights.get(other, 0.0):
                weights[other] = weights[concept] * step
                todo.append(other)

    seen = set(result.typed)
    for concept in sorted(weights, key=lambda c: (-weights[c], c)):
        for phrase in sorted(words_of[concept]) if not concept.startswith(OWN_WORDS) else ():
            for word in _TOKEN_RE.findall(phrase):
                if word not in seen:
                    seen.add(word)
                    result.added.append(word)
    for link in rows.table("node_concept"):
        if (weight := weights.get(link["concept"], 0.0)) > result.nodes.get(link["node_id"], 0.0):
            result.nodes[link["node_id"]] = weight
    for rule in term_rules or ():
        if rule["term"].lower() in seen:
            result.nodes.setdefault(rule["node_id"], RULE_WEIGHT)
    return result


def expand_terms(
    question: str,
    rows: Rows,
    term_rules: list[dict[str, str]] | None = None,
    *,
    use_alignment: bool = True,
) -> tuple[list[str], set[str]]:
    """All search words of a question and the rows its concepts name, without weights."""
    if not use_alignment:
        return tokenize_question(question), set()
    found = expand(question, rows, term_rules)
    return found.typed + found.added, set(found.nodes)


def rank(
    typed: dict[str, float],
    added: dict[str, float],
    named: dict[str, float],
    confirmed: Collection[str] = (),
    alike: dict[str, float] | None = None,
) -> dict[str, float]:
    """One score per row from the word scores and the rows that the concepts name.

    Word scores depend on the size of the KB, so each kind is measured against its best hit.
    A typed word counts more than one that a group added. A confirmed row wins among rows that
    fit about as well; it does not pass one that fits clearly better. `alike` holds the scores by
    letter pairs: they order the rows that the other parts found and add none.
    """

    def share(scores: dict[str, float], weight: float) -> dict[str, float]:
        best = max(scores.values(), default=0.0)
        return {key: weight * score / best for key, score in scores.items()} if best > 0 else dict.fromkeys(scores, 0.0)

    total: dict[str, float] = {}
    for part in (share(typed, TYPED), share(added, ADDED), {k: LIFT * w for k, w in named.items()}):
        for key, score in part.items():
            total[key] = total.get(key, 0.0) + score
    for key, score in share(alike or {}, ALIKE).items():
        if key in total:
            total[key] += score
    return {key: score + (CONFIRMED if key in confirmed else 0.0) for key, score in total.items()}


