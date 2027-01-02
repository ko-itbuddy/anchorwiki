"""The user's home and our places in it, and whether a path lies below a folder.

Every program asks here: no other module asks for the home or joins these paths itself. `install.sh`,
`install.ps1` and the hooks run alone and keep their own lines."""

from __future__ import annotations

import os
from collections.abc import Iterable, Mapping
from pathlib import Path


def user_home() -> Path:
    """The home as this process is told it."""
    return Path.home()


def expanded(written: str) -> str:
    """A path as a person writes it, `~` taken for the home."""
    return os.path.expanduser(written)


def expanded_path(written: str | Path) -> Path:
    return Path(written).expanduser()


def home_of(env: Mapping[str, str]) -> Path:
    """The home that a program started with these variables is told, as git reads it."""
    return Path(env.get("HOME") or os.path.expanduser("~"))


def moved_folder(variable: str, usual: str) -> Path:
    """A folder of the home that a variable may move elsewhere."""
    return Path(os.environ.get(variable) or user_home() / usual)


def moved_home(variable: str) -> Path:
    """The home of a program whose variable stands for the home folder itself."""
    return Path(os.environ.get(variable) or user_home())


def config_folder(home: Path) -> Path:
    """Where programs keep their settings in a home, ours and other programs' alike."""
    return home / ".config"


def settings_setting(env: Mapping[str, str] | None = None) -> str | None:
    """The settings folder as the variable names it, when it is set."""
    return (os.environ if env is None else env).get("GUNGYE_WIKI_CONFIG_DIR")


def settings_folder(env: Mapping[str, str] | None = None, home: Path | None = None) -> Path:
    base = settings_setting(env)
    return Path(base) if base else usual_settings_folder(home)


def usual_settings_folder(home: Path | None = None) -> Path:
    return config_folder(user_home() if home is None else home) / "gungye-wiki"


def cache_folder() -> Path:
    return moved_folder("GUNGYE_WIKI_CACHE_DIR", ".cache/gungye-wiki")


def data_setting(env: Mapping[str, str] | None = None) -> str:
    """The data folder as the variable names it, or nothing. Each caller says what it takes."""
    return (os.environ if env is None else env).get("GUNGYE_WIKI_HOME", "")


def usual_data_folder(home: Path | None = None) -> Path:
    """Where the program and what it installs lie when no variable says otherwise."""
    return (user_home() if home is None else home) / ".local" / "share" / "gungye-wiki"


def command_folder(home: Path | None = None) -> Path:
    return (user_home() if home is None else home) / ".local" / "bin"


def command_file(windows: bool, home: Path | None = None, name: str = "gye") -> Path:
    """Where the command that a person types lies."""
    return command_folder(home) / (f"{name}.cmd" if windows else name)


def holds_home(folder: Path) -> bool:
    """Whether the home lies in this folder, or is it. The folder is given by its real name."""
    return user_home().resolve().is_relative_to(folder)


def same_place(one: Path, other: Path) -> bool:
    """Whether two paths name one thing, in whatever letters and through whatever links."""
    try:
        return one == other or os.path.samefile(one, other)
    except OSError:
        return False


def any_below(places: Iterable[Path], folders: Iterable[Path]) -> bool:
    """Whether one of the places, or a folder above it, is one of the folders."""
    ways = [way for place in places for way in (place, *place.parents)]
    return any(same_place(way, folder) for folder in folders for way in ways)


def under_home(path: Path, home: Path) -> Path | None:
    """The path written from the home's real name, or None when it does not lie in the home.

    The home may be reached by another name: through a link to it or above it (`/home` -> `/var/home`), or on
    Windows in other letter case or as a short name. Links below the home stay as written, for the checks there."""
    written, real = Path(os.path.abspath(path)), home.resolve()
    if written.is_relative_to(real):
        return written
    for above in (*reversed(written.parents), written):
        try:
            same = os.path.samefile(above, real)
        except OSError:
            continue
        if same:
            return real / written.relative_to(above)
    return None
