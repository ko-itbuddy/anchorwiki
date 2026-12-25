"""Every process that runs tests has settings and a cache of its own, and so never those of whoever starts them.

The tests register sources, accept folders and name knowledge bases, and all of that is written into the user's
settings folder. Python runs this file for `python -m unittest tests.test_guard`; `discover -s tests` loads a test file
without its package, so each test file imports `tests` itself (tests/test_own_settings.py looks after that).
What was set before is replaced too: tests/verify.py then sees who still writes into the place it gave.
"""

from __future__ import annotations

import atexit
import faulthandler
import os
import shutil
import sys
import tempfile
from pathlib import Path

from kagkit.adapters.ai_session import NAMES

_own = Path(tempfile.mkdtemp(prefix="anchorwiki-tests-")).resolve()
atexit.register(shutil.rmtree, _own, ignore_errors=True)
os.environ["KAG_CONFIG_DIR"] = str(_own / "settings")
os.environ["KAG_CACHE_DIR"] = str(_own / "cache")
os.environ["KAG_NOIR"] = "off"  # what a test finds does not hang on a program of this machine
for _name in NAMES:  # an AI tool that runs the tests hands its session over: what they write must not hang on that
    os.environ.pop(_name, None)

if sys.__stderr__ is not None:  # a test that runs long is not ended: where it stands is told, and a person decides
    faulthandler.dump_traceback_later(300, repeat=True, file=sys.__stderr__)

# For `copytree` of an example: what a build of any version left beside the files in git stays behind.
AS_IN_GIT = shutil.ignore_patterns("kb.db*", ".state")
