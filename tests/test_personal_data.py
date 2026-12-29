"""A document with personal data is told of before it is stored, and no value is ever said again."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests import in_program  # noqa: E402
from tests.living_codec import rows_here  # noqa: E402
from kagkit.domain.personal_data import find_personal, personal_notice, values_of  # noqa: E402

# Invented values. No top-level domain `zz` exists, and no number with 0000 in its middle is given out.
MAIL = "reader@site.zz"
MOBILE = "010-0000-1234"
OTHER_MOBILE = "010-0000-5678"
RESIDENT = "990101-1000000"
MEMBER = "M-00001234"
PATTERN = '\n[personal_data]\npatterns = { member_no = "M-[0-9]{8}" }\n'
ALLOW = '\n[[personal_data.allowed]]\nsource = "docs"\ndocument = "contacts.md"\nreason = "public contact page"\n'


def kinds(text: str, own: tuple[tuple[str, str], ...] = ()) -> list[str]:
    return [found.kind for found in find_personal(text, own)]


class FindPersonalTest(unittest.TestCase):
    def test_notice_lists_only_locations_and_kinds_up_to_the_limit(self) -> None:
        self.assertEqual(personal_notice([]), "")
        found = [(MAIL, "one\r\ntwo", 3, "email"), (MAIL, "", 4, "member_no"), (MAIL, "last", 5, "email")]
        self.assertEqual(personal_notice(found, 2), "not shown: one two line 3: looks like an e-mail address; "
                         "line 4: matches the pattern 'member_no' of kb.toml; 1 more")

    def test_an_email_address_is_found(self) -> None:
        for text in (MAIL, f"write to {MAIL}.", f"<{MAIL}>", "first.last+tag@mail.site.zz", f"{MAIL}으로 보내 주세요",
                     "git@site.zz", "git@site.zz: the address of a person"):
            self.assertEqual(kinds(text), ["email"], text)

    def test_addresses_for_examples_of_repositories_and_of_pictures_are_not_personal(self) -> None:
        for text in ("a@example.com", "a@example.org", "a@example.net", "a@mail.example.com", "a@host.test", "a@host.invalid",
                     "a@host.example", "a@host.localhost", "git@github.zz:team/repo.git", "ssh://git@host.zz/team/repo",
                     "![logo](logo@2x.png)", "ui-src/screen@v2-0123456789ab.webp", "react@18.2.0", "name@localhost", "@decorator.setter"):
            self.assertEqual(kinds(text), [], text)

    def test_a_mobile_number_is_found(self) -> None:
        for text in (MOBILE, "010.0000.1234", "010 0000 1234", "01000001234", "+82 10-0000-1234", "+82-10-0000-1234",
                     "+821000001234", "011-000-1234", "0160001234", "019-0000-1234", f"번호는 {MOBILE}입니다", f"Tel:{MOBILE}.",
                     f"({MOBILE})"):
            self.assertEqual(kinds(text), ["kr_mobile"], text)

    def test_a_number_that_is_part_of_something_longer_is_not_a_mobile_number(self) -> None:
        for text in ("0100001234", "010000012345", "a01000001234", "01000001234b", f"1-{MOBILE}", f"1.{MOBILE}", f"{MOBILE}-9",
                     f"{MOBILE}.9", "012-0000-1234", "02-0000-1234"):
            self.assertEqual(kinds(text), [], text)

    def test_a_resident_number_is_found(self) -> None:
        for text in (RESIDENT, "9901011000000", "000229-3000000", "050505-8000000", f"{RESIDENT}이다"):
            self.assertEqual(kinds(text), ["kr_resident_number"], text)

    def test_a_number_without_a_real_date_is_not_a_resident_number(self) -> None:
        for text in ("991332-1000000", "990230-1000000", "010229-3000000", "990101-9000000", "990101-0000000",
                     "1990101-1000000", "990101-10000001", "990101-1000000-1"):
            self.assertEqual(kinds(text), [], text)

    def test_versions_orders_times_and_long_numbers_are_not_found(self) -> None:
        for text in ("version 1.10.1234.5678", "order 2024-0101-12345678", "2024-12-24 10:18:22.101234567",
                     "20241224101822", "id 123456789012345678901234", "2024-01-01 01:00:00 +0900"):
            self.assertEqual(kinds(text), [], text)

    def test_a_find_says_its_kind_and_line_and_holds_no_value(self) -> None:
        found = find_personal(f"# Contacts\r\n\r\n{MOBILE}\r\nand {MAIL}\r\n")
        self.assertEqual([(f.kind, f.line) for f in found], [("kr_mobile", 3), ("email", 4)])
        for value in (MOBILE, MAIL):
            self.assertNotIn(value, repr(found))

    def test_own_patterns(self) -> None:
        own = (("member_no", "M-[0-9]{8}"),)
        self.assertEqual(kinds(f"member {MEMBER}", own), ["member_no"])
        self.assertEqual(kinds(f"member {MEMBER}"), [])

    def test_one_value_has_one_hash_however_it_is_written(self) -> None:
        self.assertEqual(values_of(MOBILE), values_of("010.0000.1234"))
        self.assertEqual(values_of(MOBILE), values_of("+82 10 0000 1234"))
        self.assertEqual(values_of(MAIL), values_of("Reader@Site.ZZ"))
        self.assertEqual(values_of(RESIDENT), values_of("9901011000000"))
        self.assertNotEqual(values_of(MOBILE), values_of(OTHER_MOBILE))
        self.assertRegex(next(iter(values_of(MOBILE))), "^[0-9a-f]{64}$")


class KnowledgeBase(unittest.TestCase):
    """A knowledge base of its own with a folder of documents. No tests here."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"KAG_CACHE_DIR": str(self.top / "cache")}))
        self.kb = self.top / "wiki" / "kb"
        self.docs = self.top / "docs"
        self.docs.mkdir()
        self.run_script("init", "--pack", "packs/policy-docs")

    def run_script(self, script: str, *args: str, code: int | None = 0) -> str:
        done = in_program.start(script, [*args, "--kb", str(self.kb)])
        if code is not None:
            self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done.stdout + done.stderr

    def write(self, name: str, text: str) -> None:
        (self.docs / name).write_text(text, encoding="utf-8", newline="\n")

    def register(self) -> None:
        self.run_script("add_source", "docs", str(self.docs), "--kind", "doc")

    def settings(self, text: str) -> None:
        file = self.kb / "kb.toml"
        before = file.read_text(encoding="utf-8").split("\n[personal_data]")[0].split("\n[[personal_data.allowed]]")[0]
        file.write_text(before + text, encoding="utf-8", newline="\n")

    def ingest(self, code: int = 0) -> str:
        self.run_script("fetch")
        return self.run_script("ingest", code=code)

    def pieces(self) -> list[str]:
        rows = rows_here(self.kb).table("chunk")
        return sorted(str(chunk["text"]) for chunk in rows)

    def assert_nowhere(self, output: str, *values: str) -> None:
        for value in values:
            self.assertNotIn(value, output)
            for file in self.kb.rglob("*"):
                if file.is_file():
                    self.assertNotIn(value.encode("utf-8"), file.read_bytes(), str(file))

    def sync(self) -> tuple[int, str, str]:
        """`sync.py once` on a KB whose source is read anew as a git source with an origin is."""
        import scripts.sync

        loaded = scripts.sync.load_kb_context
        out, err = io.StringIO(), io.StringIO()
        with mock.patch.object(scripts.sync, "load_kb_context", lambda kb: replace(loaded(kb), snapshotted=frozenset({"docs"}))):
            with redirect_stdout(out), redirect_stderr(err):
                code = scripts.sync.main(["once", "--kb", str(self.kb)])
        return code, out.getvalue(), err.getvalue()

    def built_check(self) -> str:
        self.run_script("build")
        return self.run_script("check")

class StoreTest(KnowledgeBase):
    def test_a_document_with_personal_data_is_not_stored_and_the_others_are(self) -> None:
        self.write("contacts.md", f"# Contacts\n\nCall {MOBILE}\nor write to {MAIL}\n\n{RESIDENT}\n")
        self.write("leave.md", "# Leave\n\nTwenty five days a year.\n")
        self.register()
        said = self.ingest(code=1)
        for line, what in ((3, "a mobile number"), (4, "an e-mail address"), (6, "a resident registration number")):
            self.assertIn(f"FAIL ingest source 'docs': contacts.md line {line}: looks like {what}. Not stored.", said)
        self.assertIn('[[personal_data.allowed]]\nsource = "docs"\ndocument = "contacts.md"\nreason = "<why>"\n', said)
        self.assertEqual(said.count("[[personal_data.allowed]]"), 1)
        self.assertIn("FAIL ingest chunks=1", said)
        self.assertEqual(self.pieces(), ["Twenty five days a year."])
        said += self.run_script("build") + self.run_script("check")
        self.assertNotIn("NOTE personal data", said)
        self.assert_nowhere(said, MOBILE, MAIL, RESIDENT)

    def test_nothing_is_said_when_nothing_is_found(self) -> None:
        self.write("leave.md", "# Leave\n\nVersion 1.10.1234.5678, order 2024-0101-12345678. Write to a@example.com\n")
        self.register()
        said = self.ingest() + self.built_check()
        self.assertNotIn("personal data", said)

    def test_an_allowed_document_is_stored_and_no_command_speaks_of_it(self) -> None:
        self.write("contacts.md", f"# Contacts\n\nCall {MOBILE}\n")
        self.register()
        self.settings(ALLOW)
        said = self.ingest() + self.built_check()
        self.assertNotIn("contacts.md", said)
        self.assertNotIn("personal data", said)
        self.assertEqual(self.pieces(), [f"Call {MOBILE}"])

    def test_an_own_pattern_of_kb_toml_holds_a_document_back(self) -> None:
        self.write("members.md", f"# Members\n\n{MEMBER} joined.\n")
        self.register()
        self.settings(PATTERN)
        said = self.ingest(code=1)
        self.assertIn("members.md line 3: matches the pattern 'member_no' of kb.toml. Not stored.", said)
        self.assertEqual(self.pieces(), [])
        self.assertNotIn("no text was found", said)
        self.assert_nowhere(said, MEMBER)

    def test_a_setting_that_cannot_be_used_is_refused_before_anything_is_written(self) -> None:
        self.write("leave.md", "# Leave\n\nTwenty five days a year.\n")
        self.register()
        self.run_script("fetch")
        before = {f: f.read_bytes() for f in (self.kb / "dumps").rglob("*") if f.is_file()}
        allowed = '\n[[personal_data.allowed]]\nsource = "docs"\ndocument = "contacts.md"\n'
        for text, said_of in (
            ('\n[personal_data]\npatterns = { broken = "M-[0-9" }\n', "pattern 'broken' does not compile"),
            (f'\n[personal_data]\npatterns = {{ long = "{"a" * 201}" }}\n', "pattern 'long' is longer than 200 characters"),
            ('\n[personal_data]\npatterns = { nothing = "x*" }\n', "pattern 'nothing' matches the empty string"),
            ('\n[personal_data]\npatterns = { number = 7 }\n', "pattern 'number'"),
            (allowed, "document 'contacts.md' has no reason"),
            (allowed + 'reason = "  "\n', "document 'contacts.md' has no reason"),
            ('\n[[personal_data.allowed]]\nsource = "docs"\nreason = "why"\n', "names a source and a document"),
        ):
            self.settings(text)
            said = self.run_script("ingest", code=1)
            self.assertIn("FAIL ingest", said, text)
            self.assertIn(said_of, said, text)
            self.assertEqual({f: f.read_bytes() for f in (self.kb / "dumps").rglob("*") if f.is_file()}, before, text)

    def test_a_value_that_is_stored_already_goes_on_and_a_new_one_is_held_back(self) -> None:
        self.write("contacts.md", f"# Desk {OTHER_MOBILE}\n\nCall {MOBILE}\n")
        self.register()
        self.settings(ALLOW)
        self.ingest()
        self.settings("")
        self.write("contacts.md", f"# Desk {OTHER_MOBILE}\n\nCall {MOBILE}\n\nOpen on weekdays.\n")
        said = self.ingest()
        self.assertIn("ok ingest", said)
        self.assertIn("Open on weekdays.", self.pieces())
        kept = self.pieces()
        self.write("contacts.md", f"# Desk {OTHER_MOBILE}\n\nCall {MOBILE}\n\nOpen on weekends.\n\nWrite to {MAIL}\n")
        self.write("leave.md", "# Leave\n\nTwenty five days a year.\n")
        said = self.ingest(code=1)
        self.assertIn("contacts.md line 7: looks like an e-mail address. Not stored.", said)
        self.assertEqual(self.pieces(), sorted([*kept, "Twenty five days a year."]))
        self.assert_nowhere(said, MAIL)

    def test_a_document_that_alone_is_held_back_keeps_its_pieces_and_empties_no_source(self) -> None:
        self.write("contacts.md", "# Contacts\n\nAsk at the desk.\n")
        self.register()
        self.ingest()
        self.write("contacts.md", f"# Contacts\n\nCall {MOBILE}\n")
        said = self.ingest(code=1)
        self.assertNotIn("gives none now", said)
        self.assertEqual(self.pieces(), ["Ask at the desk."])
        self.assert_nowhere(said, MOBILE)

    def test_at_most_twenty_lines_are_printed(self) -> None:
        self.write("contacts.md", "# Contacts\n\n" + "".join(f"010-0000-{n:04d}\n" for n in range(25)))
        self.register()
        said = self.ingest(code=1)
        self.assertEqual(said.count("Not stored."), 20)
        self.assertIn("5 more", said)

    def test_a_file_that_is_code_is_stored_without_a_look(self) -> None:
        self.kb = self.top / "code-wiki" / "kb"
        self.run_script("init", "--pack", "packs/code-repo")
        repo = self.top / "app"
        repo.mkdir()
        (repo / "owner.py").write_text(f'def owner():\n    return "{MAIL}"\n', encoding="utf-8", newline="\n")
        for args in (("init", "-q"), ("add", "owner.py"), ("-c", "user.name=t", "-c", "user.email=t@example.com", "commit", "-qm", "x")):
            subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True)
        self.run_script("add_source", "app", str(repo), "--kind", "code")
        said = self.ingest()
        self.assertNotIn("personal data", said)
        self.assertIn(MAIL, "".join(self.pieces()))

    def test_check_names_stored_personal_data_in_a_note_and_does_not_fail(self) -> None:
        self.write("contacts.md", f"# Desk {OTHER_MOBILE}\n\nCall {MOBILE}\n\nAgain {MOBILE} or {MAIL}\n")
        self.register()
        self.settings(ALLOW)
        self.ingest()
        self.settings("")
        said = self.built_check()
        self.assertIn("NOTE personal data in source 'docs': contacts.md: looks like a mobile number, 2 found", said)
        self.assertIn("NOTE personal data in source 'docs': contacts.md: looks like an e-mail address, 1 found", said)
        for value in (MOBILE, OTHER_MOBILE, MAIL):
            self.assertNotIn(value, said)


class UpdateAndSyncTest(KnowledgeBase):
    """The commands that read sources on their own say what they did not store."""

    def test_update_stores_the_good_document_and_names_the_held_one(self) -> None:
        self.write("contacts.md", f"# Contacts\n\nCall {MOBILE}\n")
        self.write("leave.md", "# Leave\n\nTwenty five days a year.\n")
        self.register()
        said = self.run_script("update", code=1)
        self.assertIn("FAIL ingest source 'docs': contacts.md line 3: looks like a mobile number. Not stored.", said)
        self.assertIn('[[personal_data.allowed]]\nsource = "docs"\ndocument = "contacts.md"\nreason = "<why>"\n', said)
        self.assertIn("[ingest] 1 FAILED", said)
        self.assertIn("docs (ingest): contacts.md holds personal data and was not stored", said)
        self.assertIn("[build] ok", said)
        self.assertEqual(self.pieces(), ["Twenty five days a year."])
        again = self.run_script("update", code=1)
        self.assertEqual(again.count("Not stored."), 1)
        self.assert_nowhere(said + again, MOBILE)
        for file in Path(os.environ["KAG_CACHE_DIR"]).rglob("*"):
            if file.is_file():
                self.assertNotIn(MOBILE.encode(), file.read_bytes(), str(file))

    def test_update_is_silent_about_an_allowed_document(self) -> None:
        self.write("contacts.md", f"# Contacts\n\nCall {MOBILE}\n")
        self.register()
        self.settings(ALLOW)
        said = self.run_script("update")
        self.assertNotIn("Not stored", said)
        self.assertNotIn("personal data", said)
        self.assertEqual(self.pieces(), [f"Call {MOBILE}"])

    def test_sync_names_the_held_document_and_keeps_its_pieces(self) -> None:
        self.write("contacts.md", "# Contacts\n\nAsk at the desk.\n")
        self.register()
        self.ingest()
        self.run_script("build")
        self.write("contacts.md", f"# Contacts\n\nCall {MOBILE}\n")
        for _ in range(2):  # the second run says what the first one said, no more often
            code, out, err = self.sync()
            self.assertEqual(code, 1, out + err)
            self.assertEqual(err.count("contacts.md line 3: looks like a mobile number. Not stored."), 1, err)
            self.assertIn('document = "contacts.md"', err)
            said = json.loads(out)
            self.assertFalse(said["ok"])
            self.assertEqual(said["not_stored"], [{"source": "docs", "document": "contacts.md", "kind": "kr_mobile"}])
            self.assertEqual(self.pieces(), ["Ask at the desk."])
            self.assert_nowhere(out + err, MOBILE)
        self.settings(ALLOW)
        code, out, err = self.sync()
        self.assertEqual((code, json.loads(out)["not_stored"]), (0, []), out + err)
        self.assertNotIn("Not stored", err)


class ChangedOriginalTest(KnowledgeBase):
    old = "# Refund\n\nRefund costs 100 coins.\n"
    changed = f"# Refund\n\nRefund costs 900 coins on Maple Street.\n\n{MAIL}\n{MOBILE} {MEMBER}\n"
    hidden = (MAIL, MOBILE, MEMBER, "900 coins", "Maple Street")
    email = "p.md line 5: looks like an e-mail address"
    allowed = ALLOW.replace("contacts.md", "p.md")

    def prepare(self, text: str = old, *, git: bool = False, node: bool = False) -> None:
        self.write("p.md", text)
        if git:
            self.git("init", "-q")
            self.git("add", "p.md")
            self.git("commit", "-qm", "initial")
        self.register()
        self.ingest()
        if node:
            self.record_rule()
        self.run_script("build")

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                       cwd=self.docs, check=True, capture_output=True)

    def record_rule(self) -> None:
        row = {"id": "obligation.refund", "type": "obligation", "label": "Refund", "summary": "Refund costs 100 coins.",
               "attrs_json": "{}", "origin": "agent", "confidence": "heuristic"}
        self.run_script("record", "node", "--json", json.dumps(row), "--evidence", "docs:p.md:Refund")

    def absent(self, output: str, values: tuple[str, ...]) -> None:
        self.assert_nowhere(output, *values)
        for file in (self.top / "cache").rglob("*"):
            if file.is_file():
                content = file.read_bytes()
                for value in values:
                    self.assertNotIn(value.encode(), content, str(file))

    def read_both(self, script: str, *args: str, forbidden: tuple[str, ...] = (), code: int = 0) -> tuple[str, dict]:
        text = self.run_script(script, *args, code=code)
        flags = ["--json"] if script == "query" else ["--format", "json"]
        done = in_program.start(script, [*args, *flags, "--kb", str(self.kb)])
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        packet = json.loads(done.stdout)
        if forbidden:
            self.absent(text + done.stdout + done.stderr + json.dumps(packet, ensure_ascii=False), forbidden)
        return text, packet

    def withheld(self, *args: str, notice: str = email, forbidden: tuple[str, ...] = hidden) -> None:
        for script in ("answer", "query"):
            with self.subTest(script=script, args=args):
                text, packet = self.read_both(script, "Refund", *args, forbidden=forbidden)
                self.assertIn("not shown:", text)
                self.assertIn(notice, text)
                entry = packet["stale"][0]
                self.assertEqual(entry["current"], "")
                self.assertIn(notice, entry["not_shown"])
                self.assertIn("100 coins", entry["recorded"])
                self.assertIn("100 coins", text)

    def visible(self, words: str) -> None:
        for script in ("answer", "query"):
            text, packet = self.read_both(script, "Refund")
            self.assertIn(words, text)
            entry = packet["stale"][0]
            self.assertIn(words, entry["current"])
            self.assertNotIn("not_shown", entry)

    def test_folder_after_refused_ingest_and_direct_reads(self) -> None:
        self.prepare(node=True)
        self.write("p.md", self.changed)
        self.absent(self.ingest(code=1) + self.run_script("build"), self.hidden)
        self.withheld()
        text, packet = self.read_both("query", "Refund", "--include-stale", forbidden=self.hidden)
        self.assertIn("read error: not shown:", text)
        self.assertIn("100 coins", packet["stale"][0]["recorded"])
        plan = self.top / "plan.json"
        plan.write_text(json.dumps({"question": "Refund", "steps": [
            {"op": "Seed", "args": {"text": "Refund"}, "out": "rows"},
            {"op": "Source", "args": {"var": "rows"}, "out": "sources"},
            {"op": "Output", "args": {"vars": ["rows", "sources"]}},
        ]}), encoding="utf-8")
        text, packet = self.read_both("query", "--plan", str(plan), "--include-stale", forbidden=self.hidden)
        self.assertIn("read error: not shown:", text)
        self.assertIn(self.email, packet["stale"][0]["not_shown"])
        text, packet = self.read_both("answer", "--place", "docs:p.md:1-6", forbidden=self.hidden, code=1)
        self.assertIn(self.email, text)
        self.assertEqual(packet["places"], [])
        self.assertIn(self.email, packet["dropped"][0]["why"])

    def test_committed_edit_before_and_after_refused_ingest(self) -> None:
        self.prepare(git=True)
        self.write("p.md", self.changed)
        self.git("commit", "-qam", "edit")
        self.withheld()
        self.absent(self.ingest(code=1) + self.run_script("build"), self.hidden)
        self.withheld()

    def test_edit_without_ingest_and_with_each_sync_mode(self) -> None:
        self.prepare()
        self.write("p.md", self.changed)
        self.withheld()
        for mode in ("manual", "always"):
            self.withheld("--sync", mode)

    def test_pattern_added_after_a_view_was_kept(self) -> None:
        self.prepare()
        # Warm the view with an innocuous excerpt. Only the next paragraph matches.
        self.write("p.md", f"# Refund\n\nRefund at the desk.\n\n{MEMBER}\n")
        self.visible("Refund at the desk.")
        self.settings(PATTERN)
        notice = "p.md line 5: matches the pattern 'member_no' of kb.toml"
        self.withheld(notice=notice)
        self.write("p.md", f"# Refund\n\nRefund costs 900 coins on Maple Street.\n\n{MEMBER}\n")
        self.withheld(notice=notice)

    def test_allowed_document_is_read_and_then_stored(self) -> None:
        self.prepare()
        self.settings(self.allowed)
        self.write("p.md", f"# Refund\n\nRefund costs 900 coins on Maple Street. Contact {MAIL}\n")
        self.visible(MAIL)
        self.ingest()
        self.assertIn(MAIL, " ".join(self.pieces()))
        self.run_script("build")
        for script in ("answer", "query"):
            text, packet = self.read_both(script, "Refund")
            self.assertIn("900 coins", text)
            self.assertIn("900 coins", json.dumps(packet["facts"]))

    def test_stored_number_is_accepted_until_another_value_appears(self) -> None:
        self.settings(self.allowed)
        self.prepare(f"# Refund\n\nRefund costs 100 coins. Call {MOBILE}\n")
        self.settings("")
        self.write("p.md", f"# Refund\n\nRefund costs 100 coins. Call {MOBILE}. Open on weekends.\n")
        self.visible("Open on weekends.")
        self.write("p.md", f"# Refund\n\nRefund costs 900 coins on Maple Street. Call {MOBILE}\n\n{MAIL}\n")
        self.withheld(forbidden=(MAIL, MEMBER, "900 coins", "Maple Street"))


class CodeIsNotLookedAtTest(unittest.TestCase):
    def test_a_code_file_is_stored_and_not_noted(self) -> None:
        from kagkit.application.check_uc import stored_personal
        from kagkit.domain.personal_data import Settings

        rows = [{"source": "app", "text": f'OWNER = "{MAIL}"', "locator_json": '{"path": "owner.py"}'},
                {"source": "docs", "text": MAIL, "locator_json": '{"doc_id": "contacts.md"}'}]
        self.assertEqual(stored_personal(rows, Settings()), [("docs", "contacts.md", "email", 1)])


if __name__ == "__main__":
    unittest.main()
