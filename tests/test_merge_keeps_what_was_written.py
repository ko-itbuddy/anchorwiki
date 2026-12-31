"""What a person or a command writes while a merge is open is in neither branch: `migrate.py --merge` names it and leaves the files."""

from __future__ import annotations

import unittest
from collections.abc import Callable

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.domain.table_files import path_of
from scripts import delete
from tests.living_codec import said_by_files
from tests.test_merge_row_by_row import NEW, F, G, H, Tables, TwoClones, edge, function, plus, proof, review, run, summary, without

CALL = f"edge:{H[5:]}|calls|{G[5:]}"
FIRST = f"edge:{F[5:]}|calls|{G[5:]}"


def no_edges(tables: Tables) -> None:
    tables["edge"] = []


def cites(key: str, path: str) -> Callable[[Tables], None]:
    return lambda tables: tables.update(evidence=[proof(key, path) if row["row_key"] == key else row for row in tables["evidence"]])


# What is written -> the words that name it.
WRITES: dict[str, tuple[Callable[[Tables], None], tuple[str, ...]]] = {
    "a new row": (lambda t: [change(t) for change in (plus("node", function(NEW, "mine")), plus("evidence", proof(NEW, "c.py")))][0], (f"{NEW} (new)",)),
    "a changed row": (summary(H, "mine"), (f"{H} (changed)",)),
    "the older text again": (summary(F, "said before"), (f"{F} (changed)",)),
    "a row taken away": (without(H), (f"{H} (gone)",)),
    "a relation": (plus("edge", edge(H, G)), (f"{CALL} (new)",)),
    "no relation": (no_edges, (f"{FIRST} (gone)",)),
    "evidence": (plus("evidence", {**proof(H, "c.py"), "seq": 2}), (f"evidence 2 of {H} (new)",)),
    "another place cited": (cites(H, "c.py"), (f"evidence 1 of {H} (changed)",)),
    "a review": (plus("review", review(H, "mine")), (f"review 1 of {H} (new)",)),
    "words": (lambda t: [t[table].extend(rows) for table, rows in {
        "concept": [{"key": "pay", "phrase": "pay", "confidence": "heuristic"}],
        "term": [{"term": "money", "concept": "pay", "origin": "agent", "evidence": "", "confidence": "heuristic"}]}.items()][0], ("concept:pay (new)", "term:money|pay (new)")),
}


class Written(TwoClones):
    """Git stops at a file beside the wiki, so the files of the wiki can be read and written at once."""

    def beside(self) -> None:
        for kb in (self.one, self.two):
            (kb.parent / "note.txt").write_text(f"{kb.parent.name}\n", encoding="utf-8")

    def stage(self) -> None:
        self.assertEqual(self.git(self.two, "add", "-A", "dumps")[0], 0)

    def put_back(self, files: dict[str, bytes]) -> None:
        for name in self.files().keys() - files.keys():
            (self.two / "dumps" / path_of(name)).unlink()
        for name, data in files.items():
            (self.two / "dumps" / path_of(name)).write_bytes(data)
        self.stage()

    def assertNamed(self, *words: str, take: tuple[str, ...] = ()) -> None:  # noqa: N802 - as those of unittest
        """Neither the preview nor `--apply` promises or writes anything."""
        before = self.files()
        for more in ((), ("--apply",)):
            code, out = self.merge(*take, *more)
            self.assertEqual((code, self.files() == before), (1, True), out)
            for word in (*words, "nothing was written"):
                self.assertIn(word, out)

    def test_every_kind_of_write_in_files_that_git_joined(self) -> None:
        self.beside()
        self.stopped([summary(F, "of one")], [plus("edge", edge(G, H))])
        files = self.files()
        for what, (write, words) in WRITES.items():
            with self.subTest(what):
                self.store(self.two, write)
                self.assertNamed(*words)
                self.stage()
                self.assertNamed(*words)
            self.put_back(files)
        self.assertEqual(self.merge("--apply")[0], 0)  # and what git left is joined

    def test_every_kind_of_write_after_the_rows_were_joined(self) -> None:
        self.stopped([summary(F, "of one"), summary(G, "of one")], [summary(F, "of two")])
        take = ("--take", f"{F}=ours")
        self.joined(*take)
        files = self.files()
        for what, (write, words) in WRITES.items():
            with self.subTest(what):
                self.store(self.two, write)
                self.stage()
                self.assertNamed(*words, take=take)
            self.put_back(files)
        self.assertIn("already", self.merge(*take, "--apply")[1])

    def test_a_deletion_by_command(self) -> None:
        self.beside()
        self.stopped([summary(F, "of one")], [plus("edge", edge(G, H))])
        self.assertEqual(run(delete, H, "--reason", "wrong", "--apply", "--kb", str(self.two))[0], 0)
        self.stage()
        self.assertNamed(f"{H} (gone)")

    def test_a_conflict_that_a_hand_resolved(self) -> None:
        """With a text of its own, or with a line beside it that git had joined."""
        self.stopped([summary(F, "of one"), summary(G, "of one")], [summary(F, "of two")])
        path = self.two / "dumps" / path_of("node")
        stopped = path.read_text(encoding="utf-8")
        self.assertIn("<<<<<<<", stopped)
        plain = [line for line in stopped.splitlines() if line.startswith("INSERT")]
        ours = [line for line in plain if "of one" not in line]
        for lines, words in (([line.replace("of two", "of a hand") for line in ours], (F,)), (ours, (G,))):
            path.write_text("".join(f"{line}\n" for line in dict.fromkeys(lines)), encoding="utf-8", newline="\n")
            self.stage()
            self.assertNamed("node.sql", *words, take=("--take", f"{F}=ours"))

    def test_a_conflict_that_is_half_resolved(self) -> None:
        self.stopped([summary(F, "of one")], [summary(F, "of two")])
        path = self.two / "dumps" / path_of("node")
        path.write_text(path.read_text(encoding="utf-8").replace("of two", "of a hand"), encoding="utf-8", newline="\n")
        self.assertNamed("node.sql", F, take=("--take", f"{F}=ours"))

    def test_the_older_lines_between_the_marks_are_no_write(self) -> None:
        self.git(self.two, "config", "merge.conflictStyle", "diff3")
        self.stopped([summary(F, "of one")], [summary(F, "of two")])
        self.assertIn("|||||||", (self.two / "dumps" / path_of("node")).read_text(encoding="utf-8"))
        self.assertEqual(self.summaries(self.joined("--take", f"{F}=theirs"))[F], "of one")

    def test_only_the_marks_of_git_are_gone(self) -> None:
        """Both lines are there still, so nothing is lost."""
        self.stopped([summary(F, "of one")], [summary(F, "of two")])
        path = self.two / "dumps" / path_of("node")
        path.write_text("".join(f"{line}\n" for line in path.read_text(encoding="utf-8").splitlines() if line.startswith("INSERT")), encoding="utf-8", newline="\n")
        self.stage()
        self.assertEqual(self.summaries(self.joined("--take", f"{F}=ours"))[F], "of two")

    def test_what_git_left_is_not_known(self) -> None:
        """Another program than git stopped the merge, or git wrote over its own note of it."""
        self.beside()
        self.stopped([summary(F, "of one")], [plus("edge", edge(G, H))])
        note = self.two.parent / ".git" / "AUTO_MERGE"
        said = note.read_text(encoding="ascii")
        self.store(self.two, plus("node", function(NEW, "mine")), plus("evidence", proof(NEW, "c.py")))
        self.stage()
        tree = self.git(self.two, "write-tree")[1].strip()
        for text in (None, "0" * 40, "no name", tree):
            with self.subTest(text):
                note.unlink(missing_ok=True)
                if text is not None:
                    note.write_text(f"{text}\n", encoding="ascii")
                self.assertNamed(f"{NEW} (new)", "no such note of this merge")
        note.write_text(said, encoding="ascii")
        self.assertNamed(f"{NEW} (new)", "changed since git merged it")

    def test_the_message_says_how_to_keep_it(self) -> None:
        self.beside()
        self.stopped([summary(F, "of one")], [plus("edge", edge(G, H))])
        self.store(self.two, summary(H, "mine"))
        self.assertNamed(f"git -C {quoted(str(self.two))} add -A dumps", "commit --no-edit")
        self.stage()
        (self.two.parent / "note.txt").write_text("both\n", encoding="utf-8")
        self.commit(self.two)
        self.assertEqual(self.summaries(said_by_files(str(self.two / "dumps"))), {F: "of one", G: "said before", H: "mine"})


class WrittenInParts(Written):
    form = "sqldump-5"


if __name__ == "__main__":
    unittest.main()
