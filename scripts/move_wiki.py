"""Moves a knowledge base into another folder, as into the repository of a project or out of it.

  uv run scripts/move_wiki.py --kb OLD --to NEW            shows what would happen and changes nothing
  uv run scripts/move_wiki.py --kb OLD --to NEW --apply    copies, compares the two, and says how to take the old one away

NEW must be empty or not there yet. A repository that is public, or of which that cannot be told, is refused.
  uv run scripts/move_wiki.py --kb OLD --use-again         takes the mark of a move away, so that OLD can be changed again

No file of OLD is changed or deleted. After the copy a mark is put into OLD/.state, which is left out of git because the new place is
true on this computer alone: a command that would write into OLD names the new place and ends, one that reads says it first. Exit codes: 0 = ok, 1 = refused or it did not work.
"""

from __future__ import annotations

import argparse
import filecmp
import os
import shutil
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("move_wiki", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.system.any_link import is_link  # noqa: E402
from gungye_wiki.adapters.system.home_place import expanded, holds_home  # noqa: E402
from gungye_wiki.adapters.system.kind import windows_paths  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS, with_packs  # noqa: E402
from gungye_wiki.adapters.moved_mark import mark_of, put_mark, take_mark  # noqa: E402
from gungye_wiki.adapters.peers import read_list  # noqa: E402
from gungye_wiki.adapters.push_answers import AnswersOfThisUser  # noqa: E402
from gungye_wiki.adapters.vcs.public_remote import AnonymousQuestion  # noqa: E402
from gungye_wiki.adapters.vcs.push_hook import GitPushHook  # noqa: E402
from gungye_wiki.adapters.vcs.state_folder import ignored  # noqa: E402
from gungye_wiki.adapters.vcs.questions import open_questions, refusal  # noqa: E402
from gungye_wiki.adapters.vcs.trust import in_powershell, may_read, quoted, trust_file  # noqa: E402
from gungye_wiki.adapters.which_kb import read_defaults  # noqa: E402
from gungye_wiki.application.move_wiki_uc import PARTS, differences, point_sources  # noqa: E402
from gungye_wiki.application.push_check_uc import open_to_others  # noqa: E402
from gungye_wiki.domain.disclosure import own_sources  # noqa: E402
from gungye_wiki.domain.model import UntrustedRepositoryError  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from scripts._wiring import add_kb_option, load_kb_context, pack_as_written, resolve_pack_path  # noqa: E402
from scripts.push_check import keep_push_check  # noqa: E402

_NOT_LISTED = (".state", "kb.db", "kb.db-shm", "kb.db-wal")  # made again on every computer


def new_place(location: str, old: Path, new: Path) -> str:
    """What a source of the wiki says after the move, so that it is the same folder. One inside the wiki moves with it.

    A full path to a folder that holds the new place is written from there: the wiki is committed with that folder."""
    if "://" in location:
        return location
    written = Path(location)
    target = (old / written).resolve()
    if target.is_relative_to(old):
        target = new / target.relative_to(old)
        if written.is_absolute():
            return target.as_posix()
    elif written.is_absolute() and not new.is_relative_to(target):
        return location
    if not written.is_absolute() and (new / written).resolve() == target:
        return location
    try:
        return Path(os.path.relpath(target, new)).as_posix()
    except ValueError:  # Windows: another drive
        return target.as_posix()


@dataclass(frozen=True)
class Plan:
    old: Path
    new: Path
    repository: str  # the top of the repository around `new`, "" = none
    parts: list[str]  # what is copied, names in the folder of the wiki
    left: list[str]
    sources: dict[str, tuple[str, str]]  # name -> (as written, as it will be written)
    packs: list[tuple[str, Path]]  # as written, and the folder it means
    copied_packs: list[tuple[Path, Path]]  # external pack folder -> destination folder

    def anew(self) -> dict[str, str]:
        return {name: after for name, (before, after) in self.sources.items() if before != after}


def _repository_of(new: Path) -> str:
    """Raises ValueError when the wiki may not go into the repository around `new`."""
    hook = GitPushHook(next(folder for folder in (new, *new.parents) if folder.is_dir()), ROOT)
    if not hook.repository:
        return ""
    if found := open_to_others(hook.known_push_addresses(), AnonymousQuestion(), AnswersOfThisUser(), windows_paths()):
        raise ValueError(f"{new} is in a repository that a knowledge base is not moved into: {'; '.join(found)}")
    return str(hook.top)


def _check_folders(old: Path, to: str) -> Path:
    if not (old / "kb.toml").is_file() or not (old / "dumps").is_dir():
        raise ValueError(f"{old} holds no knowledge base")
    if is_link(Path(to)):
        raise ValueError(f"{to} is a link; name the folder itself")
    new = Path(to).resolve()
    if new.is_relative_to(old) or old.is_relative_to(new):
        raise ValueError("the one folder lies in the other")
    if new.exists() and (not new.is_dir() or any(new.iterdir())):
        raise ValueError(f"{new} is not empty")
    return new


def _inside(old: Path, place: Path, what: str) -> list[str]:
    """The folder of the wiki that has to be copied for `place`, none when it lies outside."""
    if not place.is_relative_to(old):
        return []
    if place == old:
        raise ValueError(f"{what} is the folder of the wiki itself; it cannot be moved with it")
    return [place.relative_to(old).parts[0]]


def _refuse_what_a_copy_changes(part: Path) -> None:
    """A link leads elsewhere from another place, and a repository in a repository is not committed."""
    for one in [part] if is_link(part) else [part, *part.rglob("*")]:
        if is_link(one) or one.name == ".git":
            raise ValueError(f"{one} is a {'link' if is_link(one) else 'repository of its own'}; move it out of the wiki first")


def _plan(old: Path, to: str, with_pack: bool = False) -> Plan:
    new = _check_folders(old, to)
    repository = _repository_of(new)
    ctx = load_kb_context(str(old), sources="skip")
    with ctx.codec.look(str(ctx.dump_dir)) as look:
        rows = own_sources(look.everything().table("source"))
    wanted, sources = list(PARTS), {}
    for row in rows:
        name, location = str(row["name"]), str(row["location"])
        sources[name] = (location, new_place(location, old, new))
        if "://" not in location:
            wanted += _inside(old, (old / location).resolve(), f"source {name}")
    packs = [(ref, resolve_pack_path(ref, old)) for ref in LocalFS(ROOT).read_kb_config(str(old)).pack]
    for ref, place in packs:
        wanted += _inside(old, place, f"pack {ref}")
    parts = [name for name in dict.fromkeys(wanted) if (old / name).exists()]
    for name in parts:
        _refuse_what_a_copy_changes(old / name)
    external = [place for _, place in packs if not place.is_relative_to(ROOT) and not place.is_relative_to(old)]
    copied_packs: list[tuple[Path, Path]] = []
    copied_dests: set[Path] = set()
    if with_pack:
        pack_parent = new / "packs" if holds_home(new.parent) else new.parent / "packs"
        for place in external:
            if may_read(new, place):
                continue
            raw_dest = pack_parent / place.name
            if is_link(raw_dest):
                raise ValueError(f"{raw_dest} is a link; name the folder itself")
            dest = raw_dest.resolve()
            if dest in copied_dests:
                raise ValueError(f"two external packs share the name {place.name}")
            if dest.is_relative_to(place) or place.is_relative_to(dest):
                raise ValueError(f"pack destination {dest} overlaps {place}")
            if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
                raise ValueError(f"{dest} is not empty")
            _refuse_what_a_copy_changes(place)
            copied_packs.append((place, dest))
            copied_dests.add(dest)
    copied_sources = {src for src, _ in copied_packs}
    staying_external = [place for place in external if place not in copied_sources]
    if questions := open_questions(new, [], staying_external, git=False):
        hint = "" if with_pack else " Or pass --with-pack to copy the pack beside the moved wiki."
        raise UntrustedRepositoryError(refusal(new, questions) + hint)
    left = sorted(p.name for p in old.iterdir() if p.name not in (*parts, *_NOT_LISTED, ".git"))  # no history is copied
    return Plan(old, new, repository, parts, left, sources, packs, copied_packs)


def _old_path_named(plan: Plan) -> list[str]:
    """The places on this computer that name the old folder. This command changes none of them."""
    said = []
    for kb in read_list():
        if Path(kb.path).resolve() == plan.old:
            said.append(f"your list of knowledge bases ({kb.name}): left as it is. To point it at the new folder: uv run scripts/peers.py add {quoted(str(plan.new))}")
            if kb.trust:
                said.append("  the old folder is trusted there; whether the new one is as well is yours to say, with --trust")
    for folder, name in read_defaults().here.items():
        if Path(folder).resolve().is_relative_to(plan.old):
            said.append(f"the knowledge base chosen for {folder} ({name}): left as it is. To choose it in another folder: uv run scripts/default.py {quoted(name)} --here")
    accepted = trust_file()
    if accepted.is_file() and str(plan.old) in accepted.read_text(encoding="utf-8", errors="replace"):
        said.append(f"your list of accepted folders: left as it is. If a command asks, run it yourself in a terminal: uv run scripts/trust.py --kb {quoted(str(plan.new))}")
    return said


def _tell(plan: Plan) -> None:
    where = f"in the repository {plan.repository}" if plan.repository else "in no git repository, so its changes are not kept"
    print(f"from  {plan.old}\nto    {plan.new}  ({where})\ncopied: {', '.join(plan.parts)}")
    if plan.left:
        print(f"not copied: {', '.join(plan.left)} (copy by hand what belongs to the wiki)")
    for name, (before, after) in plan.sources.items():
        how = f"'{before}' -> '{after}'" if before != after else f"'{before}', unchanged"
        print(f"source {name}: {how}")
    for src, dst in plan.copied_packs:
        print(f"pack {src.name}: '{src}' -> '{dst}'")
    for line in _old_path_named(plan):
        print(line)


def _copy(plan: Plan) -> None:
    plan.new.mkdir(parents=True, exist_ok=True)
    for name in plan.parts:
        if (plan.old / name).is_dir():
            shutil.copytree(plan.old / name, plan.new / name, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            shutil.copy2(plan.old / name, plan.new / name)
    for src_pack, dst_pack in plan.copied_packs:
        dst_pack.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(src_pack, dst_pack, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
    copied_map = dict(plan.copied_packs)
    refs = []
    for _, place in plan.packs:
        if place in copied_map:
            dst = copied_map[place]
            rel = Path(os.path.relpath(dst, plan.new)).as_posix()
            refs.append(rel if resolve_pack_path(rel, plan.new) == dst else pack_as_written(dst, plan.new))
        elif place.is_relative_to(plan.old):
            refs.append(pack_as_written(plan.new / place.relative_to(plan.old), plan.new))
        else:
            refs.append(pack_as_written(place, plan.new))
    if refs != [ref for ref, _ in plan.packs]:
        config = plan.new / "kb.toml"
        config.write_bytes(with_packs(config.read_bytes().decode("utf-8"), refs).encode("utf-8"))


def _other_files(plan: Plan) -> list[str]:
    """Files beside the rows that are not the same in the copy; kb.toml may name its packs anew."""
    found = []
    for name in plan.parts:
        if name in ("dumps", "kb.toml"):
            continue
        top = plan.old / name
        for path in [top] if top.is_file() else [p for p in top.rglob("*") if p.is_file() and "__pycache__" not in p.parts]:
            copy = plan.new / path.relative_to(plan.old)
            if not copy.is_file() or not filecmp.cmp(path, copy, shallow=False):
                found.append(str(path.relative_to(plan.old)))
    for src_pack, dst_pack in plan.copied_packs:
        for path in (p for p in src_pack.rglob("*") if p.is_file() and "__pycache__" not in p.parts):
            copy = dst_pack / path.relative_to(src_pack)
            if not copy.is_file() or not filecmp.cmp(path, copy, shallow=False):
                found.append(f"pack {src_pack.name}/{path.relative_to(src_pack)}")
    return found


def _move(plan: Plan) -> str:
    """Copy and compare while nobody writes into the old one. What is said when it is done."""
    before = load_kb_context(str(plan.old), sources="skip")
    with before.codec.look(str(before.dump_dir)) as old:
        _copy(plan)
        after = load_kb_context(str(plan.new), sources="skip")
        if refused := point_sources(after.codec, str(after.dump_dir), plan.anew()):
            raise ValueError(f"the new places of the sources were refused: {refused}")
        if texts := {str(r["chunk_id"]): str(r["text"]) for r in old.everything().table("chunk") if r["text"]}:
            after.codec.keep_texts(str(after.dump_dir), texts, old.texts_tried())  # no file holds them, so no copy brings them
        with after.codec.look(str(after.dump_dir)) as new:
            if wrong := [*differences(old, new, plan.anew()), *_other_files(plan)]:
                raise ValueError(f"the copy does not say the same: {', '.join(wrong)}")
            rows = new.everything()
            return (
                f"ok move_wiki the copy says the same: {len(rows.table('node'))} items, {len(rows.table('edge'))} relations, "
                f"{len(rows.table('review'))} reviews, {len(new.deletions().entries)} deleted rows"
            )


def _take_away(plan: Plan) -> str:
    history = (
        "It is a git repository of its own and its history is only there: keep the folder if you want that history. "
        if (plan.old / ".git").exists()
        else "If it lies in a git repository, commit its removal there; its git history stays in that repository. "
    )
    return (
        "The files of the old wiki are as they were. To take it away: ask the new one a question "
        + f"(uv run scripts/query.py '...' --kb {quoted(str(plan.new))}), "
        + ("commit the new folder, " if plan.repository else "")
        + f"then move {quoted(str(plan.old))} to the trash yourself. {history}"
        "A command on the new one may say that something is not accepted yet: "
        "run the line it prints yourself, in a terminal."
    )


def _why_no_mark(old: Path) -> str:
    """Why git would take the mark along, "" when it leaves it out."""
    try:
        return "" if ignored(old, mark_of(old)) else f"git does not leave {mark_of(old).parent} out; add the line .state/ to {old / '.gitignore'}"
    except (OSError, ValueError) as exc:
        return str(exc)


def _mark(plan: Plan) -> str:
    """The copy is whole by now, so a mark that cannot be put is told and is no failure."""
    try:
        if why := _why_no_mark(plan.old):
            raise ValueError(why)
        mark = put_mark(plan.old, plan.new)
    except (OSError, ValueError) as exc:
        return f"note move_wiki the old folder has no mark that says where the wiki is now: {exc}. Take care not to go on with the old one."
    return (f"The old folder is marked as moved: {mark}. The mark is for this computer only and git leaves it out. Commands that write into the old "
            f"folder end with the new place, and those that read say it first. To use the old folder again{in_powershell(str(plan.old))}:\n"
            f"  uv run scripts/move_wiki.py --kb {quoted(str(plan.old))} --use-again")


def _use_again(old: Path) -> int:
    try:
        there = take_mark(old)
    except (OSError, ValueError) as exc:
        print(f"FAIL move_wiki the mark could not be taken away: {exc}", file=sys.stderr)
        return 1
    print(f"ok move_wiki {old} can be changed again; the copy that was made of it stays as it is, and the two are two wikis with one id from now on"
          if there else f"ok move_wiki {old} has no mark; nothing was changed")
    return 0


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Move a knowledge base into another folder.")
    add_kb_option(parser, what="Folder of the knowledge base to move, or its name on your list", reads=True)
    what = parser.add_mutually_exclusive_group(required=True)
    what.add_argument("--to", type=expanded, metavar="DIR", help="Its new folder: empty or not there yet")
    what.add_argument("--use-again", action="store_true", help="Take the mark away that a move has left in this old folder")
    parser.add_argument("--with-pack", action="store_true", help="Copy external custom packs beside the moved wiki and write relative pack paths")
    parser.add_argument("--apply", action="store_true", help="Copy it; without this only what would happen is shown")
    args = parser.parse_args(argv)
    if args.use_again:
        return _use_again(Path(args.kb).resolve())
    problems = (OSError, ValueError, RuntimeError, UntrustedRepositoryError)
    try:
        plan = _plan(Path(args.kb).resolve(), args.to, with_pack=args.with_pack)
        _tell(plan)
        if why := _why_no_mark(plan.old):
            print(f"the old folder would get no mark that says where the wiki is now: {why}, before you copy it")
    except problems as exc:
        print(f"FAIL move_wiki {exc}; nothing was changed", file=sys.stderr)
        return 1
    if not args.apply:
        if args.with_pack:
            print(f"nothing was changed; to copy it: uv run scripts/move_wiki.py --kb {quoted(str(plan.old))} --to {quoted(str(plan.new))} --with-pack --apply")
        else:
            print(f"nothing was changed; to copy it: uv run scripts/move_wiki.py --kb {quoted(str(plan.old))} --to {quoted(str(plan.new))} --apply")
        return 0
    try:
        print(_move(plan))
    except problems as exc:
        print(f"FAIL move_wiki {exc}; the old wiki was not changed; move the unfinished copy in {plan.new} to the trash yourself", file=sys.stderr)
        return 1
    keep_push_check(plan.new, say_off=True)
    print(_mark(plan))
    print(_take_away(plan))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
