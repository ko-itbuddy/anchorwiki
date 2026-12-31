"""Deterministic descriptions and responsibilities derived from code definitions."""

from __future__ import annotations

import ast
from collections.abc import Callable, Iterable, Mapping, Set
from dataclasses import dataclass

from gungye_wiki.domain.code_facts import SymbolFact
from gungye_wiki.domain.qualified_name import last
from gungye_wiki.domain.signatures import shown

_WORDS = {
    "auth": "인증", "authenticate": "인증", "authorize": "권한 확인", "cache": "캐시",
    "cart": "장바구니", "check": "확인", "create": "생성", "delete": "삭제",
    "email": "이메일", "fetch": "가져오기", "find": "찾기", "get": "조회",
    "load": "불러오기", "order": "주문", "parse": "해석", "payment": "결제",
    "read": "읽기", "save": "저장", "send": "전송", "user": "사용자",
    "validate": "검증", "write": "쓰기", "update": "갱신", "search": "검색",
    "publish": "발행", "queue": "대기열", "report": "보고서", "invoice": "청구서",
}
_VERBS = frozenset({
    "authenticate", "authorize", "check", "create", "delete", "fetch", "find", "get",
    "load", "parse", "read", "save", "send", "validate", "write", "update", "search", "publish",
})


def terms(name: str) -> tuple[str, ...]:
    parts: list[str] = []
    word = ""
    for i, char in enumerate(name):
        boundary = char.isupper() and word and (
            not word[-1].isupper() or name[i + 1:i + 2].islower()
        )
        if not char.isalnum() or boundary:
            if word:
                parts.append(word.lower())
            word = ""
        if char.isalnum():
            word += char
    if word:
        parts.append(word.lower())
    return tuple(dict.fromkeys(parts))


def korean(word: str) -> str:
    return _WORDS.get(word, word)


def fallback(symbol: SymbolFact) -> str:
    words = terms(last(symbol.qualname))
    action = words[0] if words and words[0] in _VERBS else ""
    subject = " ".join(map(korean, words[1:] if action else words))
    kind = "클래스" if symbol.kind == "class" else "함수"
    description = " ".join(filter(None, (subject, korean(action))))
    signature = shown("", symbol.signature)
    return f"{description or symbol.qualname} 담당 {kind}" + (f" {signature}" if signature else "")


@dataclass(frozen=True)
class Job:
    path: str
    symbol: SymbolFact
    summary_ko: str
    terms_en: tuple[str, ...]
    topics: tuple[str, ...]


def recompute(
    files: Mapping[str, Iterable[SymbolFact]], changed_paths: Set[str], previous: Mapping[str, tuple[Job, ...]],
) -> dict[str, tuple[Job, ...]]:
    result = {path: jobs for path, jobs in previous.items() if path not in changed_paths}
    for path in sorted(changed_paths & files.keys()):
        jobs = []
        for symbol in files[path]:
            if symbol.kind not in {"class", "function"} or symbol.bodyless:
                continue
            words = terms(symbol.qualname)
            topics = tuple(word for word in words if word not in _VERBS and len(word) > 1)
            first_doc = next(iter(symbol.doc.splitlines()), "")
            summary = fallback(symbol)
            if first_doc:
                summary = f"{summary} · {first_doc.strip()}"
            jobs.append(Job(path, symbol, summary, words, (topics or words)[:3]))
        result[path] = tuple(jobs)
    return result


def _base_names(path: str, tree: ast.Module, modules: Mapping[str, str]) -> dict[str, tuple[tuple[str, str], ...]]:
    package = path.removesuffix(".py").replace("/", ".").split(".")[:-1]
    names: dict[str, tuple[str, str]] = {}
    aliases: dict[str, str] = {}
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            names[node.name] = (path, node.name)
        elif isinstance(node, ast.Import):
            for name in node.names:
                root = name.name.split(".")[0]
                aliases[name.asname or root] = name.name if name.asname else root
        elif isinstance(node, ast.ImportFrom) and node.level <= len(package):
            prefix = package[:len(package) - node.level + 1] if node.level else []
            imported = ".".join([*prefix, *([node.module] if node.module else [])])
            for name in node.names:
                names[name.asname or name.name] = (modules.get(imported, imported), name.name)
    bases = {}
    for node in tree.body:
        if not isinstance(node, ast.ClassDef):
            continue
        resolved = []
        for expr in node.bases:
            base = expr.value if isinstance(expr, ast.Subscript) else expr
            if isinstance(base, ast.Name) and base.id in names:
                resolved.append(names[base.id])
            elif isinstance(base, ast.Attribute):
                root, dot, rest = ast.unparse(base.value).partition(".")
                if root in aliases:
                    imported = aliases[root] + (dot + rest if dot else "")
                    resolved.append((modules.get(imported, imported), base.attr))
        bases[node.name] = tuple(resolved)
    return bases


def python_inheritance(
    files: Mapping[str, str], *, available: Iterable[str] = (), read: Callable[[str], str] | None = None,
) -> tuple[dict[tuple[str, str], tuple[tuple[str, str], ...]], set[tuple[str, str]]]:
    """Resolve direct bases, opening additional files only for imports named by those bases."""
    modules = {path.removesuffix(".py").removesuffix("/__init__").replace("/", "."): path
               for path in (*files, *available) if path.endswith(".py")}
    bases: dict[tuple[str, str], tuple[tuple[str, str], ...]] = {}

    def parse(path: str, content: str) -> None:
        if not path.endswith(".py"):
            return
        try:
            tree = ast.parse(content)
        except (SyntaxError, ValueError, RecursionError):
            return
        bases.update(((path, name), targets) for name, targets in _base_names(path, tree, modules).items())

    for path, content in files.items():
        parse(path, content)
    if read is not None:
        local = set(modules.values())
        for path in sorted({p for targets in bases.values() for p, _ in targets} & local - files.keys()):
            parse(path, read(path))
    protocols = {key for key, targets in bases.items()
                 if ("typing", "Protocol") in targets or ("typing_extensions", "Protocol") in targets}
    return {key: tuple(t for t in targets if t != key and t in bases) for key, targets in bases.items()}, protocols
