"""The files that let GitHub Actions or GitLab CI check a wiki before a merge. `init.py --ci` writes them, and nothing else does.

What goes into a line of their shell is fixed when the file is written: the folder of the wiki and the main branch, both looked at
first. A name that comes with a pull request never stands there. The program itself is fetched by its version and its SHA-256.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from gungye_wiki.adapters.connectors._http import default_get_bytes
from gungye_wiki.adapters.vcs.git_env import run_git
from gungye_wiki.domain.shell_words import quoted

HOSTS = ("github", "gitlab")
_FORMS = Path(__file__).resolve().parent / "ci"
_PLACES = {"github": ".github/workflows/gungye-wiki.yml", "gitlab": ".gitlab/gungye-wiki.yml"}
_GITLAB = ".gitlab-ci.yml"  # the one file that GitLab reads by itself
_OURS = "# Written by Gungye Wiki: init.py --ci"
_COMMAND = '--as-merged --kb "'
_RELEASES = "https://github.com/ko-itbuddy/gungye-wiki/releases/download"
Get = Callable[[str], bytes]


def _download(url: str) -> bytes:
    return default_get_bytes(url, {})


def _plain(what: str, said: str) -> str:
    if not said or said.startswith("-") or not all(c.isascii() and (c.isalnum() or c in "._-/") for c in said):
        raise ValueError(f"{what} {said!r} cannot stand in a file for CI: only a-z, A-Z, 0-9 and . _ - / can, and no - at the start")
    return said


def sha256_of_release(version: str, get: Get = _download) -> str:
    """As the release itself names it, beside its archive."""
    name = f"gungye-wiki-{version}.tar.gz"
    try:
        lines = get(f"{_RELEASES}/v{version}/SHA256SUMS").decode("ascii", "replace").splitlines()
    except (OSError, RuntimeError, ValueError) as exc:
        raise ValueError(f"the SHA-256 of Gungye Wiki {version} could not be read from its release, and without it a server would run what nobody checked: {exc}") from exc
    for line in lines:
        said, _, file = line.partition("  ")
        if file == name and len(said) == 64 and all(c in "0123456789abcdef" for c in said):
            return said
    raise ValueError(f"the release {version} names no SHA-256 for {name}")


def _repository(kb_dir: Path) -> Path:
    done = run_git(kb_dir, ["rev-parse", "--show-toplevel"])
    if done.returncode:
        raise ValueError(f"{kb_dir} lies in no git repository: make one first, git -C {quoted(str(kb_dir.parent))} init -b main")
    return Path(done.stdout.decode("utf-8").rstrip("\r\n")).resolve()


def _main_branch(top: Path) -> str:
    """The one that the server calls its main branch, else `main`."""
    done = run_git(top, ["symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD"])
    return done.stdout.decode("utf-8", "replace").strip().removeprefix("origin/") if done.returncode == 0 else "main"


def _added(place: Path) -> str:
    """What the owner wrote behind the command of the file that is there, such as --may-be-unread."""
    lines = place.read_text(encoding="utf-8").splitlines() if place.exists() else []
    behind = (line.partition(_COMMAND)[2].partition('"')[2].rstrip() for line in lines if _COMMAND in line and not line.startswith("#"))
    return next(behind, "")


def _filled(host: str, values: dict[str, str]) -> str:
    text = (_FORMS / f"{host}.yml").read_text(encoding="utf-8")
    line = next(line for line in text.splitlines() if line.strip() == "@CHECK@")
    margin = line.removesuffix("@CHECK@")
    text = text.replace(line, "\n".join(margin + said for said in (_FORMS / "check.sh").read_text(encoding="utf-8").splitlines()))
    for name, value in values.items():
        text = text.replace(f"@{name}@", value)
    return text.replace("\n\n  script:", "\n  script:")


def write_ci(host: str, kb_dir: Path, version: str, get: Get = _download, *, full: bool = False) -> list[str]:
    """Writes the file, and returns what to say. ValueError: nothing was written."""
    kb = kb_dir.resolve()
    top = _repository(kb)
    place = top / _PLACES[host]
    if place.is_symlink() or place.exists() and not place.read_text(encoding="utf-8", errors="replace").startswith(_OURS):
        raise ValueError(f"{place} is there and is not from Gungye Wiki: move it away first")
    main = _plain("the main branch", _main_branch(top))
    values = {"KB": _plain("the folder of the wiki", kb.relative_to(top).as_posix()), "MAIN": main,
              "VERSION": _plain("the version", version), "SHA256": sha256_of_release(version, get), "ADDED": _added(place),
              "LIGHT": "" if full else "GUNGYE_WIKI_LIGHT_CHECK=1 ", "DEPTH": "0" if full else "2",
              "GITLAB_DEPTH": '  variables:\n    GIT_DEPTH: "0"' if full else ""}
    place.parent.mkdir(parents=True, exist_ok=True)
    place.write_text(_filled(host, values), encoding="utf-8", newline="\n")
    said = [f"ok init wrote {place}: it checks each request to merge with Gungye Wiki {version}. Commit it"]
    if full:
        said.append("Full CI rebuilds the database. Allow about 17 to 24 minutes per run for a wiki of 50,000 items on a shared runner.")
    if host == "gitlab":
        said.append(_include(top))
    said.append(f"Now protect {main} on the server and require this check: docs/guide/start-a-team-kb.md, section 6")
    return said


def _include(top: Path) -> str:
    """GitLab reads one file. An own one is not changed: a person adds the line."""
    file, lines = top / _GITLAB, f"include:\n  - local: {_PLACES['gitlab']}\n"
    if not file.exists() and not file.is_symlink():
        file.write_text(lines, encoding="utf-8", newline="\n")
        return f"ok init wrote {file}, which includes it. Commit it too"
    if _PLACES["gitlab"] in file.read_text(encoding="utf-8", errors="replace"):
        return f"{file} names it already"
    return f"{file} is yours and stays as it is. Add to it, under include: - local: {_PLACES['gitlab']}"
