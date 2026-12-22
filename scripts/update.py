"""Bring a KB up to date with its sources, in one command.

  uv run scripts/update.py [--kb DIR] [--full] [--no-map]      (short: anc update --kb DIR)

Runs what this KB needs, in this order, and says what each step did and how long it took:
  fetch     the latest commit of every source; every later step reads exactly this commit
  evidence  follows cited text that moved; a confirmed row whose text changed is unconfirmed again
  ingest    the text pieces of the sources that changed
  map       routes, calls and tables, when the KB has a map or web, Java or PHP code (as map.py)
  extract   the code, rule and design rows of the sources that changed
  build     the search database, when the stored rows changed
  check     the same result as check.py
A source that did not change is not read again; `--full` reads them all. The first step that fails
ends the run with its exit code; what was stored before stays, and the same command goes on.

It never confirms, reviews or deletes what a person wrote, asks no model, and does not download
pages, tickets or designs from other services (scripts/connect.py does). What only a person or a
model can do is counted at the end.
Exit codes: 0 = done and every check passes, 1 = a step or a check failed, 4 = a source cannot be fetched.
"""

from __future__ import annotations

import argparse
import importlib.util
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.application.build_uc import build_kb  # noqa: E402
from kagkit.application.extract_uc import extract_sources  # noqa: E402
from kagkit.application.fetch_uc import fetch_sources  # noqa: E402
from kagkit.application.gap_uc import fillable_gaps, load_open_calls  # noqa: E402
from kagkit.application.index_uc import source_status  # noqa: E402
from kagkit.application.ingest_uc import ingest_sources  # noqa: E402
from kagkit.application.refresh_uc import refresh_evidence  # noqa: E402
from kagkit.application.update_uc import (  # noqa: E402
    load_states,
    map_reason,
    save_states,
    source_states,
    what_is_left,
)
from kagkit.domain.derived import compute_fingerprint  # noqa: E402
from kagkit.domain.model import SourceUnreachableError  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext,
    close_snapshots,
    closes_snapshots,
    load_kb_context,
    make_code_analyzers,
    make_evidence_adapters,
    make_vcs_by_kind,
    program_version,
    report_refused,
)
from scripts.check import check_kb  # noqa: E402
from scripts.map import draw_into_kb, make_readers  # noqa: E402

_AGAIN = "KAG_UPDATE_HAS_EXTRAS"  # set for the second start, so that there is never a third
_PARSERS = ("tree_sitter", "sqlglot")


class NeedsParsers(Exception):
    """The map needs parser packages that this Python does not have."""


class Update:
    """The steps on one loaded KB. Each reads the stored rows anew: it sees what the one before wrote."""

    def __init__(self, ctx: KBContext, full: bool, no_map: bool) -> None:
        self.ctx, self.full, self.no_map = ctx, full, no_map
        self.kb_dir, self.dump_dir = str(ctx.kb_dir), str(ctx.dump_dir)
        self.vcs, self.adapters = make_vcs_by_kind(), make_evidence_adapters(ctx.kb_dir)
        self.program = program_version()
        self.known = {} if full else load_states(ctx.fs, self.kb_dir)
        self.stale = 0

    def _states(self, known: dict[str, tuple[str, str]]) -> dict[str, tuple[str, str]]:
        ctx = self.ctx
        return source_states(ctx.fs, ctx.pack, ctx.codec.read(self.dump_dir), self.vcs, self.kb_dir, self.program, known)

    def _changed(self) -> list[str]:
        now = self._states(self.known)
        return sorted(name for name, (state, _) in now.items() if self.known.get(name, ("",))[0] != state)

    def fetch(self) -> tuple[int, str]:
        ctx = self.ctx
        res = fetch_sources(ctx.fs, ctx.codec, ctx.clock, self.vcs, kb_dir=self.kb_dir, dump_dir=self.dump_dir)
        for error in res.errors:
            print(f"FAIL fetch {error}", file=sys.stderr)
        if not res.ok:
            return 1, ""
        changed = self._changed()
        return 0, f"{len(res.fetched)} sources, to read again: {', '.join(changed) or 'none'}"

    def evidence(self) -> tuple[int, str]:
        ctx, changed = self.ctx, self._changed()
        if not changed:
            return 0, "nothing changed"
        res = refresh_evidence(
            ctx.fs, ctx.codec, ctx.clock, ctx.pack, self.adapters, kb_dir=self.kb_dir, dump_dir=self.dump_dir, only=changed,
            code_vcs=self.vcs["code"],
        )
        for error in res.errors:
            print(f"FAIL evidence {error}", file=sys.stderr)
        if not res.ok:
            return res.exit_code, ""
        for key in res.downgraded:
            print(f"  no longer confirmed, its text changed: {key}")
        for item in res.superseded:
            print(f"  superseded: {item}")
        return report_refused(res.refused), f"moved={res.moved} no_longer_confirmed={len(res.downgraded)}"

    def ingest(self) -> tuple[int, str]:
        ctx, changed = self.ctx, self._changed()
        if not changed:
            return 0, "nothing changed"
        res = ingest_sources(
            ctx.fs, ctx.codec, ctx.pack, self.vcs, self.adapters, kb_dir=self.kb_dir, dump_dir=self.dump_dir,
            source_filter=changed, may_be_empty=True,
        )
        for error in res.errors:
            print(f"FAIL ingest {error}", file=sys.stderr)
        return report_refused(res.refused) if res.ok else 1, f"read {', '.join(changed)}: chunks={res.chunks_written}"

    def map(self) -> tuple[int, str]:
        ctx = self.ctx
        if self.no_map:
            return 0, "left out (--no-map)"
        readers = [r for r in make_readers() if r.language("x.py") is None]
        why = map_reason(
            ctx.codec.read(self.dump_dir), ctx.pack, self.vcs["code"], ctx.fs, self.kb_dir,
            lambda path: any(r.language(path) for r in readers),
        )
        if not why:
            return 0, "not needed: this KB has no map, and no web, Java or PHP code"
        if any(importlib.util.find_spec(name) is None for name in _PARSERS):
            raise NeedsParsers
        return draw_into_kb(ctx, [], False, "auto", self.full, last=False), why

    def extract(self) -> tuple[int, str]:
        ctx, changed = self.ctx, self._changed()
        if not changed:
            return 0, "nothing changed"
        kinds = {str(s["name"]): self._adapter(str(s["kind"])) for s in ctx.codec.read_table(self.dump_dir, "source")}
        # Rules may amend each other, and designs share ids, across sources: one of them reads its whole kind.
        whole = {kinds[name] for name in changed} & {"law", "design"}
        chosen = [n for n, kind in kinds.items() if n in changed or kind in whole]
        res = extract_sources(
            ctx.fs, ctx.codec, ctx.clock, ctx.pack, self.vcs, self.adapters, analyzers=make_code_analyzers(ctx.pack),
            kb_dir=self.kb_dir, dump_dir=self.dump_dir, source_filter=chosen,
        )
        if res.nothing_matched:
            return 0, f"no rule of the pack reads {', '.join(changed)}"
        for error in res.errors:
            print(f"FAIL extract {error}", file=sys.stderr)
        for label, items in (
            ("dropped (it was read from another file)", res.dropped), ("unparsed", res.unparsed),
            ("no longer confirmed", res.downgraded), ("its file is gone or moved", res.stranded),
        ):
            for item in items:
                print(f"  {label}: {item}")
        if res.stranded:
            print("  a file moved? uv run scripts/migrate.py --ids --resolve-path <source>:<old>=<new> --apply")
        if not res.ok:
            return res.exit_code, ""
        return report_refused(res.refused), f"read {', '.join(chosen)}: nodes={res.nodes_written} edges={res.edges_written}"

    def _adapter(self, kind: str) -> str:
        spec = self.ctx.pack.evidence_kinds.get(kind)
        return spec.adapter if spec else kind

    def build(self) -> tuple[int, str]:
        ctx = self.ctx
        wanted = compute_fingerprint(ctx.pack.raw_fingerprint, ctx.codec.fingerprint(self.dump_dir))
        if ctx.store.fingerprint() == wanted:
            what = "the database is up to date"
        else:
            res = build_kb(ctx.codec, ctx.store, ctx.clock, self.dump_dir, ctx.pack)
            if res.warning:
                print(f"WARN build {res.warning}", file=sys.stderr)
            for error in res.errors or []:
                print(f"FAIL build {error}", file=sys.stderr)
            if not res.ok:
                return 1, ""
            what = f"nodes={(res.counts or {}).get('node', 0)} chunks={(res.counts or {}).get('chunk', 0)}"
        save_states(ctx.fs, self.kb_dir, self._states({}))
        return 0, what

    def check(self) -> tuple[int, str]:
        code, self.stale = check_kb(self.ctx)
        return code, "every check passes" if code == 0 else "the FAIL lines above need someone"

    def left(self) -> str:
        ctx = self.ctx
        rows = ctx.codec.read(self.dump_dir)
        statuses = source_status(rows, ctx.pack, self.vcs["code"], ctx.fs, self.kb_dir)
        gaps, _ = fillable_gaps(rows, ctx.pack, load_open_calls(ctx.fs, self.kb_dir), statuses)
        left = what_is_left(rows, statuses, len(gaps), self.stale)
        return (
            f"left for a person or a model: open gaps {left.open_gaps} ({left.for_model} a model may fill),"
            f" unreviewed rows {left.unreviewed}, stale evidence {left.stale}"
        )


STEPS = ("fetch", "evidence", "ingest", "map", "extract", "build", "check")


def run_steps(update: Update) -> int:
    for number, name in enumerate(STEPS):
        started = time.monotonic()
        step: Callable[[], tuple[int, str]] = getattr(update, name)
        try:
            code, what = step()
        except (NeedsParsers, SourceUnreachableError):
            raise
        except Exception as exc:  # noqa: BLE001
            code, what = 1, ""
            print(f"FAIL {name} {exc}", file=sys.stderr)
        took = time.monotonic() - started
        print(f"[{name}] {'ok' if code == 0 else f'exit {code}'}, {took:.1f} s{': ' + what if what else ''}", flush=True)
        if code and name != "check":
            print(
                f"STOPPED at {name}. Stored: {', '.join(STEPS[:number]) or 'nothing'}, and of {name} only what it reports above."
                f" Not run: {', '.join(STEPS[number + 1:])}. Run the same command again to go on.", file=sys.stderr,
            )
            return code
    print(update.left())
    return code


def _with_parsers(argv: list[str]) -> int | None:
    """Start again with the parser packages; None when that is not possible."""
    uv = shutil.which("uv")
    if uv is None or os.environ.get(_AGAIN):
        return None
    print("the map needs its parsers: starting again with them", flush=True)
    command = [uv, "run", "--project", str(ROOT), "--extra", "map", "--extra", "ddl", str(Path(__file__).resolve()), *argv]
    return subprocess.run(command, env={**os.environ, _AGAIN: "1"}, check=False).returncode


@closes_snapshots("update")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--kb", default="kb", help="KB directory")
    parser.add_argument("--full", action="store_true", help="read unchanged sources again too")
    parser.add_argument("--no-map", action="store_true", help="leave the map as it is")
    args = parser.parse_args(argv)
    started = time.monotonic()
    try:
        ctx = load_kb_context(args.kb)
    except SourceUnreachableError:
        raise
    except Exception as exc:  # noqa: BLE001
        print(f"FAIL update {exc}; nothing was changed", file=sys.stderr)
        return 1
    print(f"[load] ok, {time.monotonic() - started:.1f} s: sources read at their latest commit", flush=True)
    try:
        return run_steps(Update(ctx, args.full, args.no_map))
    except NeedsParsers:
        close_snapshots()
        code = _with_parsers(list(sys.argv[1:] if argv is None else argv))
        if code is None:
            print("FAIL map parsers are missing. Run with: uv run --extra map --extra ddl scripts/update.py ...", file=sys.stderr)
            return 1
        return code


if __name__ == "__main__":
    raise SystemExit(main())
