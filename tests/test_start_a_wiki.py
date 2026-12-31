"""From nothing to a wiki: the pack by its name, what is said when there is none, how many rows lack words,
and the commands of the skills from the first one to a cited answer."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import re
import shlex
import shutil
import subprocess
import sys
import tomllib
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.system.on_path import on_path  # noqa: E402
from scripts import add_source, gye, answer, build, check, ddl, init, link, map as map_script, pack, peers, query, record, review, update, words  # noqa: E402
from tests.test_peers import PeersCase, run  # noqa: E402

NO_WIKI = "there is no knowledge base in"
TO_MAKE = "uv run scripts/init.py "
SKILLS = ROOT / "agent-src" / "skills"
COMMANDS = {
    "add_source": add_source, "gye": gye, "answer": answer, "build": build, "ddl": ddl, "init": init, "link": link, "map": map_script,
    "pack": pack, "peers": peers, "query": query, "record": record, "review": review, "update": update, "words": words,
}
# What a person or an agent puts for the marks of a skill.
FILLED = {
    "<pack>": "code-repo", "<dir>": "kb", "<kind>": "code", "<folder>": ".", "<question>": "x", "<next>": "x", "<code>": "base-unbound",
    "<id>": "x", "<name>": "x", "<location>": "..", "<source>": "a", "<path>": "b", "<line>": "1", "<first>": "1", "<last>": "2",
    "<fill.table>": "binding", "<fill.row>": "{}", "<map.toml>": "map.toml", "<words of the row itself>": "x", "<reason>": "x", "<table>": "concept",
}


def commands_of(skill: str) -> list[tuple[str, str]]:
    """Every command of a script that a skill shows: the script and what stands behind it."""
    text = (SKILLS / skill / "skill.src.md").read_text(encoding="utf-8")
    shown = re.findall(r"`([^`\n]+)`", text) + [line.strip() for block in re.findall(r"```bash\n(.*?)```", text, re.S) for line in block.splitlines()]
    found = (re.match(r"(?:uv run (?:--extra \w+ )*scripts/)?(\w+)\.py (.+)$", one) for one in shown)
    return [(match[1], match[2]) for match in found if match and match[1] in COMMANDS]


def filled(rest: str, **marks: str) -> list[str]:
    """The arguments as a shell takes them: what may be left out is left out, the marks are filled."""
    rest = rest.replace("[--branch main]", "--branch main").replace("<new dir>", "<dir>")  # where a wiki has moved to: its folder too
    while (shorter := re.sub(r" \[[^\[\]]*\](?= |$)", "", rest)) != rest:
        rest = shorter
    for mark, value in {**FILLED, "<new dir>": marks.get("dir", "kb"), **{f"<{name}>": value for name, value in marks.items()}}.items():
        rest = rest.replace(mark, value)
    return shlex.split(rest)


def command_in(said: str) -> list[str]:
    """The arguments of the command that a message ends with, a pack filled in."""
    line = next(line for line in said.splitlines() if TO_MAKE in line)
    command = line.split(TO_MAKE, 1)[1].removesuffix(" (in PowerShell)")
    return shlex.split(command.replace("<pack>", "code-repo"))


class ElsewhereCase(PeersCase):
    def setUp(self) -> None:
        super().setUp()
        self.here = self.tmp / "work here"
        self.here.mkdir()
        self.enterContext(contextlib.chdir(self.here))


class TestPackByName(ElsewhereCase):
    def pack_of(self, kb: Path) -> str:
        return tomllib.loads((kb / "kb.toml").read_text(encoding="utf-8"))["pack"]

    def test_a_pack_of_the_program_by_its_name(self) -> None:
        self.ok(init, "--pack", "code-repo", "--kb", "kb")
        self.assertEqual(self.pack_of(self.here / "kb"), "packs/code-repo")

    def test_a_folder_of_the_user_with_that_name_wins(self) -> None:
        shutil.copytree(ROOT / "packs" / "code-repo", self.here / "code-repo")
        self.ok(init, "--pack", "code-repo", "--kb", "kb")
        self.assertEqual(self.pack_of(self.here / "kb"), "code-repo")
        self.assertTrue((self.here / "code-repo" / "pack.toml").is_file())

    def test_an_unknown_name_lists_the_packs_and_makes_nothing(self) -> None:
        packs = {path.parent.name: tomllib.loads(path.read_text(encoding="utf-8"))["description_ko"] for path in (ROOT / "packs").glob("*/pack.toml")}
        for name in ("?", "code"):
            said = self.refused(init, "--pack", name, "--kb", "kb")
            lines = said.splitlines()
            self.assertEqual(lines[0], f"FAIL init unknown pack: {name}")
            self.assertEqual(lines[1:], [f"  {pack}  {packs[pack]}" for pack in sorted(packs)])
            self.assertFalse((self.here / "kb").exists())

    def test_a_path_is_not_looked_for_among_the_packs(self) -> None:
        for name in ("../code-repo", "./code-repo", "x\\code-repo"):
            self.assertIn(f"unknown pack: {name}", self.refused(init, "--pack", name, "--kb", "kb"))
            self.assertFalse((self.here / "kb").exists())


class TestNoWikiYet(ElsewhereCase):
    def test_reading_the_settings_of_no_wiki(self) -> None:
        for folder in (self.here / "nokb", self.here):
            with self.assertRaises(FileNotFoundError) as caught:
                LocalFS(ROOT).read_kb_config(str(folder))
            self.assertIn(f"{NO_WIKI} {folder}: it holds no kb.toml. To make one there: {TO_MAKE}", str(caught.exception))

    def test_said_once_and_the_command_runs_as_printed(self) -> None:
        kb = self.here / "a wiki"
        for command, args in ((query, ["x"]), (words, ["--missing"]), (check, [])):
            said = self.refused(command, *args, "--kb", str(kb))
            self.assertLessEqual(said.count(NO_WIKI), 1, said)
        said = self.refused(words, "--missing", "--kb", str(kb))
        self.assertEqual(said.count(NO_WIKI), 1, said)
        self.ok(init, *command_in(said))
        self.assertTrue((kb / "kb.toml").is_file())

    def test_a_name_that_is_on_no_list(self) -> None:
        said = self.refused(words, "--missing", "--kb", "kb2")
        self.assertIn("kb2 is not on your list (empty).", said)
        self.assertIn(f" To make a new one here: {TO_MAKE}--pack <pack> --kb ./kb2", said)
        self.ok(init, *command_in(said))
        self.assertTrue((self.here / "kb2" / "kb.toml").is_file())

    def test_no_command_for_what_is_no_name(self) -> None:
        said = self.refused(words, "--missing", "--kb", "@Kb 2")
        self.assertIn("is not on your list", said)
        self.assertNotIn(TO_MAKE, said)


class TestHowManyLackWords(ElsewhereCase):
    def counted(self, kb: str) -> dict:
        said = self.ok(words, "--kb", kb, "--missing", "--count")
        self.assertEqual(len(said.splitlines()), 1, said)
        return json.loads(said)

    def listed(self, kb: str) -> dict[str, int]:
        rows = json.loads(self.ok(words, "--kb", kb, "--missing"))
        return {kind: sum(row["type"] == kind for row in rows) for kind in sorted({row["type"] for row in rows})}

    def test_as_many_as_the_list_has_by_type(self) -> None:
        from hosted import accept_places
        from test_query_alignment import _shop_kb_copy

        shop, _, _ = _shop_kb_copy(self)
        accept_places(self, shop, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")
        codec = WikiCodec()
        rows = codec.read(str(shop / "dumps"))  # the example has words for its rows: start without them
        for table, column in (("term", "concept"), ("node_concept", "concept"), ("concept", "key")):
            rows.set_table(table, [r for r in rows.table(table) if not r[column].startswith("say.")])
        rows.set_table("review", [r for r in rows.table("review") if "|say." not in r["row_key"]])
        codec.write(str(shop / "dumps"), rows)
        before = self.counted(str(shop))
        self.assertEqual(before["without_words"], self.listed(str(shop)))
        one = json.loads(self.ok(words, "--kb", str(shop), "--missing"))[0]
        self.ok(words, "--kb", str(shop), "--row", one["id"], "--add", "zzz qqq")
        after = self.counted(str(shop))
        self.assertEqual(after["of"], before["of"])
        self.assertEqual(after["without_words"].get(one["type"], 0), before["without_words"][one["type"]] - 1)
        self.assertEqual(after["without_words"], self.listed(str(shop)))

    def test_an_empty_wiki(self) -> None:
        self.ok(init, "--pack", "code-repo", "--kb", "kb")
        self.assertEqual(self.counted("kb"), {"without_words": {}, "of": {}})

    def test_the_count_belongs_to_the_missing_ones(self) -> None:
        self.ok(init, "--pack", "code-repo", "--kb", "kb")
        self.assertIn("--count", self.refused(words, "--kb", "kb", "--review", "--count"))


class _Taken(Exception):
    pass


class TestTheCommandsOfTheSkills(unittest.TestCase):
    def test_each_is_accepted_by_its_parser(self) -> None:
        parse = argparse.ArgumentParser.parse_args

        def only_parse(parser, args=None, namespace=None):  # noqa: ANN001, ANN202
            parse(parser, args, namespace)
            raise _Taken

        seen = set()
        for skill in ("add-source", "map", "build-terms"):
            for script, rest in commands_of(skill):
                if script == "gye":
                    continue  # it reads the line itself
                seen.add((skill, script))
                with self.subTest(skill=skill, command=f"{script} {rest}"), mock.patch.object(argparse.ArgumentParser, "parse_args", only_parse):
                    out = io.StringIO()
                    argv = filled(rest, dir=shlex.quote(str(ROOT / "examples" / "shop" / "kb")))
                    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out), self.assertRaises((_Taken, SystemExit), msg=out) as ended:
                        COMMANDS[script].main(argv)
                    if isinstance(ended.exception, SystemExit):  # only the help ends by itself, and with success
                        self.assertEqual((argv, ended.exception.code), (["--help"], 0), out.getvalue())
        for skill, script in (("add-source", "init"), ("add-source", "peers"), ("add-source", "pack"),
                              ("map", "ddl"), ("map", "link"), ("map", "peers"), ("build-terms", "words")):
            self.assertIn((skill, script), seen)


class TestFromNothingToACitedAnswer(PeersCase):
    def repository(self, name: str, path: str, text: str) -> Path:
        repo = self.tmp / name
        (repo / path).parent.mkdir(parents=True)
        (repo / path).write_text(text, encoding="utf-8")
        self.git(repo, "init", "-q", "-b", "main")
        self.commit(repo)
        return repo

    def git(self, repo: Path, *args: str) -> None:
        who = ["-c", "user.name=sample", "-c", "user.email=sample@example.com", "-c", "commit.gpgsign=false"]
        subprocess.run([on_path("git"), "-C", str(repo), *who, *args], check=True, capture_output=True)

    def commit(self, repo: Path) -> None:
        self.git(repo, "add", "-A")
        self.git(repo, "commit", "-q", "-m", "work")

    def step(self, skill: str, script: str, part: str = "", **marks: str) -> str:
        """Run the command of a skill that has `script` and `part`, as it stands there."""
        rest = next(rest for name, rest in commands_of(skill) if name == script and part in rest)
        return self.ok(COMMANDS[script], *filled(rest, **marks))

    def make(self, wiki: str, sources: dict[str, str]) -> str:
        """Steps 0 to 6 of add-source; the folder of the project is the current one."""
        self.assertIn("no KB is listed", self.step("add-source", "peers", "list"))
        self.assertFalse(Path("kb/kb.toml").exists())
        self.step("add-source", "init", "--visibility", name="bakery", dir=wiki)
        self.step("add-source", "peers", "add", dir=wiki)
        for name, location in sources.items():
            self.step("add-source", "add_source", dir=wiki, name=name, location=location)
        self.step("add-source", "update", dir=wiki)
        listed = self.step("add-source", "peers", "list")
        self.assertIn("ok bakery ", listed)
        return self.ok(answer, "--kb", "bakery", "until when can an order be cancelled?")

    def test_a_wiki_inside_the_repository_it_reads(self) -> None:
        repo = self.repository("bakery", "app/orders.py", 'def cancel_order(order):\n    """An order can be cancelled until the dough is started."""\n')
        with contextlib.chdir(repo):
            self.assertIn("app/orders.py:1-2", self.make("kb", {"bakery": ".."}))
            self.commit(repo)  # the wiki goes in with the code
            self.step("add-source", "update", dir="kb")
            rows = WikiCodec().read("kb/dumps")
            read = [json.loads(chunk["locator_json"])["path"] for chunk in rows.table("chunk")]
            read += [node["id"] for node in rows.table("node")]
            self.assertEqual([place for place in read if "kb/" in place], [])

    def test_two_repositories_with_one_wiki_beside_them(self) -> None:
        api = self.repository("bakery-api", "app/orders.py", 'def cancel_order(order):\n    """An order can be cancelled until the dough is started."""\n')
        self.repository("bakery-web", "app/screens.py", 'def show_button(order):\n    """The button is shown before baking."""\n')
        with contextlib.chdir(api):
            said = self.make("../bakery-wiki/kb", {"api": "../../bakery-api", "web": "../../bakery-web"})
        self.assertIn("app/orders.py:1-2", said)
        self.assertIn("fn.api/app/orders.py::cancel_order", said)


if __name__ == "__main__":
    unittest.main()
