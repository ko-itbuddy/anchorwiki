"""What a text search and the names of Mongoose say: which files load it, and how it names the
collection of a model whose code names none.

The endings and the words without a plural follow Mongoose 9.13.6, lib/helpers/pluralize.js and
toCollectionName of lib/utils.js (MIT License, Copyright (c) 2010-2013 LearnBoost,
Copyright (c) 2013-2021 Automattic).
"""

from __future__ import annotations

import re
from collections.abc import Mapping

IMPORTS = re.compile(r"""\b(?:from|import\()\s*["']mongoose["']""")
REQUIRES = re.compile(r"""\brequire\(\s*["']mongoose["']\s*\)""")
_AS_THEY_ARE = frozenset({"system.profile", "system.indexes"})
_NO_PLURAL = frozenset("""advice energy excretion digestion cooperation health justice labour machinery equipment
    information pollution sewage paper money species series rain rice fish sheep moose deer news expertise status
    media""".split())
# The first ending that fits decides, so the order is part of the rule. The word is in small letters.
_ENDINGS = tuple((re.compile(pattern), plural) for pattern, plural in (
    (r"human\Z", "humans"),
    (r"(m|wom)an\Z", r"\1en"),
    (r"(pe)rson\Z", r"\1ople"),
    (r"(child)\Z", r"\1ren"),
    (r"^(ox)\Z", r"\1en"),
    (r"(ax|test)is\Z", r"\1es"),
    (r"(octop|cact|foc|fung|nucle)us\Z", r"\1i"),
    (r"(alias|status|virus)\Z", r"\1es"),
    (r"(bu)s\Z", r"\1ses"),
    (r"(buffal|tomat|potat)o\Z", r"\1oes"),
    (r"([ti])um\Z", r"\1a"),
    (r"sis\Z", "ses"),
    (r"(?:([^f])fe|([lr])f)\Z", r"\1\2ves"),
    (r"(hive)\Z", r"\1s"),
    (r"([^aeiouy]|qu)y\Z", r"\1ies"),
    (r"(x|ch|ss|sh)\Z", r"\1es"),
    (r"(matr|vert|ind)ix|ex\Z", r"\1ices"),
    (r"([m|l])ouse\Z", r"\1ice"),
    (r"(kn|w|l)ife\Z", r"\1ives"),
    (r"(quiz)\Z", r"\1zes"),
    (r"^goose\Z", "geese"),
    (r"s\Z", "s"),
    (r"([^a-z])\Z", r"\1"),
    (r"\Z", "s"),
))


def collection_of(model: str) -> str:
    """The collection of a model with this name, when neither `model` nor the schema names one."""
    if model in _AS_THEY_ARE:
        return model
    word = model.lower()
    if word in _NO_PLURAL:
        return word
    pattern, plural = next((p, r) for p, r in _ENDINGS if p.search(word))
    return pattern.sub(plural, word)


def loads_mongoose(files: Mapping[str, str]) -> bool:
    """A file loads Mongoose. With `require` it is not read, and that is said only when the reading runs."""
    return any(IMPORTS.search(source) or REQUIRES.search(source) for source in files.values())
