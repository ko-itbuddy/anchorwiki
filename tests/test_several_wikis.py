"""One question to several KBs: each fact says where it is from, and a KB that did not answer is named."""

from __future__ import annotations

import contextlib
import io
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.domain.answer_schema import AnswerPacket, CitedFact, EvidencePin
from gungye_wiki.domain.answer_set import Asked, in_brief, overview
from gungye_wiki.domain.short_answer import LEAST
from scripts import answer, peers
from tests.folders import remove_tree

ROOT = Path(__file__).resolve().parents[1]
REFUND = "cancel order refund"  # only the shop knows it
LIBRARY = "대출 연체"  # only the library does


def run(command: Any, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = command.main(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


class TestSeveralWikis(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.top = Path(temporary.name).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(self.top / "settings"), "GUNGYE_WIKI_CACHE_DIR": str(self.top / "cache")}))
        (self.top / "empty").mkdir()
        self.enterContext(contextlib.chdir(self.top / "empty"))

    def kb(self, example: str, name: str, visibility: str = "public") -> Path:
        folder = self.top / name
        shutil.copytree(ROOT / "examples" / example, folder, ignore=shutil.ignore_patterns(".state", "*.db*"))
        file = folder / "kb" / "kb.toml"
        said = f'[kb]\nid = "{name.encode().hex():0<32}"\nname = "{name}"\nvisibility = "{visibility}"\n'
        file.write_text(f'{file.read_text(encoding="utf-8").partition("[kb]")[0]}{said}', encoding="utf-8")
        for command in (("init", "-q", "-b", "main"), ("add", "."), ("-c", "user.name=Kim", "-c", "user.email=kim@example.com", "commit", "-q", "-m", "shop")):
            subprocess.run(["git", "-C", str(folder), *command], check=True, capture_output=True)
        code, out, err = run(peers, "add", str(folder / "kb"))
        self.assertEqual(code, 0, out + err)
        return folder / "kb"

    def two(self) -> None:
        self.kb("shop", "shop")
        self.kb("town-library", "library", "private")

    def line(self, out: str, begin: str) -> str:
        return next((line for line in out.splitlines() if line.startswith(begin)), "")

    def test_the_one_that_knows_is_found_and_named_and_the_other_too(self) -> None:
        self.two()
        code, out, err = run(answer, "--kb", "library", "--kb", "shop", REFUND)
        self.assertEqual(code, 0, out + err)
        rows = [line for line in out.splitlines() if "rule.refund_window" in line and line.startswith(("| ", "- **"))]
        self.assertTrue(rows, out)
        for row in rows:
            self.assertIn("`shop`", row)
        self.assertIn("맞는 기록 없음", self.line(out, "- `library`"))

    def test_every_listed_one_is_asked_and_json_names_the_kb_of_each_fact(self) -> None:
        self.two()
        code, out, err = run(answer, "--every-kb", "--format", "json", REFUND)
        self.assertEqual(code, 0, err)
        said = json.loads(out)
        self.assertEqual({(kb["name"], kb["status"], kb["result"], kb["visibility"]) for kb in said["kbs"]},
                         {("library", "answered", "nothing", "private"), ("shop", "answered", "found", "public")})
        self.assertTrue(said["complete"])
        self.assertEqual(said["result"], "found")
        facts = [fact for one in said["answers"] for fact in one["facts"]]
        self.assertTrue(facts)
        self.assertEqual({fact["kb"] for fact in facts}, {"shop"})

    def test_two_that_know_stand_side_by_side(self) -> None:
        self.kb("shop", "shop")
        self.kb("shop", "branch")
        _, out, err = run(answer, "--kb", "shop", "--kb", "branch", REFUND)
        self.assertLess(out.index("\n# 위키 `shop`"), out.index("\n# 위키 `branch`"), err)
        self.assertRegex(out, r"(?m)^\| `branch` `confirmed:model|^\| `branch` `\[confirmed:model")

    def test_one_that_cannot_be_read_is_named_and_the_others_answer(self) -> None:
        self.two()
        broken = self.kb("shop", "broken")
        (broken / "dumps" / "node.sql").write_text("this is no dump\n", encoding="utf-8")
        remove_tree(self.kb("shop", "gone").parent)
        code, out, err = run(answer, "--every-kb", REFUND)
        self.assertEqual(code, 0, err)
        for name in ("broken", "gone"):
            line = self.line(out, f"- `{name}`")
            self.assertIn("답하지 못함", line)
            self.assertNotIn("맞는 기록 없음", line)
            self.assertIn(f"WARN answer {name}", err)
        self.assertIn("rule.refund_window", out)
        _, out, _ = run(answer, "--every-kb", "--format", "json", REFUND)
        self.assertFalse(json.loads(out)["complete"])

    def test_nothing_found_is_not_said_when_a_kb_did_not_answer(self) -> None:
        self.two()
        remove_tree(self.top / "shop")
        code, out, _ = run(answer, "--every-kb", "--format", "json", REFUND)
        self.assertEqual((code, json.loads(out)["result"]), (0, "incomplete"))
        remove_tree(self.top / "library")
        self.assertNotEqual(run(answer, "--every-kb", REFUND)[0], 0)

    def test_private_content_is_pointed_out(self) -> None:
        self.two()
        said = "공개라고 적지 않은 위키의 내용"
        _, out, _ = run(answer, "--every-kb", REFUND)
        self.assertNotIn(said, out)  # the private one gave nothing
        _, out, _ = run(answer, "--every-kb", LIBRARY)
        self.assertIn("`library`", next((line for line in out.splitlines() if said in line), ""), out)

    def test_untrusted_kb_is_one_line_and_not_duplicated_on_stderr(self) -> None:
        from gungye_wiki.domain.model import UntrustedRepositoryError

        self.two()
        real_ask = answer._answer
        big_msg = "not approved\n" + ("details line about local git settings\n" * 200)

        def fake_ask(args, kb, kept=None, **kwargs):
            if kb.label == "library":
                raise UntrustedRepositoryError(big_msg)
            return real_ask(args, kb, kept, **kwargs)

        with mock.patch.object(answer, "_answer", side_effect=fake_ask):
            code, out, err = run(answer, "--every-kb", "--max-bytes", "3800", REFUND)
        self.assertEqual(code, 0, err)
        self.assertLessEqual(len(out.encode("utf-8")), 3800)
        self.assertIn("not yet approved on this machine", out)
        self.assertNotIn("details line about local git settings", out)
        self.assertNotIn("library", err)
        self.assertNotIn("details line about local git settings", err)

    def test_the_question_is_written_into_no_missed_list(self) -> None:
        """It may name what another of these KBs keeps private, and it is no gap of each of them."""
        self.two()
        for name in ("shop", "library"):
            file = self.top / name / "kb" / "kb.toml"
            file.write_text('missed = "on"\n' + file.read_text(encoding="utf-8"), encoding="utf-8")
        run(answer, "--every-kb", "zzunknownword")
        self.assertEqual(list(self.top.glob("*/kb/.state/missed/*.json")), [])
        run(answer, "--kb", "shop", "zzunknownword")
        self.assertEqual(len(list(self.top.glob("*/kb/.state/missed/*.json"))), 1)

    def test_a_limit_leaves_room_for_every_kb(self) -> None:
        names = [f"shop{n}" for n in range(4)]
        for name in names:
            self.kb("shop", name)
        _, out, err = run(answer, "--every-kb", "--max-bytes", str(LEAST), REFUND)
        self.assertLessEqual(len(out.encode()), LEAST)
        for name in names:
            self.assertRegex(out, rf"(?m)^- `{name}` `\[[^`]+\]` `", err)
        _, out, _ = run(answer, "--kb", "shop0", "--kb", "shop1", "--max-bytes", str(3 * LEAST), REFUND)
        self.assertLessEqual(len(out.encode()), 3 * LEAST)
        self.assertIn("  > ", out)  # room enough for excerpts

    def test_a_short_row_keeps_what_the_table_says_of_it(self) -> None:
        pin = EvidencePin("code", "code", "a.py:1", "git:1", drift_status="changed")
        fact = CitedFact("fn.a", "function", "a", "does a", "heuristic", (pin,), weak=True, undecided=("d1",))
        packet = AnswerPacket("q", "shop", "", "", "", (), (fact,), (), warnings=("one",))
        asked = [Asked("shop", "public", True, packet)]
        for mark in ("[changed]", "[weak: ", "[undecided: d1]", "[heuristic:미확인]"):
            self.assertIn(mark, in_brief(asked, 900))
        self.assertIn("경고 1개", overview("q", asked))

    def test_one_kb_named_twice_is_asked_once(self) -> None:
        shop = self.kb("shop", "shop")
        _, out, err = run(answer, "--kb", "shop", "--kb", str(shop), "--format", "json", REFUND)
        self.assertEqual(len(json.loads(out)["kbs"]), 1, err)

    def test_what_belongs_to_one_kb_is_refused_for_several(self) -> None:
        self.two()
        for option in (("--place", "code:a.py:1-2"), ("--in-parts",), ("--deleted",), ("--kb", "shop")):
            code, out, err = run(answer, "--every-kb", *option, REFUND)
            self.assertEqual((code, out), (2, ""), option)
            self.assertIn(option[0], err)

    def test_an_empty_list_is_said(self) -> None:
        code, _, err = run(answer, "--every-kb", REFUND)
        self.assertEqual(code, 2)
        self.assertIn("peers.py add", err)


if __name__ == "__main__":
    unittest.main()
