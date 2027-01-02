"""The home folder by another name: one table of cases for everything that asks where a path lies (#632).

The program asks `under_home`. `install.sh` and `install.ps1` run alone and carry their own few lines, so the
same table runs against them, and the guard hook, which also stands alone, has its own case here."""

from __future__ import annotations

import ast
import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401
from gungye_wiki.adapters import own_log  # noqa: E402
from gungye_wiki.adapters.cache import roblox_asset_cache  # noqa: E402
from gungye_wiki.adapters.codec import document_cache  # noqa: E402
from gungye_wiki.adapters.connectors import amplitude  # noqa: E402
from gungye_wiki.adapters.system import home_place, passing_places  # noqa: E402
from gungye_wiki.adapters.system.home_place import under_home  # noqa: E402
from scripts import gye  # noqa: E402
from scripts._log_lessons import from_home  # noqa: E402
from tests.test_guard import guard  # noqa: E402

_OUTSIDE = None
# what is written (below the top of the tree) -> where it lies below the home; None: not in the home
_CASES: tuple[tuple[str, str, str | None], ...] = (
    ("the plain home", "real/users/ab/x", "x"),
    ("the home is a link", "homelink/x", "x"),
    ("a parent of the home is a link", "link/users/ab/x", "x"),
    ("the home itself, through a linked parent", "link/users/ab", "."),
    ("a folder not there yet", "link/users/ab/new/deeper", "new/deeper"),
    ("a link below the home stays as written", "link/users/ab/inlink/x", "inlink/x"),
    ("a neighbour that begins the same", "real/users/abc/x", _OUTSIDE),
    ("that neighbour through the link", "link/users/abc", _OUTSIDE),
    ("another existing place", "other", _OUTSIDE),
    ("a link from outside into a folder below the home", "into/x", _OUTSIDE),
)


def _installer(name: str) -> dict:
    """The functions of the Python an installer carries, without running it."""
    begin, end = (("<<'GUNGYE_INSTALLER'\n", "\nGUNGYE_INSTALLER") if name.endswith(".sh")
                  else ("$source = @'\n", "\n'@"))
    source = (ROOT / name).read_text(encoding="utf-8").split(begin, 1)[1].split(end, 1)[0]
    found: dict = {"__name__": "installer"}
    exec(compile(source.split('\nfor name in ("SIGHUP"', 1)[0], name, "exec"), found)
    return found


class _Tree(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.top / "real" / "users" / "ab"
        for folder in ("real/users/ab/real_dir", "real/users/abc", "other"):
            (self.top / folder).mkdir(parents=True)
        for link, target in (("link", "real"), ("homelink", "real/users/ab"), ("into", "real/users/ab/real_dir"),
                             ("real/users/ab/inlink", "real/users/ab/real_dir")):
            try:
                (self.top / link).symlink_to(self.top / target, target_is_directory=True)
            except OSError as exc:  # Windows without the right to make links
                self.skipTest(f"not run: no link can be made here ({exc})")

    def with_home(self, home: Path | str) -> None:
        self.enterContext(mock.patch.dict(os.environ, {"HOME": str(home), "USERPROFILE": str(home)}))


class TestTheOneDecision(_Tree):
    def test_the_table(self) -> None:
        for name, written, below in _CASES:
            with self.subTest(name):
                expected = None if below is None else self.home / below
                self.assertEqual(under_home(self.top / written, self.home), expected)

    def test_the_home_may_be_given_by_its_other_name(self) -> None:
        self.assertEqual(under_home(self.home / "x", self.top / "link" / "users" / "ab"), self.home / "x")

    def test_a_home_that_is_not_there(self) -> None:
        missing = self.top / "nobody"
        self.assertEqual(under_home(missing / "x", missing), missing / "x")
        self.assertIsNone(under_home(self.top / "other", missing))


class TestTheInstallers(_Tree):
    def test_the_table(self) -> None:
        for file in ("install.sh", "install.ps1"):
            local_path = _installer(file)["local_path"]
            for name, written, below in _CASES:
                with self.subTest(f"{file}: {name}"):
                    if below is None:
                        with self.assertRaisesRegex(ValueError, "outside the user home"):
                            local_path(self.home, self.top / written)
                    elif below.startswith("inlink"):
                        with self.assertRaisesRegex(ValueError, "linked path"):
                            local_path(self.home, self.top / written)
                    else:
                        self.assertEqual(local_path(self.home, self.top / written), self.home / below)


class TestTheShimHome(_Tree):
    def shim_home(self, home: Path | str) -> Path:
        self.with_home(home)
        with mock.patch.object(gye, "_account_home", return_value=self.home):
            return gye._shim_home()

    def test_the_home_by_its_other_names(self) -> None:
        for written in ("real/users/ab", "homelink", "link/users/ab"):
            with self.subTest(written):
                self.assertEqual(self.shim_home(self.top / written), self.home)

    def test_what_stays_refused(self) -> None:
        for written, said in (("other", "outside"), ("real/users/abc", "outside"), ("into", "outside"),
                              ("link/users/ab/inlink", "linked")):
            with self.subTest(written), self.assertRaisesRegex(ValueError, said):
                self.shim_home(self.top / written)
        with self.assertRaises(ValueError):
            self.shim_home("")


class TestWhatUsesTheHome(_Tree):
    def setUp(self) -> None:
        super().setUp()
        self.linked = self.top / "link" / "users" / "ab"
        self.with_home(self.linked)

    def caches(self, root: Path) -> tuple[bool, bool, str]:
        said = io.StringIO()
        with contextlib.redirect_stderr(said):
            with document_cache._document_folder(root / "documents", create=True) as opened:
                documents = opened is not None
            assets = roblox_asset_cache.RobloxAssetCache(root)._ready(create=True)
        return documents, assets, said.getvalue()

    def test_caches_work_behind_a_linked_home(self) -> None:
        self.assertEqual(self.caches(self.linked / "cache"), (True, True, ""))

    def test_a_cache_that_stays_off_says_so(self) -> None:
        for root in (self.linked / "inlink" / "cache", self.top / "link" / "users" / "abc" / "cache"):
            with self.subTest(root.parent.name):
                documents, assets, said = self.caches(root)
                self.assertEqual((documents, assets), (False, False))
                self.assertIn("a link leads", said)

    def test_code_under_the_linked_home_is_read(self) -> None:
        (self.linked / "code").mkdir()
        (self.linked / "code" / "one.py").write_text("x = 1\n", encoding="utf-8")
        self.assertTrue(list(amplitude._code_files([(self.linked / "code", "https://example.invalid/r")])))

    def test_a_path_is_shown_from_the_home(self) -> None:
        self.assertEqual(from_home(self.home / "notes.md"), "~/notes.md")


# a place, asked about the folder `real/users/ab`: does it lie below it? The refusals rest on this answer
_BELOW: tuple[tuple[str, str, bool], ...] = (
    ("the folder itself", "real/users/ab", True),
    ("a folder not there yet", "real/users/ab/new/deeper", True),
    ("through a link above it", "link/users/ab/x", True),
    ("a link from outside into it", "into", True),
    ("a neighbour that begins the same", "real/users/abc", False),
    ("the folder above it", "real/users", False),
    ("another existing place", "other", False),
)


class TestWhatRefusalsRestOn(_Tree):
    def test_the_same_answers_for_the_log_and_for_places_that_go_away(self) -> None:
        for name, written, below in _BELOW:
            with self.subTest(name):
                place = self.top / written
                self.assertIs(passing_places.lies_within(place, self.home), below)
                self.assertIs(own_log.is_below(place, [str(self.home)]), below)
        with self.subTest("a folder that is not there"):
            self.assertFalse(own_log.is_below(self.top / "other", [str(self.top / "nobody")]))


class TestOurPlaces(_Tree):
    def test_where_they_lie_in_the_home(self) -> None:
        self.with_home(self.home)
        names = ("GUNGYE_WIKI_CONFIG_DIR", "GUNGYE_WIKI_CACHE_DIR", "GUNGYE_WIKI_HOME")
        with mock.patch.dict(os.environ):
            for name in names:
                os.environ.pop(name, None)
            self.assertEqual(home_place.command_file(False), self.home / ".local" / "bin" / "gye")
            self.assertEqual(home_place.command_file(True), self.home / ".local" / "bin" / "gye.cmd")
            self.assertEqual(home_place.settings_folder(), self.home / ".config" / "gungye-wiki")
            self.assertEqual(home_place.cache_folder(), self.home / ".cache" / "gungye-wiki")
            self.assertEqual(home_place.usual_data_folder(), self.home / ".local" / "share" / "gungye-wiki")
            os.environ.update({name: str(self.top / "other") for name in names})
            self.assertEqual(home_place.settings_folder(), self.top / "other")
            self.assertEqual(home_place.cache_folder(), self.top / "other")
            self.assertEqual(home_place.data_setting(), str(self.top / "other"))

    def test_whether_a_folder_holds_the_home(self) -> None:
        self.with_home(self.top / "link" / "users" / "ab")
        for folder, holds in ((self.home, True), (self.home.parent, True), (self.home.parent / "abc", False),
                              (self.home / "x", False)):
            with self.subTest(str(folder)):
                self.assertIs(home_place.holds_home(folder), holds)


class TestTheGuard(_Tree):
    def test_the_settings_folder_in_both_spellings(self) -> None:
        plain, linked = self.home / "settings", self.top / "link" / "users" / "ab" / "settings"
        plain.mkdir()
        for own, asked in ((plain, linked), (linked, plain), (plain, plain)):
            with self.subTest(own=str(own), asked=str(asked)), \
                    mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(own)}):
                self.assertTrue(guard._is_settings_folder(asked.as_posix()))
        with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(plain)}):
            self.assertFalse(guard._is_settings_folder((self.home / "settings-old").as_posix()))


_THE_MODULE = "gungye_wiki/adapters/system/home_place.py"
_OUR_NAMES = ("HOME", "USERPROFILE", "GUNGYE_WIKI_CONFIG_DIR", "GUNGYE_WIKI_CACHE_DIR", "GUNGYE_WIKI_HOME")
_OUR_PARTS = (".local", ".config", ".cache", "gye.cmd", "~/.config/gungye-wiki")
# file -> why it may do by itself what the module does. The hooks and installers stand alone and are not read here
_MAY: dict[str, str] = {
    "scripts/gye.py": "says where the bytecode goes before the package may be imported; writes gye.cmd",
    "gungye_wiki/domain/log_lessons.py": "the domain imports no adapter; it names folders as text a person reads",
}


def _by_itself(source: str) -> list[str]:
    """Where a module asks for the home or joins one of our paths, as `line what`."""
    found = []
    for node in ast.walk(ast.parse(source)):
        what = None
        if isinstance(node, ast.Attribute) and node.attr == "expanduser":
            what = node.attr
        elif isinstance(node, ast.Attribute) and node.attr == "home" and isinstance(node.value, ast.Name) \
                and node.value.id in ("Path", "PurePath", "pathlib"):
            what = "Path.home"
        elif isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "get" \
                and node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value in _OUR_NAMES:
            what = node.args[0].value
        elif isinstance(node, ast.Subscript) and isinstance(node.ctx, ast.Load) \
                and isinstance(node.slice, ast.Constant) and node.slice.value in _OUR_NAMES:
            what = node.slice.value
        elif isinstance(node, ast.Constant) and node.value in _OUR_PARTS:
            what = node.value
        if what:
            found.append(f"{node.lineno} {what}")
    return found


class TestNobodyElseAsks(unittest.TestCase):
    def test_the_home_and_our_paths_are_asked_in_one_module(self) -> None:
        found = {}
        for top in ("gungye_wiki", "scripts"):
            for file in sorted((ROOT / top).rglob("*.py")):
                name = file.relative_to(ROOT).as_posix()
                if name != _THE_MODULE and (asks := _by_itself(file.read_text(encoding="utf-8"))):
                    found[name] = asks
        self.assertEqual({name: asks for name, asks in found.items() if name not in _MAY}, {},
                         f"ask {_THE_MODULE} instead")
        self.assertEqual(sorted(set(_MAY) - set(found)), [], "an exception that is no longer needed")

    def test_what_counts_as_asking(self) -> None:
        for source in ("Path.home()", "p.expanduser()", "os.path.expanduser(x)", "os.environ.get('HOME')",
                       "env['GUNGYE_WIKI_HOME']", "a / '.local' / 'bin'"):
            with self.subTest(source):
                self.assertTrue(_by_itself(source))
        for source in ("installer.home(server)", "env['HOME'] = x", "{'GUNGYE_WIKI_HOME': x}", "ready.home"):
            with self.subTest(source):
                self.assertEqual(_by_itself(source), [])


@unittest.skipUnless(os.name == "nt", "not run: Windows names only")
class TestWindowsNames(unittest.TestCase):
    def test_upper_and_lower_case_and_the_short_name(self) -> None:
        import ctypes

        with tempfile.TemporaryDirectory() as folder:
            home = Path(folder).resolve() / "a long home name"
            (home / "x").mkdir(parents=True)
            short = ctypes.create_unicode_buffer(260)
            ctypes.windll.kernel32.GetShortPathNameW(str(home), short, 260)  # type: ignore[attr-defined]
            for written in (str(home).upper(), str(home).lower(), short.value):
                with self.subTest(written):
                    found = under_home(Path(written) / "x", home)
                    assert found is not None
                    self.assertTrue(os.path.samefile(found, home / "x"))
                    self.assertTrue(found.is_relative_to(home))


if __name__ == "__main__":
    unittest.main()
