"""Preview, export, and resolve links to a task's source KB items."""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("context_pack", packages=True)

from gungye_wiki.adapters.codec.sqldump import files_apart, state_in  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.peer_folder import PeerFolders, place_of  # noqa: E402
from gungye_wiki.adapters.peers import id_of  # noqa: E402
from gungye_wiki.adapters.vcs.git_env import repository_at, run_git  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl, plain_ref  # noqa: E402
from gungye_wiki.adapters.vcs.questions import linked_folders, open_questions, refusal  # noqa: E402
from gungye_wiki.application.context_handoff_uc import RevisionOf, collect, inspect  # noqa: E402
from gungye_wiki.application.sources import resolve_source  # noqa: E402
from gungye_wiki.domain.context_handoff import MAX_HANDOFF_BYTES, Handoff  # noqa: E402
from gungye_wiki.domain.disclosure import Peer, own_sources  # noqa: E402
from gungye_wiki.domain.lesson_files import LESSONS  # noqa: E402
from gungye_wiki.domain.model import (  # noqa: E402
    DUMP_FORMATS, OLD_FORMATS, KBConfig, Source, SourceUnreachableError, UntrustedRepositoryError, older_format,
)
from gungye_wiki.domain.pack_schema import Pack  # noqa: E402
from gungye_wiki.domain.peer_items import PeerReading, items_of  # noqa: E402
from gungye_wiki.domain.redaction import mask_tree, mask_values  # noqa: E402
from gungye_wiki.domain.removal import take_out  # noqa: E402
from gungye_wiki.domain.signs import is_commit  # noqa: E402
from gungye_wiki.domain.source_state import is_read  # noqa: E402
from scripts._wiring import (  # noqa: E402
    REPO_ROOT, add_kb_option, closes_snapshots, make_vcs_by_kind, open_packs, resolve_packs, with_fetch_line,
)


def _config(kb: Path, fs: LocalFS) -> KBConfig:
    if questions := linked_folders(kb):
        raise UntrustedRepositoryError(refusal(kb, questions))
    return fs.read_kb_config(str(kb))


def _pack(kb: Path, cfg: KBConfig) -> Pack:
    paths = resolve_packs(cfg, kb)
    if questions := open_questions(kb, [], [path for path in paths if not path.is_relative_to(REPO_ROOT)], git=False):
        raise UntrustedRepositoryError(refusal(kb, questions))
    return open_packs(TomlPackLoader(), paths)


def _local(kb: Path, cfg: KBConfig) -> PeerReading:
    form, identity = cfg.codec, cfg.identity
    if form not in DUMP_FORMATS:
        raise ValueError(older_format(form) if form in OLD_FORMATS else f"unknown codec adapter: {form!r}")
    files = files_apart(kb)
    if files.waiting:
        raise ValueError("a dump write is waiting to finish; try again after it has finished")
    state = state_in(kb / "dumps", files.base, DUMP_FORMATS[form], form)
    deletions = state.deletions
    rows, _ = take_out(state.rows, deletions.keys())
    items, whole = items_of(rows)
    sources = {str(row["name"]): row for row in rows.table("source")}
    return PeerReading(Peer(identity.name, identity.id, identity.visibility), items, sources,
                       whole=whole and bool(items), deletions=deletions)


def _origin_head(repo: Path, src: Source) -> str | None:
    branch = plain_ref(src.main_branch or "HEAD")
    branch = branch.removeprefix("refs/remotes/").removeprefix("origin/").removeprefix("refs/heads/")
    ref = "HEAD" if branch == "HEAD" else f"refs/heads/{branch}"
    listed = run_git(repo, ["ls-remote", "origin", ref], text=True, encoding="utf-8", errors="replace")
    if listed.returncode == 0:
        for line in listed.stdout.splitlines():
            commit, _, name = line.partition("\t")
            if name == ref and is_commit(commit):
                return commit
    return None


def _source_head(kb: Path, pack: Pack, src: Source) -> str | None:
    if src.location.startswith(("http://", "https://")):
        return None
    place = Path(src.location)
    if not place.exists():
        return None
    lesson = src.kind == LESSONS
    if open_questions(kb, [] if lesson else [place], git=not lesson, lessons=[place] if lesson else []):
        return None
    vcs = make_vcs_by_kind(kb)
    repo = None if lesson else repository_at(place if place.is_dir() else place.parent)
    if repo:
        own_repo = repository_at(kb)
        same_repo = own_repo is not None and repo.top == own_repo.top
        if same_repo:
            assert own_repo is not None
            return GitVersionControl(is_kb_repo=lambda root: (
                (found := repository_at(Path(root))) is not None and found.top == own_repo.top
            )).head(src)
        if "remote.origin.url" in repo.settings:
            return _origin_head(repo.top, src)
        return vcs["code"].head(src)
    adapter = pack.adapter_of(src.kind)
    if adapter == "code":
        return None
    ok, revision = vcs[adapter].fetch(src)
    return revision if ok else None


def _revision_reader(local_kb: Path, cfg: KBConfig, fs: LocalFS) -> RevisionOf:
    def workspace(kb_id: str) -> tuple[Path, Pack] | None:
        if kb_id == cfg.identity.id:
            return local_kb, _pack(local_kb, cfg)
        entry = place_of(kb_id)
        if isinstance(entry, str) or not entry.trust:
            return None
        kb = Path(entry.path).resolve()
        return kb, _pack(kb, _config(kb, fs))

    workspaces: dict[str, tuple[Path, Pack] | None] = {}
    revisions: dict[tuple[str, str], str | None] = {}

    def resolve(reading: PeerReading, name: str) -> str | None:
        key = (reading.peer.id, name)
        if key not in revisions:
            revisions[key] = None
            try:
                sources = own_sources([dict(row)] if (row := reading.sources.get(name)) is not None else [])
                if sources and is_read(sources[0]):
                    peer = reading.peer.id
                    if peer not in workspaces:
                        workspaces[peer] = workspace(peer)
                    if opened := workspaces[peer]:
                        kb, pack = opened
                        revisions[key] = _source_head(kb, pack, resolve_source(sources[0], str(kb), fs))
            except (SourceUnreachableError, OSError, KeyError, RuntimeError, ValueError):
                pass
        return revisions[key]

    return resolve


def add_options(parser: argparse.ArgumentParser) -> None:
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("preview", "export"):
        command = commands.add_parser(name, help=f"{name} references for a task")
        command.add_argument("task")
        command.add_argument("--peer", action="append", default=[], help="also search a KB registered on this machine")
        command.add_argument("--include", action="append", default=[], metavar="ITEM", help="keep an item by id or KB-ID/ITEM-ID")
        command.add_argument("--exclude", action="append", default=[], metavar="ITEM", help="leave out an item by id or KB-ID/ITEM-ID")
        command.add_argument("--max-bytes", type=int, default=3800, help="maximum size of the UTF-8 manifest")
        if name == "export":
            command.add_argument("--output", type=Path, help="new manifest file; omit to write to stdout")
        add_kb_option(command, reads=True)
    for name in ("import", "complete"):
        command = commands.add_parser(name, help="resolve a manifest and check its stamps")
        command.add_argument("manifest", type=Path, help="handoff manifest, or - to read stdin")
        if name == "complete":
            route = "repeatable; prefix with personal: or team: (default: personal)"
            command.add_argument("--finding", action="append", default=[], help=route)
            command.add_argument("--decision", action="append", default=[], help=route)
        add_kb_option(command, reads=True)


def _print(value: Any) -> None:
    print(json.dumps(mask_tree(value), ensure_ascii=False, indent=2))


def _routed(entries: list[str]) -> list[dict[str, str]]:
    result = []
    for entry in entries:
        prefix, split, rest = entry.partition(":")
        destination, text = (prefix, rest) if split and prefix in {"personal", "team"} else ("personal", entry)
        if not text.strip():
            raise ValueError("findings and decisions must contain text")
        result.append({"text": text.strip(), "destination": destination})
    return result


def _read_manifest(path: Path) -> Handoff:
    if str(path) == "-":
        raw = sys.stdin.buffer.read(MAX_HANDOFF_BYTES + 1)
    else:
        with path.open("rb") as stream:
            raw = stream.read(MAX_HANDOFF_BYTES + 1)
    if len(raw) > MAX_HANDOFF_BYTES:
        raise ValueError(f"handoff exceeds the limit of {MAX_HANDOFF_BYTES} bytes")
    return Handoff.read(raw.decode("utf-8"))


def run(args: argparse.Namespace) -> int:
    try:
        handoff = _read_manifest(args.manifest) if args.action in ("import", "complete") else None
        kb_dir, fs, folders = Path(args.kb).resolve(), LocalFS(REPO_ROOT), PeerFolders()
        cfg = _config(kb_dir, fs)
        local = _local(kb_dir, cfg)
        revision_of = _revision_reader(kb_dir, cfg, fs)

        def read(kb: str) -> PeerReading:
            return local if kb == local.peer.id else folders.read(kb)

        if handoff is None:
            peers = dict.fromkeys(id_of(name.removeprefix("@")) for name in args.peer)
            if "" in peers:
                raise ValueError("each peer must have a stable KB id on the registered list")
            readings = [local, *(read(kb) for kb in peers if kb != local.peer.id)]
            handoff = collect(mask_values(args.task, words=True), readings, revision_of,
                              include=args.include, exclude=args.exclude, max_bytes=args.max_bytes)
            if args.action == "export":
                if any(mask_values(ref.kb, words=True) != ref.kb or mask_values(ref.item, words=True) != ref.item
                       for ref in handoff.items):
                    raise ValueError("exclude items with redacted reference identifiers before exporting")
                if args.output is None:
                    print(handoff.text(), end="")
                else:
                    with args.output.open("x", encoding="utf-8", newline="") as stream:
                        stream.write(handoff.text())
                return 0
            _print({"manifest_bytes": len(handoff.text().encode("utf-8")),
                    "omitted": handoff.omitted, "items": inspect(handoff, read, revision_of)})
            return 0
        items = inspect(handoff, read, revision_of)
        result: dict[str, Any] = {"task": handoff.task, "omitted": handoff.omitted, "items": items}
        if args.action == "complete":
            result.update(drift=dict(Counter(item["status"] for item in items)),
                          findings=_routed(args.finding), decisions=_routed(args.decision))
        _print(result)
        return 0
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"FAIL context_pack {mask_values(with_fetch_line(str(exc), Path(args.kb)))}", file=sys.stderr)
        return 1


@closes_snapshots("context_pack")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    add_options(parser)
    return run(parser.parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
