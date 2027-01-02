"""The program as install.sh installs it: `<home>/versions/X.Y.Z`, with what belongs to it beside `versions`.

Each version has a folder of its own, so a new one never changes the files of a command that runs. The command `gye`
names the folder that is used.
"""

from __future__ import annotations

import os
import time
from collections.abc import Iterator, Mapping
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path

from gungye_wiki.adapters.system.file_lock import try_lock
from gungye_wiki.adapters.system.home_place import data_setting, usual_data_folder
from gungye_wiki.adapters.system.on_path import is_full
from gungye_wiki.domain.signs import is_number

SHIPPED = ".shipped"  # the paths that came in the archive, written by install.sh
_AUTO = "auto-update-is-on"
_CHECKED = "last-check"
_LAST = "last-update.txt"
_NEWS = "news.txt"  # what the last automatic update did, until a command has said it
_DAY = 24 * 60 * 60


def _is_example_db(path: str) -> bool:
    parts = path.split("/")
    return len(parts) == 4 and parts[0] == "examples" and parts[2] == "kb" and parts[3].startswith("kb.db")


def number(version: str) -> tuple[int, int, int] | None:
    parts = version.split(".")
    return (int(parts[0]), int(parts[1]), int(parts[2])) if len(parts) == 3 and all(is_number(part, 9) for part in parts) else None


def home_of(root: Path) -> Path | None:
    """The folder of the installation that this program belongs to; None for a clone, a plugin or a copy."""
    if number(root.name) and root.parent.name == "versions" and (root / SHIPPED).is_file():
        return root.parent.parent
    return None


def latest_version_dir(home: Path) -> Path | None:
    """The highest installed version folder under `<home>/versions` that holds `.shipped` and `scripts/self.py`."""
    versions = home / "versions"
    if not versions.is_dir():
        return None
    found: list[tuple[tuple[int, int, int], Path]] = []
    try:
        children = list(versions.iterdir())
    except OSError:
        return None
    for child in children:
        if child.is_symlink() or not child.is_dir():
            continue
        num = number(child.name)
        if num is not None and (child / SHIPPED).is_file() and (child / "scripts" / "self.py").is_file():
            found.append((num, child))
    return max(found, key=lambda item: item[0])[1] if found else None


def installed_home(env: Mapping[str, str] | None = None, home_dir: Path | None = None) -> Path | None:
    """The installed `<GUNGYE_WIKI_HOME or ~/.local/share/gungye-wiki>/program` folder on this computer, if present."""
    source = os.environ if env is None else env
    if raw := data_setting(source).strip():
        if not is_full(raw):
            return None
        base = Path(raw)
    else:
        base = usual_data_folder(home_dir)
    program = base / "program"
    return program if latest_version_dir(program) is not None else None


@contextmanager
def _locked(path: Path, shared: bool, wait: float) -> Iterator[bool]:
    """Gives False when another process holds it for longer than `wait` seconds, or when it cannot be written."""
    try:
        file = path.open("a+b")
    except OSError:
        yield False
        return
    with file:
        end = time.monotonic() + wait
        try:
            while not try_lock(file, shared):
                if time.monotonic() >= end:
                    yield False
                    return
                time.sleep(0.05)
        except OSError:  # a disk without locks
            yield False
            return
        yield True


@contextmanager
def command_runs(home: Path) -> Iterator[None]:
    """While this is held, no other version is put in place and no folder is deleted."""
    with _locked(home / "commands.lock", shared=True, wait=20):
        yield


def no_command_runs(home: Path, wait: float) -> AbstractContextManager[bool]:
    return _locked(home / "commands.lock", shared=False, wait=wait)


def only_one_update(home: Path) -> AbstractContextManager[bool]:
    return _locked(home / "update.lock", shared=False, wait=0)


def auto_is_on(home: Path) -> bool:
    return (home / _AUTO).is_file()


def set_auto(home: Path, on: bool) -> None:
    if on:
        (home / _AUTO).write_text("", encoding="utf-8")
    else:
        (home / _AUTO).unlink(missing_ok=True)


def update_is_due(home: Path) -> bool:
    if not auto_is_on(home):
        return False
    try:
        return not 0 <= time.time() - (home / _CHECKED).stat().st_mtime < _DAY
    except OSError:
        return True


def checked_now(home: Path) -> None:
    (home / _CHECKED).write_text("", encoding="utf-8")
    os.utime(home / _CHECKED)


def tell_later(home: Path, text: str) -> None:
    for name in (_LAST, _NEWS):
        (home / name).write_text(text + "\n", encoding="utf-8")


def take_news(home: Path) -> str:
    try:
        text = (home / _NEWS).read_text(encoding="utf-8").strip()
        (home / _NEWS).unlink()
    except OSError:
        return ""
    return text


def last_update(home: Path) -> str:
    try:
        return (home / _LAST).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def not_shipped(root: Path) -> list[str]:
    """The files in the folder of a version that did not come with it, such as a knowledge base that somebody made there.
    What the program makes there itself does not count: `.venv`, compiled files, the databases of the examples."""
    shipped = set((root / SHIPPED).read_text(encoding="utf-8-sig").splitlines()) | {SHIPPED}
    found = []
    for folder, folders, files in os.walk(root):
        inside = Path(folder).relative_to(root)
        folders[:] = [f for f in folders if f != "__pycache__" and not (f == ".venv" and inside == Path())]
        for name in files:
            path = (inside / name).as_posix()
            if path not in shipped and not _is_example_db(path):
                found.append(path)
    return sorted(found)
