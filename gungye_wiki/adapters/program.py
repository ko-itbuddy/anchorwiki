"""Which Gungye Wiki this is: several copies of different versions can lie on one computer."""

from __future__ import annotations

import functools
import hashlib
import os
import re
import shlex
import sys
from collections.abc import Callable, Iterable
from pathlib import Path, PurePath

from gungye_wiki import __version__
from gungye_wiki.adapters.system.kind import windows_shells
from gungye_wiki.domain.shell_words import quoted

# Where the programs keep what they installed: the variable that moves their folder, that folder in the home folder
# (GEMINI_CLI_HOME stands for the home folder itself), and the place in it.
_PLUGINS = (
    ("CLAUDE_CONFIG_DIR", ".claude", "plugins"), ("CODEX_HOME", ".codex", "plugins"),
    ("GEMINI_CLI_HOME", "", ".gemini/extensions"), ("", "", ".gemini/config/plugins"),
)
_PLUGIN_TOOLS = (
    ("Claude Code", "CLAUDE_CONFIG_DIR", ".claude", "plugins"),
    ("Codex", "CODEX_HOME", ".codex", "plugins"),
    ("Gemini CLI", "GEMINI_CLI_HOME", "", ".gemini/extensions"),
    ("Antigravity", "", "", ".gemini/config/plugins"),
)
_SKIP_PLUGIN_DIRS = frozenset({".git", ".venv", "__pycache__", "node_modules", "marketplaces"})
_ROOT = Path(__file__).resolve().parents[2]  # the folder of the program that runs


def program_id() -> str:
    """Hash of the installed program: another version may check or index differently."""
    return _hash_of(_ROOT)


@functools.cache  # a process runs the program that it was started with
def _hash_of(root: Path) -> str:
    h = hashlib.sha256(sys.version.encode("utf-8") + b"\0")
    for path in sorted(p for part in ("gungye_wiki", "scripts") for p in (root / part).rglob("*.py")):
        h.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0" + path.read_bytes() + b"\0")
    return h.hexdigest()


def files_id(files: Iterable[str]) -> str:
    """Hash of these files of the program alone, for what depends on nothing else."""
    h = hashlib.sha256()
    for name in sorted(files):
        h.update(name.encode("utf-8") + b"\0" + (_ROOT / name).read_bytes() + b"\0")
    return h.hexdigest()


def _is_word(ch: str) -> bool:
    return ch.isalnum() or ch == "_"


def _rewrite_clone_scripts(text: str) -> str:
    """Rewrites word-bounded `uv run [--extra map|ddl] scripts/<name>.py` to `gye <name>` using plain str ops."""
    out: list[str] = []
    pos = 0
    needle = "uv run "
    while (idx := text.find(needle, pos)) != -1:
        if idx > 0 and _is_word(text[idx - 1]):
            out.append(text[pos:idx + len(needle)])
            pos = idx + len(needle)
            continue
        cur = idx + len(needle)
        while True:
            if text.startswith("--extra map ", cur):
                cur += len("--extra map ")
            elif text.startswith("--extra ddl ", cur):
                cur += len("--extra ddl ")
            else:
                break
        if not text.startswith("scripts/", cur):
            out.append(text[pos:idx + len(needle)])
            pos = idx + len(needle)
            continue
        name_start = cur + len("scripts/")
        name_end = name_start
        while name_end < len(text) and ("a" <= text[name_end] <= "z" or text[name_end] == "_"):
            name_end += 1
        end = name_end + 3
        if (
            name_end > name_start
            and "a" <= text[name_start] <= "z"
            and text.startswith(".py", name_end)
            and (end == len(text) or not _is_word(text[end]))
        ):
            out.append(text[pos:idx])
            out.append(f"gye {text[name_start:name_end]}")
            pos = end
        else:
            out.append(text[pos:idx + len(needle)])
            pos = idx + len(needle)
    out.append(text[pos:])
    return "".join(out)


def _rewrite_place_hint(text: str) -> str:
    """Rewrites `answer.py --place` (not preceded by `/` or word char) to `gye answer --place`."""
    out: list[str] = []
    pos = 0
    needle = "answer.py --place"
    while (idx := text.find(needle, pos)) != -1:
        end = idx + len(needle)
        prev_ok = idx == 0 or (text[idx - 1] != "/" and not _is_word(text[idx - 1]))
        next_ok = end == len(text) or not _is_word(text[end])
        if prev_ok and next_ok:
            out.append(text[pos:idx])
            out.append("gye answer --place")
            pos = end
        else:
            out.append(text[pos:idx + len(needle)])
            pos = end
    out.append(text[pos:])
    return "".join(out)

SHIM_MARK = "gungye-wiki shim, written by scripts/gye.py setup"
LEGACY_SHIM_MARK = "anchorwiki shim, written by scripts/anc.py setup"
SHIM_IS_SAFE = "looks for uv in full folders of PATH only"  # a start file without this line may start a `uv` of the open folder


def kind_of(root: Path) -> str:
    root = root.resolve()
    places = [Path.home() / folder / place for _, folder, place in _PLUGINS]
    places += [Path(os.environ[name]) / place for name, _, place in _PLUGINS if os.environ.get(name)]
    if any(root.is_relative_to(place.resolve()) for place in places):
        return "plugin"
    return "clone" if (root / ".git").exists() else "copy"


def starter(root: PurePath, windows: bool | None = None) -> str:
    """What starts the program from any folder. Never `uv run` without `--project`: it starts the Python of a `.venv`
    that lies in the folder of whoever pastes the line, and that one may be a stranger's."""
    windows = windows_shells(windows)
    return f"{'&' if windows else 'sh'} {quoted(str(root / 'scripts' / ('gye.cmd' if windows else 'gye')), windows)}"


def terminal_line(rest: str, root: Path = _ROOT, windows: bool | None = None) -> str:
    """`gye <rest>` as a person can paste it into a terminal window of their own: from any folder, and with the settings of the program
    that says it. `rest` is written as it is: `quoted` what is in it."""
    windows = windows_shells(windows)
    settings = os.environ.get("GUNGYE_WIKI_CONFIG_DIR")
    if not settings and _installed_starts(root):
        return f"gye {rest}"
    line = f"{starter(root, windows)} {rest}"
    if not settings:
        return line
    folder = quoted(os.path.abspath(settings), windows)
    return f"$env:GUNGYE_WIKI_CONFIG_DIR = {folder}; {line}" if windows else f"GUNGYE_WIKI_CONFIG_DIR={folder} {line}"


def _installed_starts(root: Path) -> bool:
    """Whether the `gye` of PATH is the start file of this very program."""
    from gungye_wiki.adapters.system.on_path import on_path  # not above: its import changes the PATH of the process

    if not (found := on_path("gye")) or not (target := shim_target(Path(found))):
        return False
    return Path(target).resolve() == root.resolve() and shim_is_safe(Path(found))


def as_commands_for(root: Path, text: str) -> str:
    """Rewrites clone-only `uv run scripts/<name>.py` and `answer.py --place` hints to `gye <name>` outside a clone."""
    if kind_of(root) == "clone":
        return text
    return _rewrite_place_hint(_rewrite_clone_scripts(text))


def installed_plugins(home_dir: Path | None = None) -> list[tuple[str, Path, str]]:
    """Installed Gungye Wiki plugins, without retired AnchorWiki installations."""
    return _installed_plugins(version_in, home_dir)


def legacy_installed_plugins(home_dir: Path | None = None) -> list[tuple[str, Path, str]]:
    """Installed AnchorWiki plugins eligible for removal."""
    return _installed_plugins(legacy_version_in, home_dir)


def _installed_plugins(version_at: Callable[[Path], str], home_dir: Path | None = None) -> list[tuple[str, Path, str]]:
    """Installed Gungye Wiki plugin folders on this computer: `(tool, resolved_dir, version)`."""
    seen: set[tuple[str, Path]] = set()
    found: list[tuple[str, Path, str]] = []
    for tool, env_name, folder, place in _PLUGIN_TOOLS:
        roots = [(home_dir if home_dir is not None else Path.home()) / folder / place]
        if home_dir is None and env_name and os.environ.get(env_name):
            roots.append(Path(os.environ[env_name]) / place)
        for root in roots:
            if not root.is_dir():
                continue
            pending: list[tuple[Path, int]] = [(root, 0)]
            while pending:
                current, depth = pending.pop()
                if current.is_symlink():
                    continue
                if depth > 0 and (current / ".orphaned_at").exists():
                    continue
                if depth > 0 and (ver := version_at(current)):
                    resolved = current.resolve()
                    if not resolved.is_relative_to(root.resolve()):
                        continue
                    key = (tool, resolved)
                    if key not in seen:
                        seen.add(key)
                        found.append((tool, resolved, ver))
                    continue
                if depth >= 5:
                    continue
                try:
                    children = sorted(current.iterdir())
                except OSError:
                    continue
                for child in children:
                    if child.is_dir() and not child.is_symlink() and child.name not in _SKIP_PLUGIN_DIRS:
                        pending.append((child, depth + 1))
    return sorted(found, key=lambda item: (item[0], str(item[1])))


def program_line(root: Path) -> str:
    kind = kind_of(root)
    return f"Gungye Wiki {__version__} ({f'copy at {root.resolve()}' if kind == 'copy' else kind})"


def log_command(root: Path, folder: str, home: Path | None = None) -> str:
    """How the work log is called in `folder` so that a copy no older than the one at `root` answers: a text of this copy may name what an older
    one does not know. Read from files alone, for a hook.
    """
    if kind_of(root) == "clone":
        return "uv run scripts/log.py" if Path(folder).resolve() == root.resolve() else f"{starter(root)} log"
    other = shim_target((home or Path.home()) / ".local" / "bin" / ("gye.cmd" if windows_shells() else "gye"))
    if other and _numbers(version_in(Path(other))) < _numbers(version_in(root)):
        return f"{starter(root)} log"
    return "gye log"


def _numbers(version: str) -> tuple[int, ...]:
    """`0.10.3` as (0, 10, 3); nothing for a version that cannot be read, which counts as the oldest."""
    parts = version.split(".")
    return tuple(map(int, parts)) if all(part.isdecimal() for part in parts) else ()


def version_in(root: Path) -> str:
    """The version of the Gungye Wiki in a folder, read and not run; "" when there is none."""
    return _version_in(root, "gungye_wiki", "gye.py")


def legacy_version_in(root: Path) -> str:
    return _version_in(root, "kagkit", "anc.py")


def _version_in(root: Path, package: str, entrypoint: str) -> str:
    try:
        base = root.resolve()
        init_dir, scripts_dir = root / package, root / "scripts"
        init_file, starter_file = init_dir / "__init__.py", scripts_dir / entrypoint
        if any(p.is_symlink() for p in (init_dir, init_file, scripts_dir, starter_file)):
            return ""
        if not (init_file.is_file() and starter_file.is_file()):
            return ""
        if not (init_file.resolve().is_relative_to(base) and starter_file.resolve().is_relative_to(base)):
            return ""
        text = init_file.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        return ""
    found = re.search(r'^__version__ = "([0-9A-Za-z.]{1,40})"$', text, re.MULTILINE)
    return found[1] if found else ""


def shim_is_safe(path: Path) -> bool:
    try:
        return SHIM_IS_SAFE in path.read_text(encoding="utf-8")[:300]
    except (OSError, UnicodeDecodeError):
        return False


def legacy_shim(*, windows: bool | None = None, home_dir: Path | None = None) -> Path:
    home = Path.home() if home_dir is None else home_dir
    return home / ".local" / "bin" / ("anc.cmd" if windows_shells(windows) else "anc")


def is_legacy_shim(path: Path) -> bool:
    try:
        if path.is_symlink() or not path.is_file():
            return False
        with path.open(encoding="utf-8", errors="replace") as handle:
            return LEGACY_SHIM_MARK in handle.read(300)
    except OSError:
        return False


def shim_target(path: Path, *, include_legacy: bool = False) -> str | None:
    """The folder that a file written by `gye setup` starts; "" when it names none, None when it is no file of ours."""
    try:
        text = path.read_text(encoding="utf-8") if not path.is_symlink() and path.is_file() else ""
    except (OSError, UnicodeDecodeError):
        return None
    if SHIM_MARK not in text[:300] and not (include_legacy and LEGACY_SHIM_MARK in text[:300]):
        return None
    if windows := re.search(r'--project "([^"]+)"', text):
        return windows[1]
    try:
        words = next((shlex.split(line) for line in text.splitlines() if line.startswith("exec ")), [])
    except ValueError:
        return ""
    return next((after for word, after in zip(words, words[1:]) if word == "--project"), "")
