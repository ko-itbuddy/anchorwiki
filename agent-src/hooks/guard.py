"""Cross-agent PreToolUse guard hook for Claude Code, Codex CLI, and Antigravity (agy).

Blocks:
1. Direct writes to `kb/**/dumps`, store files (`kb.db*`, `.state/jsonstore.json`),
   and `packs/*/migrations/*` (already-applied migrations).
2. Reads of the narrow §10.3 secret file list (`.env*` except `.env.example`,
   `*.pem`, `*.key`, `*.p12`, `*.jks`, `*.keystore`, `id_rsa*`, `id_ed25519*`,
   `.netrc`, `.npmrc`, `.pypirc`, and filenames containing `secret` or `credential`).

3. Answers that only a person gives: declaring a knowledge base public, saying that the user trusts one,
   and leaving out or taking away the check of a push (see `_said_by_a_person`); and writes by hand to
   the user's own lists.
4. The work log: making it, confirming its lines, and changing the file of a day by hand (see `_as_the_plugin`).

Offline replay (see `judge_agent_start`):
5. Starting a knowledge-base agent that is told to read code without naming the gaps it is for.
   `guard.py --replay <file>` runs the same rule over recorded tool calls and counts its hits.

Fails closed on unparsable input.
Output contract:
- claude / codex: print deny JSON on stdout + reason on stderr + exit 2 on block; exit 0 on allow.
- agy: ALWAYS exit 0 with strict JSON `{"decision":"deny","reason":...}` or `{"decision":"allow"}`.
"""

from __future__ import annotations

import os
import sys

if __name__ == "__main__" and "--plugin" in sys.argv:
    # For a session in any folder: rules of its own, in `plugin_guard.py`. Whatever fails there lets the call go on.
    try:
        import os

        sys.dont_write_bytecode = True  # nothing is written into the folder of the plugin
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        from plugin_guard import main as for_any_folder

        for_any_folder(sys.argv[1:])
    except BaseException as exc:  # noqa: BLE001
        sys.stderr.write(f"Gungye Wiki guard did not run: {exc!r}\n")
    raise SystemExit(0)

try:
    import fnmatch
    import itertools
    import json
    import os
    import re
    import shlex
    from collections.abc import Iterator
    from pathlib import Path
    from typing import Any

    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import bounds

    # Our own tree goes first: behind other places a folder `gungye_wiki` of a stranger would be taken for ours.
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    try:
        from gungye_wiki.domain.key_files import PATTERNS as _SECRET_PATTERNS
    except ImportError as exc:
        raise ImportError(
            f"{Path(__file__).resolve().parents[2] / 'gungye_wiki' / 'domain' / 'key_files.py'} is missing or broken; "
            "a person can put it back in a terminal, for example by installing again"
        ) from exc
    finally:
        del sys.path[0]
except BaseException as exc:  # noqa: BLE001 - exit code 1 would let the call through
    sys.stderr.write(f"guard hook cannot start (fail-closed): {exc!r}\n")
    if {"agy", "gemini"} & set(sys.argv):  # these two read the decision from stdout
        sys.stdout.write('{"decision":"deny","reason":"guard hook cannot start (fail-closed)"}\n')
        raise SystemExit(0) from None
    raise SystemExit(2) from None

_WRITE_TOOLS = frozenset({
    "Write", "Edit", "MultiEdit", "NotebookEdit", "write_file", "edit_file", "replace", "apply_patch", "write_to_file", "replace_file_content",
    "multi_replace_file_content", "notebook_edit", "notebook_execution", "sed_file", "delete_file",
})
_READ_TOOLS = frozenset({
    "Read", "Grep", "Glob", "glob", "NotebookRead", "LSP", "Artifact", "SendUserFile", "read_file", "read_many_files", "view_file", "grep_search",
    "search_file_content",
})
_SHELL_TOOLS = frozenset({
    "Bash", "PowerShell", "Monitor", "run_command", "shell", "local_shell", "exec_command", "run_shell_command", "manage_task",
    "send_command_input",
})
_WINDOWS = os.name == "nt"
_TOO_MUCH = "this changes a kb.toml in more steps, or makes it longer, than is followed here, so it is not let through; change it in a few plain steps"
_TOO_LATE = "this call was not judged in time, so it is not let through; write it shorter or in parts"

_PROTECTED_WRITE_RE = re.compile(
    r"(?:^|/)(?:dumps/(?:[^/\s'\";]+/)*[^/\s'\";]+|kb\.db[^\s'\";]*|\.state/jsonstore\.json|packs/[^/\s'\";]+/migrations/[^/\s'\";]+)$"
)
_PROTECTED_WRITE_IN_CMD_RE = re.compile(
    r"(?:^|[\s/'\"=])(?:dumps/|kb\.db[^\s'\";]*|\.state/jsonstore\.json|packs/[^/\s'\";]+/migrations/[^\s'\";]+)"
)
_SHELL_WRITE_OP_RE = re.compile(
    r"(?:>>?|\btee\b|\bsed\s+-i|\bcp\b|\bmv\b|\brm\b|\btruncate\b|\binstall\b)"
)
# The same in PowerShell and cmd.exe. A short name counts only where a command begins: `del` and `move` are words too.
_BEGINS = r"(?:^|[;&|({\n]|\s[/-]c(?:ommand)?\s+[\"']?)[^\S\n]*"
_POWERSHELL_WRITE_RE = re.compile(
    r"\b(?:(?:Set|Add|Clear)-Content|(?:Remove|Copy|Move|Rename|New|Clear|Set)-Item|Out-File|Tee-Object)\b"
    rf"|{_BEGINS}(?:del|erase|rd|ri|rmdir|sc|ac|clc|copy|cpi|move|mi|ren|rni|ni)\s", re.IGNORECASE)
_POWERSHELL_READ_RE = re.compile(rf"\b(?:Get-Content|Select-String)\b|{_BEGINS}(?:gc|type|sls)\s", re.IGNORECASE)
_SHELL_READ_OP_RE = re.compile(
    r"(?:\bcat\b|\bhead\b|\btail\b|\bless\b|\bmore\b|\bgrep\b|\brg\b|\bsed\s+-n|\bawk\b)"
)

_SECRET_FILE_PATTERNS = _SECRET_PATTERNS[:-2]  # names of files; the two words also stand in ordinary text


def _basename(path: str) -> str:
    norm = path.replace("\\", "/")
    return norm.rsplit("/", 1)[-1]


def _script_name(path: str) -> str:
    """The file a command starts, as it is compared: other spellings of a name are treated alike."""
    return bounds.plain_name(_basename(path))


def _is_secret_path(path: str) -> str | None:
    clean = path.strip().strip("'\"")
    if not clean:
        return None
    base = _basename(clean)
    if base.lower() == "accepted-comment-lines.txt":
        return "accepted comment lines are managed by a person using gye trust in a terminal"
    if base.lower() == ".env.example":
        return None
    for pat in _SECRET_PATTERNS:
        if pat.search(base):
            return f"reading secret file is blocked: {base}"
    return None


def _is_protected_write_path(path: str) -> str | None:
    norm = path.replace("\\", "/").strip().strip("'\"")
    if _basename(norm).lower() == "accepted-comment-lines.txt":
        return "accepted comment lines are managed by a person using gye trust in a terminal"
    if "/dumps/" in norm or norm.startswith("dumps/") or norm.endswith("/dumps"):
        return f"direct write to KB dumps is blocked: {norm}"
    if _PROTECTED_WRITE_RE.search(norm):
        return f"direct write to protected KB path is blocked: {norm}"
    return None


def _extract_tokens(command: str) -> list[str]:
    return re.findall(r"""(?:'[^']*'|"[^"]*"|\S+)""", command)


def _named_tokens(command: str) -> Iterator[str]:
    """The tokens without what a search leaves out (`-g '!.env*'`, `--glob=!.env*`, `--exclude '.env*'`)."""
    before = ""
    for tok in _extract_tokens(command):
        clean = tok.strip().strip("'\"")
        left_out = (
            clean.startswith("!")
            or re.match(r"^--(?:glob|exclude|exclude-dir)=!", clean)
            or clean.startswith(("--exclude=", "--exclude-dir="))
            or before in ("--exclude", "--exclude-dir")
        )
        before = clean
        if not left_out:
            yield tok


def _word_at(command: str, found: re.Match[str]) -> str:
    """The whole word in which a match ends, so that the message shows what stands in the command."""
    start, end = found.end() - 1, found.end()
    while start > 0 and not command[start - 1].isspace():
        start -= 1
    while end < len(command) and not command[end].isspace():
        end += 1
    word = command[start:end]
    return word if len(word) <= 80 else f"{word[:77]}..."


def _evaluate(tool_name: str, tool_input: dict[str, Any]) -> str | None:
    # File path candidates across Claude, Codex, and Antigravity.
    path_keys = (
        "file_path", "path", "Path", "TargetFile", "AbsolutePath", "absolute_path", "notebook_path", "NotebookPath", "filePath", "SearchPath",
        "dir_path", "paths", "Paths", "files", "pattern",
    )
    named = [tool_input[k] for k in path_keys if tool_input.get(k)]
    target_paths = [str(p) for one in named for p in (one if isinstance(one, list) else [one])]

    if tool_name in _WRITE_TOOLS:
        for p in target_paths:
            reason = _is_protected_write_path(p)
            if reason:
                return reason
            sec = _is_secret_path(p)
            if sec:
                return sec
        # Codex hands the patch over as `command`.
        patch_text = "\n".join(_strings(tool_input)) if tool_name == "apply_patch" else str(tool_input.get("patch", ""))
        if patch_text:
            for line in patch_text.splitlines():
                if line.startswith(("*** Update File:", "*** Add File:", "*** Delete File:", "*** Move to:")):
                    pp = line.split(":", 1)[1].strip()
                    reason = _is_protected_write_path(pp)
                    if reason:
                        return reason
        return _written_for_a_person(target_paths, tool_input, tool_name in _TOLD_IN_FULL)

    if tool_name in _READ_TOOLS:
        for p in target_paths:
            sec = _is_secret_path(p)
            if sec:
                return sec
        return None

    if tool_name in _SHELL_TOOLS:
        return next((why for cmd in bounds.commands(tool_input) if (why := _command_why(tool_name, cmd))), None)

    return None


def _plainly_named(words: list[str]) -> list[str]:
    """A second reading of the words: each program that we know, wherever it stands, in its plain spelling. A word that
    may hold a text (a space, `;`, `::`) and options stay. Both readings are judged, so this one only adds refusals."""
    named = []
    for word in words:
        path, slash, last = word.rpartition("/")
        name = bounds.program_name(last)
        known = name in _KNOWN or name.endswith(".py")
        named.append(path + slash + name if known and not word.startswith("-") and not any(part in word for part in (" ", ";", "::")) else word)
    return named


def _stands_alone(text: str, begin: int, end: int) -> bool:
    return (not begin or text[begin - 1] in " \t") and (end == len(text) or text[end] in " \t\n;&|>")


# What may stand beside a note: commands that write only where a `>` says so, and a message to another session.
_BESIDE_A_NOTE = frozenset({"cat", "echo", "printf", "test", "[", "ls", "wc", "head", "tail", "grep", "true"})


def _is_a_note(name: str) -> bool:
    """One file of notes, written out: nothing in the name that the shell fills in or matches."""
    return name.lower().endswith((".md", ".txt")) and not set(name) & set("$`*?[]{}()\\'\"")


def _opens_notes(line: str, notes: int) -> bool:
    """Whether the line is `cat > note.md <<'END'`, in either order, `;` between several, and nothing else."""
    lexer = shlex.shlex(line, posix=False, punctuation_chars=True)
    lexer.whitespace_split, lexer.commenters = True, ""
    try:
        tokens = list(lexer)
    except ValueError:
        return False
    parts = [list(group) for ends, group in itertools.groupby(tokens, ";".__eq__) if not ends]
    for part in parts:
        if part[:1] != ["cat"] or part.count("<<") != 1:
            return False
        at = part.index("<<")
        mark = "".join(part[at + 1:] if at > 1 else part[at + 1:-2]).removeprefix("-")
        redirect = part[1:at] if at > 1 else part[-2:]
        if len(redirect) != 2 or redirect[0] not in (">", ">>") or not _is_a_note(redirect[1]):
            return False
        if mark[:1] not in ("'", '"') or mark[-1] != mark[0] or not mark[1:-1].isidentifier():
            return False
    return len(parts) == notes


def _printed_into_a_note(cmd: str, words: list[str], seen: _Seen) -> list[tuple[int, int, int]]:
    """Where the sentences stand, and which argument each is, when the whole command is `echo` or `printf` with quoted
    text and one redirect to a note; else nothing."""
    quoted = [(begin, end, at) for begin, end, whose, at in seen.texts if whose is words]
    if words[0] not in ("echo", "printf") or not quoted or [at for *_, at in quoted] != list(range(1, len(words) - 2)):
        return []
    gaps = [cmd[left[1]:right[0]] for left, right in zip(quoted, quoted[1:])]
    tail = cmd[quoted[-1][1]:].split()
    if (cmd[:quoted[0][0]].strip(" \t") != words[0] or any(gap.strip(" \t") for gap in gaps)
            or len(tail) != 2 or tail[0] not in (">", ">>") or tail[1] != words[-1] or not _is_a_note(words[-1])):
        return []
    texts = [(begin, end, at, cmd[begin + 1:end - 1]) for begin, end, at in quoted]
    if any("$" in raw or "`" in raw for *_, raw in texts):
        return []
    return [(begin, end, at) for begin, end, at, raw in texts if " " in raw]


def _without_plain_texts(cmd: str) -> str | None:
    """This command without the texts that only go into a note, or None: only exact shapes are left out."""
    if "\r" in cmd or "\\\n" in cmd or "$'" in cmd or _POWERSHELL_WRITE_RE.search(cmd):
        return None
    seen = _Seen()
    try:
        commands = list(_shell_commands(cmd, seen=seen))
    except _TooDeep:
        return None
    if seen.doubt:
        return None
    cuts: list[tuple[int, int, str]] = []
    printed: list[tuple[int, int, int]] = []
    if seen.bodies:
        first = cmd.partition("\n")[0]
        if seen.bodies[0][0] != len(first) + 1 or not _opens_notes(first, len(seen.bodies)):
            return None
        cuts = [(begin, end, "") for begin, end in seen.bodies]
    elif len(commands) == 1:
        printed = _printed_into_a_note(cmd, commands[0], seen)
        cuts = [(begin, end, "''") for begin, end, _ in printed]
    sentences = {at for *_, at in printed}
    for words in commands:
        if words[0] not in _BESIDE_A_NOTE and words[:2] != ["hc", "send"]:
            return None
        for at, word in enumerate(words):
            if at in sentences:
                continue
            for part in word.split():
                name = bounds.program_name(_basename(part))
                if name in _RUNS_A_TEXT or part.startswith("./"):
                    return None
    rest = cmd
    for begin, end, left in sorted(cuts, reverse=True):
        rest = rest[:begin] + left + rest[end:]
    if not cuts or "`" in rest or "$(" in rest or rest.count("<<") != len(seen.bodies):
        return None
    return rest


def _command_why(tool_name: str, cmd: str) -> str | None:
    """Why this command is refused. The protected places are looked for without the texts that only go into a note."""
    rest = None if tool_name == "PowerShell" else _without_plain_texts(cmd)
    if rest is None:
        return _run(tool_name, cmd)
    return _run(tool_name, cmd, places=False) or _run(tool_name, rest)


def _run(tool_name: str, cmd: str, depth: int = 0, places: bool = True) -> str | None:
    """Why this command is refused: for itself, or for a command that runs inside of it. Without `places` the
    protected places are not looked for."""
    if why := _judged(tool_name, cmd, places):
        return why
    try:
        if depth > _DEEPEST:
            raise _TooDeep
        for words in _shell_commands(cmd):
            if _is_encoded(words):
                return _WRITE_IT_PLAIN
            named = _plainly_named(words)
            for one in [words] if named == words else [words, named]:
                plain = " ".join({_REDIRECT: ">", _GIVEN: "<<"}.get(word) or shlex.quote(word) for word in one)
                if why := _judged(tool_name, plain, places):
                    return why
            for text in dict.fromkeys([*_inner_texts(words), *_inner_texts(named)]):
                if why := _run(tool_name, text, depth + 1, places):
                    return why
    except _TooDeep:
        return _TOO_DEEP
    return None


_WRITE_IT_PLAIN = "an encoded command cannot be read by the user who is asked about it; write it as plain text behind -Command"


def _is_encoded(words: list[str]) -> bool:
    """`pwsh -EncodedCommand ...`, which PowerShell also takes shortened."""
    start = next((i for i, word in enumerate(words) if re.fullmatch(r"(?:pwsh|powershell)(?:\.exe)?", _basename(word), re.IGNORECASE)), len(words))
    after = words[start + 1:]
    read = [bounds.powershell_option(word) for word in after]  # asked as written and as PowerShell reads it
    return words[0] not in _TALKERS and (_asks_encoded(after) or _asks_encoded(read))


def _asks_encoded(words: list[str]) -> bool:
    options = itertools.takewhile(lambda word: word.lower() not in ("-file", "-f", "-command", "-c"), words)
    return any(len(word) > 1 and "-encodedcommand".startswith(word.lower()) or word.lower() == "-ec" for word in options)


def _inner_texts(words: list[str]) -> list[str]:
    """What a shell or `eval` in this command runs as a text of its own: behind `-c`, or handed over with `<<<`."""
    if words[0] in _TALKERS:
        return []
    found = [" ".join(words[i + 1:]) for i, word in enumerate(words) if word == "eval"][:1]
    shell = next((i for i, word in enumerate(words) if _basename(word) in _SHELLS), len(words))
    found += [word for word in words[shell + 1:] if not re.fullmatch(r"[\w./=+-]*", word) and word not in (_REDIRECT, _GIVEN)]
    return list(dict.fromkeys(found))


def _judged(tool_name: str, cmd: str, places: bool = True) -> str | None:
    """Why this command is refused, as it stands."""
    if _PERSON_VERDICT_RE.search(cmd.replace("\\\n", " ")):
        return "--by-person records a person's verdict, and import_items.py --with-reviews takes those of a file; ask the user to run it in their own terminal"
    if _answers_for_the_user(cmd):
        return (
            "scripts/trust.py asks the user what a knowledge base may read on their machine; "
            "ask them to run it themselves in a terminal window: uv run scripts/trust.py --kb <dir>"
        )
    if why := _said_by_a_person(cmd):
        return why
    # A gateway script in the command changes nothing here: whatever else the line does is checked as always.
    write_op = _SHELL_WRITE_OP_RE.search(cmd) or _POWERSHELL_WRITE_RE.search(cmd)
    has_write_op = bool(write_op)
    has_read_op = bool(_SHELL_READ_OP_RE.search(cmd) or _POWERSHELL_READ_RE.search(cmd))

    if has_read_op:
        for tok in _named_tokens(cmd):
            sec = _is_secret_path(tok)
            if sec:
                return sec
    # Also block obvious secret file targets even without classic reader verb.
    if has_read_op or has_write_op:
        for tok in _extract_tokens(cmd):
            if tok.startswith("-"):
                continue
            if re.search(r"(?:^|/)\.env(?!\.example$)", tok, re.IGNORECASE):
                return f"accessing .env file is blocked: {tok}"
        # `>.env`, `2>'.env'`, `.env;` and `(.env)` name the same file as `.env`.
        for tok in _named_tokens(cmd):
            for word in re.split(r"[<>;&|()]+", tok):
                base = _basename(word.strip("'\""))
                if base.lower() != ".env.example" and any(pat.search(base) for pat in _SECRET_FILE_PATTERNS):
                    return f"accessing secret file is blocked: {base}"

    backslashes = _WINDOWS or tool_name == "PowerShell" or _POWERSHELL_WRITE_RE.search(cmd)
    if places and write_op and (place := _PROTECTED_WRITE_IN_CMD_RE.search(cmd) or backslashes and _PROTECTED_WRITE_IN_CMD_RE.search(cmd.replace("\\", "/"))):
        return (
            "shell write to KB dumps, store file, or applied migrations is blocked: "
            f"`{_word_at(cmd, write_op)}` counts as a write and `{_word_at(cmd, place)}` stands in the same command. "
            "Nothing of this command ran, its other parts neither: send those again by themselves. "
            "A read alone, without that write, is allowed; to change the KB use the gateway scripts. A note can also be written with the Write tool"
        )
    return None


_READERS = frozenset({"awk", "cat", "diff", "git", "grep", "head", "less", "ls", "nl", "rg", "sed", "tail", "wc"})


def _answers_for_the_user(command: str) -> bool:
    """Whether scripts/trust.py is started: what a KB may read is accepted by a person. Reading the script is fine."""
    for part in re.split(r"[;&|()\n]+", command.replace("\\\n", " ")):
        tokens = [token.strip("'\"") for token in _extract_tokens(part)]
        paths = [token.replace("\\", "/") for token in tokens]
        if not paths or paths[0] in (_READERS | _TALKERS):
            continue
        if any(_script_name(p) == "trust.py" and not p.endswith("vcs/trust.py") for p in paths):
            return True
        if any(re.fullmatch(r"(?:-\w*m)?scripts\.trust", p) for p in paths):
            return True  # python -m scripts.trust
        if any(_script_name(p) in _OURS and after == "trust" for p, after in zip(paths, paths[1:])):
            return True
        if any(flag.startswith("-") and flag.endswith("c") and _answers_for_the_user(p) for flag, p in zip(paths, paths[1:])):
            return True  # sh -c '...'
    return False


# --- What only a person says: that a KB may be read by anyone, and that a push goes on unchecked ---

_REDIRECT, _GIVEN = "\0>", "\0<"  # no word of a command can be these; the second stands for a here-document
_DEEPEST = 6  # texts inside of texts; nobody writes more, and reading them takes time
_TALKERS = (_READERS - {"git"}) | {"echo", "printf", "man", "which"}
_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh", "pwsh", "powershell"})
_RUNS_A_TEXT = _SHELLS | {"python", "python3", "perl", "ruby", "node", "source", ".", "eval", "xargs"}
_ONLY_DEFERRED_BY_A_PERSON = (
    "only a person says in kb.toml why nothing is confirmed ([check] defer_promotion) or which source opens files by such names "
    "([[open_by_name]]); ask the user to write, change or take out those lines themselves"
)
_ONLY_PUBLIC_BY_A_PERSON = (
    "only a person declares a knowledge base public, because it cannot be taken back; ask the user to run it themselves in a "
    "terminal window: uv run scripts/peers.py name --visibility public --kb <dir>. For a private one write the word private itself"
)
_WRITE_IT_OUT = (
    "what a variable says cannot be told here, and it may declare a knowledge base public, which only a person does: write the arguments out "
    "in the command itself, without $"
)
_ONLY_PUSHED_BY_A_PERSON = (
    "this would switch off the check that keeps a knowledge base out of a public repository; only a person decides that. "
    "Show the user the message of the check and let them run the command themselves"
)

_ONLY_TRUSTED_BY_A_PERSON = (
    "--trust says that the user or their team writes that knowledge base; only they know that. Add it without --trust, or ask the "
    "user to run it themselves in a terminal window: uv run scripts/peers.py add <folder> --trust"
)
_ONLY_BY_COMMAND = (
    "this file holds what the user of this computer has chosen; it is changed with the commands (scripts/peers.py, scripts/default.py), never by hand"
)

# The user's own lists: their knowledge bases and whom they trust, what may be read and searched, which one answers.
_LISTS = frozenset({"knowledge-bases.toml", "trusted-folders.txt", "search-folders.txt", "defaults.toml", "work-log.toml", "auto-pull.toml", "auto-commit.toml", "auto-repair.toml", "waiting-for-trust.txt", "lesson-places.json", "lesson-places-apart.json", "keyword-chooser.toml"})
_OUR_NAMES = _LISTS - {"defaults.toml", "work-log.toml"}  # ours alone, so refused wherever such a file lies; the two others are common
_COPIERS = frozenset({"cp", "install", "rsync", "ln", "copy-item", "copy", "cpi"})

# The hook of the check, and the file with what a person answered.
_FILE_CHANGERS = frozenset({"rm", "mv", "cp", "ln", "chmod", "unlink", "truncate", "install", "rsync", "dd", "touch"})
_CHANGERS_OF_POWERSHELL = frozenset({"remove-item", "ri", "del", "erase", "rd", "move-item", "move", "mi", "rename-item", "ren", "rni", "copy-item", "copy", "cpi",
                                     "set-content", "sc", "add-content", "ac", "clear-content", "clc", "out-file", "new-item", "ni", "tee-object"})
_STARTERS = frozenset({"env", "sudo", "doas", "nice", "nohup", "time", "command", "exec", "builtin"})
_EDITORS = frozenset({"sed", "perl"})
_OURS = ("gye", "gye.py", "gye.cmd", "gye.ps1")
_KNOWN = _TALKERS | _SHELLS | _COPIERS | _FILE_CHANGERS | _CHANGERS_OF_POWERSHELL | _STARTERS | _EDITORS | {"git", "tee", "eval", "more", *_OURS}
_CHECK_FILE_RE = re.compile(r"(?:^|[/\\=])(?:\.git[/\\](?:.*[/\\])?hooks[/\\]pre-push|gungye-wiki-pre-push|push-check\.txt)$", re.IGNORECASE)


def _closing(text: str, start: int) -> int:
    """The place of the `)` that ends what began before `start`."""
    depth = 1
    for i in range(start, len(text)):
        depth += (text[i] == "(") - (text[i] == ")")
        if not depth:
            return i
    return len(text)


class _TooDeep(Exception):
    pass


_TOO_DEEP = "this command holds commands inside of commands too deep to be checked; write it as a plain one"


class _Seen:
    """What the reader saw of the outermost text besides the words, for `_without_plain_texts`."""

    def __init__(self) -> None:
        self.texts: list[tuple[int, int, list[str], int]] = []  # a quoted word of its own: where, whose, which one
        self.bodies: list[tuple[int, int]] = []  # a here-document that the shell fills nothing into
        self.doubt = False


def _shell_commands(text: str, depth: int = 0, seen: _Seen | None = None) -> Iterator[list[str]]:
    """The words of each command in a shell text. Quoted text stays one word, so talking about a command is
    not taken for one; what a shell runs inside of it (`$(...)`, `sh -c '...'`, `<<EOF` for a shell) is."""
    if depth > _DEEPEST:
        raise _TooDeep
    words: list[str] = []
    word: str | None = None
    inner: list[str] = []
    # the here-documents that begin on the next line: end word, whether a shell reads them, whether the shell takes the
    # body as it is, and whether leading tabs are taken off
    ends: list[tuple[str, bool, bool, bool]] = []
    i, size = 0, len(text)
    while i <= size:
        c = text[i] if i < size else "\n"
        if c == "\\" and i + 1 < size:
            after = text[i + 1]
            if after != "\n":
                word = (word or "") + ("/" + after if after.isalnum() or word and text.startswith(".git", i + 1) else after)  # `scripts\x.py` is a path on Windows
            i += 2
            continue
        if c == "'":
            end = text.find("'", i + 1)
            end = size if end < 0 else end
            if seen and word is None and end < size and _stands_alone(text, i, end + 1):
                seen.texts.append((i, end + 1, words, len(words)))
            word, i = (word or "") + text[i + 1:end], end + 1
            continue
        if c == '"':
            begin_of_text = i if word is None else -1
            word, i = word or "", i + 1
            while i < size and text[i] != '"':
                if text[i] == "\\" and i + 1 < size:
                    word += text[i + 1] if text[i + 1] in '"\\$`' else text[i:i + 2]
                    i += 2
                elif text.startswith("$(", i) or text[i] == "`":
                    begin = i + (2 if text[i] == "$" else 1)
                    end = _closing(text, begin) if text[i] == "$" else text.find("`", begin)
                    end = size if end < 0 else end
                    inner.append(text[begin:end])
                    word, i = word + text[i:end + 1], end + 1
                else:
                    word, i = word + text[i], i + 1
            if seen and begin_of_text >= 0 and i < size and _stands_alone(text, begin_of_text, i + 1):
                seen.texts.append((begin_of_text, i + 1, words, len(words)))
            i += 1
            continue
        if text.startswith("<<", i) and not text.startswith("<<<", i) and (
            found := re.compile(r"<<-?[ \t]*(['\"]?)([\w.-]+)\1").match(text, i)
        ):
            if len(ends) == _DEEPEST:
                raise _TooDeep
            shells = any(_basename(w) in _SHELLS or bounds.program_name(_basename(w)) in _SHELLS for w in words)
            as_it_is = bool(found[1]) and (found.end() == size or text[found.end()] in " \t\n;&|>")
            ends.append((found[2], shells, as_it_is, text.startswith("-", i + 2)))
            if word is not None:
                words.append(word)
                word = None
            words.append(_GIVEN)
            i = found.end()
            continue
        if c == "#" and word is None:
            end = text.find("\n", i)
            i = size if end < 0 else end
            continue
        if c in ";|&()`\n<> \t\r":
            if word is not None:
                words.append(word)
                word = None
            if c == ">":
                words.append(_REDIRECT)
                i += 1
                while i < size and text[i] in ">&|":
                    i += 1
                continue
            if seen and c == "|" and not (text.startswith("|", i + 1) or i and text[i - 1] == "|"):
                seen.doubt = True  # a pipe hands a text on
            if c in ";|&()`\n" and words:
                yield words
                words = []
            if c == "\n":
                body = i + 1
                for name, for_a_shell, as_it_is, tabs in ends:
                    closed = re.compile(rf"^[ \t]*{re.escape(name)}[ \t]*$", re.MULTILINE).search(text, i + 1)
                    if for_a_shell:
                        inner.append(text[i + 1:closed.start() if closed else size])
                    i = closed.end() - 1 if closed else size
                    if seen:
                        # The shell ends at the exact word only; a line that merely looks like it leaves a doubt.
                        line = closed[0].lstrip("\t") if closed and tabs else closed[0] if closed else ""
                        if closed and as_it_is and line == name:
                            seen.bodies.append((body, closed.start()))
                            body = closed.end() + 1
                        else:
                            seen.doubt = True
                ends = []
            i += 1
            continue
        word, i = (word or "") + c, i + 1
    for part in inner:
        yield from _shell_commands(part, depth + 1)


def _started(words: list[str], name: str) -> list[str] | None:
    """What is given to scripts/<name>.py when these words start it."""
    for i, word in enumerate(words):
        base = _script_name(word)
        if base == f"{name}.py" or re.fullmatch(rf"(?:-\w*m)?scripts\.{name}", word):
            return words[i + 1:]
        if base in _OURS and words[i + 1:i + 2] == [name]:
            return words[i + 2:]
    return None


def _varies(word: str) -> bool:
    """Whether a variable stands in the word, or what another command prints."""
    return "`" in word or any(not after or after[0].isalnum() or after[0] in "_{(@*" for after in word.split("$")[1:])


def _says_public(given: list[str]) -> bool:
    """`--visibility` with anything but the word private, which alone cannot turn out as public; argparse also takes it shortened and with `=`."""
    pairs = [(*word.split("=", 1), "")[:2] if "=" in word else (word, after) for word, after in zip(given, [*given[1:], ""])]
    return any(len(option) > 2 and "--visibility".startswith(option) and value != "private" for option, value in pairs)


def _unchecked_push(words: list[str]) -> bool:
    """`git push` that leaves its hook out, or `git config` that names another folder of hooks."""
    start = next((i for i, word in enumerate(words) if _basename(word) in ("git", "git.exe")), None)
    if start is None:
        return False
    rest, no_hooks = words[start + 1:], False
    while rest and rest[0].startswith("-"):
        alone = "=" in rest[0] and rest[0].startswith("--") or rest[0] not in (
            "-C", "-c", "--git-dir", "--work-tree", "--namespace", "--exec-path", "--config-env")
        no_hooks |= "core.hookspath" in " ".join(rest[:1 if alone else 2]).lower()
        rest = rest[1 if alone else 2:]
    if rest[:1] == ["config"]:
        key = next((i for i, word in enumerate(rest) if word.lower() == "core.hookspath"), len(rest))
        return any(not word.startswith("-") for word in rest[key + 1:]) and not {"--get", "get"} & set(rest[:key])
    return rest[:1] == ["push"] and (no_hooks or any(word.startswith("--no-veri") for word in rest))


def _behind_a_starter(words: list[str]) -> list[str]:
    """Without `sudo -u x` and the like. An option may take a value, so the first command that we know counts."""
    known = _FILE_CHANGERS | _TALKERS | _EDITORS | {"tee"}
    if _basename(words[0]) not in _STARTERS:
        return words
    return words[next((i for i, word in enumerate(words) if _basename(word) in known), 0):]


def _is_settings_folder(path: str) -> bool:
    place = path.strip().strip("'\"").replace("\\", "/").rstrip("/")
    own = os.environ.get("GUNGYE_WIKI_CONFIG_DIR") or "~/.config/gungye-wiki"
    return place.endswith("/.config/gungye-wiki") or bool(place) and bool(_spellings(place) & _spellings(own))


def _spellings(path: str) -> set[str]:
    """A folder as it is written and by its real path: a link above it gives it a second name."""
    return {_whole(path), os.path.normcase(os.path.realpath(_whole(path)))}


def _whole(path: str) -> str:
    return os.path.normcase(os.path.abspath(os.path.expandvars(os.path.expanduser(path))))


def _is_own_list(path: str) -> bool:
    """One of the user's lists, or a star that takes one along. Without a star, a name that is ours counts wherever it lies."""
    folder, _, name = path.strip().strip("'\"").replace("\\", "/").rpartition("/")
    name = bounds.plain_name(name)
    if name in _OUR_NAMES or name in _LISTS and any("gungye-wiki" in part for part in folder.lower().split("/")[-2:]):
        return True
    return len(name) < 256 and any(fnmatch.fnmatch(one, name) for one in _LISTS) and _is_settings_folder(folder)


def _changes_a_list(done: str, to: list[str], changed: set[str]) -> bool:
    """Whether a command writes one of the user's lists or takes it away. `chmod` stays allowed: the program itself asks for it."""
    plain = [word.removeprefix("of=") for word in to if not word.startswith("-")]
    if done in _COPIERS:
        folders = [place for place in plain if _is_settings_folder(place)]
        return any(map(_is_own_list, {*changed, *plain[-1:], *(f"{place}/{_basename(other)}" for place in folders for other in plain if other != place)}))
    if done in _FILE_CHANGERS - {"chmod"} or done in _CHANGERS_OF_POWERSHELL:
        return any(_is_own_list(place) or _is_settings_folder(place) for place in plain)
    return any(map(_is_own_list, changed))


def _said_by_a_person(command: str, depth: int = 0) -> str | None:
    """Why a shell text is refused that answers what only a person answers."""
    try:
        return _answered(command, depth)
    except _TooDeep:
        return _TOO_DEEP


def _answered(command: str, depth: int) -> str | None:
    for words in _shell_commands(command, depth):
        if words[0] not in _TALKERS and any(re.match(r"GIT_CONFIG_\w+=.*core\.hookspath", word, re.IGNORECASE | re.DOTALL) for word in words):
            return _ONLY_PUSHED_BY_A_PERSON
        while words and re.match(r"\w+=", words[0]):
            words = words[1:]
        if not words:
            continue
        shell = next((i for i, word in enumerate(words) if _basename(word) in _SHELLS), len(words))
        for flag, text in zip(words[shell + 1:], words[shell + 2:]):
            if re.fullmatch(r"-\w*c|-command", flag, re.IGNORECASE) and (why := _answered(text, depth + 1)):
                return why
        if words[0] == "eval" and (why := _answered(" ".join(words[1:]), depth + 1)):
            return why
        changed = {after for word, after in zip(words, words[1:]) if word == _REDIRECT}
        done, *to = _behind_a_starter(words)
        done = _basename(done)
        in_place = done in _EDITORS and any(re.match(r"-\w*i|--in-place", word) for word in to)
        if in_place or done == "tee":
            changed |= set(to)
        if of_powershell := done.lower() in _CHANGERS_OF_POWERSHELL:
            changed |= set(to)
        if any(map(_CHECK_FILE_RE.search, changed | set(to if done in _FILE_CHANGERS else ()))):
            return _ONLY_PUSHED_BY_A_PERSON
        if _changes_a_list(done.lower() if of_powershell else done, to, changed):
            return _ONLY_BY_COMMAND
        into = {_basename(name) for name in changed}
        # What comes by a pipe or a here-document stands elsewhere in the text.
        if any(map(bounds.is_kb_toml, into)):
            said = command if done == "tee" or of_powershell or _GIVEN in words else " ".join(words)
            if any(word in said for word in _PERSONS):
                return _ONLY_DEFERRED_BY_A_PERSON
            if re.search(r"\bpublic\b", said):
                return _ONLY_PUBLIC_BY_A_PERSON
        if in_place and (why := _edited_for_a_person(done, to, command, [name for name in changed if bounds.is_kb_toml(_basename(name))])):
            return why
        if words[0] in _TALKERS:
            continue
        if _unchecked_push(words):
            return _ONLY_PUSHED_BY_A_PERSON
        if _basename(words[0]) == "git":
            continue
        if any(  # what a program text does with the file cannot be told
            "push-check.txt" in text and re.fullmatch(r"-\w*[ce]", flag) and _basename(program) not in _SHELLS
            for program, flag, text in zip(words, words[1:], words[2:])
        ):
            return _ONLY_PUSHED_BY_A_PERSON
        if any((given := _started(words, name)) is not None and _says_public(given) for name in ("peers", "init", "split")):
            return _ONLY_PUBLIC_BY_A_PERSON
        if any(_varies(word) for name in ("peers", "init", "split") for word in _started(words, name) or ()):
            return _WRITE_IT_OUT
        given = _started(words, "peers") or []
        if given[:1] == ["add"] and any(len(word) > 2 and "--trust".startswith(word) for word in given):
            return _ONLY_TRUSTED_BY_A_PERSON
        given = _started(words, "push_check") or []
        if any(word == "--off" or word.split("=", 1)[0] == "--not-public" for word in given):
            return _ONLY_PUSHED_BY_A_PERSON
    return None


def _edited_for_a_person(name: str, words: list[str], text: str, files: list[str]) -> str | None:
    """`sed -i` and `perl -i` that leave a kb.toml saying otherwise what only a person says there."""
    from plugin_guard import substituted

    for file in files:
        try:
            before = Path(file).with_name("kb.toml").read_text(encoding="utf-8")
            if _persons_say(before) is not None and _persons_say(substituted(name, words, text, before)) != _persons_say(before):
                return _ONLY_DEFERRED_BY_A_PERSON
        except bounds.TooMuch:
            return _TOO_MUCH
        except (OSError, ValueError):
            continue
    return None


def _as_the_plugin(tool_name: str, tool_input: dict[str, Any], cwd: str) -> str | None:
    """Use the plugin's standard-library shell policy in the checkout hook too."""
    here = os.path.dirname(os.path.abspath(__file__))
    if here not in sys.path:
        sys.path.insert(0, here)  # python -I leaves it out
    from plugin_guard import in_a_clone

    return in_a_clone(tool_name, tool_input, cwd)


def _strings(value: Any) -> Iterator[str]:
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, part in value.items():
            if not str(key).lower().startswith(("old", "target")):
                yield from _strings(part)
    elif isinstance(value, list):
        for part in value:
            yield from _strings(part)


_PATCHED_FILE_RE = re.compile(r"^\*\*\* (?:Update|Add) File:\s*(.+?)\s*$")


_SAYS_PUBLIC_RE = re.compile(r"""^[^#\n]*\bvisibility["']?\s*=\s*["']+public\b""", re.MULTILINE)


def _declares(text: str) -> bool:
    """Whether this kb.toml declares its KB public."""
    try:
        import tomllib

        table = tomllib.loads(text).get("kb")
        return isinstance(table, dict) and table.get("visibility") == "public"
    except (ImportError, ValueError):
        return bool(_SAYS_PUBLIC_RE.search(text))


_PERSONS = ("defer_promotion", "open_by_name")  # of a kb.toml: the first takes a failure of C9 away, the second opens files


def _persons_say(text: str) -> object:
    """What this kb.toml says that only a person may, to compare what a write leaves with what stood there."""
    try:
        import tomllib  # from Python 3.11 on

        table = tomllib.loads(text)
    except (ImportError, ValueError, RecursionError):
        lines = [line.strip() for line in text.splitlines() if line.partition("#")[0].strip()]
        return lines if any(word in line for line in lines for word in _PERSONS) else None
    check = table.get("check")
    said = (check.get("defer_promotion") if isinstance(check, dict) else None, table.get("open_by_name"))
    return None if said == (None, None) else said


def _after_the_edit(before: str, tool_input: dict[str, Any]) -> str | None:
    """The file as Write, Edit or MultiEdit leaves it; None when that cannot be told."""
    if isinstance(tool_input.get("content"), str):
        return tool_input["content"]
    edits = tool_input.get("edits", [tool_input])
    if isinstance(edits, list) and len(edits) > bounds.STEPS:
        raise bounds.TooMuch
    for edit in edits if isinstance(edits, list) else [None]:
        if not isinstance(edit, dict):
            return None
        old, new = edit.get("old_string"), edit.get("new_string")
        if not (isinstance(old, str) and isinstance(new, str) and old and old in before):
            return None
        before = bounds.swapped(before, old, new, -1 if edit.get("replace_all") else 1)
    return before


_TOLD_IN_FULL = frozenset({"write_to_file", "replace_file_content", "multi_replace_file_content"})  # what these do can be told, so no word is searched


def _written_for_a_person(paths: list[str], tool_input: dict[str, Any], told: bool = False) -> str | None:
    """The same for a write tool: a kb.toml that comes to declare its KB public or to say otherwise why nothing is confirmed,
    the hook, or the list of a person's answers."""
    added: dict[str, list[str]] = {path: [] for path in paths}
    taken: dict[str, list[str]] = {}  # by a patch
    texts = list(_strings({k: v for k, v in tool_input.items() if str(v) not in paths}))
    patched = False
    for text in texts:
        file = ""
        for line in text.splitlines():
            if found := _PATCHED_FILE_RE.match(line):
                file, patched = found[1], True
                added.setdefault(file, [])
            elif file and line.startswith("+"):
                added[file].append(line[1:])
            elif file and line.startswith("-"):
                taken.setdefault(file, []).append(line[1:])
    for path, lines in added.items():
        name = _basename(path.strip().strip("'\""))
        if _CHECK_FILE_RE.search(path.strip().strip("'\"")):
            return _ONLY_PUSHED_BY_A_PERSON
        if _is_own_list(path):
            return _ONLY_BY_COMMAND
        if not bounds.is_kb_toml(name):
            continue
        try:
            before = Path(path).with_name("kb.toml").read_text(encoding="utf-8")
        except (OSError, ValueError):
            before = ""
        try:
            ways = bounds.readings(tool_input, before)
            if not (told and ways):
                ways.append(None if patched else _after_the_edit(before, tool_input))
        except bounds.TooMuch:
            return _TOO_MUCH
        new = "\n".join(lines if patched else texts)
        touched = "\n".join([new, *taken.get(path, [])])
        # Of an entry of [[open_by_name]], or a value on several lines, a patch names no key: such a patch is not let through there.
        unsure = any(word in touched for word in _PERSONS) or _persons_say(before) is not None and (
            "open_by_name" in before or '"""' in before or "'''" in before)
        if any(unsure if after is None else _persons_say(after) != _persons_say(before) for after in ways):
            return _ONLY_DEFERRED_BY_A_PERSON
        if _declares(before):
            continue  # a person has said so already
        by_word = bool(re.search(r"^[^#\n]*\bpublic\b", new, re.MULTILINE))
        if any(by_word if after is None else _declares(after) for after in ways):  # one bad way is enough
            return _ONLY_PUBLIC_BY_A_PERSON
    return None


# A person's verdict is typed by a person; argparse also accepts the shortened option.
_PERSON_VERDICT_RE = re.compile(
    r"\b(?:review(?:\.py)?['\"]?\s+add\b.*\s--by?(?:-[\w-]*)?|import_items(?:\.py)?\b.*\s--w[\w-]*)(?=[\s=;&|)]|$)", re.DOTALL)


# --- Report-only rule: a knowledge-base agent reads code only for named gaps -----------------

# Claude Code: Agent (older: Task); Codex CLI: spawn_agent; Antigravity: invoke_subagent; Gemini CLI: invoke_agent.
# Seen reaching this hook in a real run: Claude Code's Agent. The other CLIs are not confirmed.
_AGENT_TOOLS = frozenset({"Agent", "Task", "spawn_agent", "invoke_subagent", "invoke_agent"})
_ROLE_KEYS = ("subagent_type", "agent_type", "agent_name", "TypeName", "Role")
_PROMPT_KEYS = ("prompt", "message", "Prompt")
_KB_ROLE_RE = re.compile(r"\bkb-(reader|writer|reviewer)\b")
_KB_WORK_RE = re.compile(r"\bscripts/(?:record|map|review)\.py\b|\bknowledge base\b|지식 ?베이스|위키|지도", re.IGNORECASE)
_OPEN_SPACE_RE = re.compile(r"\bscripts/collab\.py\b.*\bopen-space\b", re.DOTALL)
# gap.<source>/<path>(::<function>)#<kind>:<8 hex>(~<8 hex>); path and function may hold spaces.
GAP_ID_RE = re.compile(r"\bgap\.[^/|\n]+/[^|\n]*?#[\w.-]+:[0-9a-f]{8}(?:~[0-9a-f]{8})?(?![0-9A-Za-z])")
_ROW_RE = re.compile(r"\brow_key\b|\bedge:[^|\n]+\|[^|\n]+\|\S|\bnode:\w[^\s|]*[./]\S")
READS_CODE_RE = re.compile(
    r"\b(?:read|open|inspect|inspecting|reading|browse|scan|grep|search|explore|look (?:at|through|into))\b[^.\n]{0,40}"
    r"\b(?:code|codebase|source files?|sources|source tree|repository|repositories|repos?|controllers?)\b"
    r"|(?:코드|소스|저장소)[^.\n]{0,20}(?:읽|열어|훑|뒤져|살펴)",
    re.IGNORECASE,
)
_NOT_BEFORE_RE = re.compile(r"\b(?:not|never|don't|without|no need to)\b[^.\n]{0,30}$", re.IGNORECASE)
_NOT_AFTER_RE = re.compile(r"^[^.\n]{0,6}(?:지 ?마|지 ?말|지 ?않)")


def reads_code(text: str) -> bool:
    return any(
        not _NOT_BEFORE_RE.search(text[: m.start()]) and not _NOT_AFTER_RE.match(text[m.end() :])
        for m in READS_CODE_RE.finditer(text)
    )


def _agent_starts(tool_name: str, tool_input: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """(role, prompt) of every agent a tool call starts."""
    if tool_name in _SHELL_TOOLS:
        for cmd in bounds.commands(tool_input):
            if _OPEN_SPACE_RE.search(cmd):
                yield cmd, cmd
    elif tool_name in _AGENT_TOOLS:
        listed = tool_input.get("Subagents")
        for spec in listed if isinstance(listed, list) else [tool_input]:
            if isinstance(spec, dict):
                yield tuple(  # type: ignore[misc]
                    " ".join(str(spec[k]) for k in keys if spec.get(k)) for keys in (_ROLE_KEYS, _PROMPT_KEYS)
                )


def judge_agent_start(tool_name: str, tool_input: dict[str, Any]) -> list[tuple[str, str]]:
    """(role, reason) for each knowledge-base agent started; an empty reason means the rule has no objection."""
    verdicts = []
    for role_text, prompt in _agent_starts(tool_name, tool_input):
        named = _KB_ROLE_RE.search(role_text)
        role = named.group(0) if named else "other"
        if not named and not (_KB_WORK_RE.search(prompt) and reads_code(prompt)):
            continue  # ordinary development work is none of this rule's business
        reason = ""
        if role == "kb-reviewer":
            if not _ROW_RE.search(prompt):
                reason = "reviewer started without a row to review"
        elif reads_code(prompt) and not GAP_ID_RE.search(prompt):
            reason = "told to read code without a gap id"
        verdicts.append((role, reason))
    return verdicts


def _recorded_calls(entry: Any) -> Iterator[tuple[str, dict[str, Any]]]:
    """Tool calls in one line of a record: a hook input, or a transcript message with tool_use blocks."""
    if not isinstance(entry, dict):
        raise ValueError("not a JSON object")
    call = entry.get("toolCall")
    if isinstance(call, dict):
        found = [(call.get("name"), call.get("args"))]
    elif "tool_name" in entry:
        found = [(entry["tool_name"], entry.get("tool_input"))]
    else:
        message = entry.get("message")
        blocks = message.get("content") if isinstance(message, dict) else None
        found = [
            (b.get("name"), b.get("input"))
            for b in (blocks if isinstance(blocks, list) else [])
            if isinstance(b, dict) and b.get("type") == "tool_use"
        ]
    for name, args in found:
        if isinstance(name, str) and isinstance(args, dict):
            yield name, args


def replay(path: str) -> int:
    """Run the report-only rule over a JSON Lines record. Prints line numbers and reasons, never the text."""
    judged = hits = unread = 0
    try:
        with open(path, encoding="utf-8") as lines:
            for number, line in enumerate(lines, 1):
                if not line.strip():
                    continue
                try:
                    calls = list(_recorded_calls(json.loads(line)))
                except ValueError:
                    unread += 1
                    continue
                for name, args in calls:
                    for role, reason in judge_agent_start(name, args):
                        judged += 1
                        if reason:
                            hits += 1
                            print(f"line {number}: would block {role}: {reason}")
    except (OSError, UnicodeDecodeError) as exc:
        print(f"FAIL replay {type(exc).__name__}", file=sys.stderr)
        return 2
    print(f"knowledge-base agents started {judged}, would block {hits}, unreadable lines {unread}")
    if not judged:
        print("FAIL replay empty input: no knowledge-base agent was started in this record", file=sys.stderr)
        return 1
    return 0


def _normalize_input(agent: str, data: Any) -> tuple[str, dict[str, Any]]:
    if not isinstance(data, dict):
        raise ValueError("hook input must be a JSON object")
    if agent == "agy":
        tc = data.get("toolCall")
        if not isinstance(tc, dict):
            raise ValueError("agy input missing toolCall object")
        name = str(tc.get("name", ""))
        args = tc.get("args")
        if not isinstance(args, dict):
            args = {}
        return name, args
    name = str(data.get("tool_name", ""))
    inp = data.get("tool_input")
    if not name or not isinstance(inp, dict):
        raise ValueError("hook input missing tool_name or tool_input")
    return name, inp


def _emit(agent: str, decision: str, reason: str = "") -> int:
    if agent in ("agy", "gemini"):
        payload: dict[str, str] = {"decision": decision}
        if reason:
            payload["reason"] = reason
        sys.stdout.write(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        return 0
    if decision == "deny":
        payload_cc = {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }
        sys.stdout.write(json.dumps(payload_cc, ensure_ascii=False, separators=(",", ":")) + "\n")
        sys.stdout.flush()
        sys.stderr.write(reason + "\n")
        sys.stderr.flush()
        return 2
    return 0


def _parse_agent(argv: list[str]) -> str:
    agent = "claude"
    i = 0
    while i < len(argv):
        if argv[i] == "--agent" and i + 1 < len(argv):
            agent = argv[i + 1].strip().lower()
            i += 2
        elif argv[i].startswith("--agent="):
            agent = argv[i].split("=", 1)[1].strip().lower()
            i += 1
        else:
            i += 1
    return agent if agent in ("claude", "codex", "agy", "gemini") else "claude"


def _allow_with_advisory(
    agent: str, data: dict[str, Any], tool_name: str, tool_input: dict[str, Any], folder: str, pre_stderr: bytes = b"",
) -> int:
    if pre_stderr:
        sys.stderr.buffer.write(pre_stderr)
        sys.stderr.flush()
    try:
        from activity import note_start

        note_start(agent, data)
    except Exception:  # noqa: BLE001
        pass
    try:
        from lesson_support import tool_context

        if context := bounds.in_short_time(lambda: tool_context(agent, data, tool_name, tool_input, folder)):
            sys.stdout.buffer.write(context.encode("utf-8") + b"\n")
            sys.stdout.flush()
            return 0
    except (Exception, bounds.Late):  # noqa: BLE001
        pass
    return _emit(agent, "allow")


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args[:1] == ["--replay"]:
        if len(args) != 2:
            print("usage: guard.py --replay <file.jsonl>", file=sys.stderr)
            return 2
        return replay(args[1])
    agent = _parse_agent(args)
    try:
        given = sys.stdin.buffer.read()
        raw = given.decode("utf-8")
        if not raw.strip():
            return _emit(agent, "deny", "guard hook: empty input (fail-closed)")
        data = json.loads(raw)
        tool_name, tool_input = _normalize_input(agent, data)
        if tool_name == "Skill":  # nothing to judge; the lessons note what the conversation has read
            return _allow_with_advisory(agent, data, tool_name, tool_input, str(data.get("cwd") or os.getcwd()))
        if tool_name not in _WRITE_TOOLS | _READ_TOOLS | _SHELL_TOOLS | _AGENT_TOOLS:
            return _emit(agent, "allow")
        folder = str(data.get("cwd") or os.getcwd())
        if bounds.needs_child(args):
            code, out, errors = bounds.ask_child(given, args)
            if code or b'"deny"' in out or b'"permissionDecision": "deny"' in out or b'"permissionDecision":"deny"' in out or errors.startswith(b"BLOCKED:"):
                for stream, said in ((sys.stdout, out), (sys.stderr, errors)):
                    stream.buffer.write(said)
                    stream.flush()
                return code
            return _allow_with_advisory(agent, data, tool_name, tool_input, folder, pre_stderr=errors)
        deny_reason = bounds.in_time(lambda: _evaluate(tool_name, tool_input) or _as_the_plugin(tool_name, tool_input, folder), args)
        if deny_reason:
            return _emit(agent, "deny", deny_reason)
        if bounds.CHILD in args:
            return _emit(agent, "allow")
        return _allow_with_advisory(agent, data, tool_name, tool_input, folder)
    except bounds.Late:
        return _emit(agent, "deny", _TOO_LATE)
    except BaseException as exc:  # noqa: BLE001
        return _emit(agent, "deny", f"guard hook error (fail-closed): {exc}")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:  # noqa: BLE001 - such as a closed stdout
        sys.stderr.write(f"guard hook error (fail-closed): {exc!r}\n")
        raise SystemExit(2) from None
