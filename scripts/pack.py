"""CLI: uv run scripts/pack.py new NAME | lint PATH | add PATH --kb DIR | remove NAME --kb DIR"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from dataclasses import asdict
from collections.abc import Sequence
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("pack", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.pack_toml import GIT_PACK_PIN, TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS, with_packs  # noqa: E402
from gungye_wiki.adapters.program import as_commands_for  # noqa: E402
from gungye_wiki.adapters.system.any_link import is_link  # noqa: E402
from gungye_wiki.adapters.system.home_place import expanded_path  # noqa: E402
from gungye_wiki.adapters.vcs.git_env import PACK_REMOTE_SCHEMES, read_pack_git  # noqa: E402
from gungye_wiki.application.git_pack_uc import GitPackPin, replacing_pack  # noqa: E402
from gungye_wiki.application.kb_packs_uc import add_pack, remove_pack  # noqa: E402
from gungye_wiki.domain.pack_merge import merge_packs  # noqa: E402
from gungye_wiki.domain.pack_schema import Pack, lint_pack  # noqa: E402
from gungye_wiki.domain.ops_facts import find_connection_secret  # noqa: E402
from gungye_wiki.domain.shell_words import quoted  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from scripts._wiring import KBContext, add_kb_option, load_kb_context, make_first, open_packs, pack_as_written, resolve_pack_path  # noqa: E402
from gungye_wiki.application.pack_service import create_pack, lint_pack_at, pack_warnings_at  # noqa: E402

_WORK_LOG = "work-log"


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Create or lint a domain pack.")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_new = sub.add_parser("new", help="Scaffold a new domain pack")
    p_new.add_argument("name", help="Pack name (e.g. my-domain)")
    p_new.add_argument("--dest", default=None, help="Destination directory (default: packs/<name>)")

    p_lint = sub.add_parser("lint", help="Lint a domain pack")
    p_lint.add_argument("path", help="Path to pack directory")

    p_add = sub.add_parser("add", help="Add a pack to a KB that exists; no stored fact changes unless you are told so first")
    p_add.add_argument("path", help="Pack folder, e.g. packs/jira-tickets")
    p_add.add_argument("--apply", action="store_true", help="Go on although confirmed facts will need a new review")
    add_kb_option(p_add)
    p_remove = sub.add_parser("remove", help="Take a pack out of a KB; refused while a fact needs it")
    p_remove.add_argument("name", help="Name of the pack, e.g. jira-tickets")
    add_kb_option(p_remove)
    for command, argument in (("install", "url"), ("upgrade", "name")):
        git = sub.add_parser(command, help=f"{command.capitalize()} a local copy of a Git pack pinned to a commit")
        git.add_argument(argument)
        git.add_argument("--rev", default="HEAD")
        git.add_argument("--apply", action="store_true", help="Allow affected confirmed facts to be sent back for review")
        add_kb_option(git)

    args = parser.parse_args(argv)
    loader = TomlPackLoader()
    if args.cmd == "new":
        dest = args.dest or str(ROOT / "packs" / args.name)
        try:
            create_pack(loader, args.name, dest)
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL pack new {exc}", file=sys.stderr)
            return 1
        print(f"ok pack new {dest}")
        return 0

    if args.cmd == "lint":
        ok, errors = lint_pack_at(loader, args.path)
        if not ok:
            for err in errors:
                print(f"FAIL pack lint {err}")
            return 1
        for warning in pack_warnings_at(loader, args.path):
            print(f"WARN pack lint {warning}")
        print(f"ok pack lint {args.path}")
        return 0

    if args.cmd == "add":
        return _add(loader, args)
    if args.cmd == "remove":
        return _remove(loader, args)
    if args.cmd in ("install", "upgrade"):
        return _git_pack(loader, args)

    return 2


def _git_url(address: str) -> str:
    if address.startswith("-") or not address.isprintable():
        raise ValueError("use a Git URL without credentials")
    if "://" in address:
        url = urlsplit(address)
        if url.password or (url.scheme != "ssh" and find_connection_secret(address)):
            raise ValueError("use a Git URL without credentials")
        if url.scheme not in PACK_REMOTE_SCHEMES or url.query or url.fragment:
            raise ValueError("unsupported Git pack URL")
        if url.scheme != "file" and not url.hostname:
            raise ValueError("Git pack URL needs a hostname")
        return address
    local = expanded_path(address)
    if local.exists() and local.is_dir():
        return str(local.resolve())
    raise ValueError("use a Git URL or a local Git repository directory")


def _pack_file(path: Path) -> bool:
    if any(part.startswith(".") or any(c in part for c in ":\\") for part in path.parts):
        return False
    if len(path.parts) == 1:
        return path.name in {"pack.toml", "types.toml", "terms.toml", "extract.toml", "evidence.toml", "reviewer.md"}
    if path.parts[0] == "migrations":
        return len(path.parts) == 2 and path.suffix == ".toml"
    return path.parts[0] == "examples" and path.suffix in {".json", ".md", ".txt", ".csv"}


def _snapshot_pack(repo: Path, commit: str, stage: Path) -> None:
    entries = read_pack_git(repo, "ls-tree", "-r", "-z", commit).decode("utf-8").split("\0")
    for entry in filter(None, entries):
        desc, _, name = entry.partition("\t")
        mode, _, blob = desc.split()
        place = Path(name)
        if not _pack_file(place):
            continue
        if mode != "100644" or place.is_absolute() or ".." in place.parts:
            raise ValueError("Git pack files must be ordinary relative files")
        size = int(read_pack_git(repo, "cat-file", "-s", blob))
        if size > 10_000_000:
            raise ValueError("a Git pack file exceeds the 10 MB limit")
        destination = stage / place
        destination.parent.mkdir(parents=True, exist_ok=True)
        with destination.open("xb") as stream:
            stream.write(read_pack_git(repo, "cat-file", "blob", blob))


def _pack_digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(folder.rglob("*")):
        name = path.relative_to(folder)
        if is_link(path):
            raise ValueError("Git pack contains a linked path")
        if path.is_dir() or name.as_posix() == GIT_PACK_PIN:
            continue
        if not path.is_file():
            raise ValueError("Git pack contains a special file")
        digest.update(name.as_posix().encode("utf-8") + b"\0")
        with path.open("rb") as stream:
            digest.update(hashlib.file_digest(stream, "sha256").digest())
    return digest.hexdigest()


def _pin_at(folder: Path) -> GitPackPin:
    pin = folder / GIT_PACK_PIN
    if is_link(folder) or is_link(pin):
        raise ValueError("Git pack pin must be in the local pack folder")
    return GitPackPin.from_values(json.loads(pin.read_text(encoding="utf-8")))


def _git_pack_name(name: str) -> str:
    if not name or not name[0].isalnum() or any(not (ch.isascii() and (ch.isalnum() or ch in "-_")) for ch in name):
        raise ValueError("invalid pack name")
    return name


def _upgrade_folder(ctx: KBContext, home: Path, name: str) -> Path:
    folder = home / _git_pack_name(name)
    if folder not in ctx.pack_paths:
        raise ValueError(f"the KB has no installed Git pack {name!r}")
    return folder


def _publish_pack(ctx: KBContext, merged: Pack, stage: Path, target: Path, *, upgrade: bool, apply: bool) -> None:
    kb_dir = Path(ctx.kb_dir)
    fs = LocalFS(ROOT)
    backup = target.with_name(f".{target.name}.previous")
    if upgrade:
        if backup.exists() or is_link(backup):
            raise ValueError(f"an earlier upgrade left a backup at {backup}")
        if _pack_digest(target) != _pin_at(target).digest:
            raise ValueError("the installed pack has local edits")
        target.rename(backup)
    elif target.exists() or is_link(target):
        raise ValueError("the target pack directory already exists")
    published = False
    try:
        stage.rename(target)
        published = True
        refs = fs.read_kb_config(str(kb_dir)).pack
        if not upgrade:
            refs = (*refs, pack_as_written(target, kb_dir))
        codec = ctx.codec.checked_by(make_first(ctx.cfg, kb_dir, merged))
        done = add_pack(
            fs, codec, ctx.clock, kb_dir=str(kb_dir), dump_dir=str(ctx.dump_dir), merged=merged,
            renamed=lambda config: with_packs(config, refs), apply=apply,
        )
        if not done.written:
            raise ValueError(done.error or "confirmed facts would need a new review; use --apply")
    except Exception:
        if published:
            target.rename(stage)
        if upgrade:
            backup.rename(target)
        raise
    if upgrade:
        shutil.rmtree(backup)


def _git_pack(loader: TomlPackLoader, args: argparse.Namespace) -> int:
    upgrade = args.cmd == "upgrade"
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        kb_dir = Path(ctx.kb_dir)
        home = kb_dir / "packs"
        if kb_dir.is_relative_to(ROOT) or is_link(home):
            raise ValueError("install Git packs into the KB's own packs folder outside the program repository")
        previous = _pin_at(_upgrade_folder(ctx, home, args.name)) if upgrade else None
        url = _git_url(previous.url if previous else args.url)
        if not args.rev or args.rev.startswith("-") or ":" in args.rev or not args.rev.isprintable():
            raise ValueError("use a Git branch, tag, or commit as --rev")
        home.mkdir(exist_ok=True)
        with TemporaryDirectory(prefix="gungye-wiki-pack-") as clone, TemporaryDirectory(prefix=".incoming-", dir=home) as incoming:
            repo, stage = Path(clone), Path(incoming) / "pack"
            read_pack_git(repo, "init", "--quiet")
            read_pack_git(repo, "fetch", "--quiet", "--no-tags", url, args.rev)
            sha = read_pack_git(repo, "rev-parse", "FETCH_HEAD^{commit}").decode("ascii").strip()
            if previous and sha == previous.commit:
                with ctx.codec.locked(str(ctx.dump_dir)):
                    current = load_kb_context(args.kb, sources="skip")
                    target = _upgrade_folder(current, home, args.name)
                    if _pin_at(target) != previous:
                        raise ValueError("the pack changed during download; retry the upgrade")
                    if _pack_digest(target) != previous.digest:
                        raise ValueError("the installed pack has local edits")
                print(f"ok pack upgrade {args.name} commit={sha}")
                return 0
            if previous:
                read_pack_git(repo, "merge-base", "--is-ancestor", previous.commit, sha)
            _snapshot_pack(repo, sha, stage)
            new = loader.load(str(stage))
            _git_pack_name(new.name)
            if wrong := lint_pack(new):
                raise ValueError("; ".join(wrong))
            if upgrade and new.name != args.name:
                raise ValueError("the updated Git pack has a different name")
            pin = GitPackPin(url, sha, _pack_digest(stage))
            (stage / GIT_PACK_PIN).write_text(json.dumps(asdict(pin)) + "\n", encoding="utf-8")
            with ctx.codec.locked(str(ctx.dump_dir)):
                current = load_kb_context(args.kb, sources="skip")
                if previous and _pin_at(_upgrade_folder(current, home, args.name)) != previous:
                    raise ValueError("the pack changed during download; retry the upgrade")
                parts = replacing_pack(current.pack.parts or (current.pack,), new, upgrade=upgrade)
                merged = merge_packs(parts, loader.catalogue())
                _publish_pack(current, merged, stage, home / new.name, upgrade=upgrade, apply=args.apply)
        print(f"ok pack {args.cmd} {new.name} commit={sha}")
        return 0
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL pack {args.cmd} {exc}", file=sys.stderr)
        return 1


def _merged(parts: Sequence[Pack], new: Pack, loader: TomlPackLoader) -> Pack:
    try:
        return merge_packs([*parts, new], loader.catalogue())
    except ValueError as exc:
        if _WORK_LOG not in {p.name for p in (*parts, new)}:
            raise
        command = as_commands_for(ROOT, f"uv run scripts/log.py add done {quoted('[project] what you did')}")
        raise ValueError(f"{exc}\nThe work log is a wiki of its own, beside the others. This writes into it from any folder: {command}") from exc


def _add(loader: TomlPackLoader, args: argparse.Namespace) -> int:
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        kb_dir, place = Path(ctx.kb_dir), resolve_pack_path(args.path, Path(ctx.kb_dir))
        parts, new = ctx.pack.parts or (ctx.pack,), loader.load(str(place), beside=True)
        if new.name in {p.name for p in parts}:
            raise ValueError(f"the KB has the pack {new.name!r} already")
        if ctx.codec.older_readers is not None and place.parent == ROOT / "packs":  # before anything is written
            with ctx.codec.look(str(ctx.dump_dir)) as look:
                ctx.codec.older_readers.keep_out_pack(place.name, look.everything)
        fs = LocalFS(ROOT)
        named = (*fs.read_kb_config(str(kb_dir)).pack, pack_as_written(place, kb_dir))
        merged = _merged(parts, new, loader)
        codec = ctx.codec.checked_by(make_first(ctx.cfg, kb_dir, merged))  # the rows of this write follow the new pack
        done = add_pack(
            fs, codec, ctx.clock, kb_dir=str(kb_dir), dump_dir=str(ctx.dump_dir), merged=merged, renamed=lambda text: with_packs(text, named), apply=args.apply)
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL pack add {exc}", file=sys.stderr)
        return 1
    lowered = ", ".join(f"{kind} ({count})" for kind, count in sorted(done.lowered.items()))
    if done.error:
        print(f"FAIL pack add {done.error}", file=sys.stderr)
        return 1
    if not done.written:
        print(f"nothing written: the changes of {new.name} make these confirmed facts unconfirmed: {lowered}. Go on with --apply")
        return 1
    print(f"ok pack add {new.name} recorded={len(done.applied)}" + (f" to review again: {lowered}" if lowered else ""))
    return 0


def _remove(loader: TomlPackLoader, args: argparse.Namespace) -> int:
    try:
        ctx = load_kb_context(args.kb, sources="skip")
        fs, kb_dir = LocalFS(ROOT), Path(ctx.kb_dir)
        names = [p.name for p in ctx.pack.parts or (ctx.pack,)]
        if args.name not in names:
            raise ValueError(f"the KB has no pack {args.name!r}, it has {', '.join(names)}")
        if len(names) == 1:
            raise ValueError("a KB needs a pack, and this is its only one")
        at = names.index(args.name)
        places, written = list(ctx.pack_paths), list(fs.read_kb_config(str(kb_dir)).pack)
        del places[at], written[at]
        done = remove_pack(
            fs, ctx.codec, ctx.check_rows, kb_dir=str(kb_dir), dump_dir=str(ctx.dump_dir), now=ctx.pack, rest=open_packs(loader, places),
            name=args.name, renamed=lambda text: with_packs(text, written))
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL pack remove {exc}", file=sys.stderr)
        return 1
    if done.error or done.in_use:
        more = f" and {len(done.in_use) - 3} more" if len(done.in_use) > 3 else ""
        print(f"FAIL pack remove {done.error or 'nothing written, facts need this pack: ' + '; '.join(done.in_use[:3]) + more}", file=sys.stderr)
        return 1
    print(f"ok pack remove {args.name} (its words stay)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
