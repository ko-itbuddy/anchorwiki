"""CLI: uv run python tests/publish_examples.py FOLDER
        uv run python tests/publish_examples.py --check FOLDER

The examples of examples/ for the public repository ko-itbuddy/anchorwiki-examples. FOLDER is an empty folder or a
clone of that repository. It gets what the commit at HEAD holds: the originals (without eval.blind.json), the READMEs
of tests/examples_repo/, the licence, and the wikis, whose evidence `update.py` moves to commits of that clone. It
commits there and pushes nothing. A wiki goes public only when a person says so: in a terminal it asks for each wiki
that is not declared yet. `--check` says what the clone holds differently; published.json there tells it what each
wiki was made of. For the maintainers of Gungye Wiki; `check_release.py ready` asks it too.

Exit codes: 0 done, or nothing differs; 1 something differs; 2 it could not start or a step failed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.peers import read_identity, write_identity  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402

URL = "https://github.com/ko-itbuddy/anchorwiki-examples"
MANIFEST = "published.json"
UNREAD = "eval.blind.json"  # measures the search only as long as nobody has read it
BESIDE = {"README.md": "tests/examples_repo/README.md", "README.en.md": "tests/examples_repo/README.en.md",
          ".gitignore": "tests/examples_repo/gitignore", ".gitattributes": "tests/examples_repo/gitattributes", "LICENSE": "LICENSE"}


class Stop(Exception):
    pass


def _git(folder: Path, *args: str, text: bytes | None = None) -> bytes:
    done = subprocess.run(["git", "-c", "core.quotePath=false", "-C", str(folder), *args], input=text, capture_output=True, check=False)
    if done.returncode:
        raise Stop(f"git {' '.join(args[:2])} in {folder}: {done.stderr.decode(errors='replace').strip()[-600:]}")
    return done.stdout


def _tree(folder: Path, commit: str) -> dict[str, str]:
    """The id of the content of every file of a commit, by its path."""
    entries = _git(folder, "ls-tree", "-r", "-z", commit).decode().split("\0")
    return {path: told.split()[2] for told, _, path in (entry.partition("\t") for entry in entries if entry)}


def _made_of(source: Path, commit: str) -> dict[str, tuple[str, str]]:
    """Path in the public repository: the path in this one, and the id of its content."""
    there = _tree(source, commit)
    taken = {path.removeprefix("examples/"): path for path in there if path.startswith("examples/") and Path(path).name != UNREAD}
    taken |= {target: path for target, path in BESIDE.items() if path in there}
    if missing := sorted(set(BESIDE) - set(taken)):
        raise Stop(f"the commit does not hold {', '.join(BESIDE[one] for one in missing)}")
    return {target: (path, there[path]) for target, path in taken.items()}


def _wikis(paths: list[str]) -> list[str]:
    return sorted(path.removesuffix("/kb.toml") for path in paths if path.endswith("/kb/kb.toml"))


def _in_a_wiki(path: str, wikis: list[str]) -> bool:
    return any(path.startswith(f"{wiki}/") for wiki in wikis)


def _public(kb: Path) -> bool:
    return read_identity(kb).visibility == "public"


def _how_to_declare(folder: Path) -> str:
    """This program asks and commits the answer; a kb.toml changed by hand would stop its next run."""
    return f"a person runs this in a terminal and says yes: uv run python tests/publish_examples.py {quoted(str(folder))}"


def _manifest(folder: Path) -> dict[str, dict[str, str]]:
    try:
        told = json.loads(_git(folder, "show", f"HEAD:{MANIFEST}"))
        return {"made_of": dict(told["made_of"]), "files": dict(told["files"])}
    except (Stop, ValueError, KeyError, TypeError):
        return {"made_of": {}, "files": {}}


def _program(*args: str) -> int:
    """A command of Gungye Wiki as it is here. Its terminal is ours: a question reaches the person."""
    return subprocess.run([sys.executable, str(ROOT / "scripts" / args[0]), *args[1:]], check=False).returncode


def _commit(folder: Path, paths: list[str], said: str) -> None:
    _git(folder, "add", "--all", "--", *paths)
    if _git(folder, "diff", "--cached", "--name-only"):
        _git(folder, "commit", "--quiet", "--signoff", "-m", said)


def _ready_folder(folder: Path) -> None:
    if (folder / ".git").exists():
        if _git(folder, "status", "--porcelain"):
            raise Stop(f"{folder} holds changes that are not committed")
        return
    if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
        raise Stop(f"{folder} is neither empty nor a clone")
    folder.mkdir(parents=True, exist_ok=True)
    _git(folder, "init", "--quiet", "-b", "main")


def _check_who(folder: Path, address: str | None) -> None:
    """Everybody can read the addresses in a public commit, for good."""
    for role in ("AUTHOR", "COMMITTER"):
        used = _git(folder, "var", f"GIT_{role}_IDENT").decode().rpartition(">")[0].rpartition("<")[2]
        if used != address and not used.endswith("@users.noreply.github.com"):
            raise Stop(f"the {role.lower()} of the commits would have an address that is not made for the public. Set the noreply address of GitHub "
                       f"in {folder} with git config user.email, or name the address that may be public with --address")


def publish(folder: Path, source: Path = ROOT, address: str | None = None) -> None:
    folder = folder.resolve()
    made = _made_of(source, "HEAD")
    _ready_folder(folder)
    _check_who(folder, address)
    before = _manifest(folder)
    wikis = _wikis(list(made))
    gone = [path for path in before["made_of"] if path not in made and (folder / path).is_file()]
    for path in gone:
        (folder / path).unlink()

    plain = [path for path in made if not _in_a_wiki(path, wikis)]
    for path in plain:
        file = folder / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_bytes(_git(source, "cat-file", "blob", made[path][1]))
    _commit(folder, [*plain, *gone], "docs: the examples of Gungye Wiki")

    outputs = dict(before["files"])
    for wiki in wikis:
        kb, example = folder / wiki, f"{wiki.rpartition('/')[0]}/"
        now = {path: blob for path, (_, blob) in made.items() if path.startswith(example)}
        then = {path: blob for path, blob in before["made_of"].items() if path.startswith(example)}
        if now != then or not (kb / "kb.toml").is_file():
            _make_wiki(folder, wiki, source, made)
        if not _public(kb):
            if _program("peers.py", "name", "--visibility", "public", "--kb", str(kb)):
                print(f"TODO {wiki} is not declared public; {_how_to_declare(folder)}")
        _commit(folder, [wiki], f"docs: the wiki of {example.rstrip('/')}")
        outputs = {path: blob for path, blob in outputs.items() if not path.startswith(f"{wiki}/")}
        outputs |= {path: blob for path, blob in _tree(folder, "HEAD").items() if path.startswith(f"{wiki}/") and path != f"{wiki}/kb.toml"}

    told = {"made_of": {path: blob for path, (_, blob) in sorted(made.items())},
            "files": {path: blob for path, blob in sorted(outputs.items()) if _in_a_wiki(path, wikis)}}
    (folder / MANIFEST).write_text(json.dumps(told, ensure_ascii=False, indent=1) + "\n", encoding="utf-8", newline="\n")
    _commit(folder, [MANIFEST], "chore: what the wikis were made of")
    print(f"ok {folder} holds the examples of this commit; nothing was pushed")


def _make_wiki(folder: Path, wiki: str, source: Path, made: dict[str, tuple[str, str]]) -> None:
    """The wiki of this repository, then `update` there: it moves the evidence to the commits of that clone."""
    who = read_identity(folder / wiki) if (folder / wiki / "kb.toml").is_file() else None
    shutil.rmtree(folder / wiki, ignore_errors=True)
    for path, (_, blob) in made.items():
        if path.startswith(f"{wiki}/"):
            file = folder / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(_git(source, "cat-file", "blob", blob))
    if who is not None and (who.id or who.name or who.visibility):
        write_identity(folder / wiki, who)  # the same knowledge base as before, declared once
    if (codec := tomllib.loads((folder / wiki / "kb.toml").read_text(encoding="utf-8")).get("codec")) != DEFAULT_FORMAT:
        raise Stop(f"the wiki {wiki} has the format {codec}, not {DEFAULT_FORMAT}: move it here first with migrate.py --format, and commit it")
    if code := _program("update.py", "--kb", str(folder / wiki)):
        raise Stop(f"update.py ended with {code} for {wiki}; what it said stands above")


def differences(folder: Path, commit: str = "HEAD", source: Path = ROOT) -> list[str]:
    """What the clone holds differently from what `commit` would publish."""
    made = _made_of(source, commit)
    there, told = _tree(folder, "HEAD"), _manifest(folder)
    wikis = _wikis(list(made))
    found = []
    for path, (_, blob) in sorted(made.items()):
        if not _in_a_wiki(path, wikis) and there.get(path) != blob:
            found.append(f"{path}: {'not there' if path not in there else 'another content'}")
        elif _in_a_wiki(path, wikis) and told["made_of"].get(path) != blob:
            found.append(f"{path}: the wiki there was made of another one")
    found += [f"{path}: the wiki there was made of it, and this commit has no such file" for path in sorted(set(told["made_of"]) - set(made))]
    settings = {f"{wiki}/kb.toml" for wiki in wikis}
    built = {path: blob for path, blob in there.items() if _in_a_wiki(path, wikis) and path not in settings}
    found += [f"{path}: changed since it was published" for path in sorted(set(built) | set(told["files"])) if built.get(path) != told["files"].get(path)]
    found += [f"{path}: not published by this commit" for path in sorted(set(there) - set(made) - {MANIFEST}) if not _in_a_wiki(path, wikis)]
    for wiki in wikis:
        found += _settings(there, folder, wiki, source, made)
    return found


def _settings(there: dict[str, str], folder: Path, wiki: str, source: Path, made: dict[str, tuple[str, str]]) -> list[str]:
    """kb.toml may say who the wiki is (`[kb]`), and has to say that it is public."""
    path = f"{wiki}/kb.toml"
    if path not in there:
        return [f"{path}: not there"]
    try:
        said = tomllib.loads(_git(folder, "cat-file", "blob", there[path]).decode())
        ours = tomllib.loads(_git(source, "cat-file", "blob", made[path][1]).decode())
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return [f"{path}: cannot be read"]
    who = said.pop("kb", {})
    ours.pop("kb", None)
    found = [] if said == ours else [f"{path}: other settings"]
    if not isinstance(who, dict) or who.get("visibility") != "public":
        found.append(f"{path}: not declared public; {_how_to_declare(folder)}")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the examples of this commit into a clone of the public example repository.")
    parser.add_argument("folder", type=Path, metavar="FOLDER", help="an empty folder or a clone of the example repository")
    parser.add_argument("--check", action="store_true", help="only say what the clone holds differently; changes nothing")
    parser.add_argument("--address", metavar="ADDRESS", help="the address of the commits, when it is not a noreply address of GitHub and may be public")
    args = parser.parse_args(argv)
    for name in [name for name in os.environ if name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE")]:
        del os.environ[name]  # each git here names its folder
    try:
        if not args.check:
            publish(args.folder, address=args.address)
            return 0
        found = differences(args.folder.resolve())
    except (Stop, OSError, ValueError) as why:
        print(f"FAILED {why}", file=sys.stderr)
        return 2
    for one in found:
        print(f"DIFFERS {one}")
    print(f"{len(found)} differ from what this commit would publish" if found else "ok the clone holds what this commit would publish")
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
