"""Do the parts of Gungye Wiki on one computer fit together? What was found, and one line of what to do.

Only the judgment is here. Reading files and starting the guard belong to `scripts/doctor.py`.
"""

from __future__ import annotations

from collections.abc import Collection, Mapping, Sequence
from dataclasses import asdict, dataclass
from typing import Any

from gungye_wiki.domain.model import DUMP_FORMATS, OLD_FORMATS
from gungye_wiki.domain.signs import is_number

FITS, NOTE, WRONG = "ok", "note", "wrong"
_STEP = {"sqldump": "--ids --apply", "sqldump-2": "--format", "sqldump-3": "--format"}  # the way out of an older form


@dataclass(frozen=True)
class Finding:
    """`note`: worth knowing, but nothing that belongs together differs. Only `wrong` makes the exit code 1."""

    about: str
    state: str
    said: str
    do: str = ""

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


def order(version: str) -> tuple[int, int, int, int] | None:
    """Sorts versions; a `.dev` comes before its release. None for what is no version of ours."""
    release, dev, count = version.partition(".dev")
    parts = release.split(".")
    if len(parts) != 3 or not all(map(is_number, parts)) or dev and not is_number(count):
        return None
    return int(parts[0]), int(parts[1]), int(parts[2]), 0 if dev else 1


def is_older(one: str, other: str) -> bool:
    first, second = order(one), order(other)
    return first is not None and second is not None and first < second


def how_to_update(kind: str, root: str) -> str:
    if kind == "plugin":
        return "update the plugin gungye-wiki in the program that you use"
    return f"git pull in {root}" if kind == "clone" else f"take the newest release and put it in the place of {root}"


# From the branch of one version to the published ones, also in a clone that knows only that branch.
TO_PUBLISHED = ('git remote set-branches origin "*"', "git fetch origin", "git checkout main", "git pull")


def judge_branch(branch: str, published: bool, root: str) -> Finding | None:
    """A clone on the branch of one version. That branch is deleted when the version is published; `main` holds every published one."""
    if not branch.startswith("release/"):
        return None
    said = f"{root} follows the branch {branch}, " + (
        "whose version is published by now: the branch is deleted, and git pull fails" if published
        else "which is deleted when its version is published; git pull fails from then on")
    return Finding("branch", WRONG if published else NOTE, said, f"to get the published versions, run in that folder, one after the other: {', '.join(TO_PUBLISHED)}")


@dataclass(frozen=True)
class Shim:
    """The command `gye` that a terminal finds. `root` is "" when another program has this name."""

    path: str
    root: str = ""
    version: str = ""  # "" = the folder it points to is gone or holds no Gungye Wiki
    safe: bool = True  # False = its start file may start a `uv` that lies in the open folder


def judge_shim(shim: Shim | None, version: str, root: str, gye: str, update: str) -> Finding:
    about = "gye"
    if shim is None:
        return Finding(about, NOTE, "there is no command gye in the terminal", f"to have one: {gye} setup")
    if not shim.root:
        return Finding(about, NOTE, f"{shim.path} is another program with the same name", "nothing, or take it off PATH and set ours up")
    if not shim.version:
        return Finding(about, WRONG, f"gye in the terminal points to a folder that is gone: {shim.root}", f"{gye} setup")
    if shim.version == version and not shim.safe:
        said = "the command gye was set up by an older version: it can start a program that lies in the open folder"
        return Finding(about, WRONG, said, f"{gye} setup")
    if shim.version == version:
        same = "this program" if shim.root == root else f"another copy of the same version, {shim.root}"
        return Finding(about, FITS, f"gye in the terminal is {same}")
    said = f"gye in the terminal is {shim.version} ({shim.root}), this program is {version}"
    return Finding(about, WRONG, said, update if is_older(version, shim.version) else f"{gye} setup")


def judge_manifests(found: Mapping[str, str], version: str, kind: str, root: str) -> Finding:
    other = {name: said for name, said in found.items() if said != version}
    if not other:
        return Finding("manifests", FITS, f"{len(found)} files name the version {version}")
    said = ", ".join(f"{name} says {what or 'nothing'}" for name, what in sorted(other.items()))
    again = "remove the plugin gungye-wiki and install it again" if kind == "plugin" else (
        f"get the files of one version again (git status in {root} shows what was changed)")
    return Finding("manifests", WRONG, f"the program is {version}, but {said}", again)


def judge_kb(
    label: str, name: str, codec: str, applied: Mapping[str, str], of_pack: Sequence[tuple[str, str]], gye: str, update: str
) -> Finding:
    """`applied` and `of_pack`: number and hash of each change of the pack, as the KB and as this program has it."""
    about, known = f"kb {label}", dict(of_pack)
    newer = sorted(set(applied) - set(known))
    if codec in OLD_FORMATS:
        how = "it with Gungye Wiki 0.5.0 first" if codec == "sqldump" else "scripts/migrate.py --format"
        return Finding(about, WRONG, f"{label} has an older format ({codec}); whoever keeps it runs {how}",
                       f"{gye} migrate --kb {name} {_STEP[codec]}")
    if codec not in DUMP_FORMATS or newer:
        what = f"the form {codec}" if codec not in DUMP_FORMATS else f"step {', '.join(newer)} of its pack"
        return Finding(about, WRONG, f"{label} was written by a newer Gungye Wiki: this one does not know {what}", update)
    if differ := sorted(v for v, sha in applied.items() if known[v] != sha):
        return Finding(about, WRONG, f"{label} was made with other files of its pack: step {', '.join(differ)} differs",
                       "take the pack from the place where the KB was made; a step that was used is never changed")
    if waiting := [v for v in known if v not in applied]:
        return Finding(about, WRONG, f"{label} lacks step {', '.join(waiting)} of its pack", f"{gye} migrate --kb {name}")
    return Finding(about, FITS, f"{label} fits this program")


def judge_guard(
    here: bool, root: str, missing: Collection[str], broken: str, plugin: bool = False, *, global_plugins: Collection[str] = (),
) -> Finding:
    """`broken`: "" when the guard stopped a write that it has to stop and no other, else what happened."""
    about = "guard"
    if not here and global_plugins:
        names = ", ".join(sorted(global_plugins))
        if broken:
            return Finding(about, WRONG, f"the global plugin guard ({names}) does not work: {broken}", "remove the plugin gungye-wiki and install it again")
        return Finding(about, FITS, f"the global plugin guard is active for {names}: it stops edits of KB files by hand in every folder")
    if not here:
        return Finding(about, NOTE, "the guard is not active in this folder: an AI that is started here can edit the files of a KB by hand",
                       f"start the AI in {root} for work that writes into a KB")
    if broken:
        needs = "remove the plugin gungye-wiki and install it again" if plugin else (
            f"it needs uv and agent-src/hooks/guard.py (git status in {root} shows whether that was changed)")
        return Finding(about, WRONG, f"the guard does not work: {broken}", needs)
    if missing and plugin:
        return Finding(about, WRONG, f"the plugin has no guard for {', '.join(sorted(missing))}", "remove the plugin gungye-wiki and install it again")
    if plugin:
        return Finding(about, FITS, "the guard of the plugin works: it stops edits of KB files by hand in every folder, once the program "
                       "that has the plugin starts it. Codex starts it only after you accepted its hooks (/hooks)")
    if missing:
        return Finding(about, WRONG, f"the guard is not set up for {', '.join(sorted(missing))}", f"in {root}: uv run scripts/project.py")
    return Finding(about, FITS, "the guard stops edits of KB files by hand in this folder; Codex starts it only after you accepted its hooks there")


def summary(findings: Sequence[Finding]) -> dict[str, Any]:
    wrong = sum(f.state == WRONG for f in findings)
    return {"schema": 1, "ok": not wrong, "wrong": wrong, "findings": [f.to_dict() for f in findings]}
