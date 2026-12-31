"""The one place that everything a command prints goes through."""

from __future__ import annotations

import contextlib
import errno
import json
import re
import sys
import traceback
from collections.abc import Iterable, Iterator
from typing import Any

from gungye_wiki.adapters.vcs.waiting import note_refusal
from gungye_wiki.domain.cli_contract import ExitCode
from gungye_wiki.domain.model import UntrustedRepositoryError
from gungye_wiki.domain.redaction import mask_output

# What a terminal acts on, marks that show text in another order than it has, and characters that nobody sees but a
# model reads. U+200C and U+200D stay: some scripts and emoji need them.
_CONTROLS = {
    c: "\N{REPLACEMENT CHARACTER}"
    for c in (*range(9), *range(11, 32), *range(127, 160), 0x034F, 0x061C, 0x17B4, 0x17B5, 0x180E, 0x200B, 0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2060, 0x2070), 0x3164, 0xFEFF, 0xFFA0, *range(0xE0000, 0xE0080))
}
# One of these shapes or joins the characters beside it; a row of them can only carry hidden text.
_SHAPES, _JOINERS = "\ufe00-\ufe0f\U000e0100-\U000e01ef", "\u00ad\u200c\u200d"
_HIDDEN = re.compile(f"[{_SHAPES}{_JOINERS}]{{3,}}|[{_SHAPES}]{{2,}}|[{_JOINERS}]{{2,}}")


class _PlainStream:
    """Text of a KB can come from anyone: a terminal must show it, not obey it, and a key in it is not shown at all."""

    def __init__(self, stream: Any) -> None:
        self._stream = stream

    def write(self, text: str) -> int:
        return self.write_in_full(mask_output(text))

    def write_in_full(self, text: str) -> int:
        getattr(self._stream, "write_in_full", self._stream.write)(_HIDDEN.sub("\N{REPLACEMENT CHARACTER}", text.replace("\r\n", "\n").translate(_CONTROLS)))
        return len(text)

    def writelines(self, lines: Iterable[str]) -> None:
        for line in lines:
            self.write(line)

    def __getattr__(self, name: str) -> Any:
        return getattr(self._stream, name)


def stdin_is_tty() -> bool:
    return sys.stdin.isatty()


def in_full(text: str) -> bool:
    """For a question whose yes lets something start: whoever answers has to see all of it, a key too. Only on a terminal;
    anywhere else it is printed masked. False: a part is hidden, so no yes may be asked for."""
    if isinstance(sys.stdout, _PlainStream) and sys.stdout.isatty():
        sys.stdout.write_in_full(text + "\n")
        return True
    print(text)
    return mask_output(text) == text


# What a disk can refuse, where the reason helps and the place in the program does not.
_OF_THE_DISK = {
    errno.ENOSPC: "the disk is full", errno.EDQUOT: "the disk space of this user is used up", errno.EROFS: "this disk can only be read",
    errno.EACCES: "this user has no right to do that", errno.EPERM: "this user has no right to do that",
}


def _masked_crash(kind: type[BaseException], exc: BaseException, trace: Any) -> None:
    if isinstance(exc, OSError) and (why := _OF_THE_DISK.get(exc.errno or 0)):
        place = f" ({' '.join(str(exc.filename).splitlines())})" if exc.filename else ""
        sys.stderr.write(mask_output(f"FAIL {why}{place}. Put that right and run this again: a write that was stopped is finished then, or thrown away\n"))
        return
    sys.stderr.write(mask_output("".join(traceback.format_exception(kind, exc, trace))))


@contextlib.contextmanager
def plain_output(refusals: bool = True) -> Iterator[None]:
    """Every command prints through this; tests/test_every_output_is_masked.py looks for one that does not.

    What waits for the user's yes ends the command with 4 and its message, never with the place in the program: the outermost of
    these says so, unless `refusals` is off because the caller does."""
    outermost = not isinstance(sys.stdout, _PlainStream)
    with contextlib.redirect_stdout(_PlainStream(sys.stdout)), contextlib.redirect_stderr(_PlainStream(sys.stderr)):
        try:
            yield
        except UntrustedRepositoryError as exc:
            if not (outermost and refusals):
                sys.excepthook = _masked_crash
                raise
            note_refusal(exc)
            print(f"FAIL {exc}\nexit 4: not_trusted", file=sys.stderr)
            raise SystemExit(ExitCode.NOT_TRUSTED) from None
        except Exception:
            sys.excepthook = _masked_crash
            raise


def write_json(payload: Any) -> None:
    """Keep stdout to one JSON document, using the command's normal masked stream."""
    print(json.dumps(payload, ensure_ascii=False, indent=2))
