"""Tests for git-annex pointer detection, trust prompt labeling, and offline eval/check."""

from __future__ import annotations

import contextlib
import io
import json
import ntpath
import os
import hashlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from gungye_wiki.adapters.codec.sqldump import _read_dump  # noqa: E402
from gungye_wiki.adapters.ddl.files import load_sql_files  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.adapters.vcs import all_settings, annex_fill  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.gateway import init_kb, record_row  # noqa: E402
from gungye_wiki.domain.model import Source  # noqa: E402
from gungye_wiki.domain import stand_in  # noqa: E402
from gungye_wiki.domain.doc_formats import MOST_BYTES  # noqa: E402
from gungye_wiki.domain.stand_in import annex_pointer_message  # noqa: E402
from scripts import add_source, ask, build, check, eval as eval_cli, fetch, ingest, init, record, update  # noqa: E402
from test_doc_formats import _sample_docx, _sample_hwpx, _sample_pptx, _sample_xlsx  # noqa: E402
from test_untrusted_folders import Case, lines_of  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402


def _run(fn, *args: str) -> tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = fn(list(args))
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), "-c", "user.name=Test", "-c", "user.email=test@example.org", *args],
        stdin=subprocess.DEVNULL, capture_output=True, text=True, check=True,
    )


def _says_how_to_get(test: unittest.TestCase, said: str, name: str, folder: Path) -> None:
    """The command; for a folder with a drive letter the product gives words in its place."""
    place = annex_fill.real_place(folder)
    if ntpath.splitdrive(place)[0]:
        test.assertIn(f"no command is given; get it with git annex get in {place}", said)
        test.assertIn(name, said)
        test.assertNotIn("annex get --", said)
    else:
        test.assertIn(f'annex get -- "{name}"', said)


class TestAnnexPointer(unittest.TestCase):
    def test_pure_detection_and_message(self) -> None:
        for sample in (
            ".git/annex/objects/XX/YY/SHA256E-s10--aa/SHA256E-s10--aa",
            "../../.git/annex/objects/XX/YY/SHA256E-s10--aa",
            "/annex/objects/SHA256E-s10--aa\n",
            "..\\..\\.git\\annex\\objects\\XX\\YY\\SHA256E-s10--aa",
        ):
            with self.subTest(sample=sample):
                self.assertTrue(stand_in.is_annex_pointer(sample))
        for plain in (
            "",
            "   \n",
            "ordinary text",
            ".git/annex/objects/a\nextra line",
            "docs/annex.md",
            "/annex/objects/",
            ".git/annex/objects/",
        ):
            with self.subTest(plain=plain):
                self.assertFalse(stand_in.is_annex_pointer(plain))
        self.assertIn('git annex get -- "assets/guide.md"', stand_in.annex_pointer_message("assets/guide.md", f"/annex/objects/SHA256E-s10--{'a' * 64}"))

    def test_ingest_reports_annex_symlink_and_unlocked_pointer_without_dropping_prior_text(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            kb = top / "kb"
            docs = top / "docs"
            docs.mkdir()
            guide = docs / "guide.md"
            notes = docs / "notes.md"
            guide.write_text("# Guide\n\nOriginal guide content for ingestion.\n", encoding="utf-8")
            notes.write_text("# Notes\n\nOriginal notes content for ingestion.\n", encoding="utf-8")

            with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(top / "cfg"), "GUNGYE_WIKI_CACHE_DIR": str(top / "cache")}):
                self.assertEqual(_run(init.main, "--pack", "packs/code-repo", "--kb", str(kb))[0], 0)
                self.assertEqual(_run(add_source.main, "docs", str(docs), "--kind", "doc", "--kb", str(kb))[0], 0)
                code, out, err = _run(ingest.main, "--kb", str(kb))
                self.assertEqual(code, 0, out + err)
                self.assertEqual(_run(build.main, "--kb", str(kb))[0], 0)

                guide.unlink()
                guide.symlink_to("../" + _LINK.format("d" * 64))
                notes.write_text(f"/annex/objects/SHA256E-s10--{'b' * 64}\n", encoding="utf-8")

                code, out, err = _run(ingest.main, "--kb", str(kb))
                combined = out + err
                _says_how_to_get(self, combined, "guide.md", docs)
                _says_how_to_get(self, combined, "notes.md", docs)
                self.assertNotIn("d" * 64, combined)

                # Confirm dumps/ and ddl/ symlink defenses stay intact.
                dump_link = kb / "dumps" / "fake.sql"
                dump_link.symlink_to(notes)
                with self.assertRaises(ValueError):
                    _read_dump(dump_link)
                dump_link.unlink()

                ddl_dir = top / "ddl"
                ddl_dir.mkdir()
                (ddl_dir / "real.sql").write_text("CREATE TABLE t (id INT);\n", encoding="utf-8")
                (ddl_dir / "link.sql").symlink_to(ddl_dir / "real.sql")
                ddl_files, ddl_gaps = load_sql_files("ddl", str(ddl_dir))
                self.assertEqual(list(ddl_files), ["real.sql"])
                self.assertEqual([g.reason for g in ddl_gaps], ["symlink"])


_LINK = "../.git/annex/objects/ab/cd/SHA256E-s10--{0}/SHA256E-s10--{0}"


class TestCommandThatIsNamed(unittest.TestCase):
    """A command is printed only for a name that no shell reads between double quotes."""

    STAND_IN = f"/annex/objects/SHA256E-s3--{'a' * 64}.md"

    def told(self, path: str, folder: str = "/home/me/docs") -> str:
        return str(stand_in.annex_pointer_message(path, self.STAND_IN, folder=folder))

    def test_a_plain_name(self) -> None:
        for path in ("a b.md", "-guide.md", "sub/안내 문서.md"):
            with self.subTest(path=path):
                self.assertIn(f'get it with git -C "/home/me/docs" annex get -- "{path}"', self.told(path))

    def test_a_name_that_a_shell_reads(self) -> None:
        for path in ("a;b.md", "a$(b).md", "a`b`.md", "a&b.md", 'a"b.md', "a'b.md", "a\nb.md"):
            for said in (self.told(path), self.told("guide.md", f"/home/me/{path[:-3]}")):
                with self.subTest(said=said):
                    self.assertIn("no command is given; get it with git annex get in /home/me", said)
                    self.assertNotIn("annex get --", said)
                    self.assertNotIn("git -C", said)


def _changed(data: bytes, old: bytes, new: bytes) -> bytes:
    """The zipped document with one word replaced."""
    written = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(data)) as source, zipfile.ZipFile(written, "w") as target:
        for entry in source.namelist():
            target.writestr(entry, source.read(entry).replace(old, new))
    return written.getvalue()


class _RecordedFact(Case):
    """A wiki of one folder of documents, with one fact that a person recorded."""

    own_process = False

    def setUp(self) -> None:
        super().setUp()
        self.repo, self.wiki = self.tmp / "repo", str(self.tmp / "wiki")
        self.docs = self.repo / "docs"
        self.docs.mkdir(parents=True)
        (self.docs / "guide.md").write_text("# Refund rule\n\nA refund is paid within seven days.\n", encoding="utf-8")
        _git(self.repo, "init", "-q")

    def read(self, name: str = "guide.md", heading: str = "Refund rule") -> None:
        """A wiki of the folder with one fact that a person recorded from the document."""
        _git(self.repo, "commit", "-qm", "docs")
        self.assertEqual(_run(init.main, "--pack", str(ROOT / "packs" / "code-repo"), "--kb", self.wiki)[0], 0)
        self.assertEqual(_run(add_source.main, "docs", str(self.docs), "--kind", "doc", "--kb", self.wiki)[0], 0)
        self.accepted(update.main, "--kb", self.wiki)
        row = {"id": "module.refund", "type": "module", "label": "Refund rule", "summary": "Refunds are paid in seven days",
               "attrs_json": {"path": name}, "origin": "agent", "confidence": "heuristic"}
        self.accepted(record.main, "node", "--kb", self.wiki, "--json", json.dumps(row), "--evidence", f"docs:{name}:{heading}",
                      "--alone", "the only rule", "--ask", "when is a refund paid?", "--say", "money back")

    def accepted(self, command, *args: str) -> None:
        """The command, after the user said yes to what it asked about, in the settings folder of this test."""
        code, out, err = _run(command, *args)
        if code == 4:
            with self.list.open("a", encoding="utf-8") as written:
                written.writelines(line + "\n" for line in lines_of(out + err))
            self.list.chmod(0o600)
            code, out, err = _run(command, *args)
        self.assertEqual(code, 0, out + err)


class TestContentKeptElsewhere(_RecordedFact):
    """A cited document whose content git-annex keeps elsewhere, or that is not there at all."""

    def told(self, command, *args: str) -> str:
        code, out, err = _run(command, *args, "--kb", self.wiki)
        said = out + err
        self.assertEqual(code, 0, said)
        for inner in ("[Errno", "kag-snapshot-", "lead out of it"):
            self.assertNotIn(inner, said)
        return said

    def assert_kept(self) -> None:
        # kept elsewhere is no fault, and the source is not saved: the second update reads it again and says so
        for command in (update.main, update.main, ingest.main):
            _says_how_to_get(self, self.told(command), "guide.md", self.docs)
        for command, args in ((check.main, ()), (ask.main, ("refund rule",))):
            said = self.told(command, *args)
            _says_how_to_get(self, said, "guide.md", self.docs)
            self.assertNotIn("cited document(s) are not there", said)
        self.assertIn("module.refund", said)

    def test_a_folder_with_a_drive_letter_gets_words_in_place_of_the_command(self) -> None:
        # Imitated: the folder as Windows names it.
        with mock.patch.object(annex_fill, "real_place", return_value="C:\\docs"):
            self.test_recording_from_a_dropped_document_says_how_to_get_it()

    def test_recording_from_a_dropped_document_says_how_to_get_it(self) -> None:
        guide = self.docs / "guide.md"
        _git(self.repo, "add", "-A")
        self.read()
        key = f"SHA256E-s{guide.stat().st_size}--{hashlib.sha256(guide.read_bytes()).hexdigest()}.md"
        (self.repo / ".git" / "annex" / "objects").mkdir(parents=True, exist_ok=True)
        guide.unlink()
        guide.symlink_to(f"../.git/annex/objects/aa/bb/{key}/{key}")
        _git(self.repo, "commit", "-qam", "dropped")
        row = {"id": "module.paid", "type": "module", "label": "Paid", "summary": "Paid in seven days",
               "attrs_json": {"path": "guide.md"}, "origin": "agent", "confidence": "heuristic"}
        code, out, err = _run(record.main, "node", "--kb", self.wiki, "--json", json.dumps(row), "--evidence", "docs:guide.md:Refund rule",
                              "--alone", "a second rule", "--ask", "when is it paid?", "--say", "payout")
        said = out + err
        self.assertNotEqual(code, 0, said)
        _says_how_to_get(self, said, "guide.md", self.docs)
        for inner in ("[Errno", "kag-snapshot-"):
            self.assertNotIn(inner, said)

    def test_recording_from_an_annexed_file_with_a_closed_name_says_why_and_what_to_do(self) -> None:
        _git(self.repo, "add", "-A")
        self.read()
        name = "creden" + "tials.md"
        key = f"SHA256E-s3--{'a' * 64}.md"
        (self.repo / ".git" / "annex" / "objects").mkdir(parents=True, exist_ok=True)
        (self.docs / name).symlink_to(f"../.git/annex/objects/aa/bb/{key}/{key}")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "kept elsewhere")
        row = {"id": "module.keys", "type": "module", "label": "Keys", "summary": "Where keys are",
               "attrs_json": {"path": name}, "origin": "agent", "confidence": "heuristic"}
        code, out, err = _run(record.main, "node", "--kb", self.wiki, "--json", json.dumps(row), "--evidence", f"docs:{name}:Keys",
                              "--alone", "a second rule", "--ask", "what does the login page open with?", "--say", "sign in")
        said = out + err
        self.assertEqual(code, 1, said)
        for words in (f"'{name}' looks like keys or passwords", "[[open_by_name]]"):
            self.assertIn(words, said)
        for inner in ("[Errno", "kag-snapshot-", "doc block not found"):
            self.assertNotIn(inner, said)

    def test_a_closed_name_is_not_opened_to_see_what_it_holds(self) -> None:
        name = "id_rsa.md"
        (self.docs / name).write_text(f"/annex/objects/SHA256E-s3--{'a' * 64}.md\n", encoding="utf-8")
        adapter = DocEvidenceAdapter()
        src = Source("docs", "doc", str(self.docs))
        with mock.patch.object(Path, "open", side_effect=AssertionError("opened")):
            self.assertEqual(adapter._kept_elsewhere(src, name), "")

    def test_a_link_and_a_pointer_without_content(self) -> None:
        for name in ("link", "pointer"):
            with self.subTest(name=name):
                shutil.rmtree(self.tmp / "wiki", ignore_errors=True)
                guide = self.docs / "guide.md"
                guide.unlink()
                guide.write_text("# Refund rule\n\nA refund is paid within seven days.\n", encoding="utf-8")
                _git(self.repo, "add", "-A")
                self.read()
                guide.unlink()
                data = "# Refund rule\n\nA refund is paid within seven days.\n".encode("utf-8")
                key = f"SHA256E-s{len(data)}--{hashlib.sha256(data).hexdigest()}.md"
                (self.repo / ".git" / "annex" / "objects").mkdir(parents=True, exist_ok=True)
                if name == "link":
                    guide.symlink_to(f"../.git/annex/objects/aa/bb/{key}/{key}")
                else:
                    guide.write_text(f"/annex/objects/{key}\n", encoding="utf-8")
                _git(self.repo, "commit", "-qam", name)
                self.assert_kept()

    def test_a_cited_document_that_is_not_there_is_named(self) -> None:
        (self.docs / "other.md").write_text("# Delivery\n\nAn order is sent the next day.\n", encoding="utf-8")  # the folder stays
        _git(self.repo, "add", "-A")
        self.read()
        _git(self.repo, "rm", "-q", "docs/guide.md")
        _git(self.repo, "commit", "-qm", "gone")
        _run(update.main, "--kb", self.wiki)
        _, out, err = _run(check.main, "--kb", self.wiki)
        self.assertIn("1 cited document(s) are not there: docs:guide.md", out + err)
        self.assertNotIn("git annex", out + err)

    def test_code_that_is_kept_elsewhere_is_not_offered(self) -> None:
        _git(self.repo, "add", "-A")
        self.read()
        (self.repo / ".git" / "annex" / "objects").mkdir(parents=True)
        (self.repo / "app.py").symlink_to(_LINK.format("b" * 64))
        (self.repo / "other.py").write_text("def send() -> None:\n    pass\n", encoding="utf-8")
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "code")
        self.assertEqual(_run(add_source.main, "code", str(self.repo), "--kind", "code", "--kb", self.wiki)[0], 0)
        self.accepted(update.main, "--kb", self.wiki)
        said = self.told(ingest.main)
        self.assertIn("app.py was not read: only a git-annex pointer is here, not the content; the content is not read here", said)
        self.assertNotIn("git annex get app.py", said)

    @unittest.skipUnless(shutil.which("git-annex"), "git-annex is not installed")
    def test_wrong_content_is_a_fault(self) -> None:
        self.own_setting("user.name", "Test")
        self.own_setting("user.email", "test@example.org")
        for args in (("annex", "init", "-q"), ("annex", "add", "-q", "docs")):
            _git(self.repo, *args)
        _git(self.repo, "commit", "-qm", "added")
        _git(self.repo, "annex", "unlock", "-q", "docs")
        self.read()
        _git(self.repo, "annex", "lock", "-q", "docs")
        _git(self.repo, "commit", "-qm", "locked again")
        held = (self.docs / "guide.md").resolve()
        held.parent.chmod(0o700)
        held.chmod(0o600)
        held.write_text(held.read_text(encoding="utf-8").replace("seven", "eight"), encoding="utf-8")
        code, out, err = _run(update.main, "--kb", self.wiki)
        self.assertEqual(code, 1, out + err)
        self.assertIn("the content here is not what git committed", out + err)
        _, out, err = _run(check.main, "--kb", self.wiki)
        self.assertNotIn("annex get", out + err)

    @unittest.skipUnless(shutil.which("git-annex"), "git-annex is not installed")
    def test_a_repository_of_git_annex_after_approval(self) -> None:
        self.own_setting("user.name", "Test")
        self.own_setting("user.email", "test@example.org")
        for name in ("locked", "unlocked"):
            with self.subTest(name=name):
                for old in (self.repo, self.tmp / "wiki"):
                    subprocess.run(["chmod", "-R", "u+w", str(old)], check=False, capture_output=True)
                    shutil.rmtree(old, ignore_errors=True)
                self.docs.mkdir(parents=True)
                (self.docs / "guide.md").write_text("# Refund rule\n\nA refund is paid within seven days.\n", encoding="utf-8")
                for args in (("init", "-q"), ("annex", "init", "-q"), ("annex", "add", "-q", "docs")):
                    _git(self.repo, *args)
                # A locked file cannot be read from a commit even with its content here, so both are read unlocked.
                _git(self.repo, "commit", "-qm", "added")
                _git(self.repo, "annex", "unlock", "-q", "docs")
                self.read()
                self.assertNotIn("annex get", self.told(check.main))  # the content is here: as before
                if name == "locked":
                    _git(self.repo, "annex", "lock", "-q", "docs")
                    _git(self.repo, "commit", "-qm", "locked again")
                _git(self.repo, "annex", "drop", "-q", "--force", "docs")
                self.assert_kept()


class TestKeptElsewhereIsProved(_RecordedFact):
    """Content that is not here is taken for the quoted one only where the history of the document shows it."""

    FIRST = "# Refund rule\n\nA refund is paid within seven days.\n"
    EDITED = "# Refund rule\n\nA refund is paid within eight days.\n"

    def commit(self, content: str | bytes, said: str = "next", name: str = "guide.md") -> None:
        (self.docs / name).write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", said)

    def keep_elsewhere(self, content: str | bytes, backend: str = "SHA256E", name: str = "guide.md") -> None:
        """git commits the name of `content` in its place, and this clone is one of git-annex without that content."""
        (self.repo / ".git" / "annex" / "objects").mkdir(parents=True, exist_ok=True)
        data = content.encode("utf-8") if isinstance(content, str) else content
        self.commit(f"/annex/objects/{backend}-s{len(data)}--{hashlib.sha256(data).hexdigest()}{Path(name).suffix}\n", "kept elsewhere", name)

    def recorded(self, name: str = "guide.md", heading: str = "Refund rule") -> None:
        _git(self.repo, "add", "-A")
        self.read(name, heading)

    def another(self) -> None:
        """The folder of `setUp` again, without the wiki of the case before."""
        for old in (self.repo, self.tmp / "wiki"):
            shutil.rmtree(old, ignore_errors=True)
        self.docs.mkdir(parents=True)
        (self.docs / "other.md").write_text("# Delivery\n\nAn order is sent the next day.\n", encoding="utf-8")  # a rule reads it
        _git(self.repo, "init", "-q")

    def test_an_office_document_that_is_moved_away(self) -> None:
        samples = (
            ("guide.docx", "Grammar Guide", _sample_docx(), _sample_docx("Review chapter 4.")),
            ("guide.hwpx", "Section 1", _sample_hwpx(), _changed(_sample_hwpx(), b"Vocabulary", b"Grammar")),
            ("guide.pptx", "Slide 1", _sample_pptx(), _changed(_sample_pptx(), b"Listening", b"Reading")),
            ("guide.xlsx", "Vocab", _sample_xlsx(), _changed(_sample_xlsx(), b"bright", b"dim")),
        )
        for name, heading, first, edited in samples:
            for now, expected in ((first, (0, 0, 0)), (edited, (1, 1, 1))):
                with self.subTest(name=name, edited=now is edited):
                    self.another()
                    (self.docs / name).write_bytes(first)
                    self.recorded(name, heading)
                    if now is edited:
                        self.commit(edited, "edited", name)
                    self.keep_elsewhere(now, name=name)
                    codes, said = self.answers()
                    self.assertEqual(codes, expected, said)

    def test_an_old_version_that_cannot_be_read_leaves_the_history_incomplete(self) -> None:
        self.another()
        (self.docs / "guide.docx").write_bytes(_sample_docx())
        self.recorded("guide.docx", "Grammar Guide")
        _git(self.repo, "checkout", "-q", "--orphan", "kept")
        self.commit(b"PK\x03\x04 not a whole file", "damaged", "guide.docx")
        self.keep_elsewhere(_sample_docx(), name="guide.docx")
        codes, said = self.answers()
        self.assertEqual(codes, (0, 0, 1), said)
        self.assertIn("the history is incomplete", said)
        self.assertNotIn("Traceback", said)

    def answers(self) -> tuple[tuple[int, int, int], str]:
        found, said = [], ""
        for command, args in ((update.main, ()), (check.main, ()), (check.main, ("--gate", "merge"))):
            code, out, err = _run(command, *args, "--kb", self.wiki)
            found.append(code)
            said = out + err
        return (found[0], found[1], found[2]), said

    def test_the_same_content_kept_elsewhere(self) -> None:
        self.recorded()
        self.keep_elsewhere(self.FIRST)
        codes, said = self.answers()
        self.assertEqual(codes, (0, 0, 0), said)

    def test_line_ends_that_git_changed_are_the_same_content(self) -> None:
        # Imitated: git as set up on Windows commits LF while the file on disk, which git-annex names, has CRLF.
        crlf, edited = self.FIRST.replace("\n", "\r\n"), self.EDITED.replace("\n", "\r\n")
        for committed, kept, expected in ((self.FIRST, crlf, (0, 0, 0)), (crlf, self.FIRST, (0, 0, 0)),
                                          (self.FIRST, edited, (1, 1, 1))):
            with self.subTest(committed=committed, kept=kept):
                self.another()
                (self.docs / "guide.md").write_bytes(committed.encode("utf-8"))
                self.recorded()
                self.keep_elsewhere(kept)
                codes, said = self.answers()
                self.assertEqual(codes, expected, said)

    def test_edited_and_then_moved_away_is_changed(self) -> None:
        self.recorded()
        self.commit(self.EDITED)
        self.keep_elsewhere(self.EDITED)
        codes, said = self.answers()
        self.assertEqual(codes, (1, 1, 1), said)

    def test_ingest_and_check_name_the_same_changed_document(self) -> None:
        self.recorded()
        self.keep_elsewhere(self.FIRST)
        code, out, err = _run(ingest.main, "--kb", self.wiki)
        self.assertEqual(code, 0, out + err)  # the quoted content, only kept elsewhere
        self.keep_elsewhere(self.EDITED)
        code, out, err = _run(ingest.main, "--kb", self.wiki)
        self.assertEqual(code, 1, out + err)
        self.assertIn("FAIL ingest source 'docs': guide.md cannot be read: text changed in guide.md", err)
        code, out, err = _run(check.main, "--kb", self.wiki)
        self.assertEqual(code, 1, out + err)
        self.assertIn("text changed in guide.md", out + err)

    def test_moved_away_and_then_other_content_is_changed(self) -> None:
        self.recorded()
        self.keep_elsewhere(self.FIRST)
        self.keep_elsewhere(self.EDITED)
        codes, said = self.answers()
        self.assertEqual(codes, (1, 1, 1), said)

    def test_a_document_that_was_always_kept_in_the_annex(self) -> None:
        # no committed version holds its text, so nothing shows what was quoted once the content is away
        (self.docs / "other.md").write_text("# Delivery\n\nAn order is sent the next day.\n", encoding="utf-8")  # something stays readable
        self.recorded()
        data = self.FIRST.encode("utf-8")
        key = f"SHA256E-s{len(data)}--{hashlib.sha256(data).hexdigest()}.md"
        held = self.repo / ".git" / "annex" / "objects" / "aa" / "bb" / key / key
        held.parent.mkdir(parents=True)
        held.write_bytes(data)
        _git(self.repo, "checkout", "-q", "--orphan", "kept")  # a history in which only the name was ever committed
        (self.docs / "guide.md").unlink()
        (self.docs / "guide.md").symlink_to(f"../.git/annex/objects/aa/bb/{key}/{key}")  # as git-annex keeps a locked file
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "added to the annex")
        codes, said = self.answers()
        self.assertEqual(codes, (0, 0, 0), said)
        held.rename(self.tmp / "away")
        codes, said = self.answers()
        self.assertEqual(codes, (0, 0, 1), said)
        self.assertIn("cannot be told", said)
        self.assertIn("get the content", said)

    def test_a_shortened_history_cannot_be_told(self) -> None:
        self.recorded()
        self.keep_elsewhere(self.FIRST)
        head = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "HEAD"], capture_output=True, text=True, check=True).stdout
        (self.repo / ".git" / "shallow").write_text(head, encoding="utf-8")
        codes, said = self.answers()
        self.assertEqual(codes, (0, 0, 1), said)
        self.assertIn("the history is incomplete", said)

    def test_a_key_without_a_hash_cannot_be_told(self) -> None:
        self.recorded()
        self.keep_elsewhere(self.FIRST, backend="WORM")
        codes, said = self.answers()
        self.assertEqual(codes, (0, 0, 1), said)

    def test_a_pointer_line_in_a_clone_without_git_annex_is_a_changed_document(self) -> None:
        self.recorded()
        self.commit("/annex/objects/x\n")
        codes, said = self.answers()
        self.assertEqual((codes[0], codes[2]), (1, 1), said)


def _verifies_remotes() -> bool:
    """Whether the git-annex here has `verifyremote`, which the guide asks for in a fresh clone."""
    return bool(shutil.which("git-annex")) and subprocess.run(
        ["git", "annex", "verifyremote", "--help"], capture_output=True).returncode == 0


class TestTheCommandsOfTheGuide(_RecordedFact):
    """docs/guide/large-files.md, in its written order, with a remote that is a folder on this computer."""

    def annex(self, *args: str, fails: bool = False) -> str:
        done = subprocess.run(["git", "-C", str(self.repo), "annex", *args], capture_output=True, text=True)
        self.assertEqual(done.returncode != 0, fails, f"{args}: {done.stdout}{done.stderr}")
        return done.stdout + done.stderr

    @unittest.skipUnless(_verifies_remotes(), "git-annex with verifyremote is not installed")
    def test_from_the_move_to_a_fresh_clone(self) -> None:
        hub, store = self.tmp / "hub.git", self.tmp / "store"
        store.mkdir()
        _git(self.tmp, "init", "-q", "--bare", str(hub))
        origin = self.origin(hub)
        _git(self.repo, "remote", "add", "origin", origin)
        _git(self.repo, "add", "-A")
        _git(self.repo, "commit", "-qm", "docs")
        _git(self.repo, "push", "-q", "origin", "HEAD")
        self.assertEqual(_run(init.main, "--pack", str(ROOT / "packs" / "code-repo"), "--kb", self.wiki)[0], 0)
        self.assertEqual(_run(add_source.main, "docs", str(self.docs), "--kind", "doc", "--kb", self.wiki)[0], 0)
        self.accepted(update.main, "--kb", self.wiki)
        row = {"id": "module.refund", "type": "module", "label": "Refund rule", "summary": "Refunds are paid in seven days",
               "attrs_json": {"path": "guide.md"}, "origin": "agent", "confidence": "heuristic"}
        self.accepted(record.main, "node", "--kb", self.wiki, "--json", json.dumps(row), "--evidence", "docs:guide.md:Refund rule",
                      "--alone", "the only rule", "--ask", "when is a refund paid?", "--say", "money back")

        self.annex("init", "first")
        self.annex("initremote", "store", "type=directory", f"directory={store}", "encryption=none")
        _git(self.repo, "rm", "-q", "--cached", "docs/guide.md")
        self.annex("add", "docs/guide.md")
        self.annex("lookupkey", "docs/guide.md")
        _git(self.repo, "commit", "-qm", "move")
        self.annex("copy", "--to", "store", "docs/guide.md")
        self.annex("find", "--not", "--in", "store", "docs/guide.md")
        self.annex("fsck", "--from", "store", "docs/guide.md")
        self.annex("drop", "docs/guide.md")
        _git(self.repo, "push", "-q", "origin", "HEAD", "git-annex")

        fresh = self.tmp / "fresh"
        _git(self.tmp, "clone", "-q", origin, str(fresh))
        shutil.move(self.repo, self.tmp / "first")  # the fresh clone stands where the repository stood, as on another computer
        shutil.move(fresh, self.repo)
        self.annex("init", "second")
        self.annex("enableremote", "store", f"directory={store}")
        self.assertIn("verifyremote", self.annex("get", "--from", "store", "docs/guide.md", fails=True))
        number = self.annex("verifyremote", "store").split("--safe ")[1].split()[0]
        self.annex("verifyremote", "store", "--safe", number)
        self.annex("get", "--from", "store", "docs/guide.md")
        self.accepted(update.main, "--kb", self.wiki)
        self.accepted(check.main, "--kb", self.wiki)
        for command in (update.main, check.main):  # the yes lasts: nothing is asked a second time
            code, out, err = _run(command, "--kb", self.wiki)
            self.assertEqual(code, 0, out + err)

    def origin(self, hub: Path) -> str:
        return str(hub)


@unittest.skipIf(os.name == "nt", "git daemon as started here is for macOS and Linux")
class TestTheCommandsOfTheGuideOverGit(TestTheCommandsOfTheGuide):
    """The same with an origin that is no folder: git-annex then adds remote.origin.annex-ignore."""

    def origin(self, hub: Path) -> str:
        with socket.socket() as free:
            free.bind(("127.0.0.1", 0))
            port = free.getsockname()[1]
        exe = subprocess.check_output(["git", "--exec-path"], text=True).strip()
        daemon = subprocess.Popen(
            [f"{exe}/git-daemon", "--listen=127.0.0.1", f"--port={port}", "--enable=receive-pack", "--export-all",
             f"--base-path={self.tmp}", str(self.tmp)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )
        self.addCleanup(daemon.wait)
        self.addCleanup(daemon.terminate)
        url = f"git://127.0.0.1:{port}/{hub.name}"
        while subprocess.run(["git", "ls-remote", url], capture_output=True, check=False).returncode:
            self.assertIsNone(daemon.poll(), "git daemon ended")
            time.sleep(0.05)
        return url


class TestAnnexContentPutIntoSnapshot(Case):
    """What git committed names the object; only an object that is exactly that content is read. git-annex is not needed."""

    own_process = False

    def setUp(self) -> None:
        super().setUp()
        self.snapshot, self.git_folder = self.tmp / "snapshot", self.tmp / "repo" / ".git"
        self.snapshot.mkdir()
        self.said: list[str] = []

    def keep(self, content: bytes, *, backend: str = "SHA256E", at: Path | None = None) -> str:
        key = f"{backend}-s{len(content)}--{hashlib.sha256(content).hexdigest()}{'.md' if backend == 'SHA256E' else ''}"
        folder = (at or self.git_folder / "annex" / "objects") / "aa" / "bb" / key
        folder.mkdir(parents=True)
        (folder / key).write_bytes(content)
        return key

    def pointer(self, name: str, key: str) -> Path:
        file = self.snapshot / name
        file.write_text(f"/annex/objects/{key}\n", encoding="utf-8")
        return file

    def fill(self) -> None:
        annex_fill.fill(self.snapshot, self.git_folder, self.said.append)

    def test_a_pointer_and_a_link_get_the_committed_content(self) -> None:
        first, second = self.keep(b"# One\n"), self.keep(b"# Two\n")
        pointer, link = self.pointer("one.md", first), self.snapshot / "two.md"
        link.symlink_to(f".git/annex/objects/xx/yy/{second}/{second}")
        self.fill()
        self.assertEqual((pointer.read_bytes(), link.is_symlink(), link.read_bytes(), self.said), (b"# One\n", False, b"# Two\n", []))

    def test_an_object_reached_through_a_link_out_of_the_git_folder_is_not_read(self) -> None:
        elsewhere = self.tmp / "elsewhere"
        key = self.keep(b"# Far\n", at=elsewhere)
        objects = self.git_folder / "annex" / "objects"
        objects.mkdir(parents=True)
        (objects / "aa").symlink_to(elsewhere / "aa", target_is_directory=True)
        file = self.pointer("far.md", key)
        self.fill()
        self.assertEqual(file.read_text(encoding="utf-8"), f"/annex/objects/{key}\n")

    def test_an_object_that_is_not_the_committed_content_is_not_copied(self) -> None:
        key = self.keep(b"# Committed\n")
        (self.git_folder / "annex" / "objects" / "aa" / "bb" / key / key).write_bytes(b"# Changed!!\n")
        file = self.pointer("guide.md", key)
        self.fill()
        self.assertEqual(file.read_text(encoding="utf-8"), f"/annex/objects/{key}\n")
        self.assertEqual(self.said, ["guide.md: the content here is not what git committed; it is not read"])
        self.assertEqual(sorted(p.name for p in self.snapshot.iterdir()), ["guide.md"])

    def test_a_name_as_long_as_the_disk_allows_is_filled(self) -> None:
        name = "a" * 243 + ".md"
        file = self.pointer(name, self.keep(b"# Long\n"))
        self.fill()
        self.assertEqual((file.read_bytes(), self.said), (b"# Long\n", []))

    def test_a_committed_file_beside_it_is_left_alone(self) -> None:
        file = self.pointer("guide.md", self.keep(b"# Guide\n"))
        beside = self.snapshot / "guide.md.annex-part"
        beside.write_text("committed", encoding="utf-8")
        self.fill()
        self.assertEqual((file.read_bytes(), beside.read_text(encoding="utf-8"), self.said), (b"# Guide\n", "committed", []))

    @unittest.skipIf(os.name == "nt" or not hasattr(os, "geteuid") or os.geteuid() == 0, "a file no one may read")
    def test_a_copy_that_fails_is_not_called_other_content(self) -> None:
        key = self.keep(b"# Closed\n")
        (self.git_folder / "annex" / "objects" / "aa" / "bb" / key / key).chmod(0)
        file = self.pointer("guide.md", key)
        self.fill()
        self.assertEqual(self.said, ["guide.md: could not copy the content (Permission denied); it is not read"])
        self.assertEqual(sorted(p.name for p in self.snapshot.iterdir()), ["guide.md"])

    def test_content_under_two_names_is_copied_once(self) -> None:
        key = self.keep(b"# Both\n")
        first, second = self.pointer("one.md", key), self.pointer("two.md", key)
        self.fill()
        self.assertEqual((first.read_bytes(), second.read_bytes()), (b"# Both\n", b"# Both\n"))
        self.assertEqual(first.stat().st_ino, second.stat().st_ino)

    def test_why_a_stand_in_was_left_is_kept(self) -> None:
        big = self.pointer("big.md", self.keep(b"x" * (MOST_BYTES + 1)))
        weak = self.pointer("weak.md", self.keep(b"weak", backend="WORM"))
        away = self.pointer("away.md", f"SHA256E-s3--{'a' * 64}.md")
        self.fill()
        self.assertEqual(
            [annex_fill.why_left(f) for f in (big, weak, away)],
            ["the content is here but larger than 20 MB, so it is not read", "the key of git-annex has no SHA256, so the content is not read", ""],
        )

    def test_only_documents_with_a_proving_key_are_copied(self) -> None:
        film, weak = self.keep(b"film"), self.keep(b"weak", backend="WORM")
        files = self.pointer("film.mp4", film), self.pointer("weak.md", weak)
        self.fill()
        self.assertTrue(all(f.read_text(encoding="utf-8").startswith("/annex/objects/") for f in files))
        self.assertIn("the content is not read here", annex_pointer_message("weak.md", files[1].read_text(encoding="utf-8")))

    def test_content_of_a_file_closed_by_its_name_is_read_under_no_other_name(self) -> None:
        self.own_setting("user.name", "Test")
        self.own_setting("user.email", "test@example.org")
        repo, wiki = self.tmp / "repo", str(self.tmp / "wiki")
        docs = repo / "docs"
        docs.mkdir(parents=True)
        _git(repo, "init", "-q", "-b", "main")
        marker = "Marker-Qzv-"
        for closed, opened in (("credentials.md", "notes.md"), (".env", "setup.md")):
            key = self.keep(f"# Refund\n\n{marker}{opened} is paid within seven days.\n".encode())
            for name in (closed, opened):
                (docs / name).symlink_to(f"../.git/annex/objects/aa/bb/{key}/{key}")
        (docs / "plain.md").write_text("# Refund\n\nSeven days.\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "docs")
        _git(self.tmp, "clone", "-q", "--bare", str(repo), str(self.tmp / "origin.git"))
        _git(repo, "remote", "add", "origin", str(self.tmp / "origin.git"))
        _git(repo, "fetch", "-q", "origin")
        said = []
        for command, args in ((init.main, ("--pack", str(ROOT / "packs" / "code-repo"))), (add_source.main, ("docs", str(docs), "--kind", "doc")),
                              (update.main, ()), (ask.main, ("refund",))):
            code, out, err = _run(command, *args, "--kb", wiki)
            if code == 4:
                with self.list.open("a", encoding="utf-8") as written:
                    written.writelines(line + "\n" for line in lines_of(out + err))
                self.list.chmod(0o600)
                code, out, err = _run(command, *args, "--kb", wiki)
            said.append(out + err)
        kept = [f.relative_to(wiki).as_posix() for f in Path(wiki).rglob("*") if f.is_file() and marker.encode() in f.read_bytes()]
        self.assertEqual((kept, marker in said[3]), ([], False), said[2])
        for opened in ("notes.md", "setup.md"):
            self.assertIn(f"{opened}: names the content of a file that is closed by its name; it is not read", said[2])

    def recording_an_annexed_name(self, names: tuple[str, ...], allowed: bool) -> tuple[int, str, set[str]]:
        """Exit code and text of recording from the first of `names`, and the names whose content was put into a
        snapshot on the way. All of `names` hold the same annexed content."""
        self.own_setting("user.name", "Test")
        self.own_setting("user.email", "test@example.org")
        repo, wiki = self.tmp / "repo", str(self.tmp / "wiki")
        docs = repo / "docs"
        docs.mkdir(parents=True)
        _git(repo, "init", "-q")
        key = self.keep(b"# Rotation\n\nA key is changed every ninety days.\n")
        for name in names:
            (docs / name).symlink_to(f"../.git/annex/objects/aa/bb/{key}/{key}")
        (docs / "plain.md").write_text("# Refund\n\nSeven days.\n", encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "docs")
        row = {"id": "module.rotation", "type": "module", "label": "Rotation", "summary": "A key is changed every ninety days",
               "attrs_json": {"path": names[0]}, "origin": "agent", "confidence": "heuristic"}
        steps = (
            (init.main, ("--pack", str(ROOT / "packs" / "code-repo"))), (add_source.main, ("docs", str(docs), "--kind", "doc")),
            (update.main, ()),
            (record.main, ("node", "--json", json.dumps(row), "--evidence", f"docs:{names[0]}:Rotation", "--alone", "the only rule",
                           "--ask", "when is a key changed?", "--say", "rotation")),
        )
        with mock.patch.object(annex_fill, "_copy", wraps=annex_fill._copy) as copy:
            for command, args in steps:
                if allowed and command is update.main:
                    with (Path(wiki) / "kb.toml").open("a", encoding="utf-8") as toml:
                        toml.write('\n[[open_by_name]]\nsource = "docs"\nreason = "a guide about changing keys"\n')
                code, out, err = _run(command, *args, "--kb", wiki)
                if code == 4:
                    with self.list.open("a", encoding="utf-8") as written:
                        written.writelines(line + "\n" for line in lines_of(out + err))
                    self.list.chmod(0o600)
                    code, out, err = _run(command, *args, "--kb", wiki)
        return code, out + err, {call.args[1].name for call in copy.call_args_list}

    def test_a_name_that_a_person_allowed_is_filled(self) -> None:
        _, said, filled = self.recording_an_annexed_name(("secret-rotation.md",), allowed=True)
        self.assertIn("secret-rotation.md", filled, said)
        self.assertNotIn("annex get", said)

    def test_a_name_that_nobody_allowed_is_not_filled_and_not_offered(self) -> None:
        code, said, filled = self.recording_an_annexed_name(("secret-rotation.md",), allowed=False)
        self.assertNotEqual(code, 0, said)
        self.assertNotIn("secret-rotation.md", filled)
        self.assertNotIn("annex get", said)

    def test_content_that_a_closed_name_holds_too_stays_unread(self) -> None:
        code, said, filled = self.recording_an_annexed_name(("secret-rotation.md", ".env"), allowed=True)
        self.assertNotEqual(code, 0, said)
        self.assertEqual(filled & {"secret-rotation.md", ".env"}, set(), said)
        self.assertNotIn("annex get", said)

    def test_a_value_that_is_refused_in_a_document_is_refused_in_an_annexed_one(self) -> None:
        self.own_setting("user.name", "Test")
        self.own_setting("user.email", "test@example.org")
        repo, wiki = self.tmp / "repo", str(self.tmp / "wiki")
        docs = repo / "docs"
        docs.mkdir(parents=True)
        value = "Invented-Value-4711x"
        text = f"# Access\n\ndb_password={value}\n\n# Refund\n\nPaid within seven days.\n"
        _git(repo, "init", "-q")
        key = self.keep(text.encode("utf-8"))
        (docs / "annexed.md").symlink_to(f"../.git/annex/objects/xx/yy/{key}/{key}")
        (docs / "plain.md").write_text(text, encoding="utf-8")
        _git(repo, "add", "-A")
        _git(repo, "commit", "-qm", "docs")
        said = []
        for command, args in ((init.main, ("--pack", str(ROOT / "packs" / "code-repo"))), (add_source.main, ("docs", str(docs), "--kind", "doc")),
                              (update.main, ()), (ask.main, ("refund",))):
            code, out, err = _run(command, *args, "--kb", wiki)
            if code == 4:
                with self.list.open("a", encoding="utf-8") as written:
                    written.writelines(line + "\n" for line in lines_of(out + err))
                self.list.chmod(0o600)
                code, out, err = _run(command, *args, "--kb", wiki)
            said.append(out + err)
        self.assertNotIn(value, "".join(said))
        self.assertIn("annexed.md", said[2] + said[3])
        named = {name: [line for line in said[2].splitlines() if line.startswith("refused ") and name in line] for name in ("annexed.md", "plain.md")}
        self.assertEqual([line.replace("annexed.md", "plain.md") for line in named["annexed.md"]], named["plain.md"])
        self.assertTrue(named["plain.md"], said[2])


class TestAnnexTrustLabeling(unittest.TestCase):
    def test_metadata_keys_are_separated_from_executable_filters(self) -> None:
        settings = [
            ("filter.annex.smudge", "git-annex smudge -- %f"),
            ("filter.annex.clean", "git-annex clean -- %f"),
            ("annex.uuid", "1111-2222"),
            ("annex.version", "10"),
            ("remote.gdrive.annex-uuid", "3333-4444"),
            ("annex.ssh-options", "-o x"),
            ("user.custom", "abc"),
        ]
        text, too_much = all_settings.everything(settings, [])
        self.assertEqual(too_much, "")
        starts_hdr = "These may start a program on this computer, or lead git to another place:"
        meta_hdr = "git-annex settings that only name a repository or leave it out:"
        other_hdr = "Other settings (it is not known what each of them does):"
        self.assertIn(meta_hdr, text)
        starts_block = text.split(starts_hdr, 1)[1].split(meta_hdr, 1)[0]
        meta_block = text.split(meta_hdr, 1)[1].split(other_hdr, 1)[0]
        other_block = text.split(other_hdr, 1)[1]

        for key in ("filter.annex.smudge", "filter.annex.clean", "annex.ssh-options"):
            self.assertIn(key, starts_block)
            self.assertNotIn(key, meta_block)
        for key in ("annex.uuid", "annex.version", "remote.gdrive.annex-uuid"):
            self.assertIn(key, meta_block)
        self.assertIn("user.custom", other_block)


class TestOfflineEvalAndCheck(unittest.TestCase):
    def test_offline_eval_and_check_work_while_fetch_stays_blocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            top = Path(tmp).resolve()
            kb = top / "wiki" / "kb"
            repo = top / "code"
            repo.mkdir()
            (repo / "app.py").write_text("def refund_days():\n    return 7\n", encoding="utf-8")
            _git(repo, "init", "-b", "main")
            _git(repo, "add", "app.py")
            _git(repo, "commit", "-m", "init")

            fs = LocalFS(ROOT)
            loader = TomlPackLoader()
            codec = WikiCodec()
            clock = FixedClock(datetime(2026, 12, 26, 3, 0, tzinfo=timezone.utc))
            pack_path = ROOT / "packs" / "code-repo"
            pack = loader.load(str(pack_path))

            with mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(top / "cfg"), "GUNGYE_WIKI_CACHE_DIR": str(top / "cache")}):
                init_kb(fs, loader, codec, clock, kb_dir=str(kb), pack_rel="packs/code-repo", pack_abs=str(pack_path))
                dump_dir = str(kb / "dumps")
                self.assertTrue(record_row(
                    codec, dump_dir, pack, faults_of, "source",
                    {"name": "app", "kind": "code", "location": "../../code", "main_branch": "main", "settings_json": "{}"},
                ).ok)
                self.assertTrue(record_row(
                    codec, dump_dir, pack, faults_of, "node",
                    {
                        "id": "fn.refund", "type": "function", "label": "refund_days",
                        "summary": "Refund window is 7 days",
                        "attrs_json": '{"path":"app.py","symbol":"refund_days"}',
                        "origin": "agent", "confidence": "heuristic",
                    },
                    [{
                        "kind": "code", "source": "app",
                        "locator_json": {"path": "app.py", "line": 1, "line_end": 2},
                        "anchor_json": {"commit": "aaa111", "sha256": "deadbeef" * 8},
                    }],
                ).ok)
                build_kb(codec, SqliteStore(str(kb / "kb.db")), clock, dump_dir, pack)
                (kb.parent / "eval.json").write_text(
                    json.dumps([{"question": "refund_days", "expected": ["fn.refund"]}]),
                    encoding="utf-8",
                )

                # Add unapproved git-annex keys to the source repository.
                _git(repo, "config", "annex.uuid", "1111-2222-3333")
                _git(repo, "config", "filter.annex.smudge", "git-annex smudge -- %f")

                code, out, err = _run(fetch.main, "--kb", str(kb))
                self.assertNotEqual(code, 0, out + err)

                code, out, err = _run(check.main, "--kb", str(kb))
                self.assertNotEqual(code, 0, out + err)

                for flag in ("--offline", "--no-fetch"):
                    with self.subTest(cmd="check", flag=flag):
                        code, out, err = _run(check.main, "--kb", str(kb), flag)
                        self.assertEqual(code, 0, out + err)
                        combined = out + err
                        self.assertIn("WARN", combined)
                        self.assertIn("C7_evidence_fresh", combined)
                        self.assertIn("C15_sources_indexed", combined)
                        self.assertIn("--offline", combined)

                code, _, _ = _run(check.main, "--kb", str(kb), "--offline", "--gate", "merge")
                self.assertEqual(code, 2)

                for flag in ("--offline", "--no-fetch"):
                    with self.subTest(cmd="eval", flag=flag):
                        code, out, err = _run(eval_cli.main, "--kb", str(kb), flag)
                        self.assertEqual(code, 0, out + err)
                        self.assertIn("WARN eval --offline", out + err)


if __name__ == "__main__":
    unittest.main()
