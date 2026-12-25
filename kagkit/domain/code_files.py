"""Which files of a repository hold code of the program itself, and which of them no reader understands."""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable

SKIPPED_FOLDERS = frozenset(
    ".git .idea .gradle .next .nuxt node_modules vendor target build dist out coverage "
    "__pycache__ .venv".split()
)
_TEST = re.compile(r"(^|/)(__tests__|__mocks__|src/test|tests?)/|\.(test|spec)\.[cm]?[jt]sx?$")
# Not here: build files (`.kts`, `.gradle`), shell scripts, and SQL, which has a reader of its own.
_NO_READER = {
    "kt": "Kotlin", "go": "Go", "cs": "C#", "cshtml": "C#", "razor": "C#", "vb": "Visual Basic", "fs": "F#", "rb": "Ruby", "erb": "Ruby",
    "rs": "Rust", "scala": "Scala", "groovy": "Groovy", "clj": "Clojure", "swift": "Swift", "m": "Objective-C", "mm": "Objective-C",
    "dart": "Dart", "c": "C", "h": "C", "cc": "C++", "cpp": "C++", "cxx": "C++", "hpp": "C++", "ex": "Elixir", "exs": "Elixir",
    "erl": "Erlang", "pl": "Perl", "pm": "Perl", "lua": "Lua", "jl": "Julia", "r": "R", "jsp": "JSP", "svelte": "Svelte",
}

# Files a reader wanted and could not have; other skipped files are left out on purpose.
NOT_READ = frozenset({"not_utf8", "too_large", "unreadable_file", "sensitive_name", "generated_file"})
_READ = frozenset("py java php vue ts tsx mts cts js jsx mjs cjs".split())


def is_sensitive(name: str) -> bool:
    """A file whose name says that it keeps what nobody else may see; it is not opened."""
    return any(word in name.lower() for word in ("sec" + "ret", "creden" + "tial"))


def is_test(path: str) -> bool:
    return bool(_TEST.search(path))


def language_without_reader(path: str) -> str:
    """The language of a code file that the map cannot read; "" for a file that it reads, a test, and what is no code."""
    *folders, name = path.split("/")
    if SKIPPED_FOLDERS.intersection(folders) or is_test(path) or "." not in name:
        return ""
    return _NO_READER.get(name.rsplit(".", 1)[-1].lower(), "")


def without_reader(paths: Iterable[str]) -> dict[str, str]:
    """path -> language, of the code files that the map cannot read."""
    return {path: language for path in sorted(paths) if (language := language_without_reader(path))}


def map_reads(path: str) -> bool:
    """Whether a reader of the map takes this file."""
    *folders, name = path.split("/")
    if SKIPPED_FOLDERS.intersection(folders) or is_test(path) or is_sensitive(name):
        return False
    return name.rpartition(".")[2].lower() in _READ


def first_code(paths: Iterable[str]) -> str:
    """The first file that is program code, in whatever folder and whether or not a reader understands it; "" when none is."""
    return next((path for path in sorted(paths) if path.rsplit("/", 1)[-1].rpartition(".")[2].lower() in _READ | _NO_READER.keys()), "")


def counted(languages: Iterable[str]) -> str:
    """`Kotlin 2, Go 1`"""
    return ", ".join(f"{language} {n}" for language, n in Counter(languages).most_common())
