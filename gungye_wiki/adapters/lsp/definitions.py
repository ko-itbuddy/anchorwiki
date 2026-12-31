"""What the language servers say a file declares, held against what its parser found there.

A name, and the line where a definition begins, are made from the text of the declaration alone, so a piece has the same id on a
computer without a server. The server decides which definitions there are; where the two differ, the difference is told.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import replace

from gungye_wiki.adapters.call_graph.plain_code import without_comments
from gungye_wiki.adapters.route_map.ts_calls import script_of
from gungye_wiki.domain.chunking import Defined
from gungye_wiki.domain.qualified_name import last
from gungye_wiki.ports.lsp import LanguageServer, ServerFailed, Servers, Symbol

_LANGUAGES = {
    "java": "java", "php": "php", "ts": "typescript", "mts": "typescript", "cts": "typescript", "tsx": "typescript",
    "js": "typescript", "jsx": "typescript", "mjs": "typescript", "cjs": "typescript", "vue": "typescript",
}
_CLASSES = frozenset({5, 10, 11, 23})  # class, enum, interface, struct
_ROUTINES = frozenset({6, 9, 12})  # method, constructor, function
_SPACES = frozenset({3, 4})  # namespace, package: what stands inside is named without them
_MODULE = 2  # a namespace in TypeScript, a trait in PHP
_MOST_TOLD = 5  # differences named one by one for each source

Found = Mapping[str, tuple[Defined, ...] | None]


def _served(path: str, text: str) -> tuple[str, str]:
    """The file as its server takes it: of a .vue file the script, with every line where it was."""
    if not path.lower().endswith(".vue"):
        return path, text
    script, grammar = script_of(text)
    return path + (".ts" if grammar == "typescript" else ".tsx"), script


def _bare(name: str) -> str:
    return name.partition("(")[0].partition("<")[0].strip()


def _is_name(name: str) -> bool:
    """TypeScript calls what has no name `default` and `onMounted() callback`."""
    bare = _bare(name)
    return bare != "default" and bare.replace("$", "_").isidentifier() and (name == bare or name[-1] in ")>")


def _types(name: str) -> str:
    """`save(List<String>, int...)` as the parser names it: `save(List,int[])`."""
    kept, depth = [], 0
    for letter in name:
        depth += letter == "<"
        if not depth and not letter.isspace():
            kept.append(letter)
        depth -= letter == ">"
    return "".join(kept).replace("...", "[]")


def _all(symbols: tuple[Symbol, ...]) -> Iterator[Symbol]:
    for one in symbols:
        yield one
        yield from _all(one.children)


def _own(symbols: tuple[Symbol, ...], php: bool, around: tuple[str, ...] = ()) -> Iterator[tuple[str, Symbol]]:
    """(name, symbol) of the classes and functions that stand in no function and no value."""
    for one in symbols:
        is_class = one.kind in _CLASSES or php and one.kind == _MODULE
        if not is_class and one.kind in (*_SPACES, _MODULE):
            yield from _own(one.children, php, around)
        elif (is_class or one.kind in _ROUTINES) and _is_name(one.name):
            name = _types(one.name) if one.kind in _ROUTINES else _bare(one.name)
            yield ".".join((*around, name)), one
            if is_class:
                yield from _own(one.children, php, (*around, name))


def agreed(path: str, text: str, defined: tuple[Defined, ...], symbols: tuple[Symbol, ...]) -> tuple[tuple[Defined, ...], list[str], list[str]]:
    """(the definitions that count, those that only the parser found, those that only the server knows)."""
    known: dict[str, list[Symbol]] = {}
    for one in _all(symbols):
        known.setdefault(_bare(one.name), []).append(one)

    def confirmed(item: Defined) -> bool:
        return any(s.row < item.name_line <= s.end_row + 1 for s in known.get(last(item.name), ()))

    kept = [d if not d.piece or confirmed(d) else replace(d, piece=False) for d in defined]
    refused = [d.name for d, k in zip(defined, kept, strict=True) if d.piece and not k.piece]
    named = {d.name for d in defined}  # the same name once more is another way to call it
    more = [(name, s) for name, s in _own(symbols, path.endswith(".php"))
            if name not in named and not any(last(d.name) == _bare(s.name) and (s.row < d.name_line <= s.end_row + 1 or d.line <= s.row + 1 <= d.line_end)
                       for d in defined)]
    if more:  # `Closure` is a server's word for what has no name, and `@method` in a comment declares nothing here
        lines = without_comments(path, text).split("\n")
        more = [(name, s) for name, s in more if any(_bare(s.name) in line for line in lines[s.row:s.end_row + 1])]
    kept += [Defined(name, s.row + 1, s.end_row + 1, True, s.row + 1) for name, s in more]
    return tuple(kept), refused, [name for name, _ in more]


class ServerDefinitions:
    """Asks the server of each language once for a source, about all files at once."""

    def __init__(self, servers: Servers) -> None:
        self._servers = servers

    def check(self, source: str, files: Mapping[str, str], found: Found) -> tuple[dict[str, tuple[Defined, ...] | None], list[str]]:
        """`found` as the servers confirm it, and what a person should know. A file that its parser could not read stays unread."""
        result, told = dict(found), []
        differ: list[str] = []
        by_language: dict[str, dict[str, str]] = {}  # language -> name for the server -> path
        for path in files:
            if found.get(path) is not None and (language := _LANGUAGES.get(path.rpartition(".")[2].lower())):
                by_language.setdefault(language, {})[_served(path, files[path])[0]] = path
        for language, paths in by_language.items():
            asked = len(self._servers.uses())
            texts = {name: _served(path, files[path])[1] for name, path in paths.items()}
            # Asked a second time it leaves out the files that kept the server from answering.
            server = self._servers.open(source, language, texts, routes=False) or self._servers.open(source, language, texts, routes=False)
            left_out = self._servers.left_out(source)
            unnamed: list[str] = []
            if server is not None:
                try:
                    self._ask(server, {n: p for n, p in paths.items() if n not in left_out}, texts, result, differ, unnamed)
                except ServerFailed:
                    pass  # its account says so; the files that are left stay as the parser read them
                finally:
                    self._servers.done(server)
            told += [f"{source}: the {u.server} language server is {u.state} ({u.reason}); its files were read by the parser alone"
                     for u in self._servers.uses()[asked:] if u.state != "used"]
            told += [f"{source}: {paths.get(n, n)} was read by the parser alone: {why}" for n, why in left_out.items() if n in paths]
            if unnamed:
                told.append(f"{source}: the {language} language server names nothing in {len(unnamed)} file(s) that declare something; "
                            f"read by the parser alone: {', '.join(unnamed[:_MOST_TOLD])}{', ...' if len(unnamed) > _MOST_TOLD else ''}")
        told += differ[:_MOST_TOLD]
        if len(differ) > _MOST_TOLD:
            told.append(f"{source}: {len(differ) - _MOST_TOLD} more file(s) in which the language server and the parser differ")
        return result, told

    def _ask(self, server: LanguageServer, paths: Mapping[str, str], texts: Mapping[str, str],
             result: dict[str, tuple[Defined, ...] | None], differ: list[str], unnamed: list[str]) -> None:
        for name, path in paths.items():
            defined, symbols = result[path] or (), server.symbols(name)
            if not symbols and any(d.piece for d in defined):  # it is not ready, or leaves the file out for its size
                unnamed.append(path)
                continue
            result[path], refused, more = agreed(name, texts[name], defined, symbols)
            if refused or more:
                words = [f"only the parser finds {', '.join(refused)}"] if refused else []
                words += [f"only the language server knows {', '.join(more)}"] if more else []
                differ.append(f"{path}: {'; '.join(words)}. The language server counts")
