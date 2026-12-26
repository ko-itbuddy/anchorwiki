"""`.state` belongs to one machine. What someone else put there must not pass for what this one wrote.

A waiting write in it replaces the dumps, and git shows only the dumps to a reviewer. The times of the last fetch
stand there too. So nothing in it is used while git tracks any of it, and a write that waits is finished without a
question only where git can say that it did not come from there.
"""

from __future__ import annotations

import hashlib
import os
import unicodedata
from collections.abc import Iterator
from pathlib import Path

from kagkit.adapters.system.any_link import is_link
from kagkit.adapters.state_lock import state_lock
from kagkit.adapters.vcs import git_facts
from kagkit.adapters.vcs.git_env import run_git
from kagkit.adapters.vcs.inside import is_inside
from kagkit.adapters.vcs.trust import Question, how_to_accept, how_to_trust, is_trusted, shown, spelled
from kagkit.domain.shell_words import in_powershell, quoted
from kagkit.domain.table_files import name_of, name_staged, staged_as

STATE = ".state"


def journal_of(kb_dir: Path) -> Path:
    return kb_dir / STATE / "dumps-journal"


def waits(kb_dir: Path) -> bool:
    """Whether a committed write is there that was not moved to its end."""
    return (journal_of(kb_dir) / "COMMIT").exists()


def ignored(kb_dir: Path, path: Path) -> bool:
    """Whether git leaves `path`, a place in the KB, out of its commits. True outside a repository: nothing takes it in there."""
    real = kb_dir.resolve()
    if not any((folder / ".git").exists() for folder in (real, *real.parents)):
        return True
    # Git takes no literal pathspec here; the path is made of names of this program, so it holds no pattern.
    done = run_git(real, ["check-ignore", "-q", "--", path.relative_to(kb_dir).as_posix()], {"GIT_LITERAL_PATHSPECS": "0"})
    if done.returncode in (0, 1):
        return done.returncode == 0
    said = done.stderr.decode("utf-8", errors="replace") if isinstance(done.stderr, bytes) else str(done.stderr)
    if "not a git repository" in said:
        return True
    raise ValueError(f"git cannot say whether it leaves {path.relative_to(kb_dir).as_posix()} out (exit code {done.returncode})")


def refuse_foreign_state(kb_dir: Path) -> None:
    """ValueError, on one line, when git tracks anything in `.state` or a link in it leads out of the KB."""
    place = kb_dir / STATE
    if tops := sorted({name.split("/")[0] for name in _tracked(kb_dir) or () if _is_state(name.split("/")[0])}):
        kb = str(kb_dir)
        tops += _store_files(kb_dir)
        raise ValueError(  # the command stands last and without marks: a folder can be named so that it ends them
            "git tracks files in the .state folder of this knowledge base, which belongs to one machine only. A write that waits there "
            "would replace the dumps unseen, so nothing in it was read. Add the lines .state/, kb.db and kb.db-* to the file .gitignore in the folder of the knowledge base, run the command at the end of this line, "
            "which leaves the files on the disk, commit, and run fetch.py, because the fetch times in it may be those of someone else"
            + in_powershell(kb, *tops) + ": " + " ".join(["git -C", quoted(kb), "rm -r --cached --", *map(quoted, tops)])
        )
    if place.is_dir():
        real = place.resolve()  # the folder itself may lie elsewhere when the user accepted that
        for path in _below(place):
            if not (is_inside(real, path) or is_inside(kb_dir, path)):
                raise ValueError(f"{spelled(path)} is a link that leads out of the knowledge base; delete the link, nothing in the folder was read")


def tracked_store(kb_dir: Path) -> str:
    """The command that takes the search database out of git and leaves it on the disk. Empty when git does not track it."""
    kb, names = str(kb_dir), _store_files(kb_dir)
    return " ".join(["git -C", quoted(kb), "rm --cached --", *map(quoted, names)]) + in_powershell(kb, *names) if names else ""


def _store_files(kb_dir: Path) -> list[str]:
    return sorted(name for name in _tracked(kb_dir) or () if name == "kb.db" or name.startswith("kb.db-"))


def _below(folder: Path) -> Iterator[Path]:
    """All that lies in the folder. A write of another session may take some of it away meanwhile."""
    def failed(problem: OSError) -> None:
        if not isinstance(problem, FileNotFoundError):
            raise problem

    for top, folders, files in os.walk(folder, onerror=failed):
        yield from (Path(top) / name for name in (*folders, *files))


def journal_question(kb_dir: Path) -> Question | None:
    """What to ask before a waiting write is finished. None: there is none, git shows that it was made here, or it is no
    journal of this program, which whoever would move it refuses."""
    if not waits(kb_dir) or is_link(journal_of(kb_dir)):
        return None
    with state_lock(kb_dir.resolve(), shared=True):  # a write that goes on now is over then, and leaves nothing
        return _question(kb_dir) if waits(kb_dir) else None


def _question(kb_dir: Path) -> Question | None:
    journal = journal_of(kb_dir)
    files = sorted(journal.iterdir())
    if any(path.is_symlink() or not path.is_file() for path in files) or _made_here(kb_dir):
        return None
    told = hashlib.sha256()
    for path in files:
        told.update(f"{path.name}\0{hashlib.sha256(path.read_bytes()).hexdigest()}\0".encode("utf-8", "surrogatepass"))
    named = {name_of(name) for name, _ in _entries(journal)} | {name_staged(path.name) for path in files}
    names = ", ".join(shown(name, 40) for name in sorted(name for name in named if name)) or "no table"
    return Question(kb_dir.resolve(), (f"finish the write {told.hexdigest()}",), (
        f"an unfinished write waits in {spelled(journal)} and would replace dumps of this knowledge base ({names}). A command that was cut "
        "off leaves one, but whoever gave you this folder may have put it there, and git cannot tell. " + _if_not_known(journal)
    ))


def _entries(journal: Path) -> list[tuple[str, bool]]:
    """The files that the waiting write is about, and whether it takes them away."""
    lines = (journal / "COMMIT").read_text(encoding="utf-8", errors="replace").splitlines()
    return [(said[0], said[2:] == ["-"]) for line in lines if (said := line.split())]


def _if_not_known(journal: Path) -> str:
    """What deleting the folder does: nothing to the dumps, unless a part of the write is in them already."""
    names = [name for name, goes in _entries(journal) if not goes]  # the files that go do so after the last of these has come
    waiting = [name for name in names if (journal / staged_as(name)).is_file()]
    if not waiting or len(waiting) == len(names):
        return "If you do not know it, do not accept it and delete that folder: the dumps stay as they are."
    there, rest = (", ".join(shown(name, 40) for name in some) for some in ([name for name in names if name not in waiting], waiting))
    return (
        f"A part of it is in the dumps already ({there}); the rest is only in that folder ({rest}). If a command of yours was "
        "cut off here, finish the write first: accept it. Deleting the folder loses the rest, and a row that the write took from one file to "
        "another can be gone for good. If you do not know it, do not accept it, and compare the dumps with a copy that you trust before you "
        "delete anything.")


def open_journal_question(kb_dir: Path) -> list[Question]:
    asked = journal_question(kb_dir)
    return [asked] if asked and not is_trusted(asked.folder, asked.facts) else []


def refuse_unknown_journal(kb_dir: Path) -> None:
    """Before a waiting write is finished: ValueError unless it was made here or the user accepted it."""
    refuse_foreign_state(kb_dir)
    for asked in open_journal_question(kb_dir):
        raise ValueError(f"{asked.why}\n{how_to_accept(kb_dir)}\n{how_to_trust(asked.folder, asked.facts)}")


def _is_state(name: str) -> bool:
    """As a file system may take it: some ignore case, and characters that nobody sees."""
    return "".join(c for c in name if unicodedata.category(c) != "Cf").casefold() == STATE


def _tracked(kb_dir: Path) -> list[str] | None:
    """The files of the KB in git, from the folder of the KB on. None outside a repository."""
    real = kb_dir.resolve()
    if not any((folder / ".git").exists() for folder in (real, *real.parents)):
        return None
    names = _asked(real, ["ls-files", "-z"])
    git_facts.know(("tracked", real), names)
    return names


def tracked_once(kb_dir: Path) -> list[str] | None:
    """As `_tracked`, asked once in a command. Not for the check of `.state`, which asks anew each time."""
    return git_facts.once(("tracked", kb_dir.resolve()), lambda: _tracked(kb_dir))


def _made_here(kb_dir: Path) -> bool:
    """Git keeps the dumps of this KB and never had anything of its `.state`: then the write came from no one else.

    The history counts, because taking a tracked journal out of git leaves it on the disk.
    """
    if not any(name.split("/")[0] == "dumps" for name in _tracked(kb_dir) or ()):
        return False
    ever = _asked(kb_dir.resolve(), ["log", "--all", "--full-history", "-m", "--name-only", "-z", "--format=%x00", "--", "."])
    return ever is not None and not any(_is_state(part) for name in ever for part in name.strip("\n").split("/"))


def _asked(folder: Path, args: list[str]) -> list[str] | None:
    """None when git finds no repository: a folder `.git` can be empty."""
    try:
        done = run_git(folder, args)
    except OSError as exc:
        raise ValueError(f"git cannot be asked what it tracks in {spelled(folder)} ({type(exc).__name__})") from None
    if done.returncode:
        if done.stderr.startswith(b"fatal: not a git repository"):  # git_env() has git speak English
            return None
        why = shown(done.stderr.decode("utf-8", "replace").strip(), 300)
        raise ValueError(f"git does not say what it tracks in {spelled(folder)}: {why}")
    return [name for name in done.stdout.decode("utf-8", "surrogateescape").split("\0") if name.strip("\n")]
