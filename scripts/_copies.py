"""The one step that clears what this computer keeps of a KB beside its folder. Used by ingest, build, update, sync and delete."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.cache.kept_copies import KeptCopies
from gungye_wiki.adapters.state_lock import state_lock
from gungye_wiki.adapters.store.sqlite_store import remove_unfinished
from gungye_wiki.domain.derived import compute_fingerprint
from gungye_wiki.domain.model import local_columns
from gungye_wiki.domain.told import one_line
from scripts._wiring import KBContext

IN_GIT = "The history of git still holds them, and an answer shows one while a row cites its old commit. A password that stood there must be changed."


def clear_copies(
    ctx: KBContext, always: bool = False, building: bool = False, spare: bool = True, former: bool = False,
) -> tuple[list[str], list[str]]:
    """Clears them when the rows are not those of the last time. Returns (what was cleared, what may still hold an old text).

    `spare`: the living database may stay when it holds these rows and nothing older. `former`: the files of 0.8.3 are emptied as well, for a
    command that says that a text is gone from this computer; that version fills them again."""
    if next(ctx.kb_dir.glob("kb.db[-.]*"), None) is not None:  # what a build that was ended has left beside `kb.db`
        with state_lock(ctx.kb_dir):
            remove_unfinished(ctx.kb_dir / "kb.db")
    copies = KeptCopies(default_cache_dir(), ctx.kb_dir)
    state = ctx.codec.fingerprint(str(ctx.dump_dir))
    if not always and copies.cleared_for(state):
        return [], []
    done, left = copies.clear(state, compute_fingerprint(ctx.pack.raw_fingerprint, state) if spare else None, building)
    return done, left + (copies.clear_former() if former else [])


def tell_cleared(ctx: KBContext, command: str, gone: int = 0, held: Sequence[str] = (), always: bool = False, building: bool = False) -> None:
    """The same for a command that has just written rows or the database, in at most three lines on stderr, so that --json stays whole.

    `gone`: texts that left the rows. `held`: passages that stay, because somebody reviewed them, although no original has them any more.
    """
    # A passage that stays although no original has it is in the rows. Where the files hold no text, the database has the only one.
    _, left = clear_copies(ctx, always, building, spare=not held or "text" in local_columns(ctx.cfg.codec, "chunk"))
    if left:
        print(f"WARN {command} an old text may still be in {' and '.join(left)} on this computer; the next {command} tries again", file=sys.stderr)
    if held:
        print(
            f"note {command}: {len(held)} reviewed passage(s) are in no original any more and stay in this knowledge base, e.g. {one_line(held[0])}",
            file=sys.stderr)
    if gone:
        then = "; run build.py to take them out of the database too" if command == "ingest" else ""
        print(f"note {command}: {gone} old passage(s) left this knowledge base{then}. {IN_GIT}", file=sys.stderr)
