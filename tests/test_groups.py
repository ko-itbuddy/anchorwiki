"""Every test file stands in one subject of tests/groups.toml and says in its first line what it tests."""

from __future__ import annotations

import ast
import unittest
from collections import Counter
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from tests.list_tests import first_line, groups, left_out

HERE = {path.stem for path in Path(__file__).resolve().parent.glob("test_*.py")}


class GroupsTest(unittest.TestCase):
    def test_every_file_is_in_one_subject(self) -> None:
        in_subjects = Counter(file for name, one in groups().items() if not name.startswith("systems") for file in one.files)
        self.assertEqual(sorted(HERE - in_subjects.keys()), [], "write the new file into one subject of tests/groups.toml")
        self.assertEqual(sorted(in_subjects.keys() - HERE), [], "tests/groups.toml names a file that is not there")
        self.assertEqual([file for file, times in in_subjects.items() if times > 1], [])

    def test_the_parts_of_systems_name_files_that_are_there(self) -> None:
        self.assertEqual(sorted(set(groups()["systems"].files) - HERE), [])

    def test_every_file_says_what_it_tests(self) -> None:
        folder = Path(__file__).resolve().parent
        self.assertEqual([file for file in sorted(HERE) if not first_line(ast.parse((folder / f"{file}.py").read_text(encoding="utf-8")))], [])

    def test_a_mark_is_read_for_each_system(self) -> None:
        marks = {"os.name == 'nt'": "windows", "sys.platform != 'darwin'": "windows linux", "WINDOWS": "windows",
                 "os.name == 'nt' or os.geteuid() == 0": "windows", "not hasattr(os, 'mkfifo')": "windows"}
        for mark, away in marks.items():
            tree = ast.parse(f"@unittest.skipIf({mark}, 'why')\ndef test_x(): ...")
            self.assertEqual(" ".join(one for one in ("windows", "macos", "linux") if [*left_out(tree, one)]), away, mark)


if __name__ == "__main__":
    unittest.main()
