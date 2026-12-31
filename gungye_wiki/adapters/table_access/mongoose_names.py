"""Which files load Mongoose, and how it names the collection of a model whose code names none.

The endings and the words without a plural follow Mongoose 9.13.6, lib/helpers/pluralize.js and
toCollectionName of lib/utils.js (MIT License, Copyright (c) 2010-2013 LearnBoost,
Copyright (c) 2013-2021 Automattic).
"""

from __future__ import annotations

import re
from collections.abc import Mapping

from gungye_wiki.adapters.route_map.syntax import field, has_syntax_error, parse_loosely, text, walk
from gungye_wiki.adapters.route_map.ts_calls import _arguments, _string, grammar_of

CODE = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
IMPORT, REQUIRE = "import", "require"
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


def loaded_by(name: str, source: str) -> set[str]:
    """How a file loads Mongoose: IMPORT, REQUIRE, both, or not at all."""
    if "mongoose" not in source or not name.endswith(CODE):
        return set()
    found = set()
    for node in walk(parse_loosely(grammar_of(name), source.encode("utf-8"))):
        if node.type in ("import_statement", "export_statement", "import_require_clause"):
            given, how = [field(node, "source")], REQUIRE if node.type == "import_require_clause" else IMPORT
        elif node.type == "call_expression" and text(field(node, "function")) == "require":
            given, how = _arguments(node)[:1], REQUIRE
        else:
            continue
        found |= {how for one in given if one is not None and one.type == "string" and _string(one) == "mongoose"}
    return found


def loads_mongoose(files: Mapping[str, str]) -> bool:
    """A file loads Mongoose. With `require`, or with an error in the file, it is not read, and that is said only when the reading runs."""
    return any(loaded_by(name, source) or _is_damaged(name, source) for name, source in files.items())


def _is_damaged(name: str, source: str) -> bool:
    if "mongoose" not in source or not name.endswith(CODE):
        return False
    grammar = grammar_of(name)
    return has_syntax_error(grammar, parse_loosely(grammar, source.encode("utf-8")))
