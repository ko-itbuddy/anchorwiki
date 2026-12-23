"""The one step that clears what this computer keeps of a KB beside its folder. Used by ingest, build, update, sync and delete."""

from __future__ import annotations

import sys
from collections.abc import Sequence

from kagkit.adapters.cache._paths import default_cache_dir
from kagkit.adapters.cache.kept_copies import KeptCopies
from kagkit.domain.told import one_line
from scripts._wiring import KBContext

IN_GIT = "The history of git still holds the old text: a password that stood there must be changed."


def clear_copies(ctx: KBContext, always: bool = False) -> tuple[list[str], list[str]]:
    """Clears them when the rows are not those of the last time. Returns (what was cleared, what may still hold an old text)."""
    copies = KeptCopies(default_cache_dir(), ctx.kb_dir)
    state = ctx.codec.fingerprint(str(ctx.dump_dir))
    return ([], []) if not always and copies.cleared_for(state) else copies.clear(state)


def tell_cleared(ctx: KBContext, command: str, gone: int = 0, held: Sequence[str] = ()) -> None:
    """The same for a command that has just written rows or the database, in at most three lines on stderr, so that --json stays whole.

    `gone`: texts that left the rows. `held`: passages that stay, because somebody reviewed them, although no original has them any more.
    """
    done, left = clear_copies(ctx)
    if left:
        print(f"WARN {command} an old text may still be in {' and '.join(left)} on this computer; the next {command} tries again", file=sys.stderr)
    if held:
        print(
            f"note {command}: {len(held)} reviewed passage(s) are in no original any more and stay in this knowledge base, e.g. {one_line(held[0])}",
            file=sys.stderr)
    if done or gone:
        what = f"cleared {' and '.join(done)}" if done else f"{gone} old passage(s) left this knowledge base"
        print(f"note {command}: {what}. {IN_GIT}", file=sys.stderr)
