"""Two clones of one knowledge base are joined with git, and `migrate.py --merge` finishes what git stops."""

from __future__ import annotations

import io
import shutil
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.codec import journal
from gungye_wiki.adapters.codec.on_disk import files_in
from gungye_wiki.adapters.codec.sqldump import parse_line
from gungye_wiki.adapters.store.dump_lines import file_of
from gungye_wiki.domain.model import DumpState, Rows
from gungye_wiki.domain.row_time import with_merge_attributes
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.domain.table_files import digits_of, path_of
from gungye_wiki.domain.table_parts import divided
from scripts import _merge, delete, migrate, restore
from tests.living_codec import WikiCodec, read_rows, said_by_files, write_rows

F, G, H, NEW = (f"node:function.shop/a.py#{name}" for name in ("f", "g", "h", "new"))
Tables = dict[str, list[dict]]


def run(script, *args: str) -> tuple[int, str]:
    said = io.StringIO()
    with redirect_stdout(said), redirect_stderr(said):
        code = script.main(list(args))
    return code, said.getvalue()


def function(key: str, text: str) -> dict:
    return {"id": key[5:], "type": "function", "label": key[-1], "summary": text, "attrs_json": '{"path":"a.py","symbol":"%s","language":"python"}' % key[-1],
            "origin": "extract", "confidence": "heuristic"}


def proof(key: str, path: str) -> dict:
    return {"row_key": key, "seq": 1, "kind": "code", "source": "shop", "locator_json": '{"path":"%s"}' % path, "anchor_json": "{}"}


def review(key: str, reason: str) -> dict:
    return {"row_key": key, "round": 1, "verdict": "unresolved", "row_sha256": "0" * 64, "reason": reason, "reviewer_checklist_version": "t",
            "reviewed_at": "2026-12-01T00:00:00+00:00"}


def summary(key: str, text: str) -> Callable[[Tables], None]:
    def change(tables: Tables) -> None:
        for row in tables["node"]:
            if f"node:{row['id']}" == key:
                row["summary"] = text
    return change


def without(key: str) -> Callable[[Tables], None]:
    """As a tool leaves it that no longer finds the function: no line tells of a deletion."""
    def change(tables: Tables) -> None:
        tables["node"] = [row for row in tables["node"] if f"node:{row['id']}" != key]
        for table in ("evidence", "review"):
            tables[table] = [row for row in tables[table] if row["row_key"] != key]
        tables["edge"] = [row for row in tables["edge"] if key[5:] not in (row["src"], row["dst"])]
    return change


def plus(table: str, *rows: dict) -> Callable[[Tables], None]:
    return lambda tables: tables[table].extend(rows)


def edge(src: str, dst: str) -> dict:
    return {"src": src[5:], "rel": "calls", "dst": dst[5:], "origin": "extract", "confidence": "heuristic"}


class TwoClones(unittest.TestCase):
    form = "sqldump-4"
    template: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.template = Path(tempfile.mkdtemp()).resolve()
        cls.addClassCleanup(shutil.rmtree, cls.template, True)
        kb = cls.template / "one" / "kb"
        (kb / "dumps").mkdir(parents=True)
        for place, text in ((kb / "kb.toml", f'pack = "packs/code-repo"\ncodec = "{cls.form}"\n'), (kb / ".gitignore", ".state/\nkb.db\nkb.db-*\n"),
                            (kb / "dumps" / ".gitattributes", with_merge_attributes("", cls.form))):
            place.write_text(text, encoding="utf-8", newline="\n")
        shop = {"name": "shop", "kind": "code", "location": "https://example.com/shop", "main_branch": "main", "settings_json": "{}"}
        cls.store(kb, plus("source", shop), plus("node", *(function(key, "said before") for key in (F, G, H))),
                  plus("evidence", *(proof(key, "a.py") for key in (F, G, H))), plus("review", review(F, "of before")), plus("edge", edge(F, G)))
        cls.git(kb.parent, "init", "-q", "-b", "main")
        cls.commit(kb.parent)
        cls.git(cls.template, "clone", "-q", str(kb.parent), str(cls.template / "two"))
        cls.git(cls.template / "two", "remote", "remove", "origin")  # a folder of this computer is asked about, a server is not

    def setUp(self) -> None:
        home = Path(tempfile.mkdtemp()).resolve()
        self.addCleanup(shutil.rmtree, home, True)
        for name in ("one", "two"):
            shutil.copytree(self.template / name, home / name)
        self.one, self.two = home / "one" / "kb", home / "two" / "kb"
        self.enterContext(mock.patch.object(journal.os, "fsync"))  # no test here cuts the power

    @staticmethod
    def git(folder: Path, *words: str) -> tuple[int, str]:
        done = subprocess.run(
            ["git", "-c", "user.name=n", "-c", "user.email=n@example.com", "-c", "commit.gpgsign=false", *words],
            cwd=folder, capture_output=True, text=True, encoding="utf-8")
        return done.returncode, done.stdout + done.stderr

    @classmethod
    def commit(cls, folder: Path) -> None:
        cls.git(folder, "add", "-A")
        assert cls.git(folder, "commit", "-qm", "change")[0] == 0

    @staticmethod
    def store(kb: Path, *changes: Callable[[Tables], None]) -> None:
        codec, dumps = WikiCodec(), str(kb / "dumps")
        tables = read_rows(codec, dumps).to_dict()
        for change in changes:
            change(tables)
        assert not write_rows(codec, dumps, Rows(tables))

    def stopped(self, one: list[Callable[[Tables], None]], two: list[Callable[[Tables], None]]) -> None:
        """Each clone changes its rows; then the second one takes in the first, and git stops."""
        self.store(self.one, *one)
        self.store(self.two, *two)
        self.meet()

    def meet(self) -> None:
        self.commit(self.one)
        self.commit(self.two)
        self.git(self.two, "fetch", "-q", str(self.one.parent), "main")
        code, out = self.git(self.two, "merge", "FETCH_HEAD")
        self.assertNotEqual(code, 0, out)

    def merge(self, *args: str) -> tuple[int, str]:
        with mock.patch.object(_merge, "_checked", return_value=0) as checked:
            code, out = run(migrate, "--merge", *args, "--kb", str(self.two))
        self.assertEqual(checked.called, "ok migrate --merge" in out, out)
        return code, out

    def files(self) -> dict[str, bytes]:
        return {name: path.read_bytes() for name, path in files_in(self.two / "dumps").items()}

    def joined(self, *args: str) -> DumpState:
        """The files hold what one write would have left."""
        code, out = self.merge(*args, "--apply")
        self.assertEqual(code, 0, out)
        state = said_by_files(str(self.two / "dumps"))
        self.assertEqual((state.format_errors, len(set(state.uids.values()))), ([], len(state.uids)))
        return state

    def assertOpen(self, *words: str, take: tuple[str, ...] = ()) -> None:  # noqa: N802 - as those of unittest
        """`--apply` writes nothing either."""
        before = self.files()
        code, out = self.merge(*take, "--apply")
        self.assertEqual((code, self.files() == before), (5, True), out)
        for word in (*words, "nothing written"):
            self.assertIn(word, out)

    def summaries(self, state: DumpState) -> dict[str, str]:
        return {f"node:{row['id']}": row["summary"] for row in state.rows.table("node")}


class RowByRow(TwoClones):
    def test_what_one_side_changed_added_or_deleted_is_taken(self) -> None:
        both = summary(H, "alike")
        self.stopped([summary(F, "of one"), both, plus("node", function(NEW + "1", "")), plus("evidence", proof(NEW + "1", "b.py"))],
                     [summary(G, "of two"), both, plus("node", function(NEW + "2", "")), plus("evidence", proof(NEW + "2", "c.py"))])
        state = self.joined()
        self.assertEqual(self.summaries(state), {F: "of one", G: "of two", H: "alike", NEW + "1": "", NEW + "2": ""})
        self.assertEqual({(row["row_key"], row["seq"]) for row in state.rows.table("evidence")}, {(key, 1) for key in self.summaries(state)})
        base = said_by_files(str(self.template / "one" / "kb" / "dumps"))
        self.assertEqual({key: state.uids[key] for key in base.uids}, base.uids)

    def test_the_preview_writes_nothing_and_a_second_run_finds_nothing_to_do(self) -> None:
        self.stopped([summary(F, "of one")], [summary(G, "of two")])
        before = self.files()
        code, out = self.merge()
        self.assertEqual((code, self.files() == before), (0, True), out)
        self.assertIn("preview migrate --merge: nothing is open and nothing was written", out)

    def test_a_second_run_finds_nothing_to_do(self) -> None:
        self.stopped([summary(F, "of one")], [summary(G, "of two")])
        self.joined()
        self.assertIn("already", self.merge("--apply")[1])

    def test_a_row_that_one_side_deleted_and_the_other_left_alone_stays_deleted(self) -> None:
        self.stopped([without(F), summary(G, "of one")], [summary(H, "of two")])
        state = self.joined()
        self.assertEqual(self.summaries(state), {G: "of one", H: "of two"})
        self.assertEqual((state.rows.table("edge"), state.rows.table("review")), ([], []))

    def test_what_both_changed_differently_is_open_until_a_side_is_taken(self) -> None:
        self.stopped([summary(F, "of one"), summary(G, "g")], [summary(F, "of two")])
        self.assertOpen(f"open: {F}", "ours:   summary: of two", "theirs: summary: of one", f"--take {quoted(f'{F}=ours')}", f"--take {quoted(f'{F}=theirs')}")

    def test_an_answer_is_for_an_open_row_and_names_a_side(self) -> None:
        self.stopped([summary(F, "of one"), summary(G, "g")], [summary(F, "of two")])
        for take, why in ((f"{G}=ours", "names what is not open"), (f"{F}=mine", "--take wants")):
            code, out = self.merge("--take", take)
            self.assertEqual((code, why in out), (1, True), out)
        self.assertEqual(self.summaries(self.joined("--take", f"{F}=theirs")), {F: "of one", G: "g", H: "said before"})

    def test_deleted_here_and_changed_there(self) -> None:
        self.stopped([without(F)], [summary(F, "of two"), plus("evidence", {**proof(F, "b.py"), "seq": 2})])
        self.assertOpen(f"open: {F}", "summary: of two", "does not have it", "evidence 2, which hangs on it")
        self.assertEqual(sorted(self.summaries(self.joined("--take", f"{F}=theirs"))), [G, H])

    def test_changed_there_and_the_changed_row_holds(self) -> None:
        self.stopped([without(F)], [summary(F, "of two"), plus("evidence", {**proof(F, "b.py"), "seq": 2})])
        state = self.joined("--take", f"{F}=ours")
        self.assertEqual(self.summaries(state)[F], "of two")
        self.assertEqual([(row["row_key"], row["seq"]) for row in state.rows.table("evidence") if row["row_key"] == F], [(F, 1), (F, 2)])
        self.assertEqual((len(state.rows.table("edge")), len(state.rows.table("review"))), (1, 1))

    def test_a_new_relation_to_a_row_that_the_other_side_deleted(self) -> None:
        self.stopped([without(G), summary(F, "x")], [plus("edge", edge(H, G)), plus("evidence", proof(f"edge:{H[5:]}|calls|{G[5:]}", "c.py")), summary(H, "y")])
        self.assertOpen(f"open: {G}", f"edge:{H[5:]}|calls|{G[5:]}, which names it")
        state = self.joined("--take", f"{G}=theirs")
        self.assertEqual((sorted(self.summaries(state)), state.rows.table("edge")), ([F, H], []))

    def test_evidence_and_reviews_that_both_sides_added(self) -> None:
        self.stopped([plus("evidence", {**proof(F, "b.py"), "seq": 2}), plus("review", {**review(F, "of one"), "round": 2})],
                     [plus("evidence", {**proof(F, "c.py"), "seq": 2}), plus("review", {**review(F, "of two"), "round": 2})])
        state = self.joined()
        self.assertEqual([(row["seq"], row["locator_json"]) for row in state.rows.table("evidence") if row["row_key"] == F][0], (1, '{"path":"a.py"}'))
        self.assertEqual({row["locator_json"] for row in state.rows.table("evidence") if row["row_key"] == F}, {f'{{"path":"{x}.py"}}' for x in "abc"})
        self.assertEqual([row["seq"] for row in state.rows.table("evidence") if row["row_key"] == F], [1, 2, 3])
        self.assertEqual({(row["round"], row["reason"]) for row in state.rows.table("review")} & {(1, "of before")}, {(1, "of before")})
        self.assertEqual({row["reason"] for row in state.rows.table("review")}, {"of before", "of one", "of two"})

    def test_one_piece_of_evidence_that_both_changed(self) -> None:
        def cites(path: str) -> Callable[[Tables], None]:
            return lambda tables: tables.update(evidence=[proof(F, path) if row["row_key"] == F else row for row in tables["evidence"]])

        self.stopped([cites("b.py")], [cites("c.py")])
        self.assertOpen(f"open: {F}", "evidence 1", '{"path":"b.py"}', '{"path":"c.py"}')
        state = self.joined("--take", f"{F}=ours")
        self.assertEqual([row["locator_json"] for row in state.rows.table("evidence") if row["row_key"] == F], ['{"path":"c.py"}'])

    def test_the_evidence_goes_with_the_text(self) -> None:
        """What goes is shown in the question and told before it is written."""
        self.stopped([summary(F, "of one"), plus("evidence", {**proof(F, "b.py"), "seq": 2})], [summary(F, "of two"), plus("evidence", {**proof(F, "c.py"), "seq": 2})])
        self.assertOpen(f"open: {F}", '{"path":"b.py"}', '{"path":"c.py"}', "A row is taken whole")
        self.assertIn(f"evidence 2 of {F}, which ours wrote", self.merge("--take", f"{F}=theirs")[1])
        state = self.joined("--take", f"{F}=theirs")
        self.assertEqual([row["locator_json"] for row in state.rows.table("evidence") if row["row_key"] == F], ['{"path":"a.py"}', '{"path":"b.py"}'])

    def test_a_deletion_by_command_can_be_taken_back_later(self) -> None:
        self.assertEqual(run(delete, F, "--reason", "gone", "--apply", "--kb", str(self.one))[0], 0)
        self.store(self.two, summary(F, "of two"))
        self.meet()
        self.assertOpen(f"open: {F}")
        state = self.joined("--take", f"{F}=theirs")
        self.assertEqual((sorted(self.summaries(state)), state.deletions.keys()), ([G, H], {F}))
        self.assertEqual(run(restore, F, "--apply", "--kb", str(self.two))[0], 0)
        self.assertEqual(self.summaries(said_by_files(str(self.two / "dumps")))[F], "of two")

    def test_a_new_relation_to_a_row_that_a_command_deleted(self) -> None:
        call = f"edge:{H[5:]}|calls|{G[5:]}"
        self.assertEqual(run(delete, G, "--reason", "gone", "--apply", "--kb", str(self.one))[0], 0)
        self.store(self.one, summary(F, "of one"))
        self.store(self.two, plus("edge", edge(H, G)), plus("evidence", proof(call, "c.py")), summary(F, "of two"))
        self.meet()
        self.assertOpen(f"open: {F}", f"open: {G}", f"{call}, which names it")
        answers, dumps, kept = ("--take", f"{F}=ours", "--take"), self.two / "dumps", self.two.parent / "kept"
        shutil.copytree(dumps, kept)
        self.assertIn(f"{call}, which ours wrote: it stays with the deletion of {G}", self.merge(*answers, f"{G}=theirs")[1])
        state = self.joined(*answers, f"{G}=theirs")
        self.assertEqual((sorted(self.summaries(state)), state.rows.table("edge")), ([F, H], []))
        self.assertEqual(run(restore, G, "--apply", "--kb", str(self.two))[0], 0)
        self.assertIn(edge(H, G), said_by_files(str(self.two / "dumps")).rows.table("edge"))
        shutil.rmtree(dumps)
        shutil.copytree(kept, dumps)
        self.assertEqual(len(self.joined(*answers, f"{G}=ours").rows.table("edge")), 2)

    def test_a_deletion_by_command_that_does_not_hold(self) -> None:
        self.assertEqual(run(delete, F, "--reason", "gone", "--apply", "--kb", str(self.one))[0], 0)
        self.store(self.two, summary(F, "of two"))
        self.meet()
        state = self.joined("--take", f"{F}=ours")
        self.assertEqual((self.summaries(state)[F], state.deletions.keys(), len(state.rows.table("edge"))), ("of two", frozenset(), 1))

    def test_a_stop_in_between_leaves_the_files(self) -> None:
        self.stopped([summary(F, "of one")], [summary(G, "of two")])
        before = self.files()
        write = journal._fsync_write

        def stopped(path: Path, data: bytes) -> None:
            if path.name == "COMMIT.tmp" and self.two in path.parents:
                raise KeyboardInterrupt
            write(path, data)

        with mock.patch.object(journal, "_fsync_write", stopped), self.assertRaises(KeyboardInterrupt):
            self.merge("--apply")
        self.assertEqual(self.files(), before)
        self.assertEqual(self.summaries(self.joined())[F], "of one")

    def test_what_was_changed_beside_the_merge_is_not_written_over(self) -> None:
        self.stopped([summary(F, "of one")], [summary(G, "of two")])
        path = self.two / "dumps" / "edge.sql"
        path.write_bytes(b"")
        code, out = self.merge("--apply")
        self.assertEqual((code, path.read_bytes()), (1, b""), out)
        self.assertIn("edge.sql changed since git merged it", out)

    def test_without_a_stopped_merge(self) -> None:
        code, out = self.merge()
        self.assertEqual(code, 1, out)
        self.assertIn("git has stopped no merge", out)

    def test_two_formats_are_not_joined(self) -> None:
        settings = self.one / "kb.toml"
        self.store(self.one, summary(F, "of one"))
        self.store(self.two, summary(F, "of two"))
        settings.write_text(settings.read_text(encoding="utf-8").replace(self.form, "sqldump-5" if self.form == "sqldump-4" else "sqldump-4"), encoding="utf-8")
        TwoClones.meet(self)
        code, out = self.merge("--apply")
        self.assertEqual(code, 1, out)
        self.assertIn(f"ours has the format {self.form} and kb.toml names", out)

    def test_settings_in_conflict_come_first(self) -> None:
        settings = self.two / "kb.toml"
        settings.write_text(f"<<<<<<< HEAD\n{settings.read_text(encoding='utf-8')}=======\n>>>>>>> one\n", encoding="utf-8")
        code, out = self.merge()
        self.assertEqual((code, "kb.toml itself is in conflict" in out), (1, True), out)

    def test_the_checks_run_and_the_merge_can_be_committed(self) -> None:
        self.stopped([summary(F, "of one")], [summary(G, "of two")])
        out = run(migrate, "--merge", "--apply", "--kb", str(self.two))[1]
        self.assertIn("C1_pack_valid", out)
        self.assertIn(f"git -C {quoted(str(self.two))} add -A dumps", out)
        self.commit(self.two)
        self.assertEqual(self.git(self.two, "status", "--porcelain")[1], "")


class InParts(RowByRow):
    """The same with the format whose large tables lie in parts, and one side has divided its table."""

    form = "sqldump-5"

    def meet(self) -> None:
        for table in ("node", "evidence"):
            whole = self.one / "dumps" / path_of(table)
            lines = [(parse_line(line, table), line) for line in whole.read_text(encoding="utf-8").splitlines()]
            whole.unlink()
            for name, some in divided(table, lines, 1).items():
                part = self.one / "dumps" / path_of(name)
                part.parent.mkdir(exist_ok=True)
                part.write_bytes(file_of(some))
        super().meet()

    def joined(self, *args: str) -> DumpState:
        state = super().joined(*args)
        self.assertEqual({digits_of(name) for name in self.files() if name.startswith("node")}, {0})  # so small a table is one file
        return state

    def test_the_message_names_the_command(self) -> None:
        self.stopped([summary(F, "of one")], [summary(G, "of two")])
        self.assertLessEqual({"node", "node/0"}, self.files().keys())
        code, out = run(migrate, "--ids", "--kb", str(self.two))
        self.assertEqual(code, 1)
        self.assertIn("scripts/migrate.py --merge --kb", out)


if __name__ == "__main__":
    unittest.main()
