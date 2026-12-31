"""A command that we print is pasted by people and agents, and an id in it may be a stranger's: nothing in it may end its quotes."""

from __future__ import annotations

import argparse
import ast
import importlib
import json
import os
import plistlib
import re
import shlex
import shutil
import string
import subprocess
import sys
import tempfile
import unittest
from collections import Counter
from collections.abc import Iterator
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from tests.living_codec import WikiCodec
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.application.deleted_list_uc import DeletedList
from gungye_wiki.application.drawn_again_uc import drawn_again
from gungye_wiki.application.fetch_uc import load_fetch_stamp
from gungye_wiki.domain import shell_words
from gungye_wiki.domain.answer_schema import NEXT_PAGE, AnswerPacket, build_answer_packet, render_answer_markdown
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.removal import Deletions
from gungye_wiki.domain.shell_words import in_powershell, quoted
from gungye_wiki.domain.shown_groups import Beside, GroupList, lines_beside, list_table
from scripts import _filters, answer, build, check, delete, query, record, restore, sync, update
from scripts import map as map_script
from scripts._filters import deleted_table
from scripts.ddl import _as_path_text
from tests.test_peers import PeersCase, a_node, run

ROOT = Path(__file__).resolve().parents[1]
BAD = "rule.x'; touch PWNED; '"
KEY = f"node:{BAD}"

# A command has begun and its sentence has not ended: a value here is an argument.
_IN_COMMAND = re.compile(r"(?:\w+\.py|\bgye [a-z]+|(?<![\w-])--[a-z][a-z-]*)(?:[ =](?:[^;:,()\n]|:(?!\s))*)?$")
# Values that no knowledge base gives, each looked at: (file, value).
_OURS = {
    ("gungye_wiki/adapters/lsp/catalog.py", "server.name"), ("gungye_wiki/adapters/lsp/installer.py", "server.name"),
    ("gungye_wiki/application/map_uc.py", "use.server"), ("scripts/lsp.py", "parser['extra']"),  # names in this program
    ("gungye_wiki/adapters/peers.py", "peer.name"), ("scripts/peers.py", "twin"),  # letters, digits and "-" only
    ("scripts/add_source.py", "args.kind"),  # a kind of the pack that has just been found there
    ("scripts/sync.py", "sec"), ("scripts/push_check.py", "option"), ("scripts/push_check.py", "os.sep"),
    ("gungye_wiki/adapters/lsp/installer.py", "_REGISTRY"), ("gungye_wiki/application/skill_budget_uc.py", "profile"),
    # files that the installer writes with the folder of the program itself, quoted there in their own way
    *(("scripts/gye.py", name) for name in ("quoted[0]", "quoted[1]", "ROOT", "script")),
    *(("gungye_wiki/adapters/projection/_hook_command.py", name) for name in ("root", "path", "agent")),
    # the versions of Python and the short program that the hook starts, all written in that file
    *(("gungye_wiki/adapters/projection/_hook_command.py", name) for name in ("ask", "oldest")),
    ("scripts/release_notes.py", "version"), ("scripts/release_notes.py", "REPO_URL"),  # digits and dots, and our own address
    # what quotes a value itself: for a shell, and for SQL
    ("gungye_wiki/domain/shell_words.py", """re.sub("(['\u2018\u2019\u201a\u201b])", '\\\\1\\\\1', text)"""),
    ("gungye_wiki/adapters/store/tables.py", """value.replace("'", "''")"""), ("gungye_wiki/adapters/store/subtypes.py", """value.replace("'", "''")"""), ("gungye_wiki/adapters/codec/sqldump.py", """text.replace("'", "''")"""), ("gungye_wiki/adapters/codec/sqldump.py", """''.join(buf).replace("'", "''")"""),
    ("gungye_wiki/adapters/codec/sqldump6.py", """text.replace("'", "''")"""), ("gungye_wiki/adapters/codec/sqldump6.py", """''.join(buf).replace("'", "''")"""),
    ("scripts/_linked.py", "beside"), ("scripts/add_source.py", "said"),
    ("gungye_wiki/adapters/which_kb.py", "option"), ("gungye_wiki/domain/shown_groups.py", "more"),  # one of two fixed texts, or nothing
    ("gungye_wiki/application/skill_budget_uc.py", "'\\n'.join(disabled)"),  # lines of a file, below a comment
    # the name of an option or of a command in a message, and no command to paste
    ("gungye_wiki/application/deleted_list_uc.py", "most"), ("gungye_wiki/application/deleted_list_uc.py", "way"), ("gungye_wiki/application/deleted_list_uc.py", "after"),
    ("gungye_wiki/application/query_uc.py", "page.after"), ("gungye_wiki/application/seed_uc.py", "page.after"), ("gungye_wiki/domain/filters.py", "pack.max_rows"), ("gungye_wiki/domain/filters.py", "way"),
    ("scripts/_filters.py", "way"), ("scripts/migrate.py", "err"), ("scripts/migrate.py", "done.error"),
    ("gungye_wiki/application/links_uc.py", "there"),  # quoted in the line above; another function there uses the name for something else
    ("gungye_wiki/application/update_uc.py", "value"),  # looked for in SQL
    ("gungye_wiki/adapters/which_kb.py", "name"),  # a name on the list of the user: letters, digits and "-" only
    ("gungye_wiki/domain/versions_fit.py", "name"), ("scripts/doctor.py", "name"),  # such a name, or a folder that doctor.py has quoted
    ("gungye_wiki/domain/versions_fit.py", "_STEP[codec]"), ("gungye_wiki/domain/versions_fit.py", "same"), ("gungye_wiki/domain/versions_fit.py", "shim.version"),
    ("gungye_wiki/domain/shown_groups.py", "asked"), ("gungye_wiki/domain/shown_groups.py", "after"),  # what the user has just typed, in a message
    ("gungye_wiki/adapters/vcs/state_folder.py", "*map(quoted, names)"), ("gungye_wiki/adapters/vcs/state_folder.py", "*map(quoted, tops)"),  # each one quoted
    ("scripts/sync.py", "text"),  # what quotes a value itself, for systemd
    ("gungye_wiki/domain/checks.py", "'' if named == NO_GROUPER else ', and without --clear it calculates them anew'"),  # one of two fixed texts
    ("scripts/_filters.py", "ctx.pack.max_rows"), ("scripts/trust.py", "'-missing' if args.remove_missing else ''"),
}
_SAFE_CALLS = {"quoted", "in_powershell", "len", "_for_systemd"}


class Text:
    """The texts of one file as they are printed, however they are put together: f"", +, %, .format, .join and the words of print."""

    def __init__(self, source: str) -> None:
        self.tree = ast.parse(source)
        given: dict[str, list[ast.expr]] = {}
        for one in ast.walk(self.tree):
            if isinstance(one, (ast.Assign, ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and one.value is not None:
                for target in one.targets if isinstance(one, ast.Assign) else [one.target]:
                    for name in ast.walk(target):
                        if isinstance(name, ast.Name):
                            given.setdefault(name.id, []).append(one.value)
        bound = Counter(one.id for one in ast.walk(self.tree) if isinstance(one, ast.Name) and isinstance(one.ctx, ast.Store))
        bound.update(one.arg for one in ast.walk(self.tree) if isinstance(one, ast.arg))
        # A name for one fixed text is that text; a name that is given a quoted value and nothing else is quoted.
        self.fixed = {name: values[0].value for name, values in given.items() if bound[name] == 1 and isinstance(values[0], ast.Constant) and isinstance(values[0].value, str)}
        self.quoted = {name for name, values in given.items() if all("quoted(" in ast.unparse(value) for value in values)}

    def parts(self, node: ast.expr) -> list[str | ast.expr] | None:
        """Text and values in their order; None for what is no text put together here. Raises ValueError when it is one and cannot be read."""
        if isinstance(node, ast.Constant):
            return [node.value] if isinstance(node.value, str) else None
        if isinstance(node, ast.Name) and node.id in self.fixed:
            return [self.fixed[node.id]]
        if isinstance(node, ast.JoinedStr):
            return [part for one in node.values for part in (self.parts(one) or [one] if isinstance(one, ast.Constant) else self.value(one.value))]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
            left, right = self.parts(node.left), self.parts(node.right)
            return None if left is None and right is None else [*(left or [node.left]), *(right or [node.right])]
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            text = self.parts(node.left)
            return None if text is None else self.percent(text, node.right)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
            if node.func.attr == "format" and (text := self.parts(node.func.value)) is not None:
                return self.formatted(text, node)
            if node.func.attr == "join" and (text := self.parts(node.func.value)) is not None and len(node.args) == 1 and isinstance(node.args[0], (ast.List, ast.Tuple)):
                return self.between(text, node.args[0].elts)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "print":
            given = next((one.value for one in node.keywords if one.arg == "sep"), None)
            return self.between([" "] if given is None or isinstance(given, ast.Constant) and given.value is None else self.value(given), node.args)
        return None

    def value(self, node: ast.expr) -> list[str | ast.expr]:
        return self.parts(node) or ([str(node.value)] if isinstance(node, ast.Constant) else [node])

    def between(self, mark: list[str | ast.expr], values: list[ast.expr]) -> list[str | ast.expr]:
        return [part for n, one in enumerate(values) for part in ([*mark] if n else []) + self.value(one)]

    def percent(self, text: list[str | ast.expr], given: ast.expr) -> list[str | ast.expr]:
        named = {key.value: value for key, value in zip(given.keys, given.values) if isinstance(key, ast.Constant)} if isinstance(given, ast.Dict) else None
        waiting = list(given.elts) if isinstance(given, ast.Tuple) else [given]
        found: list[str | ast.expr] = []
        for part in text:
            if not isinstance(part, str):
                raise ValueError("a value stands in the text before %")
            end = 0
            for mark in re.finditer(r"%(?:\((\w+)\))?[-+ #0]*[\d.]*([a-zA-Z%])|%", part):
                found.append(part[end:mark.start()])
                end = mark.end()
                if mark[2] == "%":
                    found.append("%")
                elif mark[2] is None or (mark[1] is None) != (named is None) or (mark[1] not in named if named is not None else not waiting):
                    raise ValueError("a mark after % has no value")
                else:
                    one = named[mark[1]] if named is not None else waiting.pop(0)
                    if isinstance(one, ast.Starred):
                        raise ValueError("the values after % are not written there")
                    found += self.value(one)
            found.append(part[end:])
        if named is None and waiting:
            raise ValueError("a value after % has no mark")
        return found

    def formatted(self, text: list[str | ast.expr], node: ast.Call) -> list[str | ast.expr]:
        if any(not isinstance(part, str) for part in text):
            raise ValueError("a value stands in the text before .format")
        if any(isinstance(one, ast.Starred) for one in node.args) or any(one.arg is None for one in node.keywords):
            raise ValueError("the values of .format are not written there")
        named, count = {one.arg: one.value for one in node.keywords}, 0
        found: list[str | ast.expr] = []
        for before, field, spec, _ in string.Formatter().parse("".join(text)):
            found.append(before)
            if field is None:
                continue
            first = re.split(r"[.\[]", field)[0]
            if not first:
                first, count = str(count), count + 1
            value = named.get(first) if not first.isdigit() else node.args[int(first)] if int(first) < len(node.args) else None
            if value is None or "{" in (spec or ""):
                raise ValueError(f"the mark {{{field}}} of .format has no value that can be read")
            found += self.value(value) if first == field or not field else [value]
        return found

    def all(self) -> Iterator[tuple[int, list[str | ast.expr] | str]]:
        """(line, parts) of each whole text, or (line, why it cannot be read). A piece of a text is not told again by itself."""
        waiting: list[ast.AST] = [self.tree]
        while waiting:
            node = waiting.pop()
            try:
                parts = self.parts(node) if isinstance(node, ast.expr) else None
            except ValueError as why:
                yield node.lineno, f"{why}: {ast.unparse(node)[:80]}"
                parts = None
            if parts is None:
                waiting += ast.iter_child_nodes(node)
                continue
            yield node.lineno, parts
            waiting += [child for part in parts if isinstance(part, ast.expr) for child in ([part] if part is not node else ast.iter_child_nodes(node))]
            waiting += [one.value for one in node.keywords] if isinstance(node, ast.Call) else []


def _pieces(parts: list[str | ast.expr]) -> Iterator[tuple[str, ast.expr]]:
    """(the text before it, the value) for each value, with every earlier value as one letter."""
    before = ""
    for part in parts:
        if isinstance(part, str):
            before += part
        else:
            yield before, part
            before += "x"


def unquoted(text: str, name: str) -> list[str]:
    found = []
    texts = Text(text)
    for line, parts in texts.all():
        if isinstance(parts, str):
            found.append(f"{name}:{line} cannot be read: {parts}")
            continue
        alone = [part if isinstance(part, str) else "" for part in parts] == ["'", "", "'"]  # made to be joined into a command
        for before, value in _pieces(parts):
            said = ast.unparse(value)
            call = value.func.id if isinstance(value, ast.Call) and isinstance(value.func, ast.Name) else ""
            if (alone or _IN_COMMAND.search(before)) and call not in _SAFE_CALLS and said not in texts.quoted and (name, said) not in _OURS:
                found.append(f"{name}:{line} {before[-40:]!r} {{{said}}}")
    return found


def between_marks(text: str, name: str) -> list[str]:
    """Quoted values between backticks: copied with the marks, a backtick in the value ends them for a shell, inside quotes too."""
    texts = Text(text)
    return [
        f"{name}:{line} {before[-40:]!r} {{{ast.unparse(value)}}}"
        for line, parts in texts.all() if not isinstance(parts, str) for before, value in _pieces(parts)
        if before.count("`") % 2 and not ast.unparse(value).startswith("span(")  # it writes another mark for a backtick
        and ("quoted(" in ast.unparse(value) or isinstance(value, ast.Name) and value.id in texts.quoted)]


class TestEveryPrintedCommand(unittest.TestCase):
    def test_the_search_sees_what_it_is_for(self) -> None:
        for text in (
            """f"uv run scripts/restore.py '{key}' brings it back\"""", 'f"next: --after {one.next}"', """f"  --gap '{g.id}'\"""",
            """" ".join(f"'{key}'" for key in keys)""", 'f"delete.py --purge node:{i} --apply"', 'f"--source={name}"',
            'f"scripts/map.py --kb {quoted(kb)} --source {name}"',
        ):
            self.assertEqual(len(unquoted(text, "x.py")), 1, text)
        for text in ('f"restore.py {quoted(key)} brings it back"', 'f"delete.py is refused: {why}"', 'f"{key} was deleted"', 'f"{name!r} is no kind"'):
            self.assertEqual(unquoted(text, "x.py"), [], text)

    def test_a_command_is_read_however_it_is_put_together(self) -> None:
        shapes = (
            """"uv run scripts/restore.py " + {} + " brings it back\"""", '"uv run scripts/restore.py {{}} brings it back".format({})', '"uv run scripts/restore.py %s brings it back" % {}',
            '" ".join(["uv run scripts/restore.py", {}])', 'print("uv run scripts/restore.py", {})',
            '"%s restore.py %s" % ("uv run", {})', '"restore.py %(key)s" % {{"key": {}}}', '"restore.py {{0}} {{key}}".format(1, key={})', 'NEXT = "restore.py "\nNEXT + {}',
            'print("restore.py", {}, sep=" --kb ")', '"restore.py " + f"--kb {{{}}}"',
        )
        for shape in shapes:
            with self.subTest(shape):
                self.assertEqual(len(unquoted(shape.format("key"), "x.py")), 1)
                self.assertEqual(unquoted(shape.format("quoted(key)"), "x.py"), [])
        for text in ('"a" + key', '"%s is no kind" % key', '"{} was deleted".format(key)', '", ".join([key, why])', 'print(key, why)', "3 % n", "a + b", "out.format(key)"):
            self.assertEqual(unquoted(text, "x.py"), [], text)

    def test_a_text_that_cannot_be_read_is_named(self) -> None:
        for text in ('"restore.py %s" % (*keys,)', '"restore.py {}".format(*keys)', '"restore.py {key}".format(**row)', '"restore.py %s %s" % keys', '"restore.py {key}".format(a=1)'):
            found = unquoted(text, "x.py")
            self.assertEqual((len(found), "x.py:1 cannot be read: " in found[0]), (1, True), text)

    def test_no_value_stands_in_a_command_without_the_helper(self) -> None:
        found = []
        for folder in ("gungye_wiki", "scripts"):
            for path in sorted((ROOT / folder).rglob("*.py")):
                found += unquoted(path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix())
        self.assertEqual(found, [], "use quoted() of gungye_wiki/domain/shell_words.py, and in_powershell() beside the command")

    def test_no_command_with_a_value_stands_between_marks(self) -> None:
        for text in ('f"run `map.py --kb {quoted(kb)}` next"', 'out = f"git -C {quoted(kb)} rm"\nf"`{out}` takes them out"'):
            self.assertEqual(len(between_marks(text, "x.py")), 1, text)
        for text in ('f"run map.py --kb {quoted(kb)}"', 'f"`map.py` --kb {quoted(kb)}"', 'f"`{name}` is no kind"', 'f"`{span(quoted(item))}`"'):
            self.assertEqual(between_marks(text, "x.py"), [], text)
        found = []
        for folder in ("gungye_wiki", "scripts"):
            for path in sorted((ROOT / folder).rglob("*.py")):
                found += between_marks(path.read_text(encoding="utf-8"), path.relative_to(ROOT).as_posix())
        # to_copy() itself, which gives words for a value that holds a backtick
        self.assertEqual([x for x in found if not x.startswith("gungye_wiki/domain/told.py:")], [], "use to_copy() of gungye_wiki/domain/told.py in Markdown, no marks elsewhere")


_SCRIPT = re.compile(r"(?<![\w/.-])(?:scripts/)?(\w+)\.py\b")
_ENDS = re.compile(r"[`;|&,)\n\"]|:\s")  # where the words of one command are over
_OPTION = re.compile(r"(?<![\w-])--[a-z][a-z0-9-]*")
_VERB = re.compile(r"[ \t]+([a-z][a-z_]*)")  # `gye.py <name> ...` hands on to the script of that name


class _Parser(Exception):
    pass


def options_of(script: str) -> set[str]:
    """Every option that the script takes, those of its subcommands too: read from the parser that it builds."""
    def caught(parser: argparse.ArgumentParser, *_a: object, **_k: object) -> None:
        raise _Parser(parser)

    with mock.patch.object(argparse.ArgumentParser, "parse_known_args", caught):
        try:
            importlib.import_module(f"scripts.{script}").main([])
        except _Parser as built:
            waiting, found = [built.args[0]], set()
            while waiting:
                for action in waiting.pop()._actions:
                    found |= set(action.option_strings)
                    waiting += action.choices.values() if isinstance(action, argparse._SubParsersAction) else []
            return found
    raise AssertionError(f"scripts/{script}.py builds no parser before it starts")


def named_options(source: str) -> Iterator[tuple[int, str, str]]:
    """(line, script, option) for each option that a text names behind a script of ours."""
    scripts = {path.stem for path in (ROOT / "scripts").glob("*.py")}
    for line, parts in Text(source).all():
        if isinstance(parts, str):
            continue
        text = "".join(part if isinstance(part, str) else "X" for part in parts)
        found = list(_SCRIPT.finditer(text))
        for here, then in zip(found, [*found[1:], None]):
            script, rest = here[1], text[here.end():then.start() if then else len(text)]
            if script == "gye":
                verb = _VERB.match(rest)
                script = verb[1] if verb else ""
            if script in scripts:
                for option in _OPTION.findall(_ENDS.split(rest, maxsplit=1)[0]):
                    yield line, script, option


class TestEveryNamedOption(unittest.TestCase):
    def test_the_search_sees_what_it_is_for(self) -> None:
        source = """print(f"run: uv run scripts/migrate.py --gone --kb {kb}; then build.py --kb {kb}")\nsaid = "`restore.py --apply`, or --other" """
        self.assertEqual(sorted({(script, option) for _, script, option in named_options(source)}),
                         [("build", "--kb"), ("migrate", "--gone"), ("migrate", "--kb"), ("restore", "--apply")])
        self.assertNotIn("--gone", options_of("migrate"))
        self.assertIn("--format", options_of("migrate"))

    def test_no_printed_command_names_an_option_that_its_script_does_not_have(self) -> None:
        has: dict[str, set[str]] = {}
        wrong = []
        for folder in ("gungye_wiki", "scripts", "hooks"):
            for path in sorted((ROOT / folder).rglob("*.py")):
                for line, script, option in named_options(path.read_text(encoding="utf-8")):
                    if option not in has.setdefault(script, options_of(script)):
                        wrong.append(f"{path.relative_to(ROOT).as_posix()}:{line}: {script}.py has no {option}")
        self.assertEqual(sorted(set(wrong)), [])


class TestQuoted(unittest.TestCase):
    def test_a_posix_shell_reads_one_word(self) -> None:
        for text in (BAD, "a b", "$(x)", "`x`", "a;b", 'a"b', "a\\b", "", "-", "a\nb", "a|b", "‘a’", "환불", "node:rule.x", "a\n"):
            self.assertEqual(shlex.split(quoted(text, windows=False)), [text])

    def test_powershell(self) -> None:
        self.assertEqual(quoted(BAD, windows=True), f'"{BAD}"')
        self.assertEqual(quoted(f"{BAD}$", windows=True), "'rule.x''; touch PWNED; ''$'")
        self.assertEqual(quoted("a\u2019b", windows=True), "'a\u2019\u2019b'")
        self.assertEqual((in_powershell(f"{BAD}$", windows=True), in_powershell("node:rule.x", windows=True), in_powershell(BAD, windows=False)), (" (in PowerShell)", "", ""))
        with mock.patch.object(shell_words, "on_windows", True):
            self.assertEqual((quoted("a b'c"), in_powershell("a b")), ('"a b\'c"', ""))
        for text in ("C:\\a\\", "\\\\server\\share", "C:\\a\\\\b", "/usr/x"):  # no spelling is right in all three shells
            self.assertEqual(quoted(text, windows=True), text)
        for text in ("\\\\server\\my share", "C:\\a b\\", "/a b", "a=/b c", "-a b", "50% x"):
            self.assertEqual((quoted(text, windows=True), in_powershell(text, windows=True)), (f"'{text}'", " (in PowerShell)"))

    @unittest.skipUnless(os.name == "nt", "the shells of Windows")
    def test_the_shells_of_windows_hand_on_the_text(self) -> None:
        everywhere = ["C:\\Users\\x", "C:\\a b\\it's", "C:\\R&D (x86)\\new", "a|b;c<d>", "node:route.GET /api/{id}", "~", "*", "#a", "@(b)", "\ud658\ubd88 \uaddc\uce59", "a^b=c,d"]
        two = ["C:\\a\\", "\\\\server\\share", "/usr/x"]
        powershell = ["$HOME x", "a`b", "50% x", "it\u2019s $x"]
        git = shutil.which("git")
        bash = next((str(up / "bin" / "bash.exe") for up in Path(git or "").parents if (up / "bin" / "bash.exe").is_file()), None)
        with tempfile.TemporaryDirectory() as tmp:
            told = Path(tmp) / "told.py"
            told.write_text("import json, sys\nprint(json.dumps(sys.argv[1:]))\n", encoding="utf-8")
            start = f'"{Path(sys.executable).as_posix()}" "{told.as_posix()}" '

            def line(texts: list[str]) -> str:
                return start + " ".join(quoted(text, windows=True) for text in texts)

            script = Path(tmp) / "line.ps1"
            script.write_text("& " + line(everywhere + two + powershell), encoding="utf-8-sig")
            shells: list[tuple[list[str], list[str] | str]] = [
                (everywhere + two + powershell, ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(script)]),
                (everywhere + two, f'cmd.exe /d /s /c "{line(everywhere + two)}"'),
            ]
            if bash:
                shells.append((everywhere, [bash, "--noprofile", "--norc", "-c", line(everywhere)]))
            for texts, command in shells:
                with self.subTest(command[0] if isinstance(command, list) else "cmd"):
                    done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace", stdin=subprocess.DEVNULL)
                    self.assertEqual(json.loads(done.stdout or "[]"), texts, done.stderr)


class TestAStrangersId(PeersCase):
    """Each place, through the command that prints it."""

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(shell_words, "on_windows", False))
        self.kb = self.new_kb("kb", "--name", "kb", "--visibility", "private")
        self.dumps = self.kb / "dumps"

    def forge(self, *nodes: dict, edges: tuple[dict, ...] = (), source: str = "") -> None:
        codec = WikiCodec()
        rows = codec.read(str(self.dumps))
        for table, given in (("node", nodes), ("edge", edges)):
            for row in given:
                rows.upsert(table, row)
        if source:
            rows.upsert("source", {"name": source, "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"})
        self.assertEqual(list(codec.write(str(self.dumps), rows) or ()), [])

    def rule(self, node_id: str, **more: str) -> dict:
        return a_node(node_id, attrs_json='{"doc_id": "x"}', **more)

    def text(self, table: str) -> str:
        return (self.dumps / f"{table}.sql").read_text(encoding="utf-8")

    def del_files(self) -> dict[str, str]:
        return {p.name: p.read_text(encoding="utf-8") for p in self.dumps.glob("deleted_row*.sql")}

    def put_del_files(self, *snapshots: dict[str, str]) -> None:
        names = {n for snap in snapshots for n in snap}
        for old in self.dumps.glob("deleted_row*.sql"):
            if old.name not in names:
                old.unlink()
        for name in sorted(names):
            lines = sorted({ln for snap in snapshots for ln in snap.get(name, "").splitlines(True)})
            (self.dumps / name).write_text("".join(lines), encoding="utf-8", newline="\n")

    def put(self, table: str, text: str) -> None:
        (self.dumps / f"{table}.sql").write_text(text, encoding="utf-8", newline="\n")

    def said(self, command, *args: str) -> str:  # noqa: ANN001
        return run(command, *args, "--kb", str(self.kb))[1]

    def holds(self, out: str, command: str, value: str = KEY) -> None:
        self.assertIn(f"{command} {quoted(value, windows=False)}", out)
        self.assertNotIn(f"{command} '{value}'", out)
        self.assertNotIn(f"{command} {value}", out)

    def gone(self) -> None:
        self.ok(delete, KEY, "--reason", "x", "--apply", "--kb", str(self.kb))

    def test_a_row_beside_its_deletion(self) -> None:
        self.forge(self.rule(BAD))
        live = self.text("node")
        self.gone()
        self.put("node", live)
        self.holds(self.said(check), "restore.py")

    def test_a_row_that_two_branches_lost(self) -> None:
        from gungye_wiki.adapters.codec import sqldump6

        self.forge(self.rule(BAD), self.rule("rule.y"))
        self.gone()
        self.ok(restore, KEY, "--apply", "--kb", str(self.kb))
        node_lines = self.text("node").splitlines(True)
        dropped_uids = {str(sqldump6.parse_insert(ln.rstrip("\r\n"), "node")["uid"]) for ln in node_lines if "PWNED" in ln}
        self.put("node", "".join(line for line in node_lines if "PWNED" not in line))
        sub = self.dumps / "node_policy_rule.sql"
        if sub.is_file():
            kept_sub = [ln for ln in sub.read_text(encoding="utf-8").splitlines(True)
                        if str(sqldump6.parse_insert(ln.rstrip("\r\n"), "node_policy_rule")["node_uid"]) not in dropped_uids]
            sub.write_text("".join(kept_sub), encoding="utf-8", newline="\n")
        out = self.said(check)
        self.holds(out, "restore.py")
        self.holds(out, "delete.py")

    def test_a_purged_text_that_a_branch_brought_back(self) -> None:
        self.forge(self.rule(BAD))
        self.gone()
        node, first = self.text("node"), self.del_files()
        self.ok(restore, KEY, "--apply", "--kb", str(self.kb))
        there = self.del_files()
        self.ok(delete, "--purge", KEY, "--apply", "--kb", str(self.kb))
        cleared, live = self.del_files(), self.text("node")
        self.put("node", node)
        self.put_del_files(first)
        self.ok(restore, KEY, "--apply", "--kb", str(self.kb))
        self.ok(delete, KEY, "--reason", "y", "--apply", "--kb", str(self.kb))
        again = self.del_files()
        found = []
        for snaps, rows in (((cleared, there), live), ((cleared, again), live), ((cleared, again), node)):
            self.put_del_files(*snaps)
            self.put("node", rows)
            found.append(self.said(check))
        self.holds("\n".join(found), "--purge")
        self.assertNotIn(f"'{KEY}'", "\n".join(found))

    def test_writing_what_is_deleted_or_leads_to_it(self) -> None:
        self.forge(self.rule(BAD), self.rule("rule.y"))
        self.gone()
        self.holds(self.said(record, "node", "--json", json.dumps(self.rule(BAD))), "restore.py")
        edge = {"src": "rule.y", "rel": "implements", "dst": BAD, "origin": "agent", "confidence": "heuristic"}
        self.holds(self.said(record, "edge", "--json", json.dumps(edge)), "restore.py")

    def test_older_texts(self) -> None:
        self.forge(self.rule(BAD))
        self.gone()
        self.ok(restore, KEY, "--apply", "--kb", str(self.kb))
        self.forge(self.rule(BAD, label="another text"))
        self.holds(self.said(delete, KEY, "--reason", "x"), "--purge")

    def test_a_decision_that_comes_back(self) -> None:
        told = json.dumps({"state": "valid", "decided_on": "2026-01-05", "decided_by": "owner"})
        old, new = (a_node(i, type="decision", attrs_json=told) for i in (BAD, "dec.new"))
        self.forge(old, new, edges=({"src": "dec.new", "rel": "replaces", "dst": BAD, "origin": "agent", "confidence": "heuristic"},))
        self.holds(self.said(delete, "node:dec.new", "--reason", "x"), "--reinstates", BAD)

    def test_the_next_page(self) -> None:
        self.forge(*(self.rule(i) for i in ("rule.a", BAD, "rule.z")))
        self.ok(build, "--kb", str(self.kb))
        for command in (query, answer):
            self.holds(self.said(command, "--created-since", "7d", "--limit", "2"), "--after", BAD)
        for i in ("rule.a", BAD, "rule.z"):
            self.ok(delete, f"node:{i}", "--reason", "x", "--apply", "--kb", str(self.kb))
        # the newest come first, and the clock may turn between two of them
        self.put("deleted_row", re.sub(r"'20\d\d-\d\d-\d\dT[\d:]+Z'", "'2026-12-01T00:00:00Z'", self.text("deleted_row")))
        for command in (query, answer):
            self.holds(self.said(command, "--deleted", "--limit", "2"), "--after")

    def test_a_lone_backtick_becomes_no_quote_in_a_command(self) -> None:
        self.forge(*(self.rule(i) for i in ("rule.a", "rule.x`; touch PWNED #", "rule.z")))
        self.ok(build, "--kb", str(self.kb))
        line = next(x for x in self.said(query, "--created-since", "7d", "--limit", "2").splitlines() if "--after" in x)
        words = shlex.split(line.partition("--after ")[2])
        self.assertEqual((len(words), words[0].endswith("; touch PWNED #")), (1, True), line)
        # Between the marks of Markdown the same command would run what stands in the id.
        said = self.said(answer, "--created-since", "7d", "--limit", "2")
        self.assertNotIn("--after", said)
        self.assertIn("다음 쪽: JSON 답의 filter 에 있는 next 값 다음부터", said)

    @unittest.skipUnless(shutil.which("sh"), "needs a POSIX shell")
    def test_nothing_of_an_id_runs_with_the_marks_and_without(self) -> None:
        for value in ("x``touch PWNED #", "x`` touch PWNED ``y", "x`touch PWNED`", "x'; touch PWNED; '", "$(touch PWNED)", "x\\'; touch PWNED #",
                      "x\\`touch PWNED\\`", "x\ntouch PWNED\n", "x; touch PWNED"):
            group = {"id": value, "key": "k", "label": "l", "grouper": "g", "version": "1", "calculated_at": None, "current": True, "size": 1, "of": [], "members": []}
            page = replace(build_answer_packet(question="q", kb="kb", bundle={}, ev_by_key={}, adapter_by_kind={}),
                           about=(f"{NEXT_PAGE} --after {quoted(value)}",), filter=({"next": value},))
            deleted = mock.Mock(items=(), asked=(), total=0, undated=0, next=value)
            with mock.patch.object(_filters, "_zone", return_value=None):
                texts = (*lines_beside(Beside((group,)), True), list_table(GroupList("r", (), (), 1, value)),
                         render_answer_markdown(page), _filters.deleted_table(deleted, mock.Mock(), mock.Mock()))
            for text in texts:
                for line in text.splitlines():
                    if not (code := re.search(r"`+--(?:after|group-of) .*`", line)):
                        continue
                    for pasted in (code[0], code[0].strip("`")):
                        with self.subTest(pasted=pasted):
                            subprocess.run(["sh", "-c", f"echo {pasted}"], cwd=self.tmp, capture_output=True)
                            self.assertFalse((self.tmp / "PWNED").exists())
            safe = "`" not in value and value.isprintable()
            self.assertEqual([("--after" in text or "--group-of" in text) for text in texts], [safe] * 4, value)

    @unittest.skipIf(os.name == "nt", "for a POSIX shell")
    def test_the_next_page_of_deleted_rows_copied_with_its_marks(self) -> None:
        for bad in ("rule.x`;touch PWNED;`y", "rule.x`\ntouch PWNED\n`y", "rule.x`<img src=x>`y", "rule.x\n\n<img src=x>", BAD, "rule.y"):
            with self.subTest(bad=bad):
                key, empty = f"node:{bad}", self.tmp / "empty"
                empty.mkdir(exist_ok=True)
                shown = deleted_table(
                    DeletedList((), ({"row_key": key, "label": "", "deleted_at": None, "reason": "", "with_it": 0, "state": "purged"},), 2, 0, key),
                    mock.Mock(tz=None), mock.Mock(cfg=mock.Mock(timezone="")))
                last = shown.partition("다음 쪽: ")[2]
                self.assertNotIn("<img", last)
                for line in (last, last.strip("`")):
                    for shell in ("sh", "bash"):
                        if shutil.which(shell):
                            subprocess.run([shell, "-c", f"echo {line}"], cwd=empty, capture_output=True, check=False)
                self.assertEqual(list(empty.iterdir()), [])
                self.assertEqual(f"`--after {quoted(key)}`" == last, bad in (BAD, "rule.y"))

    def test_a_line_end_in_a_name_writes_no_line_of_its_own(self) -> None:
        self.forge(source="zz")  # our own writer takes no line end in a name
        self.put("source", self.text("source").replace("'zz'", "'zz'||char(10)||'FORGED ok'"))
        for command, *args in ((sync, "plan"), (check,), (update,)):
            with self.subTest(command=command.__name__):
                said = self.said(command, *args)
                self.assertIn("FORGED", said)
                self.assertNotRegex(said, r"(?m)^FORGED")
        config = self.kb / "kb.toml"
        text = re.sub(r"(?m)^pack = .*$", lambda _: r'pack = "x\nFORGED"', config.read_text(encoding="utf-8"))
        config.write_text(text, encoding="utf-8")
        for command, *args in ((sync, "plan"), (check,), (query, "x")):
            with self.subTest(command=command.__name__, pack=True):
                self.assertNotRegex(self.said(command, *args), r"(?m)^FORGED")

    def test_a_time_of_the_last_fetch_that_is_none(self) -> None:
        self.forge(source="docs")
        stamp, right = self.kb / ".state" / "fetch-stamp.json", "2026-01-01T00:00:00+00:00"
        for said, kept in (("9` <img src=x>\nFORGED", ""), ("2026-01-01T00:00:00", ""), (7, ""), (["x"], ""), (right, right), (right.replace("T", "\n"), right)):
            with self.subTest(said=said):
                stamp.write_text(json.dumps({"docs": said}), encoding="utf-8")
                self.assertEqual(load_fetch_stamp(LocalFS(ROOT), str(self.kb), datetime.now(timezone.utc)), {"docs": kept} if kept else {})
                shown = self.said(sync, "plan")
                self.assertIn(kept or "missing", shown)
                self.assertNotIn("<img", shown)

    def test_a_time_of_the_last_fetch_that_is_still_to_come(self) -> None:
        self.forge(source="docs")
        (self.kb / "docs").mkdir()  # a source that is not there is not called checked
        stamp, now = self.kb / ".state" / "fetch-stamp.json", datetime.now(timezone.utc)
        for at, counts in ((datetime(9999, 1, 1, tzinfo=timezone.utc), False), (now + timedelta(hours=1), False),
                           (now + timedelta(minutes=2), True), (now - timedelta(minutes=2), True)):  # clocks differ a little
            with self.subTest(at=at):
                stamp.write_text(json.dumps({"docs": at.isoformat()}), encoding="utf-8")
                shown = next(x for x in self.said(sync, "plan").splitlines() if x.startswith("docs "))
                self.assertEqual((at.isoformat() in shown, "missing" in shown), (counts, not counts), shown)
                asked = self.said(query, "x")
                self.assertEqual(("fetch stamp missing" in asked, "last checked" in asked), (not counts, counts), asked)

    def test_a_store_that_is_no_database(self) -> None:
        self.forge(self.rule("rule.a"))
        (self.kb / "kb.db").write_text("no database\n" * 100, encoding="utf-8")
        line = next(x for x in self.said(check).splitlines() if "C4_store_fresh" in x)
        self.assertRegex(line, r"^FAIL .*kb\.db cannot be read as a database of this program .*scripts/build\.py")
        self.ok(build, "--kb", str(self.kb))
        self.assertIn("ok C4_store_fresh", self.said(check))
        self.assertEqual([p.read_text(encoding="utf-8")[:11] for p in self.kb.glob("kb.db-legacy-*")], ["no database"])

    def test_a_gap(self) -> None:
        reason = sorted(TomlPackLoader().load(str(ROOT / "packs" / "code-repo")).gap_reasons)[0]
        attrs = {"reason": reason, "rel": "calls", "state": "open", "raw": "x", "waits": 1}
        self.forge(a_node(BAD, type="gap", origin="extract", attrs_json=json.dumps(attrs)))
        self.holds(self.said(map_script, "--gaps"), "--gap", BAD)
        gap = mock.Mock(reason="r", what="w", at="a", id=BAD)
        self.holds(_as_path_text(mock.Mock(touches=[], gaps=[gap])), "--gap", BAD)

    def test_the_name_of_a_source(self) -> None:
        name = "docs'; touch PWNED; '"
        self.forge(source=name)
        (self.kb / "docs").mkdir()
        (self.kb / "docs" / "a.md").write_bytes(b"# a\n\n\xff\xfe b\n")
        self.holds(self.said(update), "--source", name)

    def test_a_file_that_moved(self) -> None:
        old, new = "node:fn.s/a'; touch PWNED; '.py::f", "fn.s/b'; touch PWNED; '.py::f"
        rows = Rows.empty()
        node = a_node(old[5:], type="function", origin="extract")
        rows.upsert("node", node)
        rows, gone = Deletions([]).delete(rows, [old], "2026-01-01T00:00:00Z", "x")
        rows.upsert("node", {**node, "id": new})
        with mock.patch("gungye_wiki.application.drawn_again_uc._texts", return_value={"same"}):
            said, = drawn_again(mock.Mock(rows=rows, deletions=gone), lambda _: frozenset())
        self.holds(said, "restore.py", old)
        self.holds(said, "delete.py", f"node:{new}")
        self.holds(said, "--resolve-path", "s:a'; touch PWNED; '.py=b'; touch PWNED; '.py")

    @unittest.skipIf(os.name == "nt", "a path there has backslashes, and this is for a POSIX shell")
    def test_the_schedules(self) -> None:
        strange = self.tmp / "a b $(touch PWNED) h"
        made = json.loads(self.ok(sync, "schedule", "--kb", str(strange)))
        self.assertIn(str(strange), shlex.split(made["herdr_core"]))
        self.assertIn(str(strange), shlex.split(made["cron"]))
        self.assertIn("$$(touch PWNED) h'", made["linux_systemd_user_exec"])
        self.assertEqual(plistlib.loads(made["macos_launchd_text"].encode())["ProgramArguments"][5], str(strange))
        for name in ("a\nb", "a'b", 'a"b', "a\\b", "a%b"):
            self.assertIn("rename the folder", self.refused(sync, "schedule", "--kb", str(self.tmp / name)))

    @unittest.skipIf(os.name == "nt", "a path there has backslashes, and this is for a POSIX shell")
    def test_a_schedule_can_be_pasted(self) -> None:
        kb = str(self.tmp / "kb")
        for minutes, fields, near in (
            (1, "* * * * *", 1), (5, "*/5 * * * *", 5), (45, "*/30 * * * *", 30), (50, "0 * * * *", 60), (60, "0 * * * *", 60), (90, "0 * * * *", 60),
            (120, "0 */2 * * *", 120), (1440, "0 0 * * *", 1440), (10_000, "0 0 * * *", 1440),
        ):
            with self.subTest(minutes=minutes):
                said = self.ok(sync, "schedule", "--kb", kb, "--every-minutes", str(minutes))
                self.assertNotIn("\\", said)  # what JSON writes in another way cannot be copied
                made = json.loads(said)
                self.assertTrue(made["cron"].startswith(f"{fields} cd "), made["cron"])
                self.assertEqual(f"every {near} minutes" in made.get("cron_note", ""), near != minutes)
                job = plistlib.loads(made["macos_launchd_text"].encode())
                self.assertEqual((job["StartInterval"], job["WorkingDirectory"]), (minutes * 60, str(ROOT)))
                self.assertIn(job["Label"], made["macos_launchd_file"])
                self.assertIn(made["macos_launchd_file"], made["macos_launchd_start"])
                systemd = shlex.split(made["linux_systemd_user_exec"].removeprefix("ExecStart="))
                self.assertEqual(systemd[1:4], ["run", "--directory", str(ROOT)])
                for program in (job["ProgramArguments"][0], shlex.split(made["cron"].split(" && ")[1])[0], systemd[0]):
                    self.assertTrue(program == "uv" or Path(program).is_file(), program)
        for minutes in ("0", "-5"):
            self.assertIn("1 or more", self.refused(sync, "schedule", "--kb", kb, "--every-minutes", minutes))

    def test_the_schedules_of_a_windows_path(self) -> None:
        with mock.patch.object(shell_words, "on_windows", True):
            made = json.loads(self.ok(sync, "schedule", "--kb", "C:\\team wiki\\kb"))
            given = made["herdr_core"].partition("--kb ")[2].partition(" --interval")[0]
            self.assertIn(given[0] + given[-1], ('""', "''"))  # elsewhere it is a name in the folder of the test, so it begins with a /
            self.assertTrue(given[1:-1].endswith("C:\\team wiki\\kb"), given)
            self.assertIn("rename the folder", self.refused(sync, "schedule", "--kb", "C:\\a'b\\kb"))

    def test_the_next_page_in_json(self) -> None:
        for value, there in (("rule.x", True), ("rule.x y", True), (BAD, False), ('rule.x"', False), ("rule.x\\y", False)):
            with self.subTest(value=value):
                packet = AnswerPacket("", "kb", "", "", "", (), (), (), about=(f"{NEXT_PAGE} --after {quoted(value)}", "x"), filter=({"next": value},)).to_dict()
                self.assertEqual(["--after" in line for line in packet["about"]], [there, False])
                self.assertEqual(packet["filter"][0]["next"], value)
        self.forge(*(self.rule(i) for i in ("rule.a", BAD, "rule.z")))
        self.ok(build, "--kb", str(self.kb))
        out = self.said(answer, "--created-since", "7d", "--limit", "2", "--format", "json")
        self.assertIn(f"{NEXT_PAGE} filter", out)
        self.assertNotIn("--after", out)

    def test_a_line_break_in_an_id_is_named_in_one_line(self) -> None:
        self.forge(self.rule("rule.PLACE"))
        self.put("node", self.text("node").replace("rule.PLACE", "rule.x\ntouch PWNED"))
        for command, args in ((check, ()), (query, ("rule",)), (answer, ("rule",)), (build, ())):
            code, out = run(command, *args, "--kb", str(self.kb))
            self.assertEqual((code, out.count("\n")), (1, 1), out)
            self.assertIn("node.sql:1: line is not canonical", out)


if __name__ == "__main__":
    unittest.main()
