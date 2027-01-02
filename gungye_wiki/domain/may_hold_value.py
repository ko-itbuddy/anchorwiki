"""Whether a document whose name says credentials may hold one. Stricter than `find_values`, which looks at every file: when in
doubt the answer is yes. What is told of it is the line and the rule, never the text.

Not seen: a value that is an ordinary word in running prose, neither quoted nor after a colon, as any other document may hold one.
"""

from __future__ import annotations

import re

from gungye_wiki.domain.redaction import find_values

_LABEL = (r"(?<![a-z])(?:password|passwd|passphrase|passcode|pwd|pin|secret|token|api[ _-]?key|key|credential|login|"
          r"비밀번호|비밀 번호|비번|암호|패스워드|인증키|시크릿|토큰|계정)s?(?![a-z])[*_`\])]*[ \t]*")
# A label and what is said it is: after a colon, an equals sign, an arrow or a dash, in a cell, after a Korean particle, or digits.
_LABELLED = re.compile(_LABEL + r"(?:[:=：|→—–]|[-=]>|-(?=[ \t]))(?![\s*_|]*$)|" + _LABEL + r"\d{3,}(?![\d./-])|" + _LABEL + r"(?:은|는)[ \t\"'`*]*[!-~]", re.IGNORECASE)
_LABEL_ONLY = re.compile(_LABEL, re.IGNORECASE)
_LABEL_AND_A_WORD = re.compile(_LABEL + r"[^\s|]+[ \t]*", re.IGNORECASE)  # all that a line holds
_TAG = re.compile(r"</?[a-z][^<>]*>", re.IGNORECASE)
_LINK = re.compile(r"!?\[[^\]\n]*\]\([^()\s]*\)")
_LONG_NUMBER = re.compile(r"(?<![0-9a-z])(?:\d{6,}|[0-9a-f]{16,})(?![0-9a-z])", re.IGNORECASE)
_SPAN = re.compile(r"`([^`\n]+)`|\"([^\"\n]+)\"|'([^'\n]{2,})'")
_NAME_OF_A_THING = re.compile(r"[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+|[\w.-]*(?:/[\w.-]+)+|\d{4}-\d{2}-\d{2}|\.env(?:\.\w+)?|[\w-]+\.(?:md|ya?ml|json|toml|py|js|ts|java|env|conf|ini|xml|sql|sh|properties)")
_COMMIT = re.compile(r"\b(?:commit|sha|커밋)[ \t]+[0-9a-f]{7,40}\b", re.IGNORECASE)
_BETWEEN_WORDS = re.compile(r"[\s|()\[\]{}<>\"'`,;/\\._:?-]+")
_KNOWN = frozenset("sha1 sha256 sha512 md5 base64 oauth2 utf8 ed25519 x509 log4j log4j2 ipv4 ipv6 http2 h264 p12 pkcs12 i18n l10n k8s ec2".split())
_NUMBERED = re.compile(r"v?\d+(?:st|nd|rd|th|s|ms|mb|kb|gb|px|h|m|d)?", re.IGNORECASE)
_SIGNS = frozenset("!@#$%^&*~+=")
_LEAD = re.compile(r"^[ \t>]*(?:(?:[-*+]|\d+[.)])[ \t]+)?")
_ALONE = re.compile(r"[!-~]{4,}")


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
    indented = not before.strip() and line.startswith(("    ", "\t")) and _LEAD.sub("", line) == line.lstrip()  # no item of a list
    if line.lstrip().startswith(("```", "~~~")) or indented:
        return "a code block"
    plain = _TAG.sub("", line).replace("**", "").replace("__", "")
    if _LABELLED.search(plain) or _LABEL_AND_A_WORD.fullmatch(_LEAD.sub("", plain)):
        return "something follows a word for a password or key"
    if _LABEL_ONLY.search(line):
        if re.fullmatch(r"[ \t|:-]*-{3}[ \t|:-]*", after) and "|" in line:
            return "a table with a column of passwords or keys"
        if any(not _NAME_OF_A_THING.fullmatch(next(filter(None, span))) for span in _SPAN.findall(line)):
            return "a quoted word beside a word for a password or key"
    without_commits = _COMMIT.sub(" ", line)
    if any(map(_mixed, _BETWEEN_WORDS.split(without_commits))):
        return "a word of letters mixed with digits or signs"
    if _LONG_NUMBER.search(without_commits):
        return "a long number"
    rest = _LEAD.sub("", line).strip()
    if not rest.startswith("#") and not _LINK.fullmatch(rest) and _ALONE.fullmatch(rest) and any(map(str.isalnum, rest)) and not _NAME_OF_A_THING.fullmatch(rest.strip("*_`")):
        return "one word alone on its line"
    return ""


def _mixed(piece: str) -> bool:
    word = piece.strip("*_~!?")  # marks of Markdown and of a sentence
    if len(word) < 4 or word.lower() in _KNOWN or _NUMBERED.fullmatch(word):
        return False
    letters = any(char.isascii() and char.isalpha() for char in word)
    return letters and any(char.isdigit() or char in _SIGNS for char in word)
