"""`--kb` as a folder or a name, the default for questions, and that nothing which writes ever takes it."""

from __future__ import annotations

import argparse
import ast
import contextlib
import importlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki import __version__  # noqa: E402
from gungye_wiki.adapters.peers import list_file, read_list  # noqa: E402
from gungye_wiki.adapters.program import program_line  # noqa: E402
from gungye_wiki.adapters.vcs.trust import make_settings_dir  # noqa: E402
from gungye_wiki.adapters.which_kb import WhichKBError, choose, defaults_file, read_defaults  # noqa: E402
from scripts import add_source, gye, answer, ask, build, cache, check, delete, default, init, peers, query, record, update  # noqa: E402

READERS = {"answer", "ask", "query"}  # `ask` hands its words to `answer`


def run(command: Any, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = command.main(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class _Settings(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.top = Path(temporary.name).resolve()
        for name in ("home", "empty"):
            (self.top / name).mkdir()
        self.enterContext(mock.patch.dict(os.environ, {
            "GUNGYE_WIKI_CONFIG_DIR": str(self.top / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(self.top / "cache"), "HOME": str(self.top / "home"),
            "USERPROFILE": str(self.top / "home")}))
        self.go(self.top / "empty")

    def go(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        self.enterContext(contextlib.chdir(folder))

    def ok(self, command: Any, *args: str) -> str:
        code, out, err = run(command, *args)
        self.assertEqual(code, 0, out + err)
        return out

    def kb(self, place: str, name: str = "", listed: bool = True) -> Path:
        folder = self.top / place
        self.ok(init, "--pack", "packs/code-repo", "--kb", str(folder), *(("--name", name) if name else ()))
        if name and listed:
            self.ok(peers, "add", str(folder))
        return folder


class TestFolderOrName(_Settings):
    def test_a_folder_is_taken_as_it_is_written(self) -> None:
        shop = self.kb("work/kb", "shop")
        self.go(self.top / "work")
        for written in ("kb", "./kb", str(shop), "../work/kb", "no/such/folder", "NoName", ""):
            self.assertEqual(choose(written, False), written)
        (self.top / "work" / "half").mkdir()  # a folder without kb.toml: the command says what is wrong with it
        self.assertEqual(choose("half", False), "half")

    def test_a_name_comes_from_the_list_and_from_nowhere_else(self) -> None:
        shop = self.kb("a/kb", "shop")
        self.kb("b/kb", "other", listed=False)
        for written in ("shop", "@shop"):
            found = choose(written, False)
            self.assertEqual((found, found.label), (str(shop), "shop"))
        self.go(self.top / "b")
        for written in ("other", "@other", "@kb", "@../a/kb", "@"):
            with self.assertRaisesRegex(WhichKBError, "is not on your list.*shop"):
                choose(written, False)
        self.assertEqual(choose("kb", False), "kb")

    def test_a_folder_and_a_name_at_once_is_asked_about(self) -> None:
        listed = self.kb("a/kb", "shop")
        self.kb("work/shop", "third", listed=False)
        self.go(self.top / "work")
        with self.assertRaises(WhichKBError) as caught:
            choose("shop", False)
        self.assertEqual(str(caught.exception), f"shop is the folder ./shop and also your listed KB shop ({listed}). Write ./shop or @shop")
        self.assertEqual((choose("./shop", False), choose("@shop", False)), ("./shop", str(listed)))
        code, _, err = run(build, "--kb", "shop")
        self.assertEqual((code, err.count("\n")), (2, 1), err)
        self.assertIn("FAIL build shop is the folder", err)
        self.go(self.top / "a")
        os.rename(listed, self.top / "a" / "shop")  # one KB, listed and here
        self.ok(peers, "add", "shop")
        self.assertEqual(choose("shop", False), "shop")

    def test_renamed_moved_and_another_one_in_the_folder(self) -> None:
        shop = self.kb("a/kb", "shop")
        self.ok(peers, "name", "--name", "store", "--kb", str(shop))
        found = choose("shop", False)
        self.assertEqual(found, str(shop))
        self.assertIn("shop calls itself store now", found.note)
        self.assertIn("listed as shop", str(self.refused("store")))
        os.rename(shop, self.top / "a" / "moved")
        said = str(self.refused("shop"))
        self.assertIn(f"{shop} is gone", said)
        self.assertIn("scripts/peers.py add <its folder now>", said)
        self.kb("a/kb", "shop", listed=False)
        self.assertIn("another KB lies in", str(self.refused("shop")))
        self.assertEqual([k.name for k in read_list()], ["shop"])  # nothing is rewritten by itself

    def refused(self, name: str) -> WhichKBError:
        with self.assertRaises(WhichKBError) as caught:
            choose(name, False)
        return caught.exception

    def test_a_list_that_cannot_be_used_does_not_stop_a_folder(self) -> None:
        self.kb("work/kb")
        list_file().parent.mkdir(mode=0o700, exist_ok=True)
        list_file().write_text("not toml", encoding="utf-8")
        list_file().chmod(0o600)  # as the program makes both, whatever the umask is
        self.go(self.top / "work")
        self.assertEqual((choose("kb", False), choose(None, False)), ("kb", "kb"))
        self.assertIn("cannot be read", str(self.refused("shop")))


class TestDefault(_Settings):
    def test_the_order_for_a_question(self) -> None:
        shop, books = self.kb("a/kb", "shop"), self.kb("b/kb", "books")
        with self.assertRaisesRegex(WhichKBError, "say which KB: --kb <folder or name>"):
            choose(None, True)
        self.ok(default, "shop")
        self.assertEqual((choose(None, True), choose(None, True).why), (str(shop), "default"))
        self.ok(default, "books", "--here")
        self.go(self.top / "empty" / "deep" / "er")
        self.assertEqual((choose(None, True), choose(None, True).why), (str(books), "set for this folder"))
        self.go(shop / "dumps")
        self.assertEqual(choose(None, True), str(shop))  # no repository: only the default knows it
        self.assertEqual(choose("books", True), str(books))

    def test_the_kb_of_the_folder_up_to_the_top_of_the_repository(self) -> None:
        near, far = self.kb("repo/kb", "near"), self.kb("a/kb", "far")
        self.ok(default, "far")
        self.go(self.top / "repo" / "src" / "deep")
        self.assertEqual(choose(None, True), str(far))  # not a repository: nobody says that they belong together
        (self.top / "repo" / ".git").mkdir()
        found = choose(None, True)
        self.assertEqual((found, found.label, found.why), (str(near), "near", "the KB of this folder"))
        inner = self.top / "repo" / "vendor" / "lib"
        (inner / ".git").mkdir(parents=True)
        self.go(inner)
        self.assertEqual(choose(None, True), str(far))  # another repository inside: not above its top
        self.go(near)
        self.assertEqual(choose(None, True), str(near))
        self.go(self.top / "repo")
        found = choose(None, True)
        self.assertEqual((found, found.label, found.why), ("kb", "near", "the KB of this folder"))
        self.assertEqual((choose(None, False), choose(None, False).label), ("kb", "kb"))  # who writes gets the folder as it was
        self.ok(peers, "remove", "near")
        found = choose(None, True)
        self.assertEqual((found, found.label, found.why), ("kb", "kb", ""))  # not listed: nothing is said about it
        list_file().write_text("not toml", encoding="utf-8")
        self.assertEqual(choose(None, True).label, "kb")  # who stands in the folder needs no list

    def test_never_above_the_home_folder(self) -> None:
        self.kb("kb")
        (self.top / ".git").mkdir()
        self.go(self.top / "home" / "work")
        with self.assertRaises(WhichKBError):
            choose(None, True)

    def test_set_shown_and_taken_back(self) -> None:
        shop = self.kb("a/kb", "shop")
        before = list_file().read_bytes()
        self.assertIn("no default", self.ok(default))
        self.ok(default, "@shop")
        self.ok(default, "shop", "--here")
        said = self.ok(default)
        self.assertIn(f"* shop {shop}", said)
        self.assertIn(f"in {self.top / 'empty'}: shop", said)
        self.assertEqual(list_file().read_bytes(), before)  # a program that knows only the list refuses that file when anything else stands in it
        self.ok(default, "--none")
        self.assertEqual(read_defaults().everywhere, "")
        self.assertEqual(choose(None, True).why, "set for this folder")
        self.ok(default, "--none", "--here")
        self.assertIn("no default", self.ok(default))
        for wrong in (("nobody",), ("./kb",), ("--here",), ("shop", "--none")):
            self.assertEqual(run(default, *wrong)[0], 2, wrong)

    def test_a_kb_that_leaves_the_list_is_no_default_any_more(self) -> None:
        self.kb("a/kb", "shop")
        books = self.kb("b/kb", "books")
        self.ok(default, "shop")
        self.ok(default, "books", "--here")
        self.assertIn(f"books was your default in {self.top / 'empty'}", self.ok(peers, "remove", "books"))
        self.assertEqual((read_defaults().everywhere, read_defaults().here), ("shop", {}))
        self.assertEqual(choose(None, True).label, "shop")
        self.ok(peers, "add", str(books))
        said = self.ok(peers, "remove", "shop")
        self.assertIn("shop was your default, and that was taken back", said)
        self.assertIn("uv run scripts/gye.py default <name>", said)
        self.assertEqual(read_defaults().everywhere, "")
        with self.assertRaisesRegex(WhichKBError, "^say which KB"):
            choose(None, True)
        self.assertNotIn("default", self.ok(peers, "remove", "books"))

    def test_a_default_that_is_no_longer_there_is_said(self) -> None:
        self.kb("a/kb", "shop")
        self.kb("b/kb", "books")
        make_settings_dir()
        defaults_file().touch(mode=0o600)  # as `gye default` leaves it: one that others can write is not believed
        defaults_file().write_text("default = 'gone'\n", encoding="utf-8")
        with self.assertRaisesRegex(WhichKBError, "your default: gone is not on your list .*gye.py default <name>. .*gye.py default --none$"):
            choose(None, True)
        for broken in ("not toml", "default = 3\n", "default = 'shop'\nhere = 1\n", "[here]\n'relative' = 'shop'\n"):
            defaults_file().write_text(broken, encoding="utf-8")
            with self.assertRaisesRegex(WhichKBError, "defaults.toml"):
                choose(None, True)
            self.assertEqual(choose("books", True).label, "books")  # who names a KB needs no default
        defaults_file().write_text("default = 'books'\nlater = 'something of a newer version'\n", encoding="utf-8")
        self.assertEqual(choose(None, True).label, "books")


class TestCommands(_Settings):
    def question(self) -> tuple[Path, str]:
        shop = self.kb("a/kb", "shop")
        notes = self.top / "a" / "kb" / "notes"
        notes.mkdir()
        (notes / "rule.md").write_text("# Zebra\n\nThe zebra opens at nine.\n", encoding="utf-8")
        self.ok(add_source, "notes", str(notes), "--kind", "doc", "--kb", "shop")
        self.ok(importlib.import_module("scripts.ingest"), "--kb", "@shop")
        self.ok(build, "--kb", "shop")
        return shop, "zebra"

    def test_who_answers_and_with_what_is_said(self) -> None:
        shop, asked = self.question()
        self.ok(default, "shop")
        for args, first in (((asked,), "KB: shop (default)"), ((asked, "--kb", "shop"), "KB: shop (--kb)"), ((asked, "--kb", str(shop)), f"KB: {shop} (--kb)")):
            lines = self.ok(ask, *args).splitlines()
            self.assertEqual((lines[0], lines[-1]), (first, program_line(ROOT)))
            self.assertIn("nine", "\n".join(lines))
        code, out, err = run(ask, asked, "--json")
        self.assertEqual(code, 0, err)
        self.assertEqual(json.loads(out)["kb"], "shop")
        self.assertIn("KB: shop (default)", err)
        self.assertIn(program_line(ROOT), err)
        self.assertEqual(self.ok(answer, asked).splitlines()[0], "KB: shop (default)")
        self.assertEqual(self.ok(query, asked).splitlines()[0], "KB: shop (default)")

    def test_a_listed_kb_has_one_name_from_every_folder(self) -> None:
        shop, asked = self.question()
        self.ok(default, "shop")
        for args in (("init", "-q"), ("add", "-A"), ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-qm", "wiki")):
            subprocess.run(["git", "-C", str(shop.parent), *args], check=True, capture_output=True)
        for folder, why in ((self.top / "empty", "default"), (shop.parent, "the KB of this folder"), (shop.parent / "src", "the KB of this folder")):
            self.go(folder)
            for command in (answer, query, ask):
                self.assertEqual(self.ok(command, asked).splitlines()[0], f"KB: shop ({why})")

    def test_what_0_2_0_wrote_looks_as_it_did(self) -> None:
        shop, asked = self.question()
        self.ok(peers, "remove", "shop")
        self.go(shop.parent)
        for command in (answer, query):
            for args in ((), ("--kb", "kb"), ("--kb", str(shop))):
                out = self.ok(command, asked, *args)
                self.assertNotIn("KB: ", out.splitlines()[0])
                self.assertNotIn("Gungye Wiki 0", out)

    def test_a_reader_without_any_kb_and_a_check_of_an_answer_that_needs_none(self) -> None:
        code, out, err = run(ask, "zebra")
        self.assertEqual((code, out, err.count("\n")), (2, "", 1), err)
        self.assertIn("say which KB: --kb <folder or name>", err)
        reply = self.top / "empty" / "reply.md"
        reply.write_text("text", encoding="utf-8")
        self.assertEqual(run(answer, "--validate-file", str(reply))[0], 1)  # it was read and judged
        packet = reply.with_name("packet.json")
        for held in (b"text", b"", b"[]", b"{}", b'{"facts": [1]}', b"\xff\xfe", b"[" * 100_000):
            packet.write_bytes(held)
            code, out, err = run(answer, "--validate-file", str(reply), "--against", str(packet))
            self.assertEqual((code, out, err.count("\n")), (2, "", 1), err)
            self.assertIn("is no answer in JSON", err)
        packet.write_text('{"facts": []}', encoding="utf-8")
        self.assertNotIn("no answer in JSON", run(answer, "--validate-file", str(reply), "--against", str(packet))[2])
        reply.write_bytes(b"\xff\xfe")
        self.assertEqual(run(answer, "--validate-file", str(reply))[0], 2)
        self.ok(cache, "stats")

    def test_what_writes_never_takes_the_default(self) -> None:
        shop = self.kb("a/kb", "shop")
        self.ok(default, "shop")
        self.ok(default, "shop", "--here")
        before = {p: p.read_bytes() for p in shop.rglob("*") if p.is_file()}
        row = json.dumps({"id": "a", "type": "gap"})
        for command, *args in (
            (update,), (build,), (check,), (delete, "node:a", "--reason", "why", "--apply"), (record, "node", "--json", row),
            (add_source, "s", "."), (peers, "name", "--visibility", "public"),
        ):
            code, out, err = run(command, *args)
            self.assertEqual((code, out), (2, ""), err)
            self.assertIn("say which KB: --kb <folder or name>", err)
        self.assertEqual({p: p.read_bytes() for p in shop.rglob("*") if p.is_file()}, before)
        self.go(shop)  # inside a KB it has to be named too
        self.assertEqual(run(build)[0], 2)
        self.go(shop.parent)
        self.ok(build)

    def test_a_new_kb_is_a_folder_also_when_its_name_is_listed(self) -> None:
        self.kb("a/kb", "shop")
        self.ok(init, "--pack", "packs/code-repo", "--kb", "shop")
        self.assertTrue((self.top / "empty" / "shop" / "kb.toml").is_file())

    def test_the_version(self) -> None:
        self.assertEqual(self.ok(gye, "--version").strip(), program_line(ROOT))
        self.assertTrue(program_line(ROOT).startswith(f"Gungye Wiki {__version__} ("))
        for place, kind in (
            (".claude/plugins/cache/x/gungye-wiki/0.3.0", "plugin"), (".codex/plugins/gungye-wiki", "plugin"),
            (".gemini/extensions/gungye-wiki", "plugin"), (".gemini/config/plugins/gungye-wiki", "plugin"), ("work/gungye-wiki", "clone"), ("Downloads/gungye-wiki", "copy at"),
        ):
            folder = self.top / "home" / place
            folder.mkdir(parents=True)
            if kind == "clone":
                (folder / ".git").mkdir()
            self.assertIn(f"({kind}", program_line(folder))
        for name, place in (("CLAUDE_CONFIG_DIR", "plugins/x"), ("CODEX_HOME", "plugins/x"), ("GEMINI_CLI_HOME", ".gemini/extensions/x")):
            folder = self.top / "moved" / name / place
            (folder / ".git").mkdir(parents=True)  # Codex and Gemini CLI copy it too
            self.assertIn("(clone", program_line(folder))
            with mock.patch.dict(os.environ, {name: str(self.top / "moved" / name)}):
                self.assertIn("(plugin", program_line(folder))


class TestEveryScript(unittest.TestCase):
    """A script that reads `--kb` in its own way would know no names, or would write into the default."""

    @staticmethod
    def options(name: str) -> list[argparse.Action]:
        """Every `--kb` of the parser that the script builds, in its subcommands too."""
        class Built(Exception):
            pass

        def stop(parser: argparse.ArgumentParser, *_: Any, **__: Any) -> None:
            raise Built(parser)

        def walk(parser: argparse.ArgumentParser) -> list[argparse.Action]:
            found = []
            for action in parser._actions:
                if "--kb" in action.option_strings:
                    found.append(action)
                if isinstance(action, argparse._SubParsersAction):
                    found += [a for sub in action.choices.values() for a in walk(sub)]
            return found

        module = importlib.import_module(f"scripts.{name}")
        if not hasattr(module, "main"):
            return []
        with mock.patch.object(argparse.ArgumentParser, "parse_args", stop), mock.patch.object(argparse.ArgumentParser, "parse_known_args", stop):
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                try:
                    module.main([])
                except Built as built:
                    return walk(built.args[0])
        return []

    def problems(self, name: str, text: str, options: list[argparse.Action]) -> list[str]:
        tree = ast.parse(text)
        handed_on = {id(e) for n in ast.walk(tree) if isinstance(n, ast.List | ast.Tuple) for e in n.elts}  # words for another script
        said = [f"{name}.py:{n.lineno} reads --kb by itself" for n in ast.walk(tree)
                if isinstance(n, ast.Constant) and n.value == "--kb" and id(n) not in handed_on]
        said += [f"{name}: a --kb that is not from add_kb_option" for o in options if not hasattr(o.type, "may_default")]
        said += [f"{name}: takes the default" for o in options if getattr(o.type, "may_default", False) and name not in READERS]
        return said

    def test_all_read_it_in_one_way_and_only_questions_take_the_default(self) -> None:
        names = sorted(p.stem for p in (ROOT / "scripts").glob("*.py") if p.stem not in ("_wiring", "__init__"))
        found, wrong, asking = 0, [], set()
        for name in names:
            options = self.options(name)
            found += len(options)
            asking |= {name for o in options if getattr(o.type, "may_default", False)}
            wrong += self.problems(name, (ROOT / "scripts" / f"{name}.py").read_text(encoding="utf-8"), options)
        self.assertEqual(wrong, [])
        self.assertEqual(asking, READERS)
        self.assertGreater(found, 35)  # it looked at them

    def test_a_new_script_that_does_it_by_itself_is_found(self) -> None:
        parser = argparse.ArgumentParser()
        own = parser.add_argument("--kb", default="kb")
        for text in ('parser.add_argument("--kb", default="kb")', 'if "--kb" in sys.argv: pass', 'at = argv.index("--kb")'):
            self.assertTrue(self.problems("new", text, []), text)
        self.assertTrue(self.problems("new", "", [own]))
        self.assertEqual(self.problems("new", 'run(["check.py", "--kb", folder])', []), [])


class TestFromAnotherFolder(_Settings):
    def test_the_command_anc(self) -> None:
        self.kb("a/kb", "shop")
        self.ok(default, "shop")
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "gye.py"), "default"], capture_output=True, text=True, stdin=subprocess.DEVNULL)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("* shop ", done.stdout)


if __name__ == "__main__":
    unittest.main()
