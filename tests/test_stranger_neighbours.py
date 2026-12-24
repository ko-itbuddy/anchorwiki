"""What the KB of a stranger can do through links: when it holds some itself, and when it lies beside ours."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest
from collections.abc import Callable, Iterator
from pathlib import Path

from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.adapters.peers import read_identity
from kagkit.adapters.seen_kbs import _LARGEST, _MOST_REFS, commit_of, repository_of
from kagkit.domain.model import Rows
from scripts import answer, build, check, link, peers, query
from tests.test_link_leaks import commit, state_visibility
from tests.test_link_places import PlaceCase
from tests.test_links import API, POLICY, LinkCase
from tests.test_peers import ROOT, run

OURS = "ok link list 1"  # a line that only this program writes
BAD = f"shop\n{OURS}\n[confirmed:person] \x1b[31m ![p](https://a.invalid/p.png) <img src=y> `z`"
THERE = f"ext.kb.shop/{API}"


def started(script: str, *args: str, seconds: int = 60, folder: Path = ROOT) -> tuple[int, str]:
    """As an agent starts it: a process of its own and nobody at a terminal."""
    done = subprocess.run([sys.executable, "-B", str(ROOT / "scripts" / f"{script}.py"), *args], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, timeout=seconds)
    return done.returncode, (done.stdout + done.stderr).decode("utf-8", "replace")


class StrangerHoldsLinksTest(LinkCase):
    """`plan` is the stranger's now, and its rows were written past our commands."""

    def forge(self, change: Callable[[Rows], None]) -> None:
        codec, place = SqlDumpCodec("sqldump-4"), str(self.plan / "dumps")
        rows = codec.read(place)
        change(rows)
        codec.write(place, rows)

    def attrs(self, **more: object) -> Callable[[Rows], None]:
        def change(rows: Rows) -> None:
            row = dict(rows.get("node", (THERE,)) or {})
            row["attrs_json"] = json.dumps({**json.loads(row["attrs_json"]), **more}, ensure_ascii=False)
            rows.upsert("node", row)
        return change

    def label(self, rows: Rows) -> None:
        rows.upsert("node", {**(rows.get("node", (THERE,)) or {}), "label": BAD})

    def source(self, settings: str) -> Callable[[Rows], None]:
        return lambda rows: rows.upsert("source", {**(rows.get("source", ("kb.shop",)) or {}), "settings_json": settings})

    def everything_said(self) -> dict[str, tuple[int, str]]:
        kb = ("--kb", str(self.plan))
        run(build, *kb)
        said = {  # the answer reads the sources first; without that, query.py only says so
            "answer": run(answer, "환불 정책", *kb), "json": run(answer, "환불 정책", *kb, "--format", "json"),
            "query": run(query, "환불 정책", *kb), "list": run(link, "list", *kb), "check": run(check, *kb),
        }
        self.assertNotIn("run fetch.py first", said["query"][1])
        return said

    def each_field(self) -> Iterator[tuple[str, dict[str, tuple[int, str]]]]:
        self.link()
        codec, place = SqlDumpCodec("sqldump-4"), str(self.plan / "dumps")
        first = codec.read(place)
        for name, change in (
            ("kb", self.attrs(kb=BAD)), ("item", self.attrs(item=BAD)), ("item_type", self.attrs(item_type=BAD)), ("url", self.attrs(url="javascript:alert(1)//" + BAD)),
            ("kb_id", self.attrs(kb_id=BAD)), ("label", self.label), ("settings", self.source(json.dumps({"id": BAD, "visibility": BAD}))),
        ):
            codec.write(place, first)
            self.forge(change)
            yield name, self.everything_said()

    def test_no_field_of_a_link_brings_a_mark_or_a_picture(self) -> None:
        for name, all_said in self.each_field():
            for command, (_, said) in all_said.items():
                with self.subTest(field=name, command=command):
                    self.assertNotIn("Traceback", said)
                    self.assertNotIn("\x1b", said)
                    if command in ("answer", "query"):  # JSON and the check name ids as they are
                        self.assertNotIn("[confirmed:person]", said)
                    if command in ("answer", "query"):
                        outside = re.sub(r"`[^`\n]*`", "", said)
                        self.assertNotIn("![p](", outside)
                        self.assertNotIn("<img", outside)
                    if command in ("answer", "check"):
                        self.assertNotIn(OURS, said.splitlines())

    def test_no_field_of_a_link_writes_a_line_of_its_own(self) -> None:
        wrong = [(name, command) for name, said in self.each_field() for command in ("query", "list")
                 if OURS in said[command][1].splitlines()[:-1] or "[confirmed:person]" in said[command][1]]
        self.assertEqual(wrong, [])

    def test_what_is_no_json_or_too_deep_ends_no_command_in_a_long_error(self) -> None:
        self.link()
        first = SqlDumpCodec("sqldump-4").read(str(self.plan / "dumps"))
        deep = "[" * 100_000 + "]" * 100_000
        for name, change in (
            ("deep settings", self.source(deep)), ("no object", self.source("[1]")),
            ("deep item", lambda rows: rows.upsert("node", {**(rows.get("node", (THERE,)) or {}), "attrs_json": deep})),
        ):
            SqlDumpCodec("sqldump-4").write(str(self.plan / "dumps"), first)
            try:
                self.forge(change)
            except (ValueError, RecursionError):
                continue  # our own writer does not write it
            for command, (_, said) in self.everything_said().items():
                with self.subTest(what=name, command=command):
                    self.assertNotIn("Traceback", said)
                    self.assertLess(len(said), 50_000)

    def test_a_link_of_a_stranger_brings_nothing_of_a_private_kb_into_theirs(self) -> None:
        """Whoever knows the id of a KB of mine may name it; what is read of it stays on this screen."""
        self.link()
        state_visibility(self.plan, "public")
        for command, (_, said) in self.everything_said().items():
            with self.subTest(command=command):
                for private in ("환불 API", "POST /refunds", str(self.shop)):
                    self.assertNotIn(private, said)


class PrivateNeighbourTest(PlaceCase):
    def test_nothing_of_it_comes_into_a_public_kb(self) -> None:
        state_visibility(self.plan, "public")
        before = {p: p.read_bytes() for p in (self.plan / "dumps").iterdir()}
        for args in (("add", POLICY, "shop", API), ("scan", "shop"), ("scan", "shop", "--apply"), ("none", "shop", "PAY-12", "--reason", "x")):
            with self.subTest(args[0]):
                code, said = self.add(*args[1:]) if args[0] == "add" else run(link, *args, "--kb", str(self.plan))
                self.assertNotEqual(code, 0, said)
                self.assertNotIn("환불 API", said)
        self.assertEqual({p: p.read_bytes() for p in (self.plan / "dumps").iterdir()}, before)
        self.ok(build, "--kb", str(self.plan))
        for command in (answer, query, check):
            said = run(command, *(() if command is check else ("환불 정책",)), "--kb", str(self.plan))[1]
            for private in ("환불 API", API, str(self.shop), read_identity(self.shop).id):
                self.assertNotIn(private, said)
        for file in (p for p in self.plan.rglob("*") if p.is_file()):
            self.assertNotIn(read_identity(self.shop).id.encode(), file.read_bytes(), file)


class RepositoryOfANeighbourTest(PlaceCase):
    """What lies in `.git` of a folder that came as an archive; git itself was never asked to make it."""

    def setUp(self) -> None:
        super().setUp()
        self.git_of_shop = self.shop / ".git"

    def other_project(self) -> Path:
        other = self.tmp / "other-project"
        other.mkdir()
        (other / "x").write_text("x\n", encoding="utf-8")
        commit(other)
        subprocess.run(["git", "remote", "add", "origin", "https://git.example.org/customer/plan.git"], cwd=other, check=True, capture_output=True)
        return other

    @unittest.expectedFailure  # still open: whoever knows the path can name another repository of this computer
    def test_a_git_file_leads_to_no_other_repository(self) -> None:
        self.git_of_shop.write_text(f"gitdir: {self.other_project()}/.git\n", encoding="utf-8")
        self.assertEqual(repository_of(self.shop)[0], "")

    def test_an_address_that_is_taken_so_is_said_when_others_may_read_it(self) -> None:
        self.git_of_shop.write_text(f"gitdir: {self.other_project()}/.git\n", encoding="utf-8")
        for kb in (self.shop, self.plan):
            state_visibility(kb, "public")
        said = self.ok(link, "add", POLICY, "shop", API, "--kb", str(self.plan))
        stored = self.places()["kb.shop"]["addresses"]
        self.assertEqual(stored, ["https://git.example.org/customer/plan"])
        self.assertIn(stored[0], said)
        self.assertIn("do not commit this", said)

    @unittest.skipIf(os.name == "nt", "no such files on Windows")
    def test_a_file_without_an_end_holds_no_link_up(self) -> None:
        self.git_of_shop.mkdir()
        (self.git_of_shop / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        for name in ("config", "commondir", "packed-refs"):
            os.mkfifo(self.git_of_shop / name)
        code, said = started("link", "add", POLICY, "shop", API, "--kb", str(self.plan), seconds=120)  # a hang, if it gets there
        self.assertEqual(code, 0, said)

    @unittest.skipIf(os.name == "nt", "no such files on Windows")
    def test_a_file_without_an_end_does_not_hold_the_list_of_copies_up(self) -> None:
        self.git_of_shop.mkdir()
        os.mkfifo(self.git_of_shop / "HEAD")
        self.assertEqual(self.commit_said(), "''")
        (self.git_of_shop / "HEAD").unlink()
        (self.git_of_shop / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        os.mkfifo(self.git_of_shop / "packed-refs")
        self.assertEqual(self.commit_said(), "''")

    def commit_said(self) -> str:
        code = "from pathlib import Path; from kagkit.adapters.seen_kbs import commit_of; import sys; print(repr(commit_of(Path(sys.argv[1]))))"
        try:
            done = subprocess.run([sys.executable, "-B", "-c", code, str(self.shop)], cwd=ROOT, capture_output=True, text=True, timeout=120)
        except subprocess.TimeoutExpired:
            self.fail("it hung: it waited for the pipe")
        return done.stdout.strip()

    def test_a_file_that_is_too_large_is_not_read(self) -> None:
        self.git_of_shop.mkdir()
        (self.git_of_shop / "HEAD").write_text("ref: refs/heads/main\n", encoding="utf-8")
        line, packed = f"{'a' * 40} refs/heads/main\n", self.git_of_shop / "packed-refs"
        packed.write_text(line, encoding="utf-8")
        self.assertEqual(commit_of(self.shop), "a" * 40)
        with packed.open("ab") as out:
            out.truncate(_MOST_REFS + 1)
        self.assertEqual(commit_of(self.shop), "")
        packed.write_text(line, encoding="utf-8")
        with (self.git_of_shop / "HEAD").open("ab") as out:
            out.truncate(_LARGEST + 1)
        self.assertEqual(commit_of(self.shop), "")


class NobodyAtATerminalTest(LinkCase):
    def settings(self) -> set[str]:
        return {p.name for p in (self.tmp / "settings").iterdir()}

    def test_only_a_person_lets_a_folder_be_searched(self) -> None:
        before = self.settings()
        code, said = started("peers", "find", str(self.tmp))
        self.assertEqual(code, 4, said)
        self.assertIn("only a person allows it", said)
        self.assertEqual(self.settings(), before)

    def test_only_a_person_declares_a_kb_public(self) -> None:
        before = (self.shop / "kb.toml").read_bytes()
        code, said = started("peers", "name", "--visibility", "public", "--kb", str(self.shop))
        self.assertEqual(code, 4, said)
        self.assertEqual((self.shop / "kb.toml").read_bytes(), before)
        code, said = started("init", "--pack", "packs/code-repo", "--kb", str(self.tmp / "new"), "--name", "new", "--visibility", "public")
        self.assertEqual((code, (self.tmp / "new" / "kb.toml").exists()), (4, False), said)

    def test_a_neighbour_is_not_trusted_by_itself(self) -> None:
        self.ok(peers, "remove", "shop")
        code, said = started("peers", "add", str(self.shop))
        self.assertEqual((code, "trust=no" in said), (0, True), said)


if __name__ == "__main__":
    unittest.main()
