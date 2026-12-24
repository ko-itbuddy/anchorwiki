"""`migrate.py --format` repairs by itself what has exactly one right answer, names each repair, and accounts for every line."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from test_move_format import _Wiki, content  # noqa: E402


class _Broken(_Wiki):
    """The wiki of the move test, with one file changed as a person or a tool may leave it."""

    def lines(self, table: str) -> list[bytes]:
        return (self.kb / "dumps" / f"{table}.sql").read_bytes().splitlines(keepends=True)

    def put(self, table: str, *lines: bytes) -> None:
        (self.kb / "dumps" / f"{table}.sql").write_bytes(b"".join(lines))

    def total(self) -> int:
        return sum(len(data.splitlines()) for data in self.files().values())

    def accounted(self, out: str, total: int, repaired: int) -> None:
        self.assertEqual(out.splitlines()[-1], f"all {total} lines accounted for: {total - repaired} moved, {repaired} repaired")

    def stays(self, *said: str) -> None:
        """The command stops, says this, and the files and kb.toml are as they were."""
        before, settings = self.files(), self.settings()
        code, out, err = self.move()
        self.assertNotEqual(code, 0, out)
        for part in said:
            self.assertIn(part, out + err)
        self.assertEqual((self.files(), self.settings()), (before, settings))


class RepairTest(_Broken):
    def test_line_ends_a_byte_order_mark_and_blank_lines(self) -> None:
        sound = content(self.files())
        first, second, *rest = self.lines("node")
        self.put("node", b"\xef\xbb\xbf" + first, b"\n", second.replace(b"\n", b"\r\n"), *rest, b"   \n")
        total = self.total()

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(content(self.files()), sound)
        for said in ("line 1: a byte order mark", "line 2: a blank line", "line 3: a line end of Windows", f"line {len(rest) + 4}: a blank line"):
            self.assertIn(f"\nrepaired dumps/node.sql {said}\n", out)
        self.assertNotIn(b"\r", (self.kb / "dumps" / "node.sql").read_bytes())
        self.accounted(out, total, 4)

    def test_lines_that_follow_each_other_are_named_together(self) -> None:
        self.put("node", *(line.replace(b"\n", b"\r\n") for line in self.lines("node")))
        self.put("row_time", *(line.replace(b"\n", b"\r\n") for line in self.lines("row_time")))
        nodes, times, total = len(self.lines("node")), len(self.lines("row_time")), self.total()

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.assertIn(f"\nrepaired dumps/node.sql lines 1-{nodes}: a line end of Windows\n", out)
        self.assertIn(f"\nrepaired dumps/row_time.sql lines 1-{times}: a line end of Windows\n", out)
        self.assertNotIn(b"\r", b"".join(self.files().values()))
        self.accounted(out, total, nodes + times)

    def test_the_same_line_twice_stands_once(self) -> None:
        sound = content(self.files())
        lines = self.lines("node")
        self.put("node", *lines, lines[0])
        total = self.total()

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(content(self.files()), sound)
        self.assertIn(f"\nrepaired dumps/node.sql line {len(lines) + 1}: the same line as line 1\n", out)
        self.accounted(out, total, 1)

    def test_two_equal_sides_of_a_git_conflict(self) -> None:
        sound = content(self.files())
        first, *rest = self.lines("node")
        self.put("node", b"<<<<<<< HEAD\n", first, b"=======\n", first, b">>>>>>> theirs\n", *rest)
        total = self.total()

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(content(self.files()), sound)
        self.accounted(out, total, 4)

    def test_two_sides_with_rows_of_their_own_both_stay(self) -> None:
        sound = content(self.files())
        first, second, *rest = self.lines("node")
        self.put("node", b"<<<<<<< HEAD\n", first, b"||||||| base\n", second, b"=======\n", second, b">>>>>>> theirs\n", *rest)
        total = self.total()

        code, out, err = self.move()

        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(content(self.files()), sound)
        self.assertIn("\nrepaired dumps/node.sql line 4: the common ancestor in a git conflict\n", out)
        self.accounted(out, total, 5)


class NotRepairedTest(_Broken):
    def test_a_row_that_one_side_of_a_conflict_does_not_have(self) -> None:
        first, *rest = self.lines("node")
        self.put("node", b"<<<<<<< HEAD\n", first, b"=======\n", b">>>>>>> theirs\n", *rest)
        self.stays("dumps/node.sql line 2", "one side of a git conflict does not have it")

    def test_two_sides_that_say_different_things_of_one_row(self) -> None:
        first, *rest = self.lines("node")
        other = first.replace(b"'owner'", b"'agent'").replace(b"'extract'", b"'agent'")
        self.assertNotEqual(other, first)
        self.put("node", b"<<<<<<< HEAD\n", first, b"=======\n", other, b">>>>>>> theirs\n", *rest)
        self.stays("it has the key of line 2 and says something else")

    def test_a_marker_without_its_end(self) -> None:
        self.put("node", b"<<<<<<< HEAD\n", *self.lines("node"))
        self.stays("dumps/node.sql line 1")


if __name__ == "__main__":
    unittest.main()
