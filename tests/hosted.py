"""A place for hosted repositories without a network, and settings of the user that are not the developer's."""

from __future__ import annotations

import os
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.vcs.trust import outside_fact, remember

HOST = "https://git.example.invalid/"


def use_host(case: unittest.TestCase, tmp: Path, settings: Path | None = None) -> Path:
    """`HOST + "x.git"` is the repository `tmp/x.git` until the test ends. Returns the user's git settings.

    A clone of it has an address like any hosted one, so it needs no trust line.
    """
    env = host_environment(tmp, settings or tmp / "user-settings")
    patched = mock.patch.dict(os.environ, env)
    patched.start()
    case.addCleanup(patched.stop)
    return Path(env["GIT_CONFIG_GLOBAL"])


def host_environment(tmp: Path, settings: Path) -> dict[str, str]:
    """Writes the settings of `use_host` and returns the variables that name them."""
    settings.mkdir(mode=0o700, exist_ok=True)  # as the program makes it, whatever the umask is
    git_settings = settings / "gitconfig"
    git_settings.write_text(f'[url "{tmp.as_uri()}/"]\n\tinsteadOf = {HOST}\n', encoding="utf-8")
    return {"GUNGYE_WIKI_CONFIG_DIR": str(settings), "GIT_CONFIG_GLOBAL": str(git_settings), "GIT_CONFIG_NOSYSTEM": "1"}


@contextmanager
def hosted_at(tmp: Path) -> Iterator[None]:
    """`use_host` for the length of a block, with settings that are gone after it."""
    with tempfile.TemporaryDirectory() as settings, mock.patch.dict(os.environ, host_environment(tmp, Path(settings))):
        yield


def accept_places(case: unittest.TestCase, kb: Path, *places: Path) -> None:
    """The user of the test accepts what a copied KB reads outside its folder, in settings of the test's own."""
    settings = case.enterContext(tempfile.TemporaryDirectory())
    case.enterContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=settings))
    for place in places:
        remember(place.resolve(), outside_fact(kb.resolve()))
