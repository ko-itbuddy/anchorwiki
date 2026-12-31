"""What the parts of `log.py` share: a command as it is typed on this computer, and the rows as an answer reads them."""

from __future__ import annotations

import contextlib
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.log_rows import LogRows
from gungye_wiki.adapters.own_log import ApartLog, OwnLog, read_own_log
from gungye_wiki.adapters.program import as_commands_for
from gungye_wiki.adapters.store.sqlite_store import SqliteStore
from gungye_wiki.application.log_index_uc import CannotIndex
from gungye_wiki.application.sources import own_sources
from gungye_wiki.application.view_uc import CheckedView, open_view
from gungye_wiki.domain.lesson_files import LESSONS
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.ports.protocols import KnowledgeStore
from scripts._wiring import KBContext, make_evidence_adapters, make_history, make_vcs_by_kind, make_view

ROOT = Path(__file__).resolve().parents[1]


def settings_of(ctx: KBContext) -> OwnLog | ApartLog:
    """What is set for this log: its clones, and the remotes that a person agreed to. For a log of somebody else, what holds for the main one."""
    own = read_own_log()
    return own.of(Path(ctx.kb_dir)) or own


def command(kb: str | None, *words: str) -> str:
    """A command as it can be pasted. `kb`: the `--kb` that this one was called with, or the next one would mean another log."""
    said = as_commands_for(ROOT, "uv run scripts/log.py")
    for word in words:
        said += f" {quoted(word)}"
    return said if kb is None else f"{said} --kb {quoted(kb)}"


@contextlib.contextmanager
def checked_view(ctx: KBContext) -> Iterator[CheckedView]:
    """The view that an answer keeps, not the dumps."""
    with tempfile.TemporaryDirectory(prefix="kag-view-") as folder:
        stores, cache, notes = make_view(ctx.cfg, ctx.kb_dir, Path(folder))
        view, errors = open_view(
            ctx.fs, ctx.codec, ctx.clock, ctx.pack, make_vcs_by_kind(ctx.kb_dir), make_evidence_adapters(ctx.kb_dir), kb_dir=str(ctx.kb_dir),
            dump_dir=str(ctx.dump_dir), stores=stores, notes=notes, cache=cache, latest_sources=ctx.snapshotted, history=make_history(), peers=ctx.peers)
        if view is None:
            raise CannotIndex("; ".join(errors))
        yield view


def rows_of(store: KnowledgeStore) -> LogRows:
    if not isinstance(store, SqliteStore):  # the log keeps its rows beside those of the wiki, in one file of SQLite
        raise CannotIndex("the log can only be searched in a wiki that is kept in SQLite")
    return LogRows(Path(store.db_path))


def sources_of_lessons(ctx: KBContext) -> list[dict[str, Any]]:
    with ctx.codec.look(str(ctx.dump_dir), "source") as unit:
        return [raw for raw in own_sources(unit.find("source")) if raw["kind"] == LESSONS]
