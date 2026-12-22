"""A place for hosted repositories without a network, and settings of the user that are not the developer's."""

from __future__ import annotations

import os
import unittest
from pathlib import Path
from unittest import mock

HOST = "https://git.example.invalid/"


def use_host(case: unittest.TestCase, tmp: Path, settings: Path | None = None) -> Path:
    """`HOST + "x.git"` is the repository `tmp/x.git` until the test ends. Returns the user's git settings.

    A clone of it has an address like any hosted one, so it needs no trust line.
    """
    settings = settings or tmp / "user-settings"
    settings.mkdir(exist_ok=True)
    git_settings = settings / "gitconfig"
    git_settings.write_text(f'[url "{tmp.as_uri()}/"]\n\tinsteadOf = {HOST}\n', encoding="utf-8")
    env = {"KAG_CONFIG_DIR": str(settings), "GIT_CONFIG_GLOBAL": str(git_settings), "GIT_CONFIG_NOSYSTEM": "1"}
    patched = mock.patch.dict(os.environ, env)
    patched.start()
    case.addCleanup(patched.stop)
    return git_settings
