"""Analyzer driven by a pack's regex rules, for non-Python files and custom definitions.

A regex cannot know what a name refers to, so no reference gets a target.
"""

from __future__ import annotations

import re

from gungye_wiki.domain.code_facts import FileFacts, RefFact, SymbolFact
from gungye_wiki.domain.extraction import _PY_KEYWORDS, _first_doc_line, _symbol_block_end
from gungye_wiki.domain.model import Source
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.pack_schema import ExtractorRule
from gungye_wiki.domain.path_pattern import path_matches
from gungye_wiki.ports.protocols import VersionControl

_NO_TARGET = "a regex rule cannot confirm a target"


def _definitions(lines: list[str], rules: list[ExtractorRule]) -> list[SymbolFact]:
    matched: list[tuple[int, int, str, str]] = []  # line, line_end, kind, name
    for rule in rules:
        if rule.kind != "symbol":
            continue
        pattern = re.compile(rule.pattern)
        for idx, line in enumerate(lines):
            if m := pattern.match(line):
                matched.append((idx + 1, _symbol_block_end(lines, idx), rule.node_type, m.group(1)))
    symbols: list[SymbolFact] = []
    enclosing: list[SymbolFact] = []
    for start, line_end, kind, name in sorted(matched):
        while enclosing and enclosing[-1].line_end < start:
            enclosing.pop()
        qualname = f"{enclosing[-1].qualname}.{name}" if enclosing else name
        symbol = SymbolFact(kind, qualname, start, line_end, _first_doc_line(lines, start - 1))
        symbols.append(symbol)
        enclosing.append(symbol)
    return symbols


def _references(lines: list[str], rules: list[ExtractorRule], symbols: list[SymbolFact]) -> list[RefFact]:
    found: list[RefFact] = []
    for idx, line in enumerate(lines):
        number, stripped = idx + 1, line.strip()
        if stripped.startswith("#"):
            continue
        inside = [s for s in symbols if s.line <= number <= s.line_end]
        owner = inside[-1] if inside else None
        for rule in rules:
            if not rule.rel or not rule.pattern:
                continue  # an empty pattern only names the relation
            if rule.kind == "import" and (m := re.match(rule.pattern, stripped)):
                if any(m.groups()):
                    found.append(
                        RefFact(rule.rel, owner.qualname if owner else "", None, number, number, _NO_TARGET)
                    )
            # A definition's own header line is not a call.
            elif rule.kind == "call" and owner is not None and number != owner.line:
                found.extend(
                    RefFact(rule.rel, owner.qualname, None, number, number, _NO_TARGET)
                    for m in re.finditer(rule.pattern, line)
                    if m.group(1) not in _PY_KEYWORDS
                )
    return found


class RegexRulesAnalyzer:
    name = "regex_rules"
    version = "1"

    def __init__(self, vcs: VersionControl, rules: tuple[ExtractorRule, ...]) -> None:
        self.vcs = vcs
        self.rules = tuple(r for r in rules if r.source_kind == "code")

    def analyze(self, src: Source, sha: str, files: list[str]) -> list[FileFacts]:
        return [self._facts(src, sha, path) for path in one_by_one(files, src.name)]

    def _facts(self, src: Source, sha: str, path: str) -> FileFacts:
        rules = [r for r in self.rules if any(path_matches(path, g) for g in r.globs)]
        try:
            lines = self.vcs.show(src, sha, path).replace("\r\n", "\n").split("\n")
            symbols = _definitions(lines, rules)
            refs = _references(lines, rules, symbols)
        except (OSError, ValueError, re.error) as exc:
            return FileFacts(path, error=f"{type(exc).__name__}: {exc}")
        first = lines[0].strip() if lines else ""
        doc = first.strip("\"' ") if first.startswith(('"""', "'''")) else ""
        return FileFacts(path, tuple(symbols), tuple(refs), doc=doc, line_count=len(lines))
