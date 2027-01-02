"""A document with personal data is told of before it is stored, and no value is ever said again."""

from __future__ import annotations

import io
import json
import os
import shutil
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
from tests.closed_here import CLOSES_FOLDERS, NEVER_CLOSED, open_again, shut  # noqa: E402
from tests.living_codec import rows_here  # noqa: E402
from gungye_wiki.domain.personal_data import find_personal, values_of  # noqa: E402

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
        from gungye_wiki.domain.personal_data import personal_notice

        self.assertEqual(personal_notice([]), "")
        found = [(MAIL, "one\r\ntwo", 3, "email"), (MAIL, "", 4, "member_no"), (MAIL, "last", 5, "email")]
        self.assertEqual(personal_notice(found, 2), "not shown: one two line 3: looks like an e-mail address; "
                         "line 4: matches the pattern 'member_no' of kb.toml; 1 more")

        hidden = [(MAIL, f"{MAIL}.md", 1, "email"), (MAIL, MEMBER, 2, "email")] * 3
        notice = personal_notice(hidden, patterns=(("member_no", "M-[0-9]{8}"),))
        self.assertNotIn(MAIL, notice)
        self.assertNotIn(MEMBER, notice)
        self.assertEqual(notice.count("looks like an e-mail address"), 5)
        self.assertTrue(notice.endswith("; 1 more"))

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
        self.enterContext(mock.patch.dict(os.environ, {"GUNGYE_WIKI_CACHE_DIR": str(self.top / "cache")}))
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
        for file in Path(os.environ["GUNGYE_WIKI_CACHE_DIR"]).rglob("*"):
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


class SnapshotBoundaryTest(unittest.TestCase):
    closed_target = "." + "env"  # Only a dangling link target, never created.

    def setUp(self) -> None:
        from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter
        from gungye_wiki.adapters.fs import LocalFS
        from gungye_wiki.application.cut_files import Cutting, StoredPieces
        from gungye_wiki.domain.model import Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = folder.name
        self.pages = Path(self.folder) / "snapshots"
        self.pages.mkdir()
        self.page = self.pages / "private.txt"
        self.meta = self.pages / "private.txt.meta.json"
        self.page.write_text(f"Refund {MAIL}", encoding="utf-8")
        self.src = Source("pages", "web", "https://shop.example.invalid/public")
        settings = Settings(allowed=frozenset({(self.src.name, self.src.location)}))
        self.stored = StoredPieces(Rows(), settings, ())
        self.adapter = WebEvidenceAdapter(str(self.pages))
        self.fs, self.cutting = LocalFS(), Cutting()
        self.metadata_entry = (self.src.name, "snapshots/private.txt.meta.json")

    def link(self, path: Path, target: str) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("requires symbolic links")
        try:
            path.symlink_to(target.replace("/", os.sep) if os.name == "nt" else target)
        except OSError as exc:
            self.skipTest(f"cannot make a symlink: {exc}")

    def assert_no_metadata_read(self) -> None:
        from gungye_wiki.application.cut_files import cut_snapshots

        with mock.patch.object(self.fs, "read_json") as read:
            cut_snapshots(self.cutting, self.stored, self.src, self.fs, self.folder)
            read.assert_not_called()
        self.assertEqual(self.cutting.pieces, [])

    def test_link_metadata_cannot_override_the_target_url(self) -> None:
        from gungye_wiki.application.cut_files import Cutting, cut_snapshots, original_notice
        from gungye_wiki.domain.model import Anchor

        self.link(self.pages / "latest.txt", self.page.name)
        private = "https://shop.example.invalid/private"
        self.meta.write_text(json.dumps({"url": private}), encoding="utf-8")
        own = self.pages / "latest.txt.meta.json"
        loc = self.adapter.parse(self.src.location + "#Refund")
        gye = Anchor("web", {"snapshot": "latest.txt"})
        for meta, expected in (({}, private), ({"url": self.src.location}, "")):
            with self.subTest(meta=meta):
                own.write_text(json.dumps(meta), encoding="utf-8")
                self.assertEqual(self.adapter.document_of(self.src, loc, gye), expected)
                full, text = self.adapter.read_full(self.src, loc, gye)
                notice = original_notice(self.src, loc, gye, full, text, self.stored.settings, self.stored.personal, adapter=self.adapter)
                self.assertIn("not shown:", notice)
                self.assertNotIn(MAIL, notice)
                cutting = Cutting()
                cut_snapshots(cutting, self.stored, self.src, self.fs, self.folder)
                self.assertEqual(cutting.pieces, [])
                self.assertEqual(cutting.personal, [(self.src.name, private, 1, "email")] * 2)
        self.page.write_text("Refund today.", encoding="utf-8")
        cutting = Cutting()
        cut_snapshots(cutting, self.stored, self.src, self.fs, self.folder)
        self.assertIn("different URLs", cutting.unread[(self.src.name, "snapshots/latest.txt")])

        with self.subTest(target_metadata=False):
            self.meta.unlink()
            src = replace(self.src, location=private)
            self.page.write_text(f"Refund {MAIL}", encoding="utf-8")
            self.assertEqual(self.adapter.document_of(src, loc, gye), "")
            full, text = self.adapter.read_full(src, loc, gye)
            notice = original_notice(src, loc, gye, full, text, self.stored.settings, self.stored.personal, adapter=self.adapter)
            self.assertIn("not shown:", notice)
            self.assertNotIn(MAIL, notice)
            cutting = Cutting()
            cut_snapshots(cutting, self.stored, src, self.fs, self.folder)
            self.assertEqual(cutting.pieces, [])
            self.assertEqual(cutting.personal, [(src.name, private, 1, "email")] * 2)
            self.page.write_text("Refund today.", encoding="utf-8")
            cutting = Cutting()
            cut_snapshots(cutting, self.stored, src, self.fs, self.folder)
            self.assertIn("different URLs", cutting.unread[(src.name, "snapshots/latest.txt")])

    @unittest.skipUnless(CLOSES_FOLDERS, NEVER_CLOSED)
    def test_closed_parent_does_not_prove_a_missing_page(self) -> None:
        from gungye_wiki.adapters.vcs.inside import source_file_name
        from gungye_wiki.domain.model import Anchor

        closed = self.pages / "closed_dir"
        (closed / "sub").mkdir(parents=True)
        loc = self.adapter.parse(self.src.location + "#Refund")
        shut(closed)
        try:
            for name in ("closed_dir/public.txt", "closed_dir/sub/public.txt"):
                candidate = self.pages / name
                self.assertFalse(self.fs.lexists(str(candidate)))
                self.assertEqual(self.adapter._page_document(self.src, candidate, ()), "")
                self.assertEqual(self.adapter.document_of(self.src, loc, Anchor("web", {"snapshot": name})), "")
                self.assertEqual(source_file_name(str(self.pages), name), "")
        finally:
            open_again(closed)

    def test_invalid_or_non_directory_parent_has_no_snapshot_name(self) -> None:
        from gungye_wiki.domain.model import Anchor

        loc = self.adapter.parse(self.src.location + "#Refund")
        for name in ("private.txt/public.txt", "a\x00b.txt"):
            self.assertEqual(self.adapter.document_of(self.src, loc, Anchor("web", {"snapshot": name})), "")

    def test_metadata_directory_is_not_opened(self) -> None:
        self.meta.mkdir()
        self.assert_no_metadata_read()
        self.assertEqual(self.cutting.unread[self.metadata_entry], "it is not a regular file")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "requires named pipes")
    def test_metadata_pipe_is_not_opened(self) -> None:
        try:
            os.mkfifo(self.meta)
        except OSError as exc:
            self.skipTest(f"cannot make a named pipe: {exc}")
        self.assert_no_metadata_read()
        self.assertEqual(self.cutting.unread[self.metadata_entry], "it is not a regular file")

    def test_closed_target_of_metadata_link_is_reported_without_opening_it(self) -> None:
        self.link(self.meta, self.closed_target)
        self.assert_no_metadata_read()
        self.assertIn(self.metadata_entry[1], " ".join(self.cutting.told))

    def test_closed_metadata_of_a_linked_page_outside_the_listing_is_not_opened(self) -> None:
        target = self.pages / "__pycache__" / "private.txt"
        target.parent.mkdir()
        self.page.rename(target)
        self.link(self.pages / "latest.txt", "__pycache__/private.txt")
        self.link(target.parent / self.meta.name, "../" + self.closed_target)
        self.assert_no_metadata_read()
        self.assertIn("snapshots/__pycache__/private.txt.meta.json", " ".join(self.cutting.told))

    def test_valid_metadata_of_a_linked_page_outside_the_listing_is_used(self) -> None:
        from gungye_wiki.application.cut_files import cut_snapshots

        target = self.pages / "__pycache__" / "private.txt"
        target.parent.mkdir()
        self.page.rename(target)
        private = "https://shop.example.invalid/private"
        (target.parent / self.meta.name).write_text(json.dumps({"url": private}), encoding="utf-8")
        self.link(self.pages / "latest.txt", "__pycache__/private.txt")
        cut_snapshots(self.cutting, self.stored, self.src, self.fs, self.folder)
        self.assertEqual(self.cutting.unread, {})
        self.assertEqual(self.cutting.personal, [(self.src.name, private, 1, "email")])
        self.assertEqual(self.cutting.pieces, [])

    def test_metadata_loop_is_unreadable_and_does_not_grant_permission(self) -> None:
        from gungye_wiki.application.cut_files import original_notice
        from gungye_wiki.domain.model import Anchor

        self.link(self.meta, self.meta.name)
        loc = self.adapter.parse(self.src.location + "#Refund")
        gye = Anchor("web", {"snapshot": self.page.name})
        self.assertEqual(self.adapter.document_of(self.src, loc, gye), "")
        full, text = self.adapter.read_full(self.src, loc, gye)
        notice = original_notice(self.src, loc, gye, full, text, self.stored.settings, self.stored.personal, adapter=self.adapter)
        self.assertEqual(notice, "not shown: line 1: looks like an e-mail address")
        self.assertNotIn(MAIL, notice)
        self.assert_no_metadata_read()
        self.assertIn(self.metadata_entry, self.cutting.unread)

    def test_unresolved_page_does_not_inherit_the_public_url(self) -> None:
        from gungye_wiki.adapters.evidence import web_adapter
        from gungye_wiki.application.cut_files import original_notice
        from gungye_wiki.domain.model import Anchor
        from gungye_wiki.domain.not_seen import NAME_OF_ANOTHER_PLACE

        loc = self.adapter.parse(self.src.location + "#Refund")
        gye = Anchor("web", {"snapshot": self.page.name})
        full, text = self.adapter.read_full(self.src, loc, gye)
        with mock.patch.object(web_adapter, "is_inside", side_effect=PermissionError):
            self.assertEqual(self.adapter._page_document(self.src, self.page, ()), "")
            notice = original_notice(self.src, loc, gye, full, text, self.stored.settings, self.stored.personal, adapter=self.adapter)
            self.assertIn("not shown: line 1", notice)
            self.assertNotIn(MAIL, notice)

        resolve = self.fs.resolve_path

        def denied(base: str, rel: str) -> str:
            if Path(base) == self.page:
                raise PermissionError
            return resolve(base, rel)

        with mock.patch.object(self.fs, "resolve_path", side_effect=denied), mock.patch.object(self.fs, "read_text") as read:
            self.assert_no_metadata_read()
            read.assert_not_called()
        self.assertEqual(self.cutting.unread[(self.src.name, "snapshots/private.txt")], NAME_OF_ANOTHER_PLACE)

        settings = replace(self.stored.settings, allowed=frozenset({
            (self.src.name, self.src.location), (self.src.name, "snapshots/public.txt"),
        }))
        stored = replace(self.stored, settings=settings)
        nested = self.pages / "nested" / "public.txt"
        nested.parent.mkdir()
        nested.write_text(full, encoding="utf-8")
        for path in (nested, self.pages / "public.txt"):
            with self.subTest(path=path):
                if path.parent == self.pages:
                    self.link(path, self.page.name)
                candidate = Anchor("web", {"snapshot": path.relative_to(self.pages).as_posix()})
                raw, snippet = self.adapter.read_full(self.src, loc, candidate)
                with mock.patch.object(web_adapter, "is_inside", side_effect=PermissionError):
                    self.assertEqual(self.adapter._page_document(self.src, path, ()), "")
                    self.assertEqual(self.adapter.document_of(self.src, loc, candidate), "")
                    notice = original_notice(self.src, loc, candidate, raw, snippet, settings, stored.personal, adapter=self.adapter)
                    self.assertIn("not shown: line 1", notice)
                    self.assertNotIn(MAIL, notice)

    def test_external_and_dangling_links_are_not_missing_plain_snapshots(self) -> None:
        from gungye_wiki.domain.model import Anchor

        outside = Path(self.folder) / "outside.txt"
        outside.write_text("Refund today.", encoding="utf-8")
        loc = self.adapter.parse(self.src.location + "#Refund")
        for name, target in (("external.txt", "../outside.txt"), ("dangling.txt", "missing.txt")):
            with self.subTest(name=name):
                self.link(self.pages / name, target)
                self.assertEqual(self.adapter.document_of(self.src, loc, Anchor("web", {"snapshot": name})), "")

    def test_dangling_and_looping_links_have_no_resolved_snapshot(self) -> None:
        from gungye_wiki.domain.model import Anchor

        loc = self.adapter.parse(self.src.location + "#Refund")
        for name, target in (("dangling.txt", "missing.txt"), ("loop.txt", "loop.txt")):
            with self.subTest(name=name):
                path = self.pages / name
                self.link(path, target)
                self.assertIsNone(self.adapter._resolved_snapshot(path))
                self.assertEqual(self.adapter._page_document(self.src, path, ()), "")
                self.assertEqual(self.adapter.document_of(self.src, loc, Anchor("web", {"snapshot": name})), "")

    def test_missing_page_under_a_linked_directory_has_no_document_name(self) -> None:
        from gungye_wiki.domain.model import Anchor

        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        (self.pages / "inside").mkdir()
        (Path(self.folder) / "outside").mkdir()
        loc = self.adapter.parse(self.src.location + "#Refund")
        for alias, target in (("linked_dir", "inside"), ("external_dir", "../outside"), ("dangling_dir", "missing")):
            with self.subTest(alias=alias):
                try:
                    (self.pages / alias).symlink_to(target.replace("/", os.sep) if os.name == "nt" else target, target_is_directory=True)
                except OSError as exc:
                    self.skipTest(f"cannot make a symlink: {exc}")
                for leaf in ("public.txt", "nested/public.txt"):
                    gye = Anchor("web", {"snapshot": f"{alias}/{leaf}"})
                    self.assertEqual(self.adapter.document_of(self.src, loc, gye), "")

    def test_missing_page_under_a_plain_directory_keeps_its_name(self) -> None:
        from gungye_wiki.domain.model import Anchor

        loc = self.adapter.parse(self.src.location + "#Refund")
        gye = Anchor("web", {"snapshot": "plain_dir/public.txt"})
        self.assertEqual(self.adapter.document_of(self.src, loc, gye), "snapshots/plain_dir/public.txt")
        (self.pages / "plain_dir").mkdir()
        self.assertEqual(self.adapter.document_of(self.src, loc, gye), "snapshots/plain_dir/public.txt")

    def test_standalone_web_file_keeps_its_own_document_name(self) -> None:
        from gungye_wiki.domain.model import Anchor, Locator, Source

        local_file = Path(self.folder) / "local.txt"
        local_file.write_text("Refund today.", encoding="utf-8")
        src = Source("pages", "web", str(local_file))
        loc = Locator("web", {"fragment": "Refund"})
        gye = Anchor("web", {"snapshot": local_file.name})
        self.assertEqual(self.adapter.document_of(src, loc, gye), str(local_file))

    def test_web_links_use_the_target_permission_even_for_html(self) -> None:
        from gungye_wiki.application.cut_files import cut_snapshots
        from gungye_wiki.domain.model import Anchor, Source

        src = Source("pages", "web", f"https://shop.example.invalid/contact/{MAIL}")
        settings = replace(self.stored.settings, allowed=frozenset({(src.name, "snapshots/public.txt")}))
        stored = replace(self.stored, settings=settings)
        loc = self.adapter.parse(src.location + "#Refund")
        for alias, target in (("public.txt", "private.txt"), ("latest.txt", "raw.html")):
            (self.pages / target).write_text(f"Refund {MOBILE}", encoding="utf-8")
            self.link(self.pages / alias, target)
            gye = Anchor("web", {"snapshot": alias})
            self.assertEqual(self.adapter.document_of(src, loc, gye), f"snapshots/{target}")
        cut_snapshots(self.cutting, stored, src, self.fs, self.folder)
        self.assertEqual(self.cutting.pieces, [])
        self.assertEqual(self.cutting.unread, {})
        self.assertCountEqual(self.cutting.personal, [
            (src.name, "snapshots/private.txt", 1, "kr_mobile"),
            (src.name, "snapshots/private.txt", 1, "kr_mobile"),
            (src.name, "snapshots/raw.html", 1, "kr_mobile"),
        ])

    @unittest.skipIf(os.name == "nt", "backslash is a path separator")
    def test_literal_backslash_in_the_target_name_preserves_its_metadata(self) -> None:
        from gungye_wiki.application.cut_files import cut_snapshots
        from gungye_wiki.domain.model import Anchor

        target = self.pages / r"a\b.txt"
        self.page.rename(target)
        private = "https://shop.example.invalid/private"
        (self.pages / r"a\b.txt.meta.json").write_text(json.dumps({"url": private}), encoding="utf-8")
        self.assertEqual(self.fs.rel_posix(str(self.pages), str(target)), target.name)
        names = [target.name]
        if hasattr(os, "symlink"):
            with self.subTest(link="latest.txt"):
                self.link(self.pages / "latest.txt", target.name)
                names.append("latest.txt")
        loc = self.adapter.parse(self.src.location + "#Refund")
        for name in names:
            self.assertEqual(self.adapter.document_of(self.src, loc, Anchor("web", {"snapshot": name})), private)
        cut_snapshots(self.cutting, self.stored, self.src, self.fs, self.folder)
        self.assertEqual(self.cutting.pieces, [])
        self.assertEqual(self.cutting.personal, [(self.src.name, private, 1, "email")] * len(names))


class OriginalIdentityTest(unittest.TestCase):
    def link(self, path: Path, target: str) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("requires symbolic links")
        try:
            path.symlink_to(target.replace("/", os.sep) if os.name == "nt" else target)
        except OSError as exc:
            self.skipTest(f"cannot make a symlink: {exc}")

    def test_document_link_to_html_still_checks_the_body(self) -> None:
        from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter
        from gungye_wiki.application.cut_files import StoredPieces, original_notice
        from gungye_wiki.domain.model import Anchor, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        with tempfile.TemporaryDirectory() as folder:
            src, adapter = Source("docs", "doc", folder), DocEvidenceAdapter()
            (Path(folder) / "raw.html").write_text(f"# Refund\n\n{MAIL}", encoding="utf-8")
            self.link(Path(folder) / "p.md", "raw.html")
            loc, gye = adapter.parse("p.md#Refund:1"), Anchor("doc", {})
            full, text = adapter.read_full(src, loc, gye)
            self.assertIn(MAIL, full)
            stored = StoredPieces(Rows(), Settings(), ())
            notice = original_notice(src, loc, gye, full, text, stored.settings, stored.personal, adapter=adapter)
            self.assertIn("not shown:", notice)
            self.assertNotIn(MAIL, notice)

            (Path(folder) / "clean.md").write_text("# Refund\n\nRefund today.", encoding="utf-8")
            self.link(Path(folder) / f"{MAIL}.md", "clean.md")
            loc = adapter.parse(f"{MAIL}.md#Refund:1")
            full, text = adapter.read_full(src, loc, gye)
            self.assertNotIn(MAIL, full)
            notice = original_notice(src, loc, gye, full, text, stored.settings, stored.personal, adapter=adapter)
            self.assertIn("not shown:", notice)
            self.assertNotIn(MAIL, notice)

    def test_pack_places_with_personal_aliases_are_hidden_even_for_allowed_targets(self) -> None:
        from gungye_wiki.adapters.fs import LocalFS
        from gungye_wiki.domain.personal_data import Settings
        from scripts import answer

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "clean.md").write_text("Refund today.", encoding="utf-8")
            (root / "contacts.md").write_text(MOBILE, encoding="utf-8")
            self.link(root / f"{MAIL}.py", "clean.md")
            self.link(root / f"{MAIL}.md", "contacts.md")
            ctx = mock.MagicMock()
            ctx.kb_dir, ctx.fs = root, LocalFS()
            ctx.cfg.personal = Settings(allowed=frozenset({("docs", "contacts.md")}))
            ctx.pack.adapter_of.return_value = "doc"
            source = {"name": "docs", "kind": "minutes", "location": folder, "main_branch": None, "settings_json": "{}"}
            unit = ctx.codec.look.return_value.__enter__.return_value
            unit.find.side_effect = lambda table: [source] if table == "source" else []
            with redirect_stdout(io.StringIO()) as out:
                code = answer._places([f"docs:{MAIL}.py:1", f"docs:{MAIL}.md:1"], ctx, "test", True)
            self.assertEqual(code, 1)
            result = json.loads(out.getvalue())
            self.assertEqual(result["places"], [])
            self.assertEqual(len(result["dropped"]), 2)
            for dropped in result["dropped"]:
                self.assertIn("not shown:", dropped["why"])
            for value in (MAIL, MOBILE):
                self.assertNotIn(value, out.getvalue())

    def test_unreadable_design_filename_is_hidden_in_all_three_checks(self) -> None:
        from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter
        from gungye_wiki.adapters.fs import LocalFS
        from gungye_wiki.application.check_uc import _Looked, _look_at
        from gungye_wiki.application.cut_files import StoredPieces
        from gungye_wiki.application.evidence_gate_uc import stale_items
        from gungye_wiki.application.refresh_uc import _Run, _compare_one
        from gungye_wiki.domain.model import Rows, Source
        from gungye_wiki.domain.personal_data import Settings
        from gungye_wiki.domain.stale_note import Compared

        with tempfile.TemporaryDirectory() as folder:
            src, adapter = Source("docs", "design", folder), DesignEvidenceAdapter()
            path = Path(folder) / "old.unit.md"
            path.write_text("# Refund\n\nRefund today.", encoding="utf-8")
            loc = adapter.parse("design:old")
            gye = adapter.anchor(src, loc)
            path.rename(Path(folder) / f"{MAIL}.unit.md").write_bytes(b"\xff")
            ev = {"row_key": "node:x", "seq": 1, "source": "docs", "kind": "design",
                  "locator_json": loc.to_json(), "anchor_json": gye.to_json()}
            rows = Rows({"source": [{"name": "docs", "kind": "design", "location": folder, "main_branch": None, "settings_json": "{}"}]})
            stored = StoredPieces(rows, Settings(), ())
            found = _Looked()
            _look_at(ev, found, "design", adapter, src, stored, "node", {"confidence": "confirmed"})
            run = _Run(rows, Compared(()))
            _compare_one(run, ev, "design", adapter, src, stored)
            pack = mock.Mock()
            pack.adapter_of.return_value = "design"
            problems = stale_items(LocalFS(), rows, pack, {"design": adapter}, [ev], kb_dir=folder)
            for message in (found.moved_on[0], run.unchecked["docs"][1], problems[0][1]):
                self.assertNotIn(MAIL, message)
                self.assertIn("detail withheld (personal data)", message)

    def test_single_file_requires_its_own_name(self) -> None:
        from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter
        from gungye_wiki.domain.model import Anchor, Source

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "private.md"
            path.write_text(f"# Refund\n\n{MAIL}", encoding="utf-8")
            src, adapter = Source("docs", "doc", str(path)), DocEvidenceAdapter()
            gye = Anchor("doc", {})
            wrong = adapter.parse("public.md#Refund:1")
            self.assertEqual(adapter.document_of(src, wrong, gye), "")
            with self.assertRaises(FileNotFoundError):
                adapter.read_full(src, wrong, gye)
            right = adapter.parse("private.md#Refund:1")
            self.assertEqual(adapter.document_of(src, right, gye), path.name)
            self.assertEqual(adapter.read_full(src, right, gye)[1], MAIL)

    def test_linked_sources_check_the_target_on_read_and_ingest(self) -> None:
        from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter
        from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter
        from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter
        from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter
        from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl
        from gungye_wiki.application.cut_files import SourceAt, StoredPieces, original_notice, personal_in
        from gungye_wiki.domain.model import Anchor, Locator, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        for adapter, ext, citation, header in (
            (DocEvidenceAdapter(), "md", "public.md#Refund:1", "# Refund\n\n"),
            (DesignEvidenceAdapter(), "unit.md", "jira:SHOP-1", "# Refund\nticket_key: SHOP-1\n\n"),
            (LawEvidenceAdapter(), "md", "환불규정 제1조", "# 환불규정\n## 제1조\n"),
            (PaperEvidenceAdapter(), "txt", "public.txt#p1:1", "[[page 1]]\n"),
        ):
            with self.subTest(kind=adapter.kind), tempfile.TemporaryDirectory() as folder:
                alias, target = f"public.{ext}", f"private.{ext}"
                (Path(folder) / target).write_text(header + MAIL, encoding="utf-8")
                try:
                    (Path(folder) / alias).symlink_to(target)
                except OSError as exc:
                    self.skipTest(f"cannot make a symlink: {exc}")
                src = Source("docs", adapter.kind, folder)
                settings = Settings(allowed=frozenset({(src.name, alias)}))
                stored = StoredPieces(Rows(), settings, ())
                loc, gye = adapter.parse(citation), Anchor(adapter.kind, {})
                if adapter.kind != "doc":
                    loc = Locator(adapter.kind, {**loc.data, "file": alias})
                full, text = adapter.read_full(src, loc, gye)
                self.assertIn(MAIL, full)
                self.assertEqual(adapter.document_of(src, loc, gye), target)
                notice = original_notice(src, loc, gye, full, text, settings, stored.personal, adapter=adapter)
                self.assertIn(f"not shown: {target} line ", notice)
                self.assertNotIn(MAIL, notice)
                at = SourceAt(src, adapter.kind, mock.Mock(wraps=NoneVersionControl()), "", {})
                self.assertEqual(personal_in(stored, at, alias, "", full), [(src.name, target, len(full.splitlines()), "email")])

    def test_fenced_heading_move_does_not_repeat_the_new_parent(self) -> None:
        from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter
        from gungye_wiki.application.cut_files import StoredPieces, screened_drift, sha256_text
        from gungye_wiki.domain.model import Anchor, DriftStatus, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        with tempfile.TemporaryDirectory() as folder:
            src, adapter = Source("docs", "doc", folder), DocEvidenceAdapter()
            text = "Refund today."
            path = Path(folder) / "p.md"
            path.write_text(f"## Contact {MAIL}\n\n~~~\n# Code\n\n{text}\n\n~~~\n", encoding="utf-8")
            loc = adapter.parse("p.md#Code:1")
            gye = Anchor("doc", {"sha256": sha256_text(text)})
            raw = adapter.is_current(src, loc, gye)
            self.assertEqual(raw.status, DriftStatus.MOVED)
            self.assertIn(MAIL, raw.detail)
            drift, notice = screened_drift("doc", adapter, src, loc, gye, raw, StoredPieces(Rows(), Settings(), ()), detail_with_notice=True)
            self.assertEqual(drift.status, DriftStatus.CHANGED)
            self.assertIsNone(drift.new_anchor)
            self.assertIn("not shown:", notice)
            self.assertNotIn(MAIL, str(drift))

    def test_design_move_to_a_personal_filename_is_withheld_even_with_a_clean_body(self) -> None:
        from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter
        from gungye_wiki.application.cut_files import StoredPieces, screened_drift
        from gungye_wiki.domain.model import DriftStatus, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        for body in ("Refund today.", MOBILE):
            with self.subTest(body=body), tempfile.TemporaryDirectory() as folder:
                src, adapter = Source("docs", "design", folder), DesignEvidenceAdapter()
                path = Path(folder) / "old.unit.md"
                path.write_text(f"# Refund\n\n{body}", encoding="utf-8")
                loc = adapter.parse("design:old")
                gye = adapter.anchor(src, loc)
                path.rename(Path(folder) / f"{MAIL}.unit.md")
                raw = adapter.is_current(src, loc, gye)
                self.assertEqual(raw.status, DriftStatus.MOVED)
                drift, notice = screened_drift("design", adapter, src, loc, gye, raw, StoredPieces(Rows(), Settings(), ()))
                self.assertEqual(drift.status, DriftStatus.CHANGED)
                self.assertIsNone(drift.new_locator)
                self.assertIsNone(drift.new_anchor)
                self.assertIn("not shown:", notice)
                for value in (MAIL, MOBILE):
                    self.assertNotIn(value, str(drift) + notice)

    def test_new_law_with_personal_data_does_not_replace_the_old_citation(self) -> None:
        from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter
        from gungye_wiki.application.cut_files import StoredPieces, screened_drift
        from gungye_wiki.application.view_uc import View, _Inspection, warnings_of_rows
        from gungye_wiki.application.wiki_reads import Wiki
        from gungye_wiki.domain.answer_schema import EvidencePin, _Page
        from gungye_wiki.domain.model import DriftStatus, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        with tempfile.TemporaryDirectory() as folder:
            src, adapter = Source("docs", "law", folder), LawEvidenceAdapter()
            (Path(folder) / "old.md").write_text("# 환불규정\neffective_from: 2021-01-01\nversion: v1\n## 제1조\nRefund.", encoding="utf-8")
            loc = adapter.parse("환불규정 제1조")
            gye = adapter.anchor(src, loc)
            (Path(folder) / "new.md").write_text(
                f"# 개정규정 {MAIL}\namends: 환불규정\neffective_from: 2022-01-01\nversion: v2\n## 제1조\n{MOBILE}", encoding="utf-8")
            raw = adapter.is_current(src, loc, gye)
            self.assertEqual(raw.status, DriftStatus.SUPERSEDED)
            stored = StoredPieces(Rows(), Settings(), ())
            drift, notice = screened_drift("law", adapter, src, loc, gye, raw, stored)
            self.assertEqual((drift.status, notice), (DriftStatus.SUPERSEDED, ""))
            self.assertIsNone(drift.new_anchor)
            self.assertIsNone(drift.new_locator)
            self.assertIn("not shown:", drift.detail)
            pack, store = mock.Mock(), mock.Mock()
            pack.adapter_of.return_value = "law"
            store.passages_in.return_value = []
            sources, adapters = {"docs": src}, {"law": adapter}
            ev = {"row_key": "node:x", "seq": 1, "source": "docs", "kind": "law",
                  "locator_json": loc.to_json(), "anchor_json": gye.to_json()}
            store.evidence.return_value = [ev]
            view = View(Rows())
            inspection = _Inspection(view, pack, {"law": adapter}, sources, None, lambda *_: {}, stored)
            inspection.check("evidence", "node:x", 1, "law", ev, precomputed_key=("docs", "law", "", ""))
            self.assertEqual(view.superseded, {("node:x", 1): ""})
            warnings = warnings_of_rows((), {}, {"node:x": {"1": view.superseded[("node:x", 1)]}}, ["node:x"])
            self.assertIn(" (새 인용 가림)", warnings[0])
            self.assertNotIn("->", warnings[0])
            pin = EvidencePin("docs", "law", "환불규정 제1조", version="v1", drift_status="superseded", superseded_by="")
            self.assertEqual(_Page.version_of(pin), "v1 [superseded]")
            self.assertEqual(_Page.version_of(replace(pin, superseded_by="v2")), "v1 [superseded -> v2]")
            wiki = Wiki(store, pack, sources, adapters, mock.Mock(), {}, (), None, {})
            self.assertEqual(wiki.citation(ev), adapter.format(loc, gye))
            self.assertFalse(wiki.is_in_force("x"))
            checked = replace(wiki, superseded=view.superseded)
            self.assertEqual(checked.citation(ev), adapter.format(loc, gye))
            self.assertFalse(checked.is_in_force("x"))
            for value in (MAIL, MOBILE):
                self.assertNotIn(value, str(drift) + str(view.superseded) + wiki.citation(ev))


class ScreenedReadTest(unittest.TestCase):
    def test_web_proof_and_fragment_use_one_read(self) -> None:
        from gungye_wiki.adapters.evidence import web_adapter
        from gungye_wiki.domain.model import Anchor, DriftStatus, Locator, Source

        adapter = web_adapter.WebEvidenceAdapter()
        src = Source("pages", "web", "https://shop.example.invalid/refund.html")
        loc = Locator("web", {"url": src.location, "fragment": "Refund"})
        raw = "Refund today.\n\nMore."
        gye = Anchor("web", {"sha256": web_adapter.text_sha256(raw)})
        with mock.patch.object(adapter, "_page", return_value=Path("page.txt")):
            for read in (adapter.read_full, adapter.is_current):
                with self.subTest(read=read.__name__), mock.patch.object(web_adapter, "read_text", side_effect=[raw, f"Refund {MAIL}"]) as opened:
                    result = read(src, loc, gye)
                    opened.assert_called_once_with(Path("page.txt"))
                    if read == adapter.read_full:
                        self.assertEqual(result, (raw, "Refund today."))
                    else:
                        assert isinstance(result, web_adapter.Drift)
                        self.assertEqual(result.status, DriftStatus.SAME)

    def test_cached_excerpt_is_withheld_when_another_paragraph_gains_personal_data(self) -> None:
        from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter
        from gungye_wiki.application.query_uc import _text_of
        from gungye_wiki.domain.model import DriftStatus, Source

        with tempfile.TemporaryDirectory() as folder:
            adapter = DocEvidenceAdapter(revision_port=mock.Mock(current_revision=mock.Mock(return_value=None)))
            src = Source("docs", "doc", folder)
            path = Path(folder) / "p.md"
            excerpt = "Refund costs 100 coins."
            original = f"# Refund\n\n{excerpt}\n"
            path.write_text(original, encoding="utf-8")
            loc = adapter.parse("p.md#Refund:1")
            gye = adapter.anchor(src, loc)
            path.write_text(original + f"\n# Contact\n\n{MAIL}\n", encoding="utf-8")
            self.assertEqual(adapter.is_current(src, loc, gye).status, DriftStatus.SAME)
            for cached in (excerpt, None):
                with self.subTest(cached=cached):
                    cache = mock.Mock()
                    cache.get.return_value = cached
                    text, notice = _text_of((adapter, src, loc, gye), cache)
                    cache.get.assert_called_once()
                    cache.put.assert_not_called()
                    self.assertEqual(text, "")
                    self.assertIn("not shown: p.md line 7", notice)
                    self.assertNotIn(MAIL, notice)

    def test_unverified_cache_entries_are_read_again_and_hashless_text_is_never_kept(self) -> None:
        import hashlib

        from gungye_wiki.application.query_uc import _matches_anchor, _text_of
        from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Source

        adapter, cache = mock.Mock(), mock.Mock()
        adapter.document_of.return_value = "p.md"
        src = Source("docs", "doc", "here")
        loc = Locator("doc", {"doc_id": "p.md"})
        good = "Refund today."
        adapter.is_current.return_value = Drift(status=DriftStatus.SAME, detail="")
        adapter.read_full.return_value = (good, good)
        cache.get.return_value = "Changed text"
        gye = Anchor("doc", {"sha256": hashlib.sha256(good.encode()).hexdigest()})
        self.assertEqual(_text_of((adapter, src, loc, gye), cache), (good, ""))
        adapter.read_full.assert_called_once_with(src, loc, gye)
        cache.reset_mock()
        empty = Anchor("doc", {})
        self.assertFalse(_matches_anchor(loc, empty, good, good))
        self.assertEqual(_text_of((adapter, src, loc, empty), cache), (good, ""))
        adapter.read_full.return_value = (MAIL, MAIL)
        text, why = _text_of((adapter, src, loc, empty), cache)
        self.assertEqual(text, "")
        self.assertIn("not shown: p.md line 1", why)
        cache.put.assert_not_called()

    def test_empty_document_never_selects_a_sibling(self) -> None:
        from gungye_wiki.adapters.store.stored import _in_documents

        row = {"locator_json": '{"file":"public.md"}', "anchor_json": "{}"}
        self.assertFalse(_in_documents(row, {""}))
        self.assertFalse(_in_documents(row, {"snapshots/"}))
        self.assertFalse(_in_documents(row, {"snapshots/", "private.md"}))
        page = {"locator_json": "{}", "anchor_json": '{"snapshot":"p.txt"}'}
        self.assertTrue(_in_documents(page, {"snapshots/p.txt"}))
        self.assertFalse(_in_documents(row, {"", "private.md"}))
        self.assertTrue(_in_documents(row, {"public.md"}))

    def test_hand_cited_documents_use_only_their_own_permission(self) -> None:
        from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter
        from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter
        from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter
        from gungye_wiki.application.cut_files import StoredPieces, original_notice
        from gungye_wiki.domain.model import Anchor, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        cases = (
            (LawEvidenceAdapter(), "환불규정 제1조", "refund_act.md", "# 환불규정\n## 제1조\n", "# 공개규정\n## 제1조\n"),
            (DesignEvidenceAdapter(), "jira:SHOP-1", "shop-1.unit.md", "# Shop\nticket_key: SHOP-1\n\n", "# Public\nticket_key: PUB-2\n\n"),
            (PaperEvidenceAdapter(), "paper_v1.txt#p1:1", "paper_v1.txt", "[[page 1]]\n", "[[page 1]]\n"),
        )
        for adapter, citation, file, header, other in cases:
            with self.subTest(file=file), tempfile.TemporaryDirectory() as folder:
                public = "public." + file.split(".", 1)[1]
                (Path(folder) / public).write_text(other + MAIL, encoding="utf-8")
                (Path(folder) / file).write_text(header + MAIL, encoding="utf-8")
                src = Source("docs", adapter.kind, folder)
                loc, gye = adapter.parse(citation), Anchor(adapter.kind, {})
                self.assertEqual(adapter.document_of(src, loc, gye), file)
                full, snippet = adapter.read_full(src, loc, gye)
                rows = Rows({"chunk": [{
                    "chunk_id": "chk.1", "source": "docs", "locator_json": json.dumps({"file": public}),
                    "anchor_json": "{}", "parent_id": None, "text": MAIL,
                }]})
                for allowed in (public, file):
                    settings = Settings(allowed=frozenset({("docs", allowed)}))
                    stored = StoredPieces(rows, settings, ())
                    notice = original_notice(src, loc, gye, full, snippet, settings, stored.personal, adapter=adapter)
                    if allowed == file:
                        self.assertEqual(notice, "")
                    else:
                        self.assertIn(f"not shown: {file} line ", notice)
                        self.assertNotIn(MAIL, notice)

    def test_web_permission_follows_the_snapshot_metadata_instead_of_the_cited_url(self) -> None:
        from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter
        from gungye_wiki.application.cut_files import StoredPieces, original_notice
        from gungye_wiki.domain.model import Anchor, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        public = "https://shop.example.invalid/public"
        private = "https://shop.example.invalid/private"
        src = Source("pages", "web", public)
        settings = Settings(allowed=frozenset({("pages", public)}))
        stored = StoredPieces(Rows(), settings, ())
        with tempfile.TemporaryDirectory() as folder:
            adapter = WebEvidenceAdapter(folder)
            loc = adapter.parse(public + "#Refund")
            for name, url in (("public.txt", public), ("private.txt", private)):
                path = Path(folder) / name
                path.write_text(f"Refund {MAIL}", encoding="utf-8")
                Path(f"{path}.meta.json").write_text(json.dumps({"url": url}), encoding="utf-8")
                gye = Anchor("web", {"snapshot": name})
                full, text = adapter.read_full(src, loc, gye)
                notice = original_notice(src, loc, gye, full, text, settings, stored.personal, adapter=adapter)
                if name == "public.txt":
                    self.assertEqual(notice, "")
                else:
                    self.assertIn(f"not shown: {private} line 1", notice)
                    self.assertNotIn(MAIL, notice)

            private_meta = Path(folder) / "private.txt.meta.json"
            private_anc = Anchor("web", {"snapshot": "private.txt"})

            def check_fallback() -> None:
                full, text = adapter.read_full(src, loc, private_anc)
                notice = original_notice(src, loc, private_anc, full, text, settings, stored.personal, adapter=adapter)
                self.assertEqual(notice, "not shown: line 1: looks like an e-mail address")
                self.assertNotIn(MAIL, notice)
                self.assertNotIn("outside.example.invalid", notice)

            for contents in ("{broken", "[1]", '{"url": null}', '{"url": ""}', '{"url": "   "}'):
                with self.subTest(contents=contents):
                    private_meta.write_text(contents, encoding="utf-8")
                    check_fallback()
            private_meta.write_text('{"retrieved_at": "2026-12-21"}', encoding="utf-8")
            self.assertEqual(adapter.document_of(src, loc, private_anc), public)
            if hasattr(os, "symlink"):
                with self.subTest(link="outside"), tempfile.TemporaryDirectory() as other:
                    outside = Path(other) / "outside.json"
                    outside.write_text('{"url": "https://outside.example.invalid/secret"}', encoding="utf-8")
                    private_meta.unlink()
                    try:
                        private_meta.symlink_to(outside)
                    except OSError as exc:
                        self.skipTest(f"cannot make a symlink: {exc}")
                    with mock.patch("gungye_wiki.adapters.evidence.web_adapter.read_json") as read:
                        check_fallback()
                        read.assert_not_called()

    def test_cut_snapshots_rejects_unusable_metadata_before_storing_a_page(self) -> None:
        from gungye_wiki.adapters.fs import LocalFS
        from gungye_wiki.application.cut_files import Cutting, StoredPieces, cut_snapshots
        from gungye_wiki.domain.model import Rows, Source
        from gungye_wiki.domain.not_seen import NAME_OF_ANOTHER_PLACE
        from gungye_wiki.domain.personal_data import Settings

        src = Source("pages", "web", "https://shop.example.invalid/public")
        stored = StoredPieces(Rows(), Settings(allowed=frozenset({(src.name, src.location)})), ())
        fs = LocalFS()
        with tempfile.TemporaryDirectory() as folder:
            pages = Path(folder) / "snapshots"
            pages.mkdir()
            (pages / "private.txt").write_text(f"Refund {MAIL}", encoding="utf-8")
            meta = pages / "private.txt.meta.json"
            key = (src.name, "snapshots/private.txt.meta.json")
            for contents in ("{broken", "[1]", '{"url": null}', '{"url": ""}', '{"url": "   "}'):
                with self.subTest(contents=contents):
                    meta.write_text(contents, encoding="utf-8")
                    cutting = Cutting()
                    cut_snapshots(cutting, stored, src, fs, folder)
                    self.assertIn(key, cutting.unread)
                    self.assertEqual(cutting.pieces, [])
            if hasattr(os, "symlink"):
                with self.subTest(link="outside"):
                    outside = Path(folder) / "outside.json"
                    outside.write_text('{"url": "https://outside.example.invalid/secret"}', encoding="utf-8")
                    meta.unlink()
                    try:
                        meta.symlink_to(outside)
                    except OSError as exc:
                        self.skipTest(f"cannot make a symlink: {exc}")
                    cutting = Cutting()
                    with mock.patch.object(fs, "read_json") as read:
                        cut_snapshots(cutting, stored, src, fs, folder)
                        read.assert_not_called()
                    self.assertEqual(cutting.unread, {key: NAME_OF_ANOTHER_PLACE})
                    self.assertEqual(cutting.pieces, [])
                    self.assertNotIn("outside.example.invalid", str(cutting))
                    self.assertNotIn(MAIL, str(cutting))

    @unittest.skipUnless(hasattr(os, "symlink"), "requires symbolic links")
    def test_dangling_snapshot_metadata_cannot_use_the_public_url(self) -> None:
        from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter
        from gungye_wiki.adapters.fs import LocalFS
        from gungye_wiki.application.cut_files import Cutting, StoredPieces, cut_snapshots, original_notice
        from gungye_wiki.domain.model import Anchor, Rows, Source
        from gungye_wiki.domain.not_seen import NAME_OF_ANOTHER_PLACE
        from gungye_wiki.domain.personal_data import Settings

        src = Source("pages", "web", "https://shop.example.invalid/public")
        settings = Settings(allowed=frozenset({(src.name, src.location)}))
        stored = StoredPieces(Rows(), settings, ())
        for external in (True, False):
            with self.subTest(external=external), tempfile.TemporaryDirectory() as folder:
                pages = Path(folder) / "snapshots"
                pages.mkdir()
                (pages / "private.txt").write_text(f"Refund {MAIL}", encoding="utf-8")
                meta = pages / "private.txt.meta.json"
                missing_outside = Path(folder) / "missing_outside.json"
                try:
                    meta.symlink_to(missing_outside if external else "missing_inside.meta.json")
                except OSError as exc:
                    self.skipTest(f"cannot make a symlink: {exc}")
                adapter = WebEvidenceAdapter(str(pages))
                loc, gye = adapter.parse(src.location + "#Refund"), Anchor("web", {"snapshot": "private.txt"})
                full, text = adapter.read_full(src, loc, gye)
                with mock.patch("gungye_wiki.adapters.evidence.web_adapter.read_json") as read:
                    notice = original_notice(src, loc, gye, full, text, settings, stored.personal, adapter=adapter)
                    read.assert_not_called()
                self.assertEqual(notice, "not shown: line 1: looks like an e-mail address")
                self.assertNotIn(MAIL, notice)
                fs, cutting = LocalFS(), Cutting()
                key = (src.name, "snapshots/private.txt.meta.json")
                with mock.patch.object(fs, "read_json", wraps=fs.read_json) as read_meta:
                    cut_snapshots(cutting, stored, src, fs, folder)
                    if external:
                        read_meta.assert_not_called()
                        self.assertEqual(cutting.unread, {key: NAME_OF_ANOTHER_PLACE})
                    else:
                        self.assertIn(key, cutting.unread)
                self.assertEqual(cutting.pieces, [])

    @unittest.skipUnless(hasattr(os, "symlink"), "requires symbolic links")
    def test_snapshot_link_inherits_the_target_metadata(self) -> None:
        from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter
        from gungye_wiki.adapters.fs import LocalFS
        from gungye_wiki.application.cut_files import Cutting, StoredPieces, cut_snapshots, original_notice
        from gungye_wiki.domain.model import Anchor, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        src = Source("pages", "web", "https://shop.example.invalid/public")
        private = "https://shop.example.invalid/private"
        settings = Settings(allowed=frozenset({(src.name, src.location)}))
        stored = StoredPieces(Rows(), settings, ())
        with tempfile.TemporaryDirectory() as folder:
            pages = Path(folder) / "snapshots"
            pages.mkdir()
            (pages / "private.txt").write_text(f"Refund {MAIL}", encoding="utf-8")
            (pages / "private.txt.meta.json").write_text(json.dumps({"url": private}), encoding="utf-8")
            try:
                (pages / "latest.txt").symlink_to("private.txt")
            except OSError as exc:
                self.skipTest(f"cannot make a symlink: {exc}")
            adapter = WebEvidenceAdapter(str(pages))
            loc, gye = adapter.parse(src.location + "#Refund"), Anchor("web", {"snapshot": "latest.txt"})
            self.assertEqual(adapter.document_of(src, loc, gye), private)
            full, text = adapter.read_full(src, loc, gye)
            notice = original_notice(src, loc, gye, full, text, settings, stored.personal, adapter=adapter)
            self.assertIn(f"not shown: {private} line 1", notice)
            self.assertNotIn(MAIL, notice)
            cutting = Cutting()
            cut_snapshots(cutting, stored, src, LocalFS(), folder)
            self.assertEqual(cutting.pieces, [])
            self.assertEqual(cutting.personal, [(src.name, private, 1, "email")] * 2)

    def test_unresolvable_metadata_is_not_opened_or_checked_as_a_file(self) -> None:
        from gungye_wiki.adapters.evidence import web_adapter
        from gungye_wiki.domain.model import Source

        with tempfile.TemporaryDirectory() as folder:
            page = Path(folder).resolve() / "private.txt"
            page.write_text("Refund", encoding="utf-8")
            meta = Path(f"{page}.meta.json")
            meta.write_text("{}", encoding="utf-8")
            src = Source("pages", "web", "https://shop.example.invalid/public")
            adapter = web_adapter.WebEvidenceAdapter(folder)
            inside = web_adapter.is_inside

            def resolve(base: Path, candidate: Path) -> bool:
                if candidate == meta:
                    raise PermissionError
                return inside(base, candidate)

            with (mock.patch.object(web_adapter, "is_inside", side_effect=resolve),
                  mock.patch.object(web_adapter, "isfile") as is_file,
                  mock.patch.object(web_adapter, "read_json") as read):
                self.assertEqual(adapter._page_document(src, page, ()), "")
                is_file.assert_not_called()
                read.assert_not_called()

    def test_web_fragment_without_a_url_still_screens_an_html_page(self) -> None:
        from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter
        from gungye_wiki.application.cut_files import StoredPieces, original_notice
        from gungye_wiki.domain.model import Anchor, Locator, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        src = Source("pages", "web", "https://shop.example.invalid/refund.html")
        stored = StoredPieces(Rows(), Settings(), ())
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "private.txt").write_text(f"Refund {MAIL}", encoding="utf-8")
            adapter = WebEvidenceAdapter(folder)
            loc, gye = Locator("web", {"fragment": "Refund"}), Anchor("web", {"snapshot": "private.txt"})
            full, text = adapter.read_full(src, loc, gye)
            notice = original_notice(src, loc, gye, full, text, stored.settings, stored.personal, adapter=adapter)
            self.assertIn(f"not shown: {src.location} line 1", notice)
            self.assertNotIn(MAIL, notice)

    def test_paper_review_and_view_use_the_file_read_without_the_old_hash(self) -> None:
        from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter, text_sha256
        from gungye_wiki.application.changed_evidence_uc import Compared, _piece
        from gungye_wiki.application.cut_files import StoredPieces
        from gungye_wiki.application.view_uc import View, _Inspection
        from gungye_wiki.domain.model import Anchor, DriftStatus, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        with tempfile.TemporaryDirectory() as folder:
            allowed = "[[page 1]]\nRefund today."
            (Path(folder) / "refund_v1.md").write_text(allowed, encoding="utf-8")
            (Path(folder) / "refund_v1.txt").write_text(f"[[page 1]]\nRefund {MAIL}", encoding="utf-8")
            adapter, src = PaperEvidenceAdapter(), Source("docs", "paper", folder)
            loc = adapter.parse("refund#p1:1")
            gye = Anchor("paper", {"version": "v1", "sha256": text_sha256(allowed), "paragraph_sha256": "0" * 64})
            self.assertEqual(adapter.document_of(src, loc, gye), "refund_v1.md")
            self.assertEqual(adapter.document_of(src, loc, gye.file_alone()), "refund_v1.txt")
            drift = adapter.is_current(src, loc, gye)
            self.assertEqual(drift.status, DriftStatus.CHANGED)
            settings = Settings(allowed=frozenset({("docs", "refund_v1.md")}))
            rows, pack = Rows(), mock.Mock()
            pack.adapter_of.return_value = "paper"
            stored = StoredPieces(rows, settings, ())
            ev = {"source": "docs", "kind": "paper", "seq": 1, "locator_json": loc.to_json(), "anchor_json": gye.to_json()}
            found = Compared(drift, adapter, "paper", src, loc, gye)
            piece = _piece(mock.Mock(), rows, pack, {"paper": adapter}, ev, found, folder, stored)
            self.assertIsNone(piece.now)
            self.assertIn("not shown: refund_v1.txt line 2", piece.why)
            view = View(rows)
            inspection = _Inspection(view, pack, {"paper": adapter}, {"docs": src}, None, lambda *_: {}, stored)
            inspection.check("evidence", "node:x", 1, "paper", ev, precomputed_key=("docs", "paper", "", ""))
            stale = view.stale["node:x"][0]
            self.assertEqual(stale["current"], "")
            self.assertIn("not shown: refund_v1.txt line 2", stale["not_shown"])

    def test_gate_checks_the_moved_target_and_preserves_a_deleted_section_diagnosis(self) -> None:
        from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter
        from gungye_wiki.adapters.fs import LocalFS
        from gungye_wiki.application.evidence_gate_uc import stale_items
        from gungye_wiki.domain.model import DriftStatus, Rows, Source

        with tempfile.TemporaryDirectory() as folder:
            adapter, src = DocEvidenceAdapter(), Source("docs", "doc", folder)
            pack = mock.Mock()
            pack.adapter_of.return_value = "doc"
            rows = Rows({"source": [{"name": "docs", "kind": "doc", "location": folder, "main_branch": None, "settings_json": "{}"}]})
            path = Path(folder) / "p.md"
            path.write_text("# Refund\n\nEarlier.\n\nRefund today.\n", encoding="utf-8")
            loc = adapter.parse("p.md#Refund:2")
            gye = adapter.anchor(src, loc)
            ev = {"source": "docs", "kind": "doc", "locator_json": loc.to_json(), "anchor_json": gye.to_json()}

            def problems() -> list:
                return stale_items(LocalFS(), rows, pack, {"doc": adapter}, [ev], kb_dir=folder)

            path.write_text("# Refund\n\nRefund today.\n", encoding="utf-8")
            self.assertEqual(adapter.is_current(src, loc, gye).status, DriftStatus.MOVED)
            self.assertEqual(problems(), [])
            path.write_text("# Other\n\nGone.\n", encoding="utf-8")
            self.assertIn("evidence is changed at the source", problems()[0][1])
            path.write_text(f"# Refund\n\n{MAIL}\n\nRefund today.\n", encoding="utf-8")
            self.assertEqual(adapter.is_current(src, loc, gye).status, DriftStatus.SAME)
            self.assertIn("not shown: p.md line 3", problems()[0][1])

    def test_personal_url_needs_a_real_snapshot_name(self) -> None:
        from gungye_wiki.adapters.evidence.web_adapter import WebEvidenceAdapter
        from gungye_wiki.application.cut_files import personal_document
        from gungye_wiki.domain.model import Anchor, Locator, Source
        from gungye_wiki.domain.personal_data import Settings

        url = f"https://shop.example.invalid/contact/{MAIL}"
        src, loc, gye = Source("pages", "web", url), Locator("web", {"url": url}), Anchor("web", {})
        self.assertEqual(personal_document(loc, gye, Settings()), "")
        with tempfile.TemporaryDirectory() as folder:
            adapter = WebEvidenceAdapter(folder)
            self.assertEqual(personal_document(loc, gye, Settings(), src, adapter=adapter), "")
            public = adapter.parse("https://shop.example.invalid/public#Refund")
            for data, expected in (({}, ""), ({"snapshot": "../public.txt"}, ""), ({"snapshot": "p.txt"}, "snapshots/p.txt")):
                with self.subTest(data=data):
                    unresolved = Anchor("web", data)
                    self.assertEqual(adapter.document_of(src, public, unresolved), expected)
                    self.assertEqual(personal_document(public, unresolved, Settings()), expected)
            page = Path(folder) / "nested" / "p.txt"
            page.parent.mkdir()
            page.write_text("Refund", encoding="utf-8")
            self.assertEqual(personal_document(loc, gye, Settings(), src, adapter=adapter), "snapshots/nested/p.txt")

    def test_version_identifies_the_file_even_without_a_hash(self) -> None:
        from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter
        from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter
        from gungye_wiki.domain.model import Anchor, Source

        for adapter, citation, ext in ((LawEvidenceAdapter(), "환불규정 제1조", "md"), (PaperEvidenceAdapter(), "refund#p1:1", "txt")):
            with self.subTest(kind=adapter.kind), tempfile.TemporaryDirectory() as folder:
                src, loc = Source("docs", adapter.kind, folder), adapter.parse(citation)
                for n in (1, 2):
                    heading = f"# 환불규정\neffective_from: 202{n}-01-01\nversion: v{n}\n## 제1조\n" if ext == "md" else "[[page 1]]\n"
                    (Path(folder) / f"refund_v{n}.{ext}").write_text(heading + f"Refund {n}", encoding="utf-8")
                for n in (1, 2):
                    version = {"version": f"v{n}", "effective_from": f"202{n}-01-01"}
                    gye = Anchor(adapter.kind, {**version, "sha256": "old"})
                    bare = gye.file_alone()
                    self.assertEqual(bare.data, version)
                    self.assertIn(f"Refund {n}", adapter.read_full(src, loc, bare)[1])
                    self.assertEqual(adapter.document_of(src, loc, gye), f"refund_v{n}.{ext}")

    def test_a_supplied_file_cannot_lend_its_permission_to_the_resolved_file(self) -> None:
        from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter
        from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter
        from gungye_wiki.application.cut_files import StoredPieces, original_notice
        from gungye_wiki.domain.model import Anchor, Locator, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        for adapter, citation, file, header in (
            (LawEvidenceAdapter(), "환불규정 제1조", "private.md", "# 환불규정\n## 제1조\n"),
            (DesignEvidenceAdapter(), "jira:SHOP-1", "private.unit.md", "# Shop\nticket_key: SHOP-1\n\n"),
        ):
            with self.subTest(kind=adapter.kind), tempfile.TemporaryDirectory() as folder:
                (Path(folder) / file).write_text(header + MAIL, encoding="utf-8")
                public = file.replace("private", "public")
                src = Source("docs", adapter.kind, folder)
                settings = Settings(allowed=frozenset({("docs", public)}))
                stored = StoredPieces(Rows(), settings, ())
                for field in ("locator", "anchor"):
                    data = dict(adapter.parse(citation).data)
                    if field == "locator":
                        data["file"] = public
                    loc = Locator(adapter.kind, data)
                    gye = Anchor(adapter.kind, {"file": public} if field == "anchor" else {})
                    full, text = adapter.read_full(src, loc, gye)
                    self.assertIn(MAIL, text)
                    self.assertEqual(adapter.document_of(src, loc, gye), file)
                    notice = original_notice(src, loc, gye, full, text, settings, stored.personal, adapter=adapter)
                    self.assertIn(f"not shown: {file} line ", notice)
                    self.assertNotIn(MAIL, notice)

    def test_a_move_checks_the_target_anchor_and_rejects_a_second_change(self) -> None:
        from gungye_wiki.application.cut_files import StoredPieces, screened_drift, sha256_text
        from gungye_wiki.domain.lesson_files import LESSONS
        from gungye_wiki.domain.model import Anchor, Drift, DriftStatus, Locator, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        src = Source("docs", "doc", "here")
        loc = Locator("doc", {"doc_id": "p.md", "paragraph": 1})
        moved = Locator("doc", {**loc.data, "paragraph": 2})
        old = Anchor("doc", {"sha256": sha256_text("Refund")})
        target = Anchor("doc", {**old.data, "revision": "2"})
        drift = Drift(DriftStatus.MOVED, new_locator=moved, new_anchor=target)
        adapter = mock.Mock()
        adapter.document_of.return_value = "p.md"
        stored = StoredPieces(Rows(), Settings(), ())
        for text, status in (("Refund", DriftStatus.MOVED), ("Other", DriftStatus.CHANGED)):
            adapter.read_full.return_value = (text, text)
            result, _ = screened_drift("doc", adapter, src, loc, old, drift, stored)
            adapter.read_full.assert_called_with(src, moved, target)
            self.assertEqual(result.status, status)
        lesson = Locator(LESSONS, {"path": "lessons.md", "line": 1})
        next_lesson = Locator(LESSONS, {"path": "lessons.md", "line": 2})
        expected = Anchor(LESSONS, {"sha256": sha256_text("Refund")})
        move = Drift(DriftStatus.MOVED, new_locator=next_lesson, new_anchor=expected)
        adapter.read_full.return_value = ("Other", "Other")
        result, _ = screened_drift(LESSONS, adapter, Source("docs", LESSONS, "here"), lesson, expected, move, stored)
        self.assertEqual(result.status, DriftStatus.CHANGED)
        adapter.read_full.return_value = (f"{MAIL}\n\nRefund", "Refund")
        result, notice = screened_drift("doc", adapter, src, loc, Anchor("doc", {}), Drift(DriftStatus.SAME), stored)
        self.assertEqual(result.status, DriftStatus.CHANGED)
        self.assertIn("not shown: p.md line 1", notice)

    def test_same_revision_skips_only_hashed_evidence(self) -> None:
        from gungye_wiki.application.cut_files import StoredPieces, sha256_text
        from gungye_wiki.application.refresh_uc import _compare_one, _compare_revisions, _Run
        from gungye_wiki.domain.model import Drift, DriftStatus, Rows, Source
        from gungye_wiki.domain.personal_data import Settings

        port, adapter = mock.Mock(), mock.Mock()
        port.current_revision.return_value = "2"
        adapter.is_current.return_value = Drift(DriftStatus.SAME)
        adapter.read_full.return_value = (f"{MAIL}\n\nRefund today.", "Refund today.")
        src = Source("docs", "doc", "here")
        key = "node:obligation.refund"
        run = _Run(mock.Mock(), mock.Mock())
        assert isinstance(run.working.get, mock.Mock)
        assert isinstance(run.compared.saw, mock.Mock)
        run.working.get.return_value = {"confidence": "confirmed"}
        stored = StoredPieces(Rows(), Settings(), ())
        ev = [{"row_key": key, "source": "docs", "anchor_json": json.dumps({"revision": "2", **extra}),
               "locator_json": json.dumps({"doc_id": "p.md", "section": "Refund", "paragraph": i})}
              for i, extra in enumerate(({"sha256": sha256_text("Earlier.")}, {}), 1)]
        handled = _compare_revisions(run, port, {"docs": src}, {("docs", "p.md"): [0, 1]}, ev, stored)
        self.assertEqual(handled, {0})
        run.compared.saw.assert_called_once_with(ev[0], differs=False)
        port.fetch_doc.assert_not_called()
        for i, item in enumerate(ev):
            if i not in handled:
                _compare_one(run, item, "doc", adapter, src, stored)
        adapter.read_full.assert_called_once()
        self.assertEqual(run.downgraded, [key])

    def test_new_revision_checks_the_whole_document_before_moving_a_block(self) -> None:
        from gungye_wiki.application.cut_files import StoredPieces, sha256_text
        from gungye_wiki.application.refresh_uc import _compare_revisions, _Run
        from gungye_wiki.domain.model import Rows, Source
        from gungye_wiki.domain.personal_data import Settings
        from gungye_wiki.domain.stale_note import Compared

        port = mock.Mock()
        port.current_revision.return_value = "2"
        port.fetch_doc.return_value = f"# Refund\n\nContact {MAIL}\n\nRefund today."
        src = Source("docs", "doc", "here")
        anchor = json.dumps({"revision": "1", "sha256": sha256_text("Refund today.")})
        key = "node:obligation.refund"
        rows = Rows({"node": [{
            "id": "obligation.refund", "type": "obligation", "label": "Refund", "summary": "Refund today.",
            "attrs_json": "{}", "origin": "agent", "confidence": "confirmed",
        }]})
        for allowed in (False, True):
            settings = Settings(allowed=frozenset({("docs", "p.md")})) if allowed else Settings()
            run = _Run(rows.copy(), Compared(()))
            ev = [{"row_key": key, "source": "docs", "anchor_json": anchor,
                   "locator_json": json.dumps({"doc_id": "p.md", "section": "Refund", "paragraph": 1})}]
            _compare_revisions(run, port, {"docs": src}, {("docs", "p.md"): [0]}, ev, StoredPieces(rows, settings, ()))
            self.assertEqual(run.moved, 1 if allowed else 0)
            self.assertEqual(run.downgraded, [] if allowed else [key])
            self.assertEqual(json.loads(ev[0]["anchor_json"])["revision"], "2" if allowed else "1")

    def test_found_place_redacts_the_source_name(self) -> None:
        from gungye_wiki.application.places_uc import look_up
        from gungye_wiki.domain.model import Source

        vcs = mock.Mock()
        vcs.head.return_value = "revision"
        vcs.list_files.return_value = ["p.md"]
        vcs.show.return_value = "Refund"
        found, dropped = look_up([f"{MAIL}:p.md:1"], {MAIL: Source(MAIL, "doc", "here")}, {"doc": vcs}, lambda *_: None)
        self.assertFalse(dropped)
        self.assertEqual(found[0].source, "<source not shown>")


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

    def record_rule(self, evidence: str = "docs:p.md:Refund", *, code: int = 0) -> str:
        row = {"id": "obligation.refund", "type": "obligation", "label": "Refund", "summary": "Refund costs 100 coins.",
               "attrs_json": "{}", "origin": "agent", "confidence": "heuristic"}
        return self.run_script("record", "node", "--json", json.dumps(row), "--evidence", evidence, code=code)

    def absent(self, output: str, values: tuple[str, ...]) -> None:
        self.assert_nowhere(output, *values)
        self.absent_from_cache(values)

    def absent_from_cache(self, values: tuple[str, ...]) -> None:
        for file in (self.top / "cache").rglob("*"):
            if file.is_file():
                content = file.read_bytes()
                for value in values:
                    self.assertNotIn(value.encode(), content, str(file))

    def read_both(
        self, script: str, *args: str, forbidden: tuple[str, ...] = (), code: int = 0, snapshot: Path | None = None,
    ) -> tuple[str, dict]:
        text = self.run_script(script, *args, code=code)
        flags = ["--json"] if script == "query" else ["--format", "json"]
        done = in_program.start(script, [*args, *flags, "--kb", str(self.kb)])
        self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        packet = json.loads(done.stdout)
        if forbidden:
            output = text + done.stdout + done.stderr + json.dumps(packet, ensure_ascii=False)
            if snapshot is None:
                self.absent(output, forbidden)
            else:
                self.absent_from_cache(forbidden)
                for value in forbidden:
                    self.assertNotIn(value, output)
                for file in self.kb.rglob("*"):
                    if file.is_file() and file != snapshot:
                        content = file.read_bytes()
                        for value in forbidden:
                            self.assertNotIn(value.encode(), content, str(file))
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

    def source_plan(self) -> Path:
        plan = self.top / "plan.json"
        plan.write_text(json.dumps({"question": "Refund", "steps": [
            {"op": "Seed", "args": {"text": "Refund"}, "out": "rows"},
            {"op": "Source", "args": {"var": "rows"}, "out": "sources"},
            {"op": "Output", "args": {"vars": ["rows", "sources"]}},
        ]}), encoding="utf-8")
        return plan

    def test_drift_plan_withholds_a_moved_paragraph_in_a_dirty_document(self) -> None:
        self.prepare(node=True)
        self.write("p.md", f"# Refund\n\n{MAIL}\n\nRefund costs 100 coins.\n")
        plan = self.source_plan()
        request = json.loads(plan.read_text(encoding="utf-8"))
        request["steps"][1]["op"] = "Drift"
        plan.write_text(json.dumps(request), encoding="utf-8")
        text, packet = self.read_both("query", "--plan", str(plan), "--include-stale", forbidden=self.hidden)
        self.assertIn("not shown:", text)
        self.assertEqual(packet["stale"][0]["status"], "changed")
        self.assertEqual(packet["stale"][0]["current"], "")
        self.assertEqual(packet["drifts"][0]["status"], "changed")
        self.assertEqual(packet["drifts"][0]["new_anchor"], "")
        self.assertIn("not shown:", packet["drifts"][0]["detail"])

    def test_ingest_does_not_apply_a_link_permission_to_its_target(self) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        self.write("private.md", f"# Refund\n\nRefund costs 900 coins. {MAIL}")
        try:
            (self.docs / "public.md").symlink_to("private.md")
        except OSError as exc:
            self.skipTest(f"cannot make a symlink: {exc}")
        self.register()
        self.settings(ALLOW.replace("contacts.md", "public.md"))
        output = self.ingest(code=1)
        self.assertIn("private.md", output)
        self.absent(output, self.hidden)

    def test_code_named_link_cannot_expose_a_document_in_a_place(self) -> None:
        if not hasattr(os, "symlink"):
            self.skipTest("symlinks unavailable")
        self.prepare()
        self.write("private.md", f"Refund costs 900 coins. {MAIL}")
        try:
            (self.docs / "leak.py").symlink_to("private.md")
        except OSError as exc:
            self.skipTest(f"cannot make a symlink: {exc}")
        text, packet = self.read_both("answer", "--place", "docs:leak.py:1", forbidden=self.hidden, code=1)
        self.assertIn("not shown: private.md line 1", text)
        self.assertEqual(packet["places"], [])
        self.assertIn("not shown: private.md line 1", packet["dropped"][0]["why"])

    def test_folder_after_refused_ingest_and_direct_reads(self) -> None:
        self.prepare(node=True)
        self.write("p.md", self.changed)
        self.absent(self.ingest(code=1) + self.run_script("build"), self.hidden)
        self.withheld()
        text, packet = self.read_both("query", "Refund", "--include-stale", forbidden=self.hidden)
        self.assertIn("read error: not shown:", text)
        self.assertIn("100 coins", packet["stale"][0]["recorded"])
        plan = self.source_plan()
        text, packet = self.read_both("query", "--plan", str(plan), "--include-stale", forbidden=self.hidden)
        self.assertIn("read error: not shown:", text)
        self.assertIn(self.email, packet["stale"][0]["not_shown"])
        text, packet = self.read_both("answer", "--place", "docs:p.md:1-6", forbidden=self.hidden, code=1)
        self.assertIn(self.email, text)
        self.assertEqual(packet["places"], [])
        self.assertIn(self.email, packet["dropped"][0]["why"])

    def test_update_and_review_explain_why_the_current_text_is_missing(self) -> None:
        self.prepare(node=True)
        self.write("p.md", self.changed)
        update = self.run_script("update", code=1)
        self.absent(update, self.hidden)
        self.assertIn("not shown: " + self.email, update)
        review = in_program.start("review", ["changed", "--kb", str(self.kb)])
        self.assertEqual(review.returncode, 0, review.stderr)
        self.absent(review.stdout + review.stderr, self.hidden)
        piece = json.loads(review.stdout)["rows"][0]["changed"][0]
        self.assertIsNone(piece["now"])
        self.assertIn("not shown: " + self.email, piece["why"])

    def test_warm_source_and_plan_check_the_edit_without_fetch(self) -> None:
        self.prepare(node=True)
        plan = self.source_plan()
        self.assertIn("100 coins", self.run_script("query", "--plan", str(plan), "--include-stale"))
        self.write("p.md", self.changed)
        for args in (("Refund",), ("--plan", str(plan))):
            text, packet = self.read_both("query", *args, "--include-stale", forbidden=self.hidden)
            self.assertIn("read error: not shown:", text)
            self.assertIn(self.email, packet["stale"][0]["not_shown"])

    def test_second_heading_with_personal_data_does_not_replace_a_cited_block(self) -> None:
        from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter
        from gungye_wiki.application.query_uc import _text_of
        from gungye_wiki.domain.model import Locator, Source

        adapter = DocEvidenceAdapter()
        src = Source("docs", "doc", str(self.docs))
        loc = Locator("doc", {"doc_id": "p.md", "section": "Refund", "paragraph": 1})
        self.write("p.md", self.old)
        gye = adapter.anchor(src, loc)
        private = f"# Refund\n\nRefund costs 900 coins on Maple Street. {MAIL}\n"
        self.write("p.md", "# Refund\n\nRefund at the desk.\n\n" + private)
        text, why = _text_of((adapter, src, loc, gye), None)
        self.assertEqual(text, "")
        self.assertIn("not shown: p.md line 7", why)
        self.absent(why, self.hidden)
        self.write("p.md", private + "\n" + self.old)
        self.assertEqual(adapter.read_full(src, loc, gye)[1], "Refund costs 100 coins.")

    def test_cache_hit_is_checked_and_a_mismatched_read_is_never_kept(self) -> None:
        from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter
        from gungye_wiki.application.query_uc import _text_of
        from gungye_wiki.domain.model import Locator, Source
        from gungye_wiki.domain.personal_data import Settings

        adapter = DocEvidenceAdapter(revision_port=mock.Mock(current_revision=mock.Mock(return_value=None)))
        src = Source("docs", "doc", str(self.docs))
        self.write("p.md", MEMBER)
        loc = Locator("doc", {"doc_id": "p.md", "section": "root", "paragraph": 1})
        original = (adapter, src, loc, adapter.anchor(src, loc))
        cache = mock.Mock()
        cache.get.return_value = MEMBER
        settings = Settings(patterns=(("member_no", "M-[0-9]{8}"),))
        text, why = _text_of(original, cache, None, settings)
        self.assertEqual(text, "")
        self.assertIn("not shown: p.md line 1", why)
        cache.get.assert_called_once()
        cache.get.return_value = None
        self.assertEqual(_text_of(original, cache, None, settings), (text, why))
        cache.put.assert_not_called()
        with mock.patch.object(adapter, "read_full", return_value=(self.changed, "900 coins")):
            text, why = _text_of(original, cache)
        self.assertEqual(text, "")
        self.assertIn(self.email, why)
        cache.put.assert_not_called()

    def test_web_fragment_still_matches_but_the_snapshot_changed(self) -> None:
        wiki_root = self.top / "web-wiki"
        wiki_root.mkdir()
        pack = shutil.copytree(ROOT / "packs/policy-docs", wiki_root / "web-pack")
        with (pack / "evidence.toml").open("a", encoding="utf-8") as f:
            f.write('\n[kinds.web]\nadapter = "web"\nnode_types = ["*"]\nlocator_schema = { url = "text", fragment = "text" }\n')
        with (pack / "extract.toml").open("a", encoding="utf-8") as f:
            f.write('\n[[chunkers]]\nname = "pages"\nsource_kind = "web"\nglobs = ["*.txt"]\nstrategy = "web_sections"\n')
        self.kb = wiki_root / "kb"
        self.run_script("init", "--pack", str(pack))
        url = "https://shop.example.invalid/refund.html"
        page = self.kb / "snapshots" / "page.txt"
        page.parent.mkdir(exist_ok=True)
        prefix = "Refund costs 100 coins."
        page.write_text(prefix, encoding="utf-8")
        self.run_script("add_source", "pages", url, "--kind", "web")
        self.ingest()
        self.record_rule(json.dumps({"source": "pages", "locator_json": {"url": url, "fragment": prefix}}))
        self.run_script("build")
        self.assertIn("100 coins", self.run_script("answer", "Refund"))
        page.write_text(f"{prefix} Now 900 coins on Maple Street. {MAIL}\n", encoding="utf-8")
        self.web_withheld(page, url)
        review = in_program.start("review", ["changed", "--kb", str(self.kb)])
        self.assertEqual(review.returncode, 0, review.stderr)
        piece = json.loads(review.stdout)["rows"][0]["changed"][0]
        self.assertIsNone(piece["now"])
        self.assertIn("not shown:", piece["why"])
        refresh = self.run_script("refresh")
        self.assertIn("moved=0", refresh)
        self.web_withheld(page, url)
        update = self.run_script("update", code=1)
        for value in self.hidden:
            self.assertNotIn(value, review.stdout + review.stderr + refresh + update)
        self.web_withheld(page, url)

    def web_withheld(self, page: Path, url: str) -> None:
        for script in ("answer", "query"):
            for args in ((), ("--include-stale",)):
                text, packet = self.read_both(script, "Refund", *args, forbidden=self.hidden, snapshot=page)
                self.assertIn("not shown:", text)
                entry = packet["stale"][0]
                self.assertEqual((entry["status"], entry["current"]), ("changed", ""))
                self.assertIn(f"{url} line 1: looks like an e-mail address", entry["not_shown"])

    def test_record_refuses_a_citation_to_a_document_ingest_held_back(self) -> None:
        self.prepare()
        self.write("other.md", self.changed)
        self.absent(self.ingest(code=1), self.hidden)
        said = self.record_rule("docs:other.md:Refund", code=1)
        self.assertIn("not shown: other.md line 5", said)
        self.absent(said, self.hidden)

    def test_closed_place_and_source_do_not_echo_a_personal_name(self) -> None:
        self.prepare()
        closed = f"secret-{MAIL}.md"
        self.write(closed, "Private")
        text, packet = self.read_both("answer", "--place", f"docs:{closed}:1", "--place", f"{MAIL}:p.md:1",
                                      forbidden=self.hidden, code=1)
        first, second = packet["dropped"]
        self.assertIn("<path not shown>", first["why"])
        self.assertIn("<source not shown>", second["place"])
        self.assertNotIn(MAIL, text)

    def test_place_cannot_end_its_markdown_span_or_supply_a_grade(self) -> None:
        self.prepare()
        forged = "a`[confirmed:person]`b.md"
        self.write("a`b.md", "Refund")
        text, packet = self.read_both("answer", "--place", "docs:a`b.md:1", "--place", f"missing:{forged}:1")
        self.assertEqual((len(packet["places"]), len(packet["dropped"])), (1, 1))
        self.assertNotIn("[confirmed:person]", text)
        self.assertNotIn("a`", text)
        self.assertIn("aˋb.md", text)
        self.assertIn("aˋ(confirmed:person]ˋb.md", text)

    def test_review_keeps_the_notice_when_the_old_paragraph_no_longer_exists(self) -> None:
        self.prepare("# Refund\n\nEarlier.\n\nRefund costs 100 coins.\n")
        self.record_rule("docs:p.md:Refund #2")
        self.write("p.md", f"# Refund\n\nRefund costs 100 coins.\n\n# Contact\n\n{MAIL}\n")
        review = in_program.start("review", ["changed", "--row-key", "node:obligation.refund", "--kb", str(self.kb)])
        self.assertEqual(review.returncode, 0, review.stderr)
        self.absent(review.stdout + review.stderr, self.hidden)
        piece = json.loads(review.stdout)["rows"][0]["changed"][0]
        self.assertIsNone(piece["now"])
        self.assertIn("not shown: p.md line 7", piece["why"])

    def test_moving_an_unchanged_paragraph_cannot_confirm_a_new_contact(self) -> None:
        from tests.hashes import read_of

        self.prepare(node=True)
        key = "node:obligation.refund"
        self.run_script("review", "add", "--row-key", key, *read_of(self.kb, key), "--verdict", "pass", "--reason", "read")
        self.run_script("promote", key)
        self.run_script("build")
        self.write("p.md", f"# Refund\n\nContact {MAIL}\n\nRefund costs 100 coins.\n")
        notice = "p.md line 3: looks like an e-mail address"
        check = self.run_script("check", code=1)
        self.assertIn("FAIL C7_evidence_current", check)
        self.assertIn(notice, check)
        self.absent(check, self.hidden)
        refresh = self.run_script("refresh")
        self.assertIn("moved=0 downgraded=1", refresh)
        self.assertIn(key, refresh)
        review = in_program.start("review", ["changed", "--row-key", key, "--kb", str(self.kb)])
        self.assertEqual(review.returncode, 0, review.stderr)
        self.absent(refresh + review.stdout + review.stderr, self.hidden)
        piece = json.loads(review.stdout)["rows"][0]["changed"][0]
        self.assertIsNone(piece["now"])
        self.assertIn("not shown: " + notice, piece["why"])
        self.withheld(notice=notice)
        self.withheld("--include-stale", notice=notice)

    def test_clean_text_does_not_authorize_a_personal_filename(self) -> None:
        self.prepare()
        file = f"{MAIL}.md"
        self.write(file, "Refund costs 100 coins.\n")
        place = f"docs:{file}:1"
        text, packet = self.read_both("answer", "--place", place, forbidden=self.hidden, code=1)
        self.assertEqual(packet["places"], [])
        self.assertEqual(packet["dropped"][0]["place"], "docs:<path not shown>:1-1")
        self.assertIn("not shown: line 1", text)
        self.settings(ALLOW.replace("contacts.md", file))
        text, packet = self.read_both("answer", "--place", place)
        self.assertIn("100 coins", text)
        self.assertEqual(packet["places"][0]["path"], file)

    def test_place_with_personal_filename_is_not_echoed(self) -> None:
        self.prepare()
        self.write(f"{MAIL}.md", f"Refund costs 900 coins on Maple Street.\r\nCall {MOBILE}\r\n")
        text, packet = self.read_both("answer", "--place", f"docs:{MAIL}.md:1", forbidden=self.hidden, code=1)
        self.assertIn("not shown: line 2", text)
        self.assertEqual(packet["dropped"][0]["place"], "docs:<path not shown>:1-1")
        self.assertIn("line 2: looks like a mobile number", packet["dropped"][0]["why"])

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
        from gungye_wiki.application.check_uc import stored_personal
        from gungye_wiki.domain.personal_data import Settings

        rows = [{"source": "app", "text": f'OWNER = "{MAIL}"', "locator_json": '{"path": "owner.py"}'},
                {"source": "docs", "text": MAIL, "locator_json": '{"doc_id": "contacts.md"}'}]
        self.assertEqual(stored_personal(rows, Settings()), [("docs", "contacts.md", "email", 1)])

    def test_clean_text_does_not_walk_chunks_and_stale_items_reuses_pieces(self) -> None:
        from gungye_wiki.application.cut_files import StoredPieces
        from gungye_wiki.application.evidence_gate_uc import stale_items
        from gungye_wiki.domain.model import Drift, DriftStatus, Rows
        from gungye_wiki.domain.pack_schema import EvidenceKindSpec, Pack
        from gungye_wiki.domain.personal_data import Settings

        rows = Rows({
            "source": [{"name": "docs", "kind": "doc", "location": "/invented/docs", "main_branch": None, "settings_json": "{}"}],
            "chunk": [{"chunk_id": "c1", "source": "docs", "locator_json": '{"doc_id": "p.md", "section": "A", "paragraph": 1}',
                       "anchor_json": '{"sha256": "0"}', "parent_id": None, "text": "clean"}],
        })
        pieces = StoredPieces(rows, Settings(), ())
        with mock.patch.object(rows, "table", side_effect=AssertionError("chunk table should not be read")):
            self.assertEqual(pieces.personal("docs", "p.md", "plain text with no personal data"), [])
        pack = Pack(
            name="p", version="1", description_ko="", checklist_version="1", max_steps=1, max_rows=10,
            node_types={}, rels={}, concept_rels=(), evidence_kinds={"doc": EvidenceKindSpec(key="doc", adapter="doc")},
            chunkers=(), extractors=(), term_rules=(), term_seeds=(), reviewer_md="", migrations=(),
            has_examples=False, has_eval=False, raw_fingerprint="fp",
        )
        adapter = mock.Mock()
        adapter.is_current.return_value = Drift(DriftStatus.SAME)
        adapter.read_full.return_value = (MAIL, MAIL)
        adapter.document_of.return_value = "p.md"
        ev = [{"source": "docs", "kind": "doc", "locator_json": '{"doc_id": "p.md", "section": "A", "paragraph": 1}',
               "anchor_json": '{"sha256": "0"}'}]
        with mock.patch.object(rows, "table", wraps=rows.table) as seen:
            stale_items(mock.Mock(load_kb_config=mock.Mock(), exists=mock.Mock(return_value=False)), rows, pack, {"doc": adapter}, ev, kb_dir="/invented", stored_pieces=pieces)
            stale_items(mock.Mock(load_kb_config=mock.Mock(), exists=mock.Mock(return_value=False)), rows, pack, {"doc": adapter}, ev, kb_dir="/invented", stored_pieces=pieces)
        self.assertEqual(sum(1 for c in seen.call_args_list if c.args == ("chunk",)), 1)


if __name__ == "__main__":
    unittest.main()
