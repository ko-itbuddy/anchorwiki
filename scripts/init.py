"""CLI: uv run scripts/init.py --pack packs/<name> [--kb DIR] [--name N] [--visibility private|public]
     uv run scripts/init.py --ci github|gitlab --kb DIR   (only the file that lets the server check each request to merge)"""

from __future__ import annotations

import argparse
import sys
import uuid
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("init", packages=True)  # before an import that such a Python cannot do

import tomllib  # noqa: E402

from gungye_wiki.adapters.ci_files import HOSTS, write_ci  # noqa: E402
from gungye_wiki.adapters.clock import SystemClock  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.peers import read_identity  # noqa: E402
from gungye_wiki.adapters.program import version_in  # noqa: E402
from gungye_wiki.adapters.vcs.trust import Question, how_to_accept  # noqa: E402
from gungye_wiki.adapters.vcs.waiting import note_waiting  # noqa: E402
from gungye_wiki.application.gateway import init_kb  # noqa: E402
from gungye_wiki.application.pack_service import TEAM_PACKS, packs_for_team  # noqa: E402
from gungye_wiki.domain.model import DEFAULT_FORMAT, DUMP_FORMATS, OLD_FORMATS, KBConfig, older_format  # noqa: E402
from gungye_wiki.domain.pack_schema import Pack  # noqa: E402
from gungye_wiki.domain.told import one_line  # noqa: E402
from gungye_wiki.domain.peers import PUBLIC, VISIBILITIES, Identity, problem_with  # noqa: E402
from gungye_wiki.adapters.store.first import RowsFirst  # noqa: E402
from scripts._wiring import add_kb_option, make_codec, open_packs, pack_as_written, resolve_pack_path, what_is_open  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from scripts.push_check import keep_push_check, may_declare_public, refused_public  # noqa: E402


def _packs_of_the_program() -> dict[str, Path]:
    return {manifest.parent.name: manifest.parent for manifest in sorted((ROOT / "packs").glob("*/pack.toml"))}


def _write_ci(host: str, kb_dir: Path, *, full: bool = False) -> int:
    if not (kb_dir / "kb.toml").is_file():
        print(f"FAIL init no knowledge base in {one_line(str(kb_dir))}", file=sys.stderr)
        return 1
    try:
        said = write_ci(host, kb_dir, version_in(ROOT), full=full)
    except (OSError, ValueError) as exc:
        print(f"FAIL init {one_line(str(exc))}; no file for CI was written", file=sys.stderr)
        return 1
    print("\n".join(said))
    return 0


def _to_accept(kb_dir: Path) -> list[Question]:
    """What waits for the user's yes before a command can use the new KB; none where that cannot be told."""
    try:
        return what_is_open(kb_dir)
    except (OSError, ValueError, RuntimeError):
        return []  # the next command says what is wrong


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Initialize a KB directory.")
    parser.add_argument("--pack", default=None, help="Domain pack: its name (code-repo) or its folder; '?' lists the packs")
    parser.add_argument("--for-team", help=f"Apply packs for a comma-separated list of teams: {', '.join(TEAM_PACKS)}")
    add_kb_option(parser, new=True, what="Folder of the new KB")
    parser.add_argument("--store", default="sqlite", choices=["sqlite"])
    parser.add_argument("--codec", default=DEFAULT_FORMAT, choices=[DEFAULT_FORMAT], help="Format of the SQL files; with --force a wiki keeps its own")
    parser.add_argument("--cache", default="sqlite-cache", choices=["sqlite-cache", "null"])
    parser.add_argument("--force", action="store_true", help="Empty an existing knowledge base and start over")
    parser.add_argument("--name", default=None, help="Name by which other knowledge bases know this one: a-z, 0-9 and -")
    parser.add_argument("--visibility", default=None, choices=VISIBILITIES, help="Who may read this knowledge base")
    parser.add_argument("--refresh", default=None, metavar="WHERE", help="Where the automatic refresh runs, like \"office server, cron\"")
    parser.add_argument("--team", action="store_true", help="Several people use this knowledge base; doctor.py asks more of it")
    parser.add_argument("--ci", default=None, choices=HOSTS, help="Write the file by which GitHub Actions or GitLab CI checks this wiki before a merge; "
                                                                  "without --pack for a wiki that is there")
    parser.add_argument("--full", action="store_true", help="With --ci, rebuild and check the wiki on the server")
    return parser


class _InitPacks(TomlPackLoader):
    def __init__(self, pack: Pack) -> None:
        super().__init__()
        self._pack = pack

    def load(self, path: str, *, beside: bool = False) -> Pack:
        return self._pack


class _InitFS(LocalFS):
    def __init__(self, refs: tuple[str, ...]) -> None:
        super().__init__(ROOT)
        self._refs = refs

    def write_kb_config(self, kb_dir: str, cfg: KBConfig) -> None:
        super().write_kb_config(kb_dir, replace(cfg, pack=self._refs))


def _choose_packs(pack: str | None, teams: str | None) -> list[Path]:
    ours = _packs_of_the_program()
    paths = [ours[name] for name in packs_for_team(teams)] if teams is not None else []
    if pack is not None:
        try:
            path = resolve_pack_path(pack)
        except FileNotFoundError:
            path = None
        if (path is None or not path.is_dir()) and not {"/", "\\"} & set(pack):
            path = ours.get(pack)
        if path is None or not path.is_dir():
            print(f"FAIL init unknown pack: {pack}", file=sys.stderr)
            for name, place in ours.items():
                label = tomllib.loads((place / "pack.toml").read_text(encoding="utf-8")).get("description_ko", "")
                print(f"  {name}  {label}", file=sys.stderr)
            return []
        paths.insert(0, path)
    return list(dict.fromkeys(path.resolve() for path in paths))


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = _parser()
    args = parser.parse_args(argv)
    if args.full and args.ci is None:
        parser.error("--full requires --ci")
    if args.pack is None and args.for_team is None:
        if args.ci is None:
            parser.error("--pack or --for-team is required")
        return _write_ci(args.ci, Path(args.kb), full=args.full)
    if args.name is not None and (problem := problem_with("name", args.name)):
        parser.error(f"--{problem}")
    if args.refresh is not None and not args.refresh.isprintable():
        parser.error("--refresh is one line")

    try:
        paths = _choose_packs(args.pack, args.for_team)
    except ValueError as exc:
        parser.error(str(exc))
    if not paths:
        return 1

    kb_dir = Path(args.kb).resolve()
    refs = tuple(pack_as_written(path, kb_dir) for path in paths)
    fs = _InitFS(refs)
    loader = TomlPackLoader()
    clock = SystemClock()
    before = who = Identity()
    refresh, team = args.refresh, args.team
    if args.force and (kb_dir / "kb.toml").exists():
        try:
            before = who = read_identity(kb_dir)  # others know the KB by its id: starting over does not change it
            stored = fs.read_kb_config(str(kb_dir))
            if stored.codec in OLD_FORMATS:
                print(f"FAIL init {older_format(stored.codec)}; nothing changed", file=sys.stderr)
                return 1
            refresh, team = stored.refresh if refresh is None else refresh, team or stored.team
            if stored.codec in DUMP_FORMATS:  # its files are read before they are emptied
                args.codec = stored.codec
        except (OSError, ValueError) as exc:
            print(f"FAIL init its id would be lost: {exc}; repair or delete kb.toml first; nothing changed", file=sys.stderr)
            return 1
    who = replace(who, name=args.name or who.name, visibility=args.visibility or who.visibility)
    if who.visibility == PUBLIC != before.visibility and not (answer := may_declare_public(kb_dir)):
        return refused_public("init", answer)
    if who != before:
        who = replace(who, id="")  # often a copy that becomes a KB of its own
    who = replace(who, id=who.id or uuid.uuid4().hex)
    try:
        pack = open_packs(loader, paths)
        in_memory = RowsFirst(lambda: None, pack)
        init_kb(
            fs,
            _InitPacks(pack),
            make_codec(args.codec, first=in_memory),
            clock,
            kb_dir=str(kb_dir),
            pack_rel=refs[0],
            pack_abs=str(paths[0]),
            store_name=args.store,
            codec_name=args.codec,
            cache_name=args.cache,
            overwrite=args.force,
            identity=who,
            refresh=refresh or "",
            team=team,
        )
    except ValueError as exc:
        hint = "an existing KB of a newer format needs the newer program" if args.force else "--force empties it"
        print(f"FAIL init {exc}; nothing changed ({hint})", file=sys.stderr)
        return 1
    if before.id and who.id != before.id:
        print(
            f"note init the name or visibility changed, so this is another knowledge base now, with the new id {who.id}. "
            "To change them and keep the id, use scripts/peers.py name"
        )
    print(f"ok init {kb_dir} pack={','.join(refs)} store={args.store} codec={args.codec}")
    if args.codec == "sqldump-6" and not args.ci:
        print("note init: sqldump-6 wikis require Gungye Wiki 0.9.0+ (0.8.3 cannot open sqldump-6).")
    if waits := _to_accept(kb_dir):  # said once, here: the push check is put in by the first command after the yes
        note_waiting(kb_dir)
        print(f"note init: before the next command, {len(waits)} thing(s) of this folder need your yes. {how_to_accept(kb_dir)}")
    else:
        keep_push_check(kb_dir, say_off=True)
    return _write_ci(args.ci, kb_dir, full=args.full) if args.ci else 0


if __name__ == "__main__":
    raise SystemExit(main())
