"""Whether a document whose name says credentials may hold one. Stricter than `find_values`, which looks at every file: when in
doubt the answer is yes. What is told of it is the line and the rule, never the text.

No rule on words finds every value: an ordinary word is not seen where no sign and no "is" leads to it ("Use sunshine to log in"),
nor where its clause goes on ("The password is sunshine for now").
"""

from __future__ import annotations

from collections.abc import Iterator

from gungye_wiki.domain.redaction import find_values

_LABELS = (
    "password", "passwd", "passphrase", "passcode", "pwd", "pw", "pin", "secret", "token", "api key", "api_key", "api-key", "apikey", "key",
    "credential", "login", "비밀번호", "비밀 번호", "비번", "암호", "패스워드", "인증키", "시크릿", "토큰", "계정",
)
_MARKS = "*_`])"  # of Markdown, between a label and what follows it
_SIGNS_OF_A_VALUE = (":", "=", "：", "|", "→", "—", "–", "->", "=>", " - ", " / ")  # anywhere behind a label
_LINKS = frozenset({"is", "was", "are", "were"})
_TWO_WORD_LINKS = frozenset({("set", "to"), ("will", "be")})
_KOREAN_PARTICLES = ("은", "는", "이", "가")
_KOREAN_TO_BE = frozenset({"이다", "입니다", "임", "다"})
_ENDS_A_CLAUSE = ".,;!?)|。"
_HTML_TABLE = ("<table", "<tr", "<td", "<th")
_KOREAN_IS = ("은", "는")
_QUOTES = " \t\"'`*"
_BETWEEN_WORDS = str.maketrans(dict.fromkeys("|()[]{}<>\"'`,;/\\._:?-", " "))
_SIGNS = frozenset("!@#$%^&*~+=")
_HEX = frozenset("0123456789abcdefABCDEF")
_BEFORE_A_COMMIT = frozenset({"commit", "sha", "커밋"})
_KNOWN = frozenset("sha1 sha256 sha512 md5 base64 oauth2 utf8 ed25519 x509 log4j log4j2 ipv4 ipv6 http2 h264 p12 pkcs12 i18n l10n k8s ec2".split())
_UNITS = ("", "st", "nd", "rd", "th", "s", "ms", "mb", "kb", "gb", "px", "h", "m", "d")
_FILE_ENDINGS = frozenset("md yml yaml json toml py js ts java env conf ini xml sql sh properties".split())
_BULLETS = ("-", "*", "+")


def why_held(text: str) -> str:
    """`line N: rule`, "" when nothing in the text can be a value."""
    if "\x00" in text:
        return "line 1: it is no plain text"
    if found := find_values(text, words=True):
        return f"line {found[0].line}: a value that every file is searched for ({found[0].kind})"
    lines = text.split("\n")
    for number, line in enumerate(lines, 1):
        before = lines[number - 2] if number > 1 else ""
        after = lines[number] if number < len(lines) else ""
        if rule := _rule(before, line, after):
            return f"line {number}: {rule}"
    return ""


def _rule(before: str, line: str, after: str) -> str:
    item = _after_the_mark(line)
    indented = not before.strip() and line.startswith(("    ", "\t")) and item == line.strip()  # no item of a list
    if line.lstrip().startswith(("```", "~~~")) or indented:
        return "a code block"
    if any(tag in line.lower() for tag in _HTML_TABLE):
        return "a table of HTML"
    plain = _without_tags(line).replace("**", "").replace("__", "")
    behind = [plain[end:] for _, end in _labels(plain)]
    if any(map(_says_what_it_is, behind)) or _label_and_a_word(_after_the_mark(plain)):
        return "something follows a word for a password or key"
    if any(map(_says_it_in_words, behind)):
        return "a word for a password or key, and one word that it is said to be"
    if next(_labels(line), None):
        if "|" in line and "-" in after and not after.strip(" \t|:-"):
            return "a table with a column of passwords or keys"
        if any(not _names_a_thing(quoted) for quoted in _quoted(line)):
            return "a quoted word beside a word for a password or key"
    words = _without_commits(line.translate(_BETWEEN_WORDS).split())
    if any(map(_mixed, words)):
        return "a word of letters mixed with digits or signs"
    if any(map(_long_number, _letters_and_digits(" ".join(words)))):
        return "a long number"
    if _one_word_alone(item):
        return "one word alone on its line"
    return ""


def _labels(line: str) -> Iterator[tuple[int, int]]:
    """(start, end) of each word for a password or key; a Latin letter on either side makes it part of another word."""
    low = line.lower()
    for label in _LABELS:
        at = low.find(label)
        while at >= 0:
            end = at + len(label)
            end += low[end:end + 1] == "s"
            if not _latin(low[max(at - 1, 0):at]) and not _latin(low[end:end + 1]):
                yield at, end
            at = low.find(label, at + 1)


def _latin(sign: str) -> bool:
    return sign.isascii() and sign.isalpha()


def _says_what_it_is(rest: str) -> bool:
    """`rest`: what follows a label. A colon, an equals sign, an arrow, a dash or a cell with something behind it; a Korean particle
    or digits directly behind the label."""
    rest = rest.lstrip(_MARKS).lstrip(" \t")
    if rest.startswith(("- ", "/ ")) or any(rest.partition(sign)[2].strip(" \t*_|`") for sign in _SIGNS_OF_A_VALUE):
        return True
    if rest.startswith(_KOREAN_IS):
        value = rest[1:].lstrip(_QUOTES)[:1]
        return value.isascii() and value.isprintable() and not value.isspace() and bool(value)
    digits = len(rest) - len(rest.lstrip("0123456789"))
    return digits >= 3 and rest[digits:digits + 1] not in (".", "/", "-")  # a date or a version goes on


def _says_it_in_words(rest: str) -> bool:
    """`rest`: what follows a label. "is", "set to" or a Korean particle, then one word that ends the clause."""
    words = rest.split()
    for at, word in enumerate(words):
        linked = (
            word.lower() in _LINKS or at and (words[at - 1].lower(), word.lower()) in _TWO_WORD_LINKS
            or word.rstrip(_MARKS).endswith(_KOREAN_PARTICLES))
        if linked and _ends_the_clause(words[at + 1:]):
            return True
    return False


def _ends_the_clause(words: list[str]) -> bool:
    """Whether the first of these words is the last of its clause."""
    if not words:
        return False
    word, *more = words
    return (
        not more or word[-1] in _ENDS_A_CLAUSE or more[0][0] in _ENDS_A_CLAUSE
        or more[0].rstrip(_ENDS_A_CLAUSE) in _KOREAN_TO_BE)


def _label_and_a_word(line: str) -> bool:
    """A line that is a label and one word."""
    for start, end in _labels(line):
        rest = line[end:].lstrip(_MARKS).strip()
        if start == 0 and rest and len(rest.split()) == 1 and "|" not in rest:
            return True
    return False


def _without_tags(line: str) -> str:
    """The line without the tags of HTML that stand in it."""
    kept, *opened = line.split("<")
    for part in opened:
        name, closed, after = part.partition(">")
        kept += " " + after if closed and _latin(name.lstrip("/")[:1]) else "<" + part
    return kept


def _after_the_mark(line: str) -> str:
    """The line without the mark of a quote or of an item of a list."""
    rest = line.lstrip(" \t>")
    mark, space, after = rest.replace("\t", " ").partition(" ")
    listed = mark in _BULLETS or mark[:-1].isdigit() and mark[-1:] in (".", ")")
    return after.strip() if space and listed else rest.strip()


def _quoted(line: str) -> Iterator[str]:
    """What stands between backticks, or between quotes."""
    for quote, fewest in (("`", 1), ('"', 1), ("'", 2)):
        yield from (part for part in line.split(quote)[1:-1:2] if len(part) >= fewest)


def _names_a_thing(word: str) -> bool:
    """A setting, a path, a file or a date: these name a thing and are no value of one."""
    parts = word.split("_")
    if len(parts) > 1 and word[:1].isalpha() and all(part.isascii() and part.isalnum() and part == part.upper() for part in parts):
        return True
    if "/" in word:
        first, *below = word.split("/")
        return all(map(_of_a_name, below)) and (not first or _of_a_name(first))
    date = word.split("-")
    if [len(part) for part in date] == [4, 2, 2] and all(map(str.isdigit, date)):
        return True
    if word == ".env" or word.startswith(".env.") and _of_a_name(word[5:]):
        return True
    stem, dot, ending = word.rpartition(".")
    return bool(dot) and ending in _FILE_ENDINGS and _of_a_name(stem)


def _of_a_name(part: str) -> bool:
    return bool(part) and all(sign.isalnum() or sign in "_.-" for sign in part)


def _without_commits(words: list[str]) -> list[str]:
    """The words without the ids that are said to be of a commit."""
    return [
        word for at, word in enumerate(words)
        if not (at and words[at - 1].lower() in _BEFORE_A_COMMIT and 7 <= len(word) <= 40 and _HEX.issuperset(word))
    ]


def _mixed(piece: str) -> bool:
    word = piece.strip("*_~!?")  # marks of Markdown and of a sentence
    if len(word) < 4 or word.lower() in _KNOWN or _numbered(word.lower()):
        return False
    return any(map(_latin, word)) and any(sign.isdigit() or sign in _SIGNS for sign in word)


def _numbered(word: str) -> bool:
    """A version, or a number with its unit."""
    number = word.removeprefix("v")
    return any(number.endswith(unit) and number.removesuffix(unit).isdigit() for unit in _UNITS)


def _letters_and_digits(line: str) -> list[str]:
    return "".join(sign if sign.isascii() and sign.isalnum() else " " for sign in line).split()


def _long_number(run: str) -> bool:
    return len(run) >= 6 and run.isdigit() or len(run) >= 16 and _HEX.issuperset(run)


def _one_word_alone(item: str) -> bool:
    """A line that holds one word and nothing else. A heading, a link and the name of a thing are no such word."""
    if len(item) < 4 or item.startswith("#") or len(item.split()) != 1 or not item.isascii() or not any(map(str.isalnum, item)):
        return False
    link = item.startswith(("[", "![")) and item.endswith(")") and "](" in item
    return not link and not _names_a_thing(item.strip("*_`"))
