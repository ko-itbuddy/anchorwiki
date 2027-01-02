"""Logs apart: which log a command means by the folder where it was started, and what no other log takes from there."""

from __future__ import annotations

import json
import unicodedata
from collections.abc import Iterable
from pathlib import Path

from gungye_wiki.adapters.own_log import ApartLog, OwnLog, is_below, read_own_log
from gungye_wiki.adapters.peers import read_list
from gungye_wiki.adapters.system.home_place import expanded_path, user_home
from gungye_wiki.adapters.vcs.trust import settings_dir, shown
from gungye_wiki.application.sources import source_place
from gungye_wiki.domain.source_state import is_read
from scripts._log_lessons import from_home
from scripts._log_shared import command, sources_of_lessons
from scripts._wiring import KBContext, load_kb_context


def folders_of(log: ApartLog) -> str:
    return ", ".join(shown(from_home(Path(one)), 1000) for one in log.folders)


def not_from_here(ctx: KBContext, *, reads: bool) -> str:
    """Why a command that was started in this folder may not use this log; "" when it may."""
    own = read_own_log()
    mine, here = own.of(Path(ctx.kb_dir)), own.apart_at(Path.cwd())
    if isinstance(mine, ApartLog) and mine != here:
        return f"the log {mine.name} is for what is done below {folders_of(mine)}, and is read and written only from there"
    if here and here != mine and not reads:
        return f"this folder belongs to the log {here.name}, and no other log takes anything from here; leave --kb out"
    return ""


def belongs_elsewhere(ctx: KBContext, texts: Iterable[str], places: Iterable[str | Path]) -> str:
    """Why this log may not take these texts and files; "" when none of them is about a folder of a log apart."""
    own, texts, places = read_own_log(), list(texts), [_there(one) for one in places]
    mine = own.of(Path(ctx.kb_dir))
    for one in own.apart:
        if one != mine and (any(map(one.holds, places)) or any(_names(text, folder) for text in texts for folder in (*one.folders, one.kb))):
            return f"it is about a folder of the log {one.name}, and no other log takes anything from there. Start the command in that folder, without --kb"
    return ""


def _there(place: str | Path) -> Path:
    try:
        return Path.cwd() / expanded_path(place)
    except RuntimeError:  # `~name` of nobody
        return Path.cwd() / place


def _names(text: str, folder: str) -> bool:
    """Whether a text has the path of this folder, also with ~ for the home folder, and in whatever letters."""
    text = unicodedata.normalize("NFC", text).replace("\\", "/").casefold()
    for path in {folder, from_home(Path(folder))}:
        path = unicodedata.normalize("NFC", path).replace("\\", "/").casefold()
        _, *behind = text.split(path)
        if any(not rest or not (rest[0].isalnum() or rest[0] in "-_") for rest in behind):
            return True
    return False


def cannot_be_apart(own: OwnLog, place: Path, folder: Path, name: str) -> str:
    """Why the log in `folder` cannot be the one for what is done below `place`; "" when it can."""
    listed = {e.name: Path(e.path).resolve() for e in read_list()}
    main, same = listed.get(own.kb), own.of(folder)
    if folder == main:
        return f"{shown(folder, 1000)} is your own log {own.kb}; name another folder with --kb"
    if name == own.kb or listed.get(name, folder) != folder or any(one.name == name and one != same for one in own.apart):
        return f"another log or knowledge base is called {name}; choose another name with --name"
    for held, what in ((user_home().resolve(), "your home folder"), (settings_dir().resolve(), "the settings of Gungye Wiki"), (main, f"your log {own.kb}")):
        if held and is_below(held, [str(place)]):
            return f"{shown(place, 1000)} holds {what}; name a folder below it"
    for other in own.apart:
        if other != same and (other.holds(place) or other.holds(folder) or any(is_below(Path(one), [str(place), str(folder)]) for one in (*other.folders, other.kb))):
            return f"{shown(place, 1000)} or its log lies in a folder of the log {other.name}, or the other way round"
    if taken := _taken_by_main(own, main, place):
        return f"your log {own.kb} reads from there. Take that out first, and then do this again: {'; '.join(taken)}"
    return ""


def _taken_by_main(own: OwnLog, main: Path | None, place: Path) -> list[str]:
    """The commands that end what the main log reads below this folder."""
    found = [command(None, "repos", "remove", one.name) for one in own.repos if is_below(Path(one.folder), [str(place)])]
    if main and main.is_dir():
        ctx = load_kb_context(str(main), sources="skip")
        found += [
            command(None, "files", "remove", str(raw["name"])) for raw in sources_of_lessons(ctx)
            if is_read(raw) and is_below(Path(source_place(raw, str(ctx.kb_dir), ctx.fs)), [str(place)])]
    return found


def only_for_this_one(ctx: KBContext, place: Path) -> str:
    """Why a log apart may not write lessons into this place; "" when it may. What it learns must not get out by a file that others read."""
    mine = read_own_log().of(Path(ctx.kb_dir))
    if isinstance(mine, ApartLog) and not mine.holds(place):
        return f"the log {mine.name} takes only files of lessons below {folders_of(mine)}, because what is learned there is written into them"
    return ""


def lessons_for_every_project(ctx: KBContext, words: str, files: Iterable[str]) -> str:
    """In a log apart: how to ask for the lessons of the main log, which hold here too; "" when there is nothing to say."""
    own = read_own_log()
    if not isinstance(own.of(Path(ctx.kb_dir)), ApartLog) or not (main := next((Path(e.path) for e in read_list() if e.name == own.kb), None)) or not main.is_dir():
        return ""
    there = load_kb_context(str(main), sources="skip")
    if not any(is_read(raw) and not json.loads(str(raw["settings_json"] or "{}")).get("project") for raw in sources_of_lessons(there)):
        return ""
    names = ",".join(files)
    return command(f"@{own.kb}", "lessons", *([words] if words else []), *(["--files", names] if names else []))
