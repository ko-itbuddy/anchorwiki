"""What nobody could look at is not called changed: a drive that is not connected changes no original."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from scripts import add_source, answer, build, check, fetch, ingest, init, query
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
CHANGED, NOT_SEEN = "the original has changed", "could not be checked"


class UncheckedTest(unittest.TestCase):
    """Three sources: `far` can go away, `near` stays, `late` has a file that can change."""

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, KAG_CONFIG_DIR=str(top / "c"), KAG_CACHE_DIR=str(top / "k")))
        cls.top, cls.kb = top, str(top / "kb")
        commands: list[tuple] = [(init, "--pack", str(ROOT / "packs/policy-docs"))]
        for name, text in {"far": "Twenty five days a year.", "near": "Ten days a year are holidays.", "late": "Four days a year for moving."}.items():
            (top / name).mkdir()
            (top / name / f"{name}.md").write_text(f"# Days\n\n{text}\n", encoding="utf-8")
            commands.append((add_source, name, str(top / name), "--kind", "doc"))
        for command, *args in (*commands, (fetch,), (ingest,), (build,)):
            code, out = run(command, *args, "--kb", cls.kb)[:2]
            if code:
                raise AssertionError((command.__name__, args, code, out))

    def ask(self, command, *args: str) -> str:
        code, out = run(command, "days a year", *args, "--kb", self.kb)[:2]
        self.assertEqual(code, 0, out)
        return out

    def packet(self) -> dict:
        out = self.ask(answer, "--format", "json")
        return json.loads(out[out.index("{"):])

    def away(self) -> None:
        (self.top / "far").rename(self.top / "gone")
        self.addCleanup((self.top / "gone").rename, self.top / "far")

    def change(self) -> None:
        file = self.top / "late" / "late.md"
        self.addCleanup(file.write_text, file.read_text(encoding="utf-8"), encoding="utf-8")
        file.write_text("# Days\n\nSix days a year for moving.\n", encoding="utf-8")

    def test_a_folder_that_is_away(self) -> None:
        self.away()
        packet, said, table = self.packet(), self.ask(query), self.ask(answer)
        self.assertEqual((packet["stale"], [e["source"] for e in packet["unchecked"]]), ([], ["far"]))
        self.assertIn(f"NOTICE: {NOT_SEEN}: 1 evidence item(s), because far: its folder is not on this computer", said)
        self.assertIn(f"**원본을 확인하지 못했습니다 ({NOT_SEEN}): 1건.** 이유: far: 소스의 폴더가 이 컴퓨터에 없음", table)
        for text in (said, table, json.dumps(packet, ensure_ascii=False)):
            for wrong in (CHANGED, "Changed", "바뀐", "원본이 바뀌", "원본이 바뀜"):
                self.assertNotIn(wrong, text)
            self.assertIn("Ten days", text)

    def test_a_file_that_is_no_folder_in_its_place(self) -> None:
        if not hasattr(os, "mkfifo"):
            self.skipTest("no named pipes here")
        self.away()
        os.mkfifo(self.top / "far")
        self.addCleanup((self.top / "far").unlink)
        packet = self.packet()
        self.assertEqual((packet["stale"], [e["source"] for e in packet["unchecked"]]), ([], ["far"]))
        self.assertIn("\nnot read: far, last read ", self.ask(query))

    def test_a_folder_that_may_only_be_entered_is_called_read(self) -> None:
        if not hasattr(os, "getuid") or os.getuid() == 0:
            self.skipTest("needs permissions that bind this user")
        (self.top / "far").chmod(0o100)
        self.addCleanup((self.top / "far").chmod, 0o755)
        said, table = self.ask(query), self.ask(answer)
        self.assertIn("Twenty five days", said)
        for text in (said, table):
            self.assertIn("far from this machine", text)
            self.assertNotIn("not read:", text)
            self.assertNotIn("읽지 못한 원본", text)

    def test_check_names_a_source_that_is_away_and_stays_green(self) -> None:
        self.assertNotIn("WARN source", run(check, "--kb", self.kb)[1])
        self.away()
        code, out = run(check, "--kb", self.kb)[:2]
        self.assertEqual(code, 0, out)
        (line,) = [line for line in out.splitlines() if line.startswith("WARN source")]
        for part in ("'far' was not checked: its folder is not on this computer", "0 piece(s) of evidence, 1 passage(s)", f"Bring the folder back to {self.top / 'far'}"):
            self.assertIn(part, line)

    def sync(self) -> tuple[int, dict, list[str]]:
        done = subprocess.run([sys.executable, str(ROOT / "scripts" / "sync.py"), "once", "--kb", self.kb], capture_output=True, text=True, encoding="utf-8")
        return done.returncode, json.loads(done.stdout), [line for line in done.stderr.splitlines() if line.startswith("WARN source")]

    def test_sync_names_what_it_did_not_look_at_and_ends_as_before(self) -> None:
        code, said, warned = self.sync()
        self.assertEqual((code, said["ok"], said["not_checked"], warned), (0, True, [], []))
        self.away()
        code, said, warned = self.sync()
        self.assertEqual((code, said["ok"]), (0, True))
        self.assertEqual(said["not_checked"], [{"source": "far", "reason": "its folder is not on this computer"}])
        in_check = [line for line in run(check, "--kb", self.kb)[1].splitlines() if line.startswith("WARN source")]
        self.assertEqual((len(warned), warned), (1, in_check))

    def test_sync_names_a_folder_that_is_closed(self) -> None:
        if not hasattr(os, "getuid") or os.getuid() == 0:
            self.skipTest("needs permissions that bind this user")
        (self.top / "far").chmod(0)
        self.addCleanup((self.top / "far").chmod, 0o755)
        _, said, warned = self.sync()
        self.assertEqual([e["source"] for e in said["not_checked"]], ["far"])
        self.assertIn("does not allow opening its folder", said["not_checked"][0]["reason"])
        self.assertRegex(warned[0], "'far' was not checked: this computer does not allow .* 1 passage")
        self.assertNotIn("Bring the folder back", warned[0])

    def test_a_changed_one_is_called_changed_as_before(self) -> None:
        self.change()
        packet, said, table = self.packet(), self.ask(query), self.ask(answer)
        self.assertEqual(([e["source"] for e in packet["stale"]], packet["unchecked"]), (["late"], []))
        self.assertIn(f"NOTICE: {CHANGED} for 1 evidence item(s)", said)
        self.assertIn(f"({CHANGED}): 1건.", table)
        self.assertNotIn(NOT_SEEN, said + table)

    def test_both_are_counted_apart(self) -> None:
        self.away()
        self.change()
        packet, said, table = self.packet(), self.ask(query), self.ask(answer)
        self.assertEqual([[e["source"] for e in packet[part]] for part in ("stale", "unchecked")], [["late"], ["far"]])
        self.assertIn(f"NOTICE: {CHANGED} for 1 evidence item(s)\nNOTICE: {NOT_SEEN}: 1 evidence", said)
        self.assertLess(table.index(f"({CHANGED}): 1건"), table.index(f"({NOT_SEEN}): 1건"))
        self.assertLess(table.index("## 4b. "), table.index("## 4d. "))

    def test_nothing_is_said_when_all_is_as_it_was(self) -> None:
        for text in (self.ask(query), self.ask(answer)):
            self.assertNotIn(CHANGED, text)
            self.assertNotIn(NOT_SEEN, text)

    def test_a_name_in_the_reason_writes_no_line_of_its_own(self) -> None:
        from kagkit.domain.answer_schema import why_unchecked

        entry = {"detail": "evil\n# [confirmed] `x`: no", "source": "evil"}
        for korean in (True, False):
            self.assertNotRegex(why_unchecked([entry], korean), r"\n|\[confirmed\]")
        many = [{"detail": f"reason {n}", "source": "s"} for n in range(9)]
        self.assertTrue(why_unchecked(many, False).endswith("and 6 more"), why_unchecked(many, False))


if __name__ == "__main__":
    unittest.main()
