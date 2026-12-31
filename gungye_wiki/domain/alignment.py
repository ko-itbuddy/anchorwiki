"""Word groups: which concepts a question names, and the words and rows they add (no vectors)."""

from __future__ import annotations

import math
import functools
import re
from collections import defaultdict
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass, field

from gungye_wiki.domain.model import Rows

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
# What can follow 있, 없, 했 and 됐, written out: `없는` carries a question, `없는회사` is a name.
_ENDINGS = "|".join((
    "[어다고지죠나네니냐더게음기자]?", "어(?:요|서|도|야|야지|야죠|야만)", "다(?:고|고요|는데|면|면서|가|거나|던데|지)", "단|단다|답니다|대|대요|댔어요?",
    # A bound noun is often written without its space: `있는것`, `했을때`.
    "(?:는|은|을|던)(?:|거|것|건|걸|걸요|게|거야|거예요|거죠|곳|분|줄|때|때는|때도|때만|때마다|동안|중|만큼|대로|수|뿐|데|데요|데도|지|지요|지도|가|가요)", "더(?:라|라고|라고요|라면|라도|니)", "고요|구나|구요|군요?", "지(?:요|만|만요|도)", "나요|네요|냐고|냐고요|냐면",
    "는구나|을(?:까|까요|까봐|게요|래|래요|수록|건데|텐데|텐데요|만한|뻔)",
    "으(?:면|면서|며|나|니|니까|니까요|므로|려|려고|려면|라|라고|세요|셔요|신|신가요|신지|신지요|신데|시면|시나요|시죠|실|실까요|십니까|십니다)",
    "습니(?:다|다만|까)|습디까|사오니", "거(?:나|든|든요|늘|니와|라)", "도록|기(?:는|도|만|에|로|까지|엔)|길래|길|게끔|게요|잖아|잖아요|소|오|구만|건만|음(?:은|도|을|에도)",
))
_PAST = f"(?:었|었었|으셨)?(?:{_ENDINGS})"
_GIVING = (  # 알려 and a form of 주다, 드리다, 달다 or 지다
    "줘[요서도야]?|줬(?:{0})|주(?:|세요|셔요|시면|시고|시나요|시죠|신|신다면|실|실래요?|실까요?|실수|시겠어요|시겠습니까|시겠나요|시기|십시오|시길|셨(?:{0})|고|고요|는|는데|는지|면|면서|"
    "면요|나|나요|네요|니|냐|지|지요|지만|죠|기|기만|게|려|려고|려면|라|라고|자|거나|던|도록|므로|겠(?:{0}))|준|준다|준다면|준다고|준다는|준대|줄|줄래|줄래요|줄까|줄까요|줄게|줄게요|줄수|줄것|줄거|줄때|줌|줍니까|"
    "줍니다|줍시다|드[려릴린립림](?:|요|도|서|야|까요?|게요?|니다|니까|다)|드리(?:고|는|면|기|겠(?:{0})|려고|지|세요)|드렸(?:{0})|달(?:라|라고|라는|래|래요|란)|다오|"
    "진|질|짐|지(?:|는|고|면|기|지|나요)|져|져서|져요|져야|져도|져있(?:{0})|졌(?:{0})"
).replace("{0}", _PAST)


# Words that only carry a question: they say nothing of its subject, unless no other word stands in the KB (`할 일 목록`).
@functools.cache
def _pattern_carrying() -> re.Pattern[str]:
    """Compiled when a question is read: it is long, and most commands read none."""
    return re.compile(
        f"일들?[을이은도만]?|(?:[있없했됐]|돼있|돼버렸|없어졌|없앴){_PAST}|돼(?:|요|서|도|야|야지|야죠|야만|야해|야하는|야하나요|버린|있)|알려(?:{_GIVING})?"
        "|없이|없애(?:|요|서|도|야|고|는|면|려고|려면|기|지|나요|주세요|줘|줘요|버려)?|없앤|없앨|없앨까요?|없어(?:지|진|질|져|져서|져요|지는|지면|지고|지나요|지기)|있으[시셔]|하던|하고|하는지|되어|되고|줘요?|주세요|지금|건"
        "|관련[된해]?|관련해서|대[해한]|대해서|내용"
        "|did|done|i|we|you|me|my|our|it|this|that|there|was|were|has|have|had|been|at|on|by|with|from|about|and|or|tell|show|happened"
    )


# Words that ask for code and not for a rule, and names that only code has: `refund_window`, `refundWindow`.
_CODE = frozenset("함수 메서드 메소드 클래스 모듈 코드 소스 소스코드 파일 구현 호출 function functions method methods class classes module modules code source file files".split())
_IDENTIFIER = re.compile(r"[A-Za-z][A-Za-z0-9]*_[A-Za-z0-9]|[a-z][A-Z]")
PART = 0.5  # a row that holds less of what the KB knows of a longer question is weak
ENOUGH = 1.5  # what a row must hold of the question, see `fitting`
OWN_WORDS = "say."  # before a node id: the concept that holds the everyday words of this one row
GROUP_SEARCH_LINK = "calculated group search"
NOTHING = "no.subject"  # the concept of the words that say nothing: nothing is linked to it, and no question reaches it
RULE_WEIGHT = 0.1  # a row whose name holds one of the words
# Shares of a score: words of the question, words that a group added, rows that a concept names, confirmed rows.
TYPED, ADDED, LIFT, CONFIRMED = 1.0, 0.7, 0.4, 0.1
ALIKE = 1.0  # letter pairs shared with the question, rare ones more (the index weighs them)
LEADS = 3  # how many rows that only unreviewed everyday words lead to are named behind the answer
ALONE = 2.4  # what one word must weigh when it is all that a row holds of a longer question
LONGER = 3  # content words of a longer question
WEAK = "weak"  # the result when no row holds enough of the question
WEAK_ROWS = 5  # how many weak rows are shown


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


@dataclass(frozen=True)
class Meaning:
    """What stands for the words that name a concept: a row that is linked to it or holds a whole phrase of it."""

    words: str
    nodes: frozenset[str]
    phrases: tuple[tuple[str, ...], ...]


@dataclass
class Expansion:
    typed: list[str]  # the words of the question
    added: list[str] = field(default_factory=list)  # other words of the concepts it names
    nodes: dict[str, float] = field(default_factory=dict)  # rows that the concepts point at -> weight up to 1
    named: list[Named] = field(default_factory=list)
    means: list[Meaning] = field(default_factory=list)  # of the concepts in `named`
    said: dict[str, list[str]] = field(default_factory=dict)  # row -> its unreviewed everyday words in the question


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


def term_review_keys(rows: Rows) -> list[str]:
    keys = {f"term:{t['term']}|{t['concept']}" for t in rows.table("term")}
    keys.update(
        f"term:{w}|{c['key']}" for c in rows.table("concept")
        for raw in (str(c["phrase"]).strip(), str(c["key"]).strip(), str(c["key"]).replace("_", " ").strip())
        for w in (raw, raw.lower()) if w
    )
    return sorted(keys)


def _refuted_names(rows: Rows) -> set[tuple[str, str]]:
    latest: dict[str, tuple[int, str]] = {}
    for review in rows.table("review"):
        key = str(review["row_key"])
        if key.startswith("term:") and (number := int(review["round"])) > latest.get(key, (-1, ""))[0]:
            latest[key] = number, review["verdict"]
    blocked: set[tuple[str, str]] = set()
    for key, (_, verdict) in latest.items():
        word, sep, concept = key[5:].rpartition("|")
        if sep and verdict == "refuted":
            blocked.update((name, concept) for name in (word.lower(), squeeze(word)) if name)
            if word.lower() == concept.lower():
                blocked.add((squeeze(word.replace("_", " ")), concept))
    return blocked


def names_of_concepts(rows: Rows) -> set[tuple[str, str]]:
    """(name as `squeeze` writes it, concept) for all that `find_named` can find."""
    blocked = _refuted_names(rows)
    said = [(phrase, str(c["key"])) for c in rows.table("concept") if not c["key"].startswith(OWN_WORDS) and c["key"] != NOTHING
            for phrase in (str(c["phrase"]), str(c["key"]).replace("_", " "))]
    said += [(str(t["term"]), str(t["concept"])) for t in rows.table("term") if t["concept"] != NOTHING]
    return {(name, concept) for phrase, concept in said if (name := squeeze(phrase)) and (name, concept) not in blocked}


def may_be_named(question: str, longest: int) -> set[str]:
    """Every name of at most `longest` letters that `find_named` could find in the question, whatever names there are."""
    tokens = _tokens(question)
    found: set[str] = set()
    for first in range(len(tokens)):
        begun = {""}  # the words before this one, joined, each with or without its particle
        for word in tokens[first:]:
            for before in begun:
                found.add(before + word.stem)
                found.update(before + word.raw[:end] for end in range(1, len(word.raw) + 1) if len(before) + end <= longest)
            begun = {before + form for before in begun for form in {word.raw, word.stem} if len(before + form) < longest}
            if not begun:
                break
        stem = tokens[first].stem  # the tail of a compound
        found.update(stem[at:] for at in range(2, len(stem)))
    return {name for name in found if len(name) <= longest}


def find_named(question: str, phrases: dict[str, set[str]], *, every: bool = False) -> list[Named]:
    """The terms that the question holds, longest first; a word names only the longest one it is part of.

    With `every`, each term that is there counts and takes no word away from another.
    """
    tokens = _tokens(question)
    taken: set[int] = set()
    found: list[tuple[int, Named]] = []
    squeezed: dict[str, tuple[str, set[str]]] = {}
    for phrase, concepts in sorted(phrases.items()):
        if key := squeeze(phrase):
            squeezed.setdefault(key, (phrase, set()))[1].update(concepts)
    for key, (phrase, concepts) in sorted(squeezed.items(), key=lambda item: (-len(item[0]), item[0])):
        for i, word in enumerate(tokens):
            spans = [(word.start, tokens[last].start + length) for last, length in _ends(tokens, i, key, key)]
            # The tail of a compound: `자동환불` is a kind of `환불`.
            at = word.stem.rfind(key)
            if not spans and len(key) > 1 and at > 1 and word.stem.endswith(key) and _hangul(word.stem):
                spans = [(word.start + at, word.start + at + len(key))]
            for start, end in spans[:1]:
                if every or not taken & set(range(start, end)):
                    taken.update(range(start, end))
                    found.append((start, Named(question[start:end], phrase, frozenset(concepts))))
    return [named for _, named in sorted(found, key=lambda item: (item[0], item[1].phrase))]


def content_words(question: str) -> list[str]:
    """The words that say what a question is about, without particles, endings of asking and such."""
    return list(dict.fromkeys(t.stem for t in _tokens(question) if t.raw not in _ASKING and t.stem not in _ASKING))


def asks_for_code(question: str) -> bool:
    """Whether it says that it wants code, or writes a name of it. `어디` does not say so: a rule stands somewhere too."""
    return bool(_IDENTIFIER.search(question)) or any(t.stem in _CODE for t in _tokens(question))


def telling(words: list[str]) -> list[str]:
    """Those of the content words that can name a subject."""
    return [w for w in words if not _pattern_carrying().fullmatch(w)]


# Endings of verbs, amounts, days and people spoken to: such a word is no name, however long it is.
_AT = re.compile("([가-힣]+?)(?:에서|에게|에게서|한테|한테서|께서)(?:는|도|만|의|부터|까지)?")  # these follow a noun only, whatever it ends in
_NO_NAME = re.compile(
    "[가-힣]*(?:면|던|간|온|른|진|린|운|한|할|될|줄|갈|을|를|다|요|까|나|냐|니|네|죠|지|데|고|서|라|려|며|게|여|함|음|럼|듯|록|느라|어치|짜리|한테|에게|이랑|거나|이나|부터|아야|어야|해야|주시|아내|오늘|요일|요일에|동안|어|로|실|든|기|킨|용|종일)")


_LAST_OF_TWO = frozenset("은는이가을를에의로도만과와야")  # `빼는`, `곳에`, `거야`: of two syllables such a word says nothing


def words_to_tell(question: str) -> list[str]:
    """The Korean content words that are worth naming when the KB holds no form of them: two syllables or more, and not shaped
    like a verb, an amount or a person spoken to. Wider than `names_in`: it changes no answer, it only stands in one line."""
    return [
        w for w in telling(content_words(question))
        if len(w) >= 2 and _hangul(w) and not _NO_NAME.fullmatch(w) and (len(w) > 2 or w[-1] not in _LAST_OF_TWO)
    ]


def forms(word: str) -> list[str]:
    """The word and what it may be a form of: a KB that knows one of these knows the word."""
    if _hangul(word):
        return [word[:n] for n in range(len(word), max(2, len(word) - 2) - 1, -1)]
    return [word, *(word[: -len(end)] for end in ("s", "es", "ed", "d", "ing") if word.endswith(end) and len(word) - len(end) >= 3)]


def names_in(question: str) -> list[str]:
    """The words of a question that look like a name, for a reader who is told that the KB has none of them.

    A Korean one has four syllables or more and no ending of a verb, or stands before 에서 or 에게; one in Latin letters stands in a
    Korean question or has a capital inside the sentence. Others are left out: `처음` or `들어오면` say nothing
    when they are missing, and naming them stood above 145 of 204 questions that were answered.
    """
    words = _TOKEN_RE.findall(question)
    korean, found = 2 * sum(bool(_HANGUL_RE.search(w)) for w in words) >= len(words), dict[str, None]()
    for m in _TOKEN_RE.finditer(question):
        raw = m.group()
        noun = _AT.fullmatch(raw)
        word = noun[1] if noun else raw[: len(strip_korean_particle(raw))]  # as it was typed
        if not noun and raw[-1] in "이은을과" and _hangul(word) and (ord(word[-1]) - ord("가")) % 28 == 0:
            word = raw  # these follow a closed syllable only, so this one belongs to the name: `카카오페이`
        if word.lower() in _ASKING or raw.lower() in _ASKING or _pattern_carrying().fullmatch(word.lower()):
            continue
        if _hangul(word):
            fits = len(word) >= 4 and (bool(noun) or not _NO_NAME.fullmatch(word))
        else:
            letters = re.match("[A-Za-z]{3,}[A-Za-z0-9_]*$", word)
            fits = bool(letters) and (korean or m.start() > 0 and raw != raw.lower())
        if fits:
            found.setdefault(word, None)
    return list(found)


def held_words(
    words: list[str], total: int, holders: Mapping[str, Sequence[tuple[int, Collection[str]]]]
) -> dict[str, dict[str, float]]:
    """Row -> the words it holds, each with its weight: the rarer, the more. The rarest way that fits a row counts."""
    held: dict[str, dict[str, float]] = {}
    for word in words:
        for count, holding in holders.get(word, ()):
            for key in holding:
                mine = held.setdefault(key, {})
                mine[word] = max(mine.get(word, 0.0), math.log(1 + total / (count + 0.5)))
    return held


def judge(
    words: list[str],
    total: int,
    holders: Mapping[str, Sequence[tuple[int, Collection[str]]]],
    ids: Collection[str],
    named: Collection[str] = (),
    both: bool = True,
) -> tuple[dict[str, float], dict[str, list[str]]]:
    """(those of `ids` that hold enough of the question to be an answer -> how much, the weak ones -> the words they hold).

    `holders` says for each word in which ways a row can hold it (by itself, by a concept that the
    word names): how many rows do, and which. The rarest way that fits a row counts.
    Enough is about one word that few rows hold, or two common ones, or every word there is. In a
    KB of a few rows no word is rare, so less is asked there. Of a longer question a single word is
    enough only when it is really rare: `order` alone does not make a row an answer about lunch.
    A row is weak when it misses that and still holds one fairly rare word, or a concept of the
    question names it (`named`). All others are left out.
    Of a question of two words the rare one says little about which one is meant: in a KB about one
    subject that subject is the common word. So when no row holds both, each row that holds one is
    weak, unless a concept of the question names it: then somebody has said what the word means.
    Of a longer question a row is weak too when it holds less than half (`PART`) of what the KB knows of it,
    or one word only while the KB knows others: a name that a row lacks is then said, whatever else it holds.
    `both=False` leaves these two rules out: a lead is not part of the answer and says itself what led to it.
    """
    if not total:
        return {}, {}
    small = 0.8 * math.log(1 + total / 1.5)
    enough, alone = min(ENOUGH, small), min(ALONE if len(words) >= LONGER else ENOUGH, small)
    held = held_words(words, total, holders)
    much = {key: sum(mine.values()) for key, mine in held.items()}
    strong: dict[str, float] = {}
    weak: dict[str, list[str]] = {}
    if both and 1 < len(words) < LONGER and not any(len(held.get(key, ())) == len(words) for key in ids):
        strong = {key: much[key] for key in ids if key in named and much.get(key, 0.0) >= alone}
        return strong, {key: list(held.get(key, ())) for key in ids if key not in strong and (key in held or key in named)}
    known = {w: max((math.log(1 + total / (count + 0.5)) for count, _ in holders.get(w, ()) if count), default=0.0) for w in words}
    for key in ids:
        mine = held.get(key, {})
        weight = much.get(key, 0.0)
        part = both and len(words) >= LONGER and 0 < len(mine) < len(words) and key not in named and (
            weight < PART * sum(known.values()) or len(mine) == 1 and any(known[w] for w in words if w not in mine))
        if part:
            weak[key] = list(mine)
        elif mine and (len(mine) == len(words) or weight >= (enough if len(mine) > 1 else alone)):
            strong[key] = weight
        elif key in named or weight >= enough:
            weak[key] = list(mine)
    return strong, weak


def judge_each(
    numbers: Collection[str],
    words: list[str],
    total: int,
    holders: Mapping[str, Sequence[tuple[int, Collection[str]]]],
    ids: Collection[str],
    named: Collection[str] = (),
    both: bool = True,
) -> tuple[dict[str, float], dict[str, list[str]]]:
    """`judge`, where `numbers` are the words of the question that are numbers of tickets, pages or such.

    Each number is asked by itself: what holds one of them is not weak for lacking the others. What holds
    none of them is never an answer, whatever else it holds.
    """
    if not numbers:
        return judge(words, total, holders, ids, named, both)
    held = held_words(words, total, holders)
    strong: dict[str, float] = {}
    weak: dict[str, list[str]] = {}
    without = set(ids)
    for number in numbers:
        mine = [key for key in ids if number in held.get(key, ())]
        sound, faint = judge([w for w in words if w == number or w not in numbers], total, holders, mine, named, both)
        strong.update(sound)
        weak.update(faint)
        without.difference_update(mine)
    sound, faint = judge(words, total, holders, without, named, both)
    weak.update(faint)
    weak.update({key: list(held.get(key, ())) for key in sound})
    return strong, {key: mine for key, mine in weak.items() if key not in strong}


def all_sides(order: Sequence[str], held: Mapping[str, Collection[str]], limit: int) -> list[str]:
    """The first `limit` of `order`, and among them the first row for each word, or it would seem that nothing holds it."""
    first: dict[str, str] = {}
    for key in order:
        for word in held.get(key, ()):
            first.setdefault(word, key)
    must = list(dict.fromkeys(first.values()))[:limit]
    chosen = {*must, *[key for key in order if key not in must][: max(0, limit - len(must))]}
    return [key for key in order if key in chosen]


def standing_for(words: list[str], typed: str) -> list[str]:
    """Those of `words` that the typed words of a named concept cover."""
    typed = squeeze(typed)
    return [w for w in words if w in typed or typed in w]


def squeeze(text: str) -> str:
    """How a phrase is compared with a question: no spaces, signs or capitals."""
    return "".join(_TOKEN_RE.findall(text.lower()))


def said_words(words: list[str], phrases: Collection[str]) -> list[str]:
    """Those of a row's everyday words that hold a word of the question."""
    return sorted(p for p in phrases if any(w in p for w in words))


def letter_pairs(words: list[str]) -> list[str]:
    """Every two neighbouring syllables of the Korean words, so that `반납일` and `반납한` have one in common."""
    return list(dict.fromkeys(w[i : i + 2] for word in words for w in _HANGUL_RE.findall(word) for i in range(len(w) - 1)))


LOOKS_LIKE = 0.3  # the least share of letter pairs in common


def shared_pairs(text: str) -> set[str]:
    """Every two neighbouring letters, without spaces, signs or capitals."""
    text = squeeze(text)
    return {text[i : i + 2] for i in range(len(text) - 1)}


def known_words(rows: Rows) -> set[str]:
    """Every word a question could name: terms, concepts and the names of rows."""
    return (
        {str(t["term"]) for t in rows.table("term") if not t["concept"].startswith(OWN_WORDS) and t["concept"] != NOTHING}
        | {str(c["phrase"]) for c in rows.table("concept") if c["phrase"] and not c["key"].startswith(OWN_WORDS) and c["key"] != NOTHING}
        | {str(n["label"]) for n in rows.table("node") if n["label"]}
    )


def nearest(question: str, sharing: Callable[[Collection[str], int], Iterable[tuple[str, int, int]]], limit: int = 5) -> list[str]:
    """Known words that look most like the words of the question, by the letter pairs they share.

    `sharing(pairs, least)` gives the known words with at least that many of the pairs: (word, its pairs, how many it shares).
    """
    scored: dict[str, float] = {}
    for asked in filter(None, map(shared_pairs, content_words(question))):
        # A word has at least the pairs that it shares, so with fewer than these it stays below the limit.
        least = math.ceil(LOOKS_LIKE * len(asked) / (2 - LOOKS_LIKE) - 1e-9)
        for word, pairs, both in sharing(asked, max(1, least)):
            score = 2 * both / (pairs + len(asked))
            if score >= LOOKS_LIKE:
                scored[word] = max(score, scored.get(word, 0.0))
    return sorted(scored, key=lambda w: (-scored[w], len(w), w))[:limit]


TermRules = list[dict[str, str]] | Callable[[Collection[str]], list[dict[str, str]]]  # all of them, or those of the words asked for


def expand(question: str, rows: Rows, term_rules: TermRules | None = None) -> Expansion:
    """The words of a question, the words its concepts add, and the rows the concepts name.

    Of the concepts, `rows` needs only those that the question names and what is joined to them.
    """
    result = Expansion(tokenize_question(question))
    if not result.typed:
        return result
    blocked = _refuted_names(rows)
    group_words = {
        str(link["concept"]) for link in rows.table("node_concept") if link["evidence"] == GROUP_SEARCH_LINK
    }
    phrases: dict[str, set[str]] = defaultdict(set)
    words_of: dict[str, set[str]] = defaultdict(set)
    own_words: dict[bool, dict[str, set[str]]] = {True: defaultdict(set), False: defaultdict(set)}  # reviewed?
    for row in rows.table("concept"):
        if (row["key"].startswith(OWN_WORDS) and row["key"] not in group_words) or row["key"] == NOTHING:
            continue  # the words of a single row are looked for in a pass of their own
        for phrase in (str(row["phrase"]), str(row["key"]).replace("_", " ")):
            if phrase.strip() and (squeeze(phrase), row["key"]) not in blocked:
                phrases[phrase.lower().strip()].add(row["key"])
                words_of[row["key"]].add(phrase.lower().strip())
    for term in rows.table("term"):
        if term["concept"] == NOTHING or (squeeze(term["term"]), term["concept"]) in blocked or (term["term"].lower(), term["concept"]) in blocked:
            continue
        if term["concept"].startswith(OWN_WORDS) and term["concept"] not in group_words:
            own_words[term["confidence"] == "confirmed"][term["term"].lower()].add(term["concept"])
        else:
            phrases[term["term"].lower()].add(term["concept"])
            words_of[term["concept"]].add(term["term"].lower())

    next_to: dict[str, list[tuple[str, float]]] = defaultdict(list)
    for relation in rows.table("concept_rel"):
        if relation["rel"] == "synonym":
            next_to[relation["src"]].append((relation["dst"], _STEP["synonym"]))
            next_to[relation["dst"]].append((relation["src"], _STEP["synonym"]))
        elif relation["rel"] == "isA":  # a question about the general thing also means its kinds
            next_to[relation["dst"]].append((relation["src"], _STEP["isA"]))

    links: dict[str, list[str]] = defaultdict(list)
    for link in rows.table("node_concept"):
        links[link["concept"]].append(link["node_id"])

    def reach(concepts: Collection[str]) -> dict[str, float]:
        """These concepts and the ones beside them, with how much each counts."""
        weights = dict.fromkeys(concepts, 1.0)
        todo = sorted(weights)
        while todo:
            concept = todo.pop(0)
            for other, step in next_to[concept]:
                if weights[concept] * step > weights.get(other, 0.0):
                    weights[other] = weights[concept] * step
                    todo.append(other)
        return weights

    result.named = find_named(question, phrases)
    weights: dict[str, float] = {}
    for named in result.named:
        mine = reach(named.concepts)
        for concept, weight in mine.items():
            weights[concept] = max(weight, weights.get(concept, 0.0))
        for concepts in (named.concepts, mine):  # the concept itself says more than it with all its neighbours
            result.means.append(Meaning(
                named.words, frozenset(n for c in concepts for n in links[c]),
                tuple(sorted({tuple(_TOKEN_RE.findall(phrase)) for c in concepts for phrase in words_of[c]} - {()})),
            ))
    for named in find_named(question, own_words[True], every=True):
        weights.update(dict.fromkeys(named.concepts, 1.0))
        result.means.append(Meaning(named.words, frozenset(n for c in named.concepts for n in links[c]), ()))
    for named in find_named(question, own_words[False], every=True):
        for node in sorted({n for c in named.concepts for n in links[c]}):
            result.said.setdefault(node, []).append(named.phrase)

    seen = set(result.typed)
    for concept in sorted(weights, key=lambda c: (-weights[c], c)):
        for phrase in sorted(words_of[concept]):
            for word in _TOKEN_RE.findall(phrase):
                if word not in seen:
                    seen.add(word)
                    result.added.append(word)
    for concept, weight in weights.items():
        for node in links[concept]:
            result.nodes[node] = max(weight, result.nodes.get(node, 0.0))
    for rule in term_rules(seen) if callable(term_rules) else term_rules or ():
        if rule["term"].lower() in seen:
            result.nodes.setdefault(rule["node_id"], RULE_WEIGHT)
    return result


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


