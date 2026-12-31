"""Every process that runs tests has settings and a cache of its own, and so never those of whoever starts them.

The tests register sources, accept folders and name knowledge bases, and all of that is written into the user's
settings folder. Python runs this file for `python -m unittest tests.test_guard`; `discover -s tests` loads a test file
without its package, so each test file imports `tests` itself (tests/test_own_settings.py looks after that).
What was set before is replaced too: tests/verify.py then sees who still writes into the place it gave.
"""

from __future__ import annotations

import atexit
import os
import shutil
import sys
import tempfile
import threading
import traceback
from pathlib import Path
from typing import TextIO

from gungye_wiki.adapters.ai_session import NAMES

_own = Path(tempfile.mkdtemp(prefix="gungye-wiki-tests-")).resolve()
atexit.register(shutil.rmtree, _own, ignore_errors=True)
os.environ["GUNGYE_WIKI_CONFIG_DIR"] = str(_own / "settings")
os.environ["GUNGYE_WIKI_CACHE_DIR"] = str(_own / "cache")
os.environ["GUNGYE_WIKI_NOIR"] = "off"  # what a test finds does not hang on a program of this machine
for _name in NAMES:  # an AI tool that runs the tests hands its session over: what they write must not hang on that
    os.environ.pop(_name, None)

TELLS_WHERE = "tells where a long test stands"


def tell_where(out: TextIO, every: float, stop: threading.Event) -> None:
    """Writes where each thread stands, again and again until `stop`. Python itself reads the frames: the thread of
    `faulthandler` reads them while they change, which ends the program on Windows and can go on for ever on macOS."""
    while not stop.wait(every):
        for number, frame in sys._current_frames().items():
            if number != threading.get_ident():
                out.write(f"still running, thread {number}:\n{''.join(traceback.format_stack(frame))}")
        out.flush()


if sys.__stderr__ is not None:  # a test that runs long is not ended: where it stands is told, and a person decides
    threading.Thread(target=tell_where, args=(sys.__stderr__, 300, threading.Event()), daemon=True, name=TELLS_WHERE).start()

# For `copytree` of an example: what a build of any version left beside the files in git stays behind.
AS_IN_GIT = shutil.ignore_patterns("kb.db*", ".state")

# Tests of other things write bare rows, which record.py refuses. The program has no way to switch that off: the tests
# replace the one function that refuses, here, and tests/in_program.py does so in a process that it starts for record.py.
# tests/test_linked_when_written.py puts it back. After the settings above, which its imports read.
from scripts import record  # noqa: E402

REFUSAL = record._not_linked
record._not_linked = lambda *_: ({}, 0)
