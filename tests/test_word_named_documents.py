"""A Markdown file whose name says credentials is closed, until a person allows it for its source in `kb.toml`; then it is
read when nothing in it can be a value.

All values here are invented.
"""

from __future__ import annotations

import json
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter
from gungye_wiki.adapters.lesson_folder import LessonFolder
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.adapters.vcs.source_files import read_bytes, read_text, sha256_text
from gungye_wiki.domain.may_hold_value import why_held
from gungye_wiki.domain.model import Anchor, Locator, Source
from gungye_wiki.domain.not_seen import ClosedByName, closed_name
from scripts import check, query, record, update
from tests.living_codec import WikiCodec, read_rows
from tests.test_documents import Wiki
from tests.test_map_kb import run as run_script

KEY_WORD = "se" + "cret"
LOGIN = "creden" + "tial"
PASS = "pass" + "word"
VALUE = "Tr0ub" + "4dor&3x9"
ABOUT = f"""# Exposed {KEY_WORD}s

The database {PASS} was committed to config/app.yml on 2026-11-02 and rotated the next day (ticket OPS-1423).

- What: a {PASS} for DB_{PASS.upper()} and an OAuth2 client {KEY_WORD}.
- Where: `deploy/k8s/app.yaml`, commit 9f8a7b6c5d4e, sha256 of the file is in the ticket.
- 조치: 모든 {PASS}를 바꾸고 utf-8 설정 파일에서 지웠다. 3개월 뒤에 다시 본다.

| file | kind |
|------|------|
| config/app.yml | {PASS} |
"""
HOLDING = (  # each may be a value
    f"{PASS}: {VALUE}",
    f"**{PASS.title()}**: sunflower",
    f"{PASS}: `sunflower`",
    f"The admin {PASS} is `sunflower`.",
    f"The admin {PASS} is {VALUE}.",
    "비밀번호: 해바라기",
    "관리자 비번은 sunflower 입니다.",
    f"| account | {PASS} |\n|---|---|\n| admin | sunflower |",
    f"| {PASS} | sunflower |",
    "```\nadmin\nsunflower\n```",
    f"## {PASS}\n\nsunflower",
    "- 482913",
    "use k9Xv2LmQ8rTz4WpN6bHs1cYd to sign",
    "use abc123 to get in",
    "ghp_" + "a1B2" * 9,
    f"curl -u admin:{VALUE} https://example.com",
    f"{PASS} 482913 for the door",
    f"{PASS} -> sunflower",
    f"{PASS} — sunflower",
    f"<b>{PASS}</b> sunflower",
    "login: admin / sunflower",
    "PIN: 4829",
    "passcode: 4829",
    "use 48291377 to get in",
    "signed with deadbeefcafebabefeedface",
    "Enter this:\n\n    admin sunflower",
    f"{PASS.title()} for admin: sunflower",
    f"{PASS.title()} (admin): sunflower",
    "비밀번호(운영): 해바라기",
    "관리자 비밀번호 안내: sunflower",
    "pw: sunflower",
    f"| user | {PASS} |\n|--|--|\n| admin | sunflower |",
    f"user | {PASS}\n-|-\nadmin | sunflower",
    f"| {PASS} |\n| :-- |\n| sunflower |",
    f"The admin {PASS} is sunflower.",
    f"The {PASS} was set to sunflower, and nobody saw.",
    f"The {PASS} will be sunflower",
    "비밀번호가 sunflower이다.",
    "비밀번호는 해바라기다.",
    "비밀번호는 해바라기 입니다.",
    f"<table><tr><td>{PASS}</td><td>해바라기</td></tr></table>",
)
READ = (  # shapes of a document about them that hold nothing
    f"- DB_{PASS.upper()} in `.env`",
    "[runbook](../docs/rotate-keys.md)",
    "- 2026-11-02",
    "A monkey: the turkey - pinned.",
    "- a point\n\n    - a point below it",
    f"The {PASS} is rotated every quarter.",
    "비밀번호는 매 분기 교체한다.",
)
NAMED = (f"issues/committed-{LOGIN}s-in-config.md", f"issues/exposed-{KEY_WORD}s-list.markdown", f"{KEY_WORD.title()}s.md")
STILL_CLOSED = (
    ".env", ".env.local", "server.pem", "tls.key", "store.p12", "id_rsa", f"id_rsa-{LOGIN}s.md", "id_ed25519.md", ".netrc", ".npmrc",
    f"{KEY_WORD}s.yaml", f"{LOGIN}s.json", f"{KEY_WORD}s.txt", f"{LOGIN}s", f"{LOGIN}s.docx", f"{KEY_WORD}s.pdf", f"{LOGIN}s.xlsx",
    f"{KEY_WORD}s.csv", f"{KEY_WORD}s.mdx", f"{KEY_WORD}s.md.bak",
)


class Names(unittest.TestCase):
    def test_which_names_are_opened(self) -> None:
        self.assertEqual([name for name in NAMED if not closed_name(name)], [])
        self.assertEqual({name: closed_name(name, opens=True) for name in NAMED}, dict.fromkeys(NAMED, ""))
        self.assertEqual([name for name in STILL_CLOSED if not closed_name(name, opens=True)], [])


def built_lines(count: int, seed: int = 607) -> list[str]:
    """Lines that each give a value to a word for a password or key, put together by chance."""
    chance = random.Random(seed).choice
    labels = (PASS, PASS.title(), "pw", "pwd", "PIN", "token", "API key", "login", KEY_WORD, LOGIN, "비밀번호", "비번", "암호", "토큰", "계정")
    about = ("", " (admin)", "(운영)", " [db]", " for admin", " of the admin", " for the build server", " 안내", "(prod, eu)")
    signs = (": ", " = ", " -> ", " => ", " → ", "： ", " - ", " — ", " – ", " / ")
    words = (" is ", " was ", " are ", " were ", " set to ", " will be ", "은 ", "는 ", "이 ", "가 ")
    values = ("sunflower", "해바라기", "Sunflower", "sun flower")
    lines = []
    for _ in range(count):
        label, more, value = chance(labels), chance(about), chance(values)
        dressed = chance((label, f"**{label}**", f"`{label}`", f"<b>{label}</b>"))
        form = chance(("sign", "sign", "word", "word", "pipes", "bare pipes", "html"))
        if form == "sign":
            line = f"{chance(('', '- ', '> ', '1. ', '## '))}{dressed}{more}{chance(signs)}{value}"
        elif form == "word":
            value = value.replace(" ", "")
            end = chance(("", ".", ",", "!", ")", "이다.", " 입니다."))
            line = f"{chance(('', '- ', 'The admin '))}{dressed}{more}{chance(words)}{value}{end}"
        elif form == "html":
            line = f"<tr><td>{label}{more}</td><td>{value}</td></tr>"
        else:
            rule = chance(("---", "--", "-", ":--", "--:", ":-:"))
            rows = [["user", f"{label}{more}"], [rule, rule], ["admin", value]]
            if chance((False, True)):
                rows = [[f"{label}{more}"], [rule], [value]]
            ends = ("| ", " |") if form == "pipes" or len(rows[0]) == 1 else ("", "")
            line = "\n".join(f"{ends[0]}{' | '.join(row)}{ends[1]}" for row in rows)
        lines.append(line)
    return lines


class Readers(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        self.file = self.top / f"{KEY_WORD}s.md"

    def write(self, text: str) -> None:
        self.file.write_text(text, encoding="utf-8")

    def test_a_file_that_may_hold_a_value_is_given_to_nobody_and_the_rule_is_named(self) -> None:
        for held in HOLDING:
            with self.subTest(held):
                self.write(f"{ABOUT}\n{held}\n")
                for reader in (read_text, read_bytes):
                    with self.assertRaises(ClosedByName) as refused:
                        reader(self.file, opens=True)
                    said = str(refused.exception)
                    self.assertRegex(said, r"line \d+")
                    self.assertFalse([word for word in (VALUE, "sunflower", "해바라기", "abc123", "482913") if word in said], said)

    def test_lines_put_together_by_chance_are_all_held(self) -> None:
        self.assertEqual([line for line in built_lines(3000) if not why_held(line)], [])

    def test_a_file_without_any_is_read(self) -> None:
        self.write(ABOUT)
        self.assertEqual(read_text(self.file, opens=True), ABOUT)
        with self.assertRaises(ClosedByName):
            read_text(self.file)

    def test_links_dates_and_names_of_settings_are_no_values(self) -> None:
        for text in READ:
            with self.subTest(text):
                self.write(f"{ABOUT}\n{text}\n")
                self.assertTrue(read_text(self.file, opens=True))

    def test_git_gives_the_same_answer(self) -> None:
        def git(*args: str) -> None:
            subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.com", *args], cwd=self.top, check=True, capture_output=True)

        self.write(ABOUT)
        (self.top / f"{LOGIN}s.md").write_text(f"{PASS}: {VALUE}\n", encoding="utf-8")
        git("init", "-q", "-b", "main")
        git("add", "-A")
        git("commit", "-qm", "x")
        vcs, src = GitVersionControl(), Source(name="docs", kind="doc", location=str(self.top), opens_by_name=True)
        sha = vcs.head(src)
        with self.assertRaises(ClosedByName):
            vcs.show(Source(name="docs", kind="doc", location=str(self.top)), sha, self.file.name)
        self.assertEqual(vcs.show(src, sha, self.file.name), ABOUT)
        for read in (vcs.show, vcs.show_bytes):
            with self.assertRaises(ClosedByName):
                read(src, sha, f"{LOGIN}s.md")
        self.assertEqual(list(vcs.read_files(src, sha, [self.file.name, f"{LOGIN}s.md"])), [self.file.name])

    def test_a_paper_that_is_held_back_is_passed_over_when_a_passage_is_looked_for(self) -> None:
        self.write(f"{PASS}: {VALUE}\n")
        (self.top / "notes.md").write_text("A passage that moved here.\n\nAnd one more below it.\n", encoding="utf-8")
        src = Source(name="papers", kind="paper", location=str(self.top))
        found = PaperEvidenceAdapter()._paper(  # the search by the text of a passage, for evidence that names no file
            src, Locator(kind="paper", data={"doi": "gone", "page": 1, "paragraph": 1}),
            Anchor(kind="paper", data={"sha256": sha256_text("A passage that moved here.")}))
        self.assertEqual(found.file, "notes.md")

    def test_a_file_of_lessons_stays_closed_by_its_name(self) -> None:
        self.write(ABOUT)
        with self.assertRaises(ClosedByName):
            LessonFolder.read_at(self.file)


class InAWiki(Wiki):
    def update_said(self, code: int = 0) -> str:
        done, out, err = run_script(update.main, "--kb", self.kb)
        self.assertEqual(done, code, out + err)
        return out + err

    def allow(self, reason: str = "read by a person before") -> None:
        toml = Path(self.kb, "kb.toml")
        plain = toml.read_text(encoding="utf-8").split("\n[[open_by_name]]")[0]
        toml.write_text(plain + f'\n[[open_by_name]]\nsource = "docs"\nreason = "{reason}"\n' if reason is not None else plain, encoding="utf-8")

    def stored(self) -> str:
        return " ".join(str(path.read_text(encoding="utf-8", errors="replace")) for path in Path(self.kb, "dumps").rglob("*.sql"))

    def passages_of(self, document: str) -> int:
        """How many passages the KB holds of it; their texts stay in the original."""
        return sum(document in str(row["locator_json"]) for row in read_rows(WikiCodec(), f"{self.kb}/dumps").table("chunk"))

    def test_by_default_it_stays_closed_and_the_message_says_how_a_person_allows_it(self) -> None:
        self.write(NAMED[0], ABOUT)
        self.commit()
        said = self.update_said()
        self.assertEqual(self.passages_of(NAMED[0]), 0)
        self.assertIn(NAMED[0], said)
        self.assertIn("[[open_by_name]]", said)
        self.assertIn("does not find every password", said)

    def record_from_it(self) -> tuple[int, str]:
        row = {"id": "policy_rule.rotation", "type": "policy_rule", "label": "rotation", "summary": "rotated the next day",
               "origin": "agent", "confidence": "heuristic", "attrs_json": json.dumps({"doc_id": NAMED[0]})}
        code, out, err = run_script(record.main, "node", "--kb", self.kb, "--json", json.dumps(row), "--evidence",
                                    f"docs:{NAMED[0]}#{ABOUT.splitlines()[0][2:]}:1", "--alone", "the only rule",
                                    "--ask", "when was it rotated?", "--say", "rotation")
        return code, out + err

    def test_an_allowed_file_is_read_cited_and_checked(self) -> None:
        self.write(NAMED[0], ABOUT)
        self.commit()
        self.update_said()
        code, said = self.record_from_it()
        self.assertEqual(code, 1, said)  # nobody allowed it yet
        self.assertIn("is not opened", said)
        self.allow()
        self.update_said()
        self.assertGreater(self.passages_of(NAMED[0]), 0)
        code, said = self.record_from_it()
        self.assertEqual(code, 0, said)
        code, out, err = run_script(check.main, "--kb", self.kb)
        self.assertEqual(code, 0, out + err)
        self.assertNotIn("warnings", next(line for line in out.splitlines() if "C7_evidence_current" in line))
        self.assertIn("ok C8_evidence_servable", out)

    def test_an_empty_reason_does_not_count(self) -> None:
        self.write(NAMED[0], ABOUT)
        self.commit()
        self.allow("  ")
        self.update_said()
        self.assertEqual(self.passages_of(NAMED[0]), 0)

    def test_for_an_allowed_source_it_is_stored_and_the_one_with_a_value_is_not(self) -> None:
        self.write(NAMED[0], ABOUT)
        self.write(f"{KEY_WORD}s.md", f"# 계정\n\n{PASS}: {VALUE}\n")
        self.commit()
        self.update_said()  # read before it is allowed: the permission alone has to make it read again
        self.allow()
        said = self.update_said()
        self.assertGreater(self.passages_of(NAMED[0]), 0)
        self.assertEqual(self.passages_of(f"{KEY_WORD}s.md"), 0)
        self.assertNotIn(VALUE, self.stored() + said)
        code, out, err = run_script(query.main, "OPS-1423 rotated", "--kb", self.kb)
        self.assertEqual(code, 0, out + err)
        self.assertIn(NAMED[0], out)

    def test_taking_the_permission_back_takes_out_what_was_stored(self) -> None:
        self.write(NAMED[0], ABOUT)
        self.commit()
        self.allow()
        self.update_said()
        self.assertGreater(self.passages_of(NAMED[0]), 0)
        self.allow(None)
        self.update_said()
        self.assertEqual(self.passages_of(NAMED[0]), 0)

    def test_one_that_comes_to_hold_a_value_gives_up_its_passages(self) -> None:
        self.write(NAMED[0], ABOUT)
        self.commit()
        self.allow()
        self.update_said()
        self.assertGreater(self.passages_of(NAMED[0]), 0)
        self.write(NAMED[0], ABOUT + f"\n{PASS}: {VALUE}\n")
        self.commit()
        self.update_said()
        self.assertEqual(self.passages_of(NAMED[0]), 0)
        self.assertNotIn(VALUE, self.stored())


if __name__ == "__main__":
    unittest.main()
