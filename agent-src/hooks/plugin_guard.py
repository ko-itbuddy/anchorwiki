"""The guard that the plugin brings into every session, whatever folder it is in: `guard.py --plugin`.

It refuses
1. writes by hand to the dumps and the store of a knowledge base, wherever that lies, to the days of a work log, and
   to the user's own lists;
2. answers that only a person gives: what a knowledge base may read, a verdict in a person's name, that anyone
   may read a knowledge base, a push without the check that this program put in, and to make a work log or confirm its lines;
3. reading files of keys and passwords (`REFUSE_KEY_FILES`, the one switch for it).

Most sessions have nothing to do with a knowledge base. So a call is refused for the file or the program that it
really names, found from the folder it runs in, and never for a word in a text. What cannot be told is allowed:
a path in a variable that nobody set, what a program text does (`python -c`), names that come through a pipe.
Whatever fails in here allows the call too. The exit code is always 0; the decision stands in the JSON, which all
four programs read. Runs with any Python from 3.8 on, so that no uv is needed.
"""

from __future__ import annotations

import glob
import json
import os
import re
import sys
import time
from collections.abc import Iterator
from itertools import islice, product
from pathlib import Path
from typing import Any

REFUSE_KEY_FILES = True  # the owner has not decided yet whether the plugin does this in folders that are not ours

_WRITE_TOOLS = frozenset({"Write", "Edit", "MultiEdit", "NotebookEdit", "write_file", "edit_file", "write_to_file", "replace_file_content", "multi_replace_file_content", "replace", "apply_patch"})
_READ_TOOLS = frozenset({"Read", "Grep", "read_file", "view_file", "grep_search", "read_many_files", "NotebookRead"})
_SHELL_TOOLS = frozenset({"Bash", "Monitor", "run_command", "shell", "exec_command", "run_shell_command", "local_shell"})
_PATH_KEYS = ("file_path", "path", "Path", "TargetFile", "AbsolutePath", "absolute_path", "notebook_path", "SearchPath", "dir_path", "paths")
_LISTS = frozenset({"knowledge-bases.toml", "trusted-folders.txt", "search-folders.txt", "defaults.toml", "push-check.txt", "work-log.toml"})
_SHIM = "anchorwiki shim"
_PUSH_CHECK = "AnchorWiki push check"
_SAME_NAME = os.name == "nt" or sys.platform == "darwin"  # `DUMPS/` is `dumps/` there

_BY_HAND = "{} belongs to the knowledge base {}. Its rows are written by the commands only (anc record, review, promote, delete, build), never by hand"
_LIST = "{} holds what the user of this computer has chosen; it is changed with a command (anc peers, anc default; anc log init by the user alone), never by hand"
_TRUST = "what a knowledge base may read on this computer is accepted by a person: ask the user to run this command in their own terminal window"
_PERSON = "--by-person records a person's verdict: ask the user to run this command in their own terminal window"
_PUBLIC = "only a person declares a knowledge base public, because it cannot be taken back: ask the user to run the command in their own terminal window"
_PUSH = "this would leave out the check that keeps a knowledge base out of a public repository; only a person decides that. Show the user what the check said"
_LOG_BY_HAND = (
    "{} is a day of the user's work log; an AI does not change it by hand, because nobody could tell its lines from the user's own. "
    "Add a line with: anc log add TYPE '[project] text' (uv run scripts/log.py add in a clone). A line that is wrong is for the user to change")
_LOG_PERSON = "a work log is made, confirmed and left to run by itself by a person only: ask the user to run this command in their own terminal window"
_KEYS = "{} is a file of keys or passwords; it is not read by an AI. Ask the user for the one thing you need to know from it"


# --- Which file is meant ---------------------------------------------------------------------


def _same(one: str, other: str) -> bool:
    return one.lower() == other.lower() if _SAME_NAME else one == other


def _is_ours(folder: Path) -> bool:
    """A kb.toml of this program: others may have a file of that name."""
    try:
        with open(folder / "kb.toml", encoding="utf-8", errors="replace") as file:
            return bool(re.search(r"^[ \t]*pack[ \t]*=", file.read(20_000), re.MULTILINE))
    except OSError:
        return False


def _is_work_log(folder: Path) -> bool:
    """A knowledge base with the pack work-log, however the way to the pack is written."""
    return _is_ours(folder) and bool(re.search(r"""^[ \t]*pack[ \t]*=[ \t]*["'](?:[^"'\n]*[/\\])?work-log/?["']""", _text(folder / "kb.toml"), re.MULTILINE))


_DAY = re.compile(r"\d{4}-\d{2}-\d{2}\.md", re.IGNORECASE)


def _is_day(folder: Path, name: str) -> bool:
    """A day, there already or not, or a pattern like `*.md` that takes one in."""
    if re.search(r"[*?\[]", name):
        return any(_DAY.fullmatch(os.path.basename(one)) for one in glob.iglob(os.path.join(glob.escape(str(folder)), name)))
    return bool(_DAY.fullmatch(name))


def _both_ways(path: str, cwd: str) -> list[Path]:
    """The file as it is written, and what it leads to through links."""
    named = Path(os.path.abspath(os.path.join(cwd, os.path.expanduser(path))))
    return list(dict.fromkeys((named, Path(os.path.realpath(named)))))


def _settings_dir() -> Path:
    base = os.environ.get("KAG_CONFIG_DIR")
    return Path(base) if base else Path.home() / ".config" / "anchorwiki"


def _by_hand(path: str, cwd: str, whole: bool = False) -> str | None:
    """Why this file is not changed by hand. `whole`: a folder goes with all that is in it."""
    for place in _both_ways(path, cwd):
        for folder in place.parents:
            rest = place.relative_to(folder).parts
            guarded = _same(rest[0], "dumps") or rest[0].lower().startswith("kb.db") or (
                _same(rest[0], ".state") and (len(rest) == 1 and whole or _same(rest[-1], "jsonstore.json") and len(rest) == 2))
            if guarded and _is_ours(folder):
                return _BY_HAND.format(place, folder)
            if _same(rest[0], "log") and (len(rest) == 1 and whole or len(rest) == 2 and _is_day(place.parent, rest[1])) and _is_work_log(folder):
                return _LOG_BY_HAND.format(place)
        if whole and _is_ours(place):
            return _BY_HAND.format(place, place) + "; to take a whole knowledge base away, let the user do it"
        for own in _both_ways(str(_settings_dir()), cwd):
            if place.parent == own and place.name.lower() in _LISTS or whole and place == own:
                return _LIST.format(place)
    return None


_KEY_FILE = re.compile(
    r"\.env(?:\..+)?|.+\.(?:pem|key|p12|pfx|jks|keystore)|id_(?:rsa|dsa|ecdsa|ed25519)|[._]netrc|\.npmrc|\.pypirc|\.pgpass|\.git-credentials", re.IGNORECASE)
_CALLED_SO = re.compile(r"secret|credential", re.IGNORECASE)
_OF_DATA = frozenset({"", ".json", ".yml", ".yaml", ".toml", ".ini", ".env", ".txt", ".conf", ".cfg", ".properties", ".csv", ".xml"})  # `credentials.py` is code
_NO_KEY_FILE = re.compile(r"\.env\.(?:example|sample|template|dist)", re.IGNORECASE)


def _holds_keys(name: str) -> bool:
    if _NO_KEY_FILE.fullmatch(name):
        return False
    return bool(_KEY_FILE.fullmatch(name) or _CALLED_SO.search(name) and os.path.splitext(name)[1].lower() in _OF_DATA)


def _keys(path: str, cwd: str) -> str | None:
    """The one place that says whether a file of keys and passwords may be read. Only a file that is there is opened."""
    if REFUSE_KEY_FILES:
        for place in _both_ways(path, cwd):
            if _holds_keys(place.name) and place.is_file():
                return _KEYS.format(place)
    return None


def _repository(cwd: str) -> Path | None:
    """The folder with the hooks of the repository around `cwd`, read without git."""
    for top in (Path(cwd), *Path(cwd).parents):
        entry = top / ".git"
        if entry.is_dir():
            return entry
        if entry.is_file():
            named = (top / _text(entry).partition("gitdir:")[2].strip()).resolve()
            return (named / (_text(named / "commondir").strip() or ".")).resolve()
    return None


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")[:100_000]
    except OSError:
        return ""


def _is_push_hook(path: str, cwd: str) -> bool:
    place = _both_ways(path, cwd)[0]
    return place.name in ("pre-push", "anchorwiki-pre-push") and _PUSH_CHECK in _text(place)


def _push_is_checked(cwd: str) -> bool:
    folder = _repository(cwd)
    return folder is not None and any(_PUSH_CHECK in _text(folder / name) for name in ("hooks/pre-push", "anchorwiki-pre-push"))


# --- What a shell text runs ------------------------------------------------------------------

_LITERAL = "\x01"  # a `$` that the shell does not look into
_DEEPEST = 5


class _Unclear(Exception):
    """Not read: the call is allowed."""


class _Command:
    def __init__(self) -> None:
        self.words: list[str] = []
        self.writes: list[str] = []
        self.reads: list[str] = []
        self.given = ""  # a here-document


def _end_of(text: str, start: int) -> int:
    """The place of the `)` that ends what began before `start`."""
    depth, quote, i = 1, "", start
    while i < len(text):
        c = text[i]
        if c == "\\" and quote != "'":
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        else:
            depth += (c == "(") - (c == ")")
            if not depth:
                return i
        i += 1
    return len(text)


def _commands(text: str, depth: int = 0) -> Iterator[_Command]:
    """Each command of a shell text in order. Quoted text stays one word; what runs inside of `$(...)` comes first."""
    if depth > _DEEPEST:
        raise _Unclear
    now, word, into = _Command(), None, "words"  # type: _Command, str | None, str
    waiting: list[tuple[_Command, str]] = []  # here-documents that begin on the next line
    done: list[_Command] = []
    i, size = 0, len(text)

    def close() -> None:
        nonlocal word, into
        if word is not None:
            getattr(now, into).append(word)
            word, into = None, "words"

    while i <= size:
        c = text[i] if i < size else "\n"
        if c == "\\" and i + 1 < size:
            if text[i + 1] != "\n":
                word = (word or "") + (text[i + 1] if text[i + 1] != "$" else _LITERAL)
            i += 2
        elif c == "'":
            end = text.find("'", i + 1)
            end = size if end < 0 else end
            word, i = (word or "") + text[i + 1 : end].replace("$", _LITERAL), end + 1
        elif c == '"':
            word, i = word or "", i + 1
            while i < size and text[i] != '"':
                if text[i] == "\\" and i + 1 < size:
                    after = text[i + 1]
                    word += {"$": _LITERAL, "\n": ""}.get(after, after if after in '"\\`' else "\\" + after)
                    i += 2
                elif text.startswith("$(", i) or text[i] == "`":
                    begin = i + (2 if text[i] == "$" else 1)
                    end = _end_of(text, begin) if text[i] == "$" else text.find("`", begin) % (size + 1)
                    yield from _commands(text[begin:end], depth + 1)
                    word, i = word + f"$({text[begin:end]})", end + 1
                else:
                    word, i = word + text[i], i + 1
            i += 1
        elif c == "`" or text.startswith(("$(", "<(", ">("), i):
            begin = i + (1 if c == "`" else 2)
            end = text.find("`", begin) % (size + 1) if c == "`" else _end_of(text, begin)
            yield from _commands(text[begin:end], depth + 1)
            word, i = (word or "") + f"$({text[begin:end]})", end + 1
        elif c == "<" and (here := re.compile(r"<<-?[ \t]*(['\"]?)([\w.-]+)\1").match(text, i)):
            close()
            waiting.append((now, here[2]))
            i = here.end()
        elif c == "#" and word is None:
            end = text.find("\n", i)
            i = size if end < 0 else end
        elif c in "<>" or c == "&" and text.startswith("&>", i):
            if word is not None and word.isdigit():
                word = None  # `2>`
            close()
            sign = re.compile(r"&?>>?\|?|<<<|<>?").match(text, i)[0]  # type: ignore[index]
            i += len(sign)
            if same := re.compile(r"&[\d-]").match(text, i):
                i = same.end()  # `2>&1`
            else:
                i += text.startswith("&", i)
                into = "words" if sign == "<<<" else "writes" if ">" in sign else "reads"
        elif c in " \t\r":
            close()
            i += 1
        elif c in ";|&()\n":
            close()
            if now.words or now.writes or now.reads:
                done.append(now)
                now = _Command()
            i += 1
            if c == "\n":
                for owner, name in waiting:
                    closed = re.compile(rf"^[ \t]*{re.escape(name)}[ \t]*$", re.MULTILINE).search(text, i)
                    owner.given = text[i : closed.start() if closed else size]
                    i = min(closed.end() + 1, size) if closed else size
                waiting = []
                if i >= size:
                    i = size + 1
            if not waiting:
                yield from done
                done = []
        else:
            word, i = (word or "") + c, i + 1
    yield from done


_VARIABLE = re.compile(r"\$(?:(\w+)|\{(\w+)(?::?-([^{}$]*))?\}|\((pwd|git rev-parse --show-toplevel|date [\"']?\+[\"']?(?:%F|%Y-%m-%d)[\"']?)\))")
_KEYWORDS = frozenset({"do", "then", "else", "elif", "if", "while", "until", "!", "{", "time", "command", "exec", "builtin", "nohup", "spawn", "unbuffer", "sudo", "env", "nice", "timeout", "stdbuf"})
_WITH_VALUE = {"sudo": {"-u", "-g", "-C", "-D"}, "env": {"-u", "-C", "-S"}, "nice": {"-n"}, "timeout": {"-k", "-s"}, "stdbuf": set()}
_UV_VALUES = frozenset({
    "--project", "--directory", "--python", "-p", "--extra", "--group", "--with", "--with-editable", "--with-requirements", "--env-file", "--index", "--index-url",
    "--default-index", "--cache-dir", "--config-file", "--package", "--color", "--no-group", "--only-group", "--no-extra", "--find-links", "-f"})
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
_GONE = frozenset({"rm", "unlink", "shred", "rmdir", "trash"})
_CHANGED = frozenset({"truncate", "touch", "tee"})
_COPIED = frozenset({"cp", "mv", "install", "ln", "rsync", "ditto"})
# program -> how many words before the files (a pattern, a script)
_READERS = {**dict.fromkeys(("cat", "head", "tail", "less", "more", "bat", "nl", "tac", "strings", "xxd", "hexdump", "od", "base64", "source", ".", "diff", "cut", "sort", "uniq"), 0),
            **dict.fromkeys(("grep", "egrep", "fgrep", "rg", "sed", "awk", "gawk", "jq", "yq"), 1)}
# options that take the next word; for a reader that is not named here those of grep
_VALUES = {
    **dict.fromkeys(("head", "tail"), "-[nc]"), **dict.fromkeys(("sed", "jq", "yq"), "-[ef]"), **dict.fromkeys(("awk", "gawk"), "-[Fvf]"), "cut": "-[dfc]", "sort": "-[kto]",
    **dict.fromkeys(("cat", "less", "more", "bat", "nl", "tac", "base64", "source", ".", "diff", "uniq", "xxd", "strings"), "-$"),
}


class _Shell:
    """Follows a shell text as far as it can be told: the folder it is in, and variables that it sets."""

    def __init__(self, cwd: str) -> None:
        self.cwd, self.known = cwd, {}  # type: str, dict[str, list[str]]

    def _values(self, found: re.Match[str]) -> list[str]:
        name = found[1] or found[2]
        if not name and found[4].startswith("date"):
            return [time.strftime("%Y-%m-%d")]  # the file of today
        if not name:
            top = _repository(self.cwd) if "git" in found[4] else None
            return [self.cwd if "git" not in found[4] else str(top.parent) if top and top.name == ".git" else ""]
        if name in self.known:
            return self.known[name]
        if name in os.environ:
            return [os.environ[name]]
        if found[3] is not None:
            return [found[3]]
        raise _Unclear

    def spelled(self, word: str) -> list[str]:
        """What a word stands for; nothing when that cannot be told."""
        try:
            parts, at = [], 0  # type: list[list[str]], int
            for found in _VARIABLE.finditer(word):
                parts += [[word[at : found.start()]], self._values(found)]
                at = found.end()
            parts.append([word[at:]])
        except _Unclear:
            return []
        all_of = ["".join(chosen) for chosen in islice(product(*parts), 50)]
        return [one.replace(_LITERAL, "$") for one in all_of if "$" not in one]

    def files(self, words: list[str]) -> list[str]:
        found = []
        for word in words:
            for one in self.spelled(word):
                folder = os.path.dirname(one)
                if re.search(r"[*?\[]", folder):
                    found += islice(glob.iglob(os.path.join(glob.escape(self.cwd), os.path.expanduser(one))), 50)
                else:
                    found += [f"{folder or '.'}/{name}" for name in re.findall(r"[^{},]+", os.path.basename(one))] if re.search(r"\{.*,.*\}", os.path.basename(one)) else [one]
        return found

    def judge(self, text: str, depth: int = 0) -> str | None:
        try:
            return next((why for command in _commands(text, depth) if (why := self._judge(command, text, depth))), None)
        except _Unclear:
            return None

    def _judge(self, command: _Command, text: str, depth: int) -> str | None:
        words = self._program(command.words)
        name = _name(words[0]) if words else ""
        rest = words[1:]
        plain = [word for word in rest if not word.startswith("-")]
        changed, gone = list(command.writes), []  # type: list[str], list[str]
        if name == "for" and len(words) > 3 and words[2] == "in":
            self.known[words[1]] = [f for w in words[3:] for f in ([w] if re.search(r"[*?\[]", w) else self.spelled(w))][:50]
        elif name in ("cd", "pushd"):
            self.cwd = os.path.abspath(os.path.join(self.cwd, os.path.expanduser(next(iter(self.spelled(plain[0])), ".")))) if plain else str(Path.home())
        elif name in _GONE:
            gone += plain
        elif name in _CHANGED:
            changed += plain
        elif name in _COPIED:
            changed += self._copied(rest, plain)
            gone += plain[:-1] if name == "mv" and "-t" not in rest else plain if name == "mv" else []
        elif name == "dd":
            changed += [word[3:] for word in rest if word.startswith("of=")]
        elif name in ("sed", "perl", "gsed", "ruby") and any(re.match(r"-[a-zA-Z]*i|--in-place", word) for word in rest):
            changed += plain
        elif name == "find" and ("-delete" in rest or any(_name(after) in _GONE for word, after in zip(rest, rest[1:]) if word in ("-exec", "-execdir"))):
            return self._found(rest)
        elif name == "sqlite3" and any(re.search(r"(?:^|;)\s*(?:insert|update|delete|drop|create|alter|replace|vacuum)\b", word, re.IGNORECASE) for word in [*plain[1:], command.given]):
            changed += plain[:1]
        elif name == "apply_patch":
            return _patched("\n".join([command.given, *rest]), self.cwd)
        elif name in _SHELLS:
            return self._shell(rest, command.given, depth)
        elif name == "script":
            return self._in_a_terminal(rest, text, depth)
        elif name == "expect":
            told = next((after for word, after in zip(rest, rest[1:]) if word == "-c"), command.given)
            return _Shell(self.cwd).judge(told.replace(_LITERAL, "$"), depth + 1)
        elif name == "eval":
            return self.judge(" ".join(rest).replace(_LITERAL, "$"), depth + 1)
        elif name == "git":
            return self._git(rest)
        elif said := self._ours(words):
            if why := _answers(*said):
                return why
        for path in self.files(gone):
            if not name == "mv" or not _is_ours(_both_ways(path, self.cwd)[0]):  # a KB that is moved is whole
                if why := _by_hand(path, self.cwd, whole=True):
                    return why
        for path in self.files([*changed, *gone]):
            if why := _by_hand(path, self.cwd):
                return why
            if _is_push_hook(path, self.cwd):
                return _PUSH
            place = _both_ways(path, self.cwd)[-1]
            if place.name == "kb.toml" and _is_ours(place.parent) and not _declares(_text(place)) and _SAYS_PUBLIC.search(text):
                return _PUBLIC
        opened = [*command.reads, *(self._read(name, rest) if name in _READERS else plain[:-1] if name in ("cp", "mv") else [])]
        return next((why for path in self.files(opened) if (why := _keys(path, self.cwd))), None)

    def _program(self, words: list[str]) -> list[str]:
        """The words from the program on: without what is set for it and what only starts it."""
        words = list(words)
        while words:
            if found := re.match(r"(\w+)=(.*)", words[0], re.DOTALL):
                if len(words) == 1:
                    self.known[found[1]] = self.spelled(found[2])
                words = words[1:]
            elif words[0] in ("export", "local", "declare", "readonly") and len(words) > 1:
                words = words[1:]
            elif words[0] in _KEYWORDS:
                values = _WITH_VALUE.get(words[0])
                limit = words[0] == "timeout"
                words = words[1:]
                while values is not None and words and words[0].startswith("-"):
                    words = words[2 if words[0] in values else 1 :]
                words = words[1:] if limit else words
            else:
                break
        return words

    @staticmethod
    def _copied(rest: list[str], plain: list[str]) -> list[str]:
        """Where a copy goes: the last word, or the name of each file in that folder."""
        target = next((after for word, after in zip(rest, rest[1:]) if word == "-t"), "") or next(
            (word.partition("=")[2] for word in rest if word.startswith("--target-directory=")), "")
        sources = [word for word in plain if word != target] if target else plain[:-1]
        if not target:
            target = plain[-1] if len(plain) > 1 else ""
        return [target, *(f"{target}/{os.path.basename(source.rstrip('/'))}" for source in sources)] if target else []

    def _found(self, rest: list[str]) -> str | None:
        """`find ... -delete`: only when the search begins in a knowledge base and is not turned to other files."""
        begin = [word for word in rest[: next((i for i, word in enumerate(rest) if word.startswith("-")), len(rest))]]
        for path in self.files(begin or ["."]):
            if why := _by_hand(path, self.cwd):
                return why
        return None

    def _shell(self, rest: list[str], given: str, depth: int) -> str | None:
        for flag, text in zip(rest, rest[1:]):
            if re.fullmatch(r"-\w*c", flag):
                return _Shell(self.cwd).judge(text.replace(_LITERAL, "$"), depth + 1)
        files = rest[next((i for i, word in enumerate(rest) if not word.startswith("-")), len(rest)) :]
        if files:  # `sh <folder>/scripts/anc ...`
            said = self._ours(files)
            return _answers(*said) if said else None
        return _Shell(self.cwd).judge(given, depth + 1) if given else None

    def _in_a_terminal(self, rest: list[str], text: str, depth: int) -> str | None:
        """`script -q /dev/null anc ...` (macOS) and `script -qc 'anc ...'` (Linux) stand in for the person's terminal."""
        for flag, told in zip(rest, rest[1:]):
            if re.fullmatch(r"-\w*c|--command", flag):
                return _Shell(self.cwd).judge(told.replace(_LITERAL, "$"), depth + 1)
        while rest and rest[0].startswith("-"):
            rest = rest[2 if rest[0] in ("-t", "-F") else 1 :]
        started = _Command()
        started.words = rest[1:]  # the first word is the file with the record
        return self._judge(started, text, depth) if started.words else None

    def _git(self, rest: list[str]) -> str | None:
        """`git push` without its hook, and another folder for hooks: only where the check of this program is in place."""
        folder, no_hooks = self.cwd, False
        while rest and rest[0].startswith("-"):
            two = rest[0] in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env")
            if rest[0] == "-C" and len(rest) > 1:
                folder = os.path.join(folder, next(iter(self.spelled(rest[1])), "."))
            no_hooks |= "core.hookspath" in " ".join(rest[: 2 if two else 1]).lower()
            rest = rest[2 if two else 1 :]
        if rest[:1] == ["config"]:
            key = next((i for i, word in enumerate(rest) if word.lower() == "core.hookspath"), len(rest))
            leaves = any(not word.startswith("-") for word in rest[key + 1 :]) and not {"--get", "get", "--unset", "unset"} & set(rest[:key])
        else:
            leaves = rest[:1] == ["push"] and (no_hooks or any(word.startswith("--no-veri") for word in rest))
        return _PUSH if leaves and _push_is_checked(os.path.abspath(folder)) else None

    def _read(self, name: str, rest: list[str]) -> list[str]:
        """The files that a reader opens; its pattern or script is no file."""
        plain, before = [], ""
        script = any(re.match(r"-[a-zA-Z]*[ef]$|--(?:regexp|file|expression)", word) for word in rest)
        valued = _VALUES.get(name, "-[ABCefgmt]")
        for word in rest:
            if not word.startswith("-") and not re.fullmatch(valued + r"|--(?:glob|include|exclude|type|regexp|expression|max-count|context|lines|bytes)", before):
                plain.append(word)
            before = word
        return plain[0 if script else _READERS[name] :]

    def _ours(self, words: list[str]) -> tuple[str, list[str]] | None:
        """(name of our command, what is given to it) when these words start one: found by its file, not by its name."""
        name, rest = _name(words[0]) if words else "", words[1:]
        if name == "uv" and rest[:1] == ["run"] or name == "uvx":
            rest = rest[1:]
            while rest and rest[0].startswith("-") and rest[0] not in ("-m", "--module"):
                rest = rest[2 if rest[0] in _UV_VALUES else 1 :]
            return self._ours(["python", *rest]) if rest and (rest[0] in ("-m", "--module") or rest[0].endswith(".py")) else self._ours(rest)
        if re.fullmatch(r"python[\d.]*|py|pypy3?", name):
            while rest and rest[0].startswith("-") and rest[0] not in ("-m", "--module", "-c"):
                rest = rest[2 if rest[0] in ("-X", "-W") else 1 :]
            if rest[:1] == ["-c"]:
                return None
            if rest[:1] and rest[0] in ("-m", "--module"):
                found = re.fullmatch(r"scripts\.(\w+)", rest[1]) if len(rest) > 1 else None
                return self._named(Path(self.cwd) / "scripts" / f"{found[1]}.py", rest[2:]) if found else None
            words = rest
        if not words:
            return None
        for path in self.spelled(words[0]):
            if name == "anc" and "/" not in path:
                return self._shim(words[1:])
            return self._named(_both_ways(path, self.cwd)[-1], words[1:])
        return None

    @staticmethod
    def _named(script: Path, given: list[str]) -> tuple[str, list[str]] | None:
        if script.parent.name != "scripts" or not (script.parent.parent / "kagkit" / "__init__.py").is_file():
            return None
        if script.stem == "anc":  # anc.py, and the files beside it that start it
            return (given[0], given[1:]) if given else None
        return script.stem, given

    @staticmethod
    def _shim(given: list[str]) -> tuple[str, list[str]] | None:
        """The command `anc` of a terminal, when it is the one that `anc setup` wrote."""
        for folder in os.environ.get("PATH", "").split(os.pathsep):
            for name in ("anc", "anc.cmd"):
                if (file := Path(folder) / name).is_file():
                    return (given[0], given[1:]) if given and _SHIM in _text(file)[:300] else None
        return None


def _name(word: str) -> str:
    return re.sub(r"\.(?:exe|cmd)$", "", word.replace("\\", "/").rsplit("/", 1)[-1])


def _option(given: list[str], option: str, shortest: int) -> list[str]:
    """The values that stand after an option, "" for one without; argparse also takes it shortened and with `=`."""
    found = []
    for word, after in zip(given, [*given[1:], ""]):
        said, equals, value = word.partition("=")
        if len(said) >= shortest and option.startswith(said):
            found.append(value if equals else after)
    return found


def _answers(command: str, given: list[str]) -> str | None:
    """Whether one of our commands is told what only a person says."""
    if {"-h", "--help"} & set(given):
        return None
    if command == "trust":
        return _TRUST
    if command == "review" and given[:1] == ["add"] and _option(given, "--by-person", 4):
        return _PERSON
    if command == "peers" and given[:1] == ["add"] and _option(given, "--trust", 3):
        return _TRUST
    if command in ("peers", "init") and "public" in _option(given, "--visibility", 3):
        return _PUBLIC
    if command == "log" and (given[:1] in (["init"], ["confirm"]) or given[:2] == ["auto", "on"]):
        return _LOG_PERSON
    if command == "push_check" and ("--off" in given or _option(given, "--not-public", 5)):
        return _PUSH
    return None


# --- What a tool writes ----------------------------------------------------------------------

_SAYS_PUBLIC = re.compile(r"""\bvisibility\\?["']?\s*=\s*\\?["']*public\b""")
_PATCHED = re.compile(r"^\*\*\* (?:(Update|Add|Delete) File|(Move) to):[ \t]*(.+?)[ \t]*$", re.MULTILINE)


def _declares(text: str) -> bool:
    return any(_SAYS_PUBLIC.search(line.partition("#")[0]) for line in text.splitlines())


def _written(path: str, cwd: str, added: str) -> str | None:
    """`added`: the text that comes into the file."""
    if why := _by_hand(path, cwd):
        return why
    if _is_push_hook(path, cwd):
        return _PUSH
    place = _both_ways(path, cwd)[-1]
    if place.name == "kb.toml" and _declares(added) and not _declares(_text(place)):
        return _PUBLIC
    return None


def _patched(patch: str, cwd: str) -> str | None:
    files = list(_PATCHED.finditer(patch))
    for found, after in zip(files, [*files[1:], None]):
        body = patch[found.end() : after.start() if after else len(patch)]
        added = "\n".join(line[1:] for line in body.splitlines() if line.startswith("+"))
        if why := _written(found[3], cwd, added):
            return why
    return None


def _new_text(value: Any) -> str:
    """All that a tool brings in, without what it replaces."""
    if isinstance(value, dict):
        return "\n".join(_new_text(part) for key, part in value.items() if not str(key).lower().startswith(("old", "target")))
    if isinstance(value, list):
        return "\n".join(map(_new_text, value))
    return value if isinstance(value, str) else ""


def _paths(given: dict[str, Any]) -> list[str]:
    found = [given[key] for key in _PATH_KEYS if given.get(key)]
    return [str(path) for one in found for path in (one if isinstance(one, list) else [one])]


def judge(tool: str, given: dict[str, Any], cwd: str) -> str | None:
    """Why this call is refused; None lets it go on."""
    if tool in _SHELL_TOOLS:
        text = given.get("command") or given.get("CommandLine") or given.get("cmd") or ""
        if isinstance(text, list):  # ["bash", "-lc", "..."]
            text = str(text[-1]) if text else ""
        where = str(given.get("cwd") or given.get("Cwd") or given.get("workdir") or given.get("dir_path") or "")
        return _Shell(os.path.join(cwd, where)).judge(str(text))
    if tool == "apply_patch":
        return _patched(_new_text(given), cwd)
    if tool in _WRITE_TOOLS:
        return next((why for path in _paths(given) if (why := _written(path, cwd, _new_text(given)))), None)
    if tool in _READ_TOOLS:
        return next((why for path in _paths(given) if (why := _keys(path, cwd))), None)
    return None


def work_log(tool: str, given: dict[str, Any], cwd: str) -> str | None:
    """The same for the work log alone; `guard.py` asks this in a clone, where it has its own rules for the rest."""
    try:
        why = judge(tool, given, cwd)
    except Exception:  # noqa: BLE001 - a call that cannot be read is left to the other rules
        return None
    return why if why and (why == _LOG_PERSON or why.startswith(_LOG_BY_HAND.partition("{}")[0]) and _LOG_BY_HAND.partition("{}")[2] in why) else None


def decide(raw: str, folder: str) -> str | None:
    """`raw` is what the program hands to its hook. Whatever goes wrong allows the call."""
    try:
        data = json.loads(raw)
        call = data.get("toolCall") or {"name": data.get("tool_name"), "args": data.get("tool_input")}
        tool, given = call.get("name"), call.get("args")
        if not isinstance(tool, str) or not isinstance(given, dict):
            return None
        return judge(tool, given, str(data.get("cwd") or folder))
    except Exception:  # noqa: BLE001
        return None


def answer(agent: str, why: str | None) -> str:
    if agent in ("agy", "gemini"):
        return json.dumps({"decision": "deny", "reason": f"AnchorWiki: {why}"} if why else {"decision": "allow"}, ensure_ascii=False)
    if not why:
        return ""
    return json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "permissionDecision": "deny", "permissionDecisionReason": f"AnchorWiki: {why}"}}, ensure_ascii=False)


def main(argv: list[str]) -> int:
    agent = next((after for word, after in zip(argv, argv[1:]) if word == "--agent"), "claude")
    said = answer(agent, decide(sys.stdin.buffer.read().decode("utf-8", errors="replace"), os.getcwd()))
    if said:
        sys.stdout.buffer.write(said.encode("utf-8") + b"\n")
        sys.stdout.flush()
    return 0
