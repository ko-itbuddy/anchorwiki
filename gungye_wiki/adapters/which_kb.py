"""Which KB a command means: a folder, a name on the user's own list, or for a question the default.

A name is looked up on that list and nowhere else: anyone can give a folder any name and any id.
"""

from __future__ import annotations

import json
import os
import tomllib
from dataclasses import dataclass, field, replace
from pathlib import Path

from gungye_wiki.adapters.peers import read_identity, read_list, replace_file
from gungye_wiki.adapters.seen_kbs import seen_or_searched
from gungye_wiki.adapters.system.home_place import expanded, user_home
from gungye_wiki.adapters.vcs.trust import in_powershell, make_settings_dir, only_mine, quoted, settings_dir, shown
from gungye_wiki.domain.peers import ListedKB, problem_with

ASK = "say which KB: --kb <folder or name>"
_HERE = "the KB of this folder"
_OTHER = "Another default: uv run scripts/gye.py default <name>. No default any more: uv run scripts/gye.py default --none"
_OTHER_HERE = "Another one, in that folder: uv run scripts/gye.py default <name> --here. None any more: uv run scripts/gye.py default --none --here"


class WhichKBError(ValueError):
    """The call does not say which KB, or says it in a way that means none or two."""


class ChosenKB(str):
    """The folder, as a text that every command takes; `why` is empty for the folder `kb` that lies here."""

    label: str
    why: str
    note: str

    def __new__(cls, folder: str, label: str = "", why: str = "", note: str = "") -> ChosenKB:
        self = super().__new__(cls, folder)
        self.label, self.why, self.note = label or folder, why, note
        return self


@dataclass(frozen=True)
class Defaults:
    everywhere: str = ""
    here: dict[str, str] = field(default_factory=dict)  # folder -> name, for it and what lies in it


def defaults_file() -> Path:
    """Not in the list of KBs: a program that knows only the list refuses that file when anything else stands in it."""
    return settings_dir() / "defaults.toml"


def read_defaults() -> Defaults:
    """Keys that a later version may write are left alone."""
    file = defaults_file()
    try:
        if not (only_mine(file) and only_mine(file.parent)):
            raise WhichKBError(f"{file} can be written by others, so it does not say what you chose: take that right away")
        data = tomllib.loads(file.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return Defaults()
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as exc:
        raise WhichKBError(f"{file} cannot be read: {exc}") from exc
    everywhere, here = data.get("default", ""), data.get("here", {})
    if (everywhere and problem_with("name", everywhere)) or not isinstance(everywhere, str) or not isinstance(here, dict) or any(
        not os.path.isabs(folder) or problem_with("name", name) for folder, name in here.items()
    ):
        raise WhichKBError(f'{file} needs default = "<name>" and under [here] lines "<whole path>" = "<name>"')
    return Defaults(everywhere, here)


def write_defaults(new: Defaults) -> None:
    lines = ["# Which KB answers when none is named, written by `gye default`. Commands that write never use it."]
    if new.everywhere:
        lines.append(f"default = {json.dumps(new.everywhere)}")
    lines += ["", "[here]", *(f"{json.dumps(folder, ensure_ascii=False)} = {json.dumps(name)}" for folder, name in sorted(new.here.items()))]
    file = defaults_file()
    make_settings_dir()
    replace_file(file, "\n".join(lines) + "\n", mode=0o600)


def _listed() -> tuple[ListedKB, ...]:
    try:
        return read_list()
    except ValueError as exc:
        raise WhichKBError(f"your list of knowledge bases cannot be used: {exc}") from exc


def _calls_itself(folder: str) -> str:
    try:
        return read_identity(Path(folder)).name
    except (OSError, ValueError):
        return ""


def _seen_at(what: str, otherwise: str, **said: str) -> str:
    """Where a KB of this name or id was seen. Only told: whoever reads it decides, since both can be copied."""
    places = [kb.path for kb in seen_or_searched() if all(getattr(kb, key) == value for key, value in said.items())]
    if not places:
        return otherwise
    if len(places) > 1:
        return f"{what} was seen in {len(places)} folders: uv run scripts/peers.py list --copies"
    return f"{what} was seen at {places[0]}. If that is the one{in_powershell(places[0])}: uv run scripts/peers.py add {quoted(places[0])}"


def _by_name(name: str) -> ChosenKB:
    listed = _listed()
    entry = next((kb for kb in listed if kb.name == name), None)
    if entry is None:
        if earlier := next((kb.name for kb in listed if name and _calls_itself(kb.path) == name), ""):
            raise WhichKBError(f"{name} is listed as {earlier}, its earlier name: write {earlier}, or remove it and add it again (scripts/peers.py)")
        names = ", ".join(kb.name for kb in listed) or "empty"
        add = _seen_at("One that calls itself so", "To put a KB on it: uv run scripts/peers.py add <its folder>", name=name)
        said = f"{shown(name)} is not on your list ({names}). {add}"
        if not problem_with("name", name):
            said += f" To make a new one here: uv run scripts/init.py --pack <pack> --kb {quoted(f'./{name}')}"
        raise WhichKBError(said)
    if not (Path(entry.path) / "kb.toml").exists():
        now = _seen_at("A copy with its id", "If it was moved: uv run scripts/peers.py add <its folder now>", id=entry.id)
        raise WhichKBError(f"{name}: {entry.path} is gone or holds no kb.toml. {now}")
    try:
        who = read_identity(Path(entry.path))
    except (OSError, ValueError) as exc:
        raise WhichKBError(f"{name}: {shown(exc, 300)}") from exc
    if who.id != entry.id:
        now = _seen_at(" The one on your list", "", id=entry.id)
        raise WhichKBError(f"{name}: another KB lies in {entry.path} now (its id differs). If that is right: scripts/peers.py remove {name}, then add it again.{now}")
    note = f"{name} calls itself {who.name or 'nothing'} now; your list keeps the earlier name until you remove it and add it again"
    return ChosenKB(entry.path, name, "--kb", "" if who.name == name else note)


def _named(written: str) -> ChosenKB:
    if written.startswith("@"):
        return _by_name(written[1:])
    if problem_with("name", written):  # it has a / or a \, begins with . or ~, or is no name for another reason
        return ChosenKB(expanded(written) if written.startswith("~") else written, written, "--kb")
    if (Path(written) / "kb.toml").exists():
        try:
            other = next((kb.path for kb in read_list() if kb.name == written), "")
        except ValueError:
            other = ""  # who names a folder needs no list
        if other and Path(other).resolve() != Path(written).resolve():
            raise WhichKBError(f"{written} is the folder ./{written} and also your listed KB {written} ({other}). Write ./{written} or @{written}")
        return ChosenKB(written, why="--kb")
    if Path(written).is_dir():
        try:
            return _by_name(written)
        except WhichKBError:
            return ChosenKB(written, why="--kb")  # the command says what the folder lacks
    return _by_name(written)


def kb_of_folder(folder: Path) -> str:
    """The KB of the repository that `folder` lies in: `kb/` or the folder itself, the nearest one upwards.

    Outside a repository only the folder itself is looked at, and nothing above the home folder ever is:
    a KB further up may be anybody's.
    """
    home, way = user_home().resolve(), [folder, *folder.parents]
    top = next((i for i, place in enumerate(way) if (place / ".git").exists()), 0)
    for place in way[: top + 1]:
        if found := next((kb for kb in (place / "kb", place) if (kb / "kb.toml").is_file()), None):
            return str(found)
        if place == home:
            break
    return ""


def _listed_name(folder: Path) -> str:
    """The name on the list of the KB that lies in this folder, "" when it is not listed. Who stands in a folder needs no list."""
    try:
        there = [kb for kb in read_list() if Path(kb.path).resolve() == folder.resolve()]
        return there[0].name if there and read_identity(folder).id == there[0].id else ""
    except (OSError, ValueError):
        return ""


def forget_default(name: str) -> list[str]:
    """Takes back every default that is this name. Returns the folders it was set for, "" for the one that counts everywhere."""
    before = read_defaults()
    of_folders = [folder for folder, kb in before.here.items() if kb == name]
    of_all = [""] if before.everywhere == name else []
    if of_all or of_folders:
        write_defaults(replace(
            before, everywhere="" if of_all else before.everywhere, here={folder: kb for folder, kb in before.here.items() if kb != name}))
    return of_all + of_folders


def _default(folder: Path) -> ChosenKB:
    if near := kb_of_folder(folder):
        return ChosenKB(near, _listed_name(Path(near)) or near, _HERE)
    chosen = read_defaults()
    for name, why, option in (
        (next((chosen.here[str(p)] for p in (folder, *folder.parents) if str(p) in chosen.here), ""), "set for this folder", " --here"),
        (chosen.everywhere, "default", ""),
    ):
        if name:
            try:
                kb = _by_name(name)
            except WhichKBError as exc:
                raise WhichKBError(
                    f"your default{' for this folder' if option else ''}: {exc}. {_OTHER_HERE if option else _OTHER}") from exc
            return ChosenKB(kb, name, why, kb.note)
    raise WhichKBError(f"{ASK}. For questions a default can be set: uv run scripts/gye.py default <name>")


def choose(written: str | None, may_default: bool) -> ChosenKB:
    """`written`: what stands after `--kb`, None when it was not given. Raises `WhichKBError`."""
    if written is not None:
        return _named(written)
    if Path("kb").is_dir():  # the folder that lies here goes before every default
        name = _listed_name(Path("kb")) if may_default else ""
        return ChosenKB("kb", name, _HERE if name else "")
    if may_default:
        return _default(Path.cwd().resolve())
    raise WhichKBError(ASK)
