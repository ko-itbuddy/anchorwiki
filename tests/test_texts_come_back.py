"""The text of a passage that this computer does not have is read again from its original, and kept only when it is that text.
All values are invented."""

from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from gungye_wiki.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter, DocLinesAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store import stamps  # noqa: E402
from gungye_wiki.adapters.store.first import RowsFirst  # noqa: E402
from gungye_wiki.adapters.store.living_codec import LivingCodec  # noqa: E402
from gungye_wiki.adapters.vcs import git_env  # noqa: E402
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl  # noqa: E402
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl  # noqa: E402
from gungye_wiki.application import texts_uc  # noqa: E402
from gungye_wiki.application.ingest_uc import chunk_rows  # noqa: E402
from gungye_wiki.application.texts_uc import TextsOutcome, bring_texts  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.pack_schema import ChunkerRule, EvidenceKindSpec  # noqa: E402
from gungye_wiki.domain.not_seen import FILE_GONE, FOLDER_AWAY, NOT_HELD, OTHER_KIND, OTHER_TEXT, SENSITIVE  # noqa: E402
from tests.living_codec import WikiCodec, said_by_files  # noqa: E402
from tests.test_fresh_read import git  # noqa: E402
from tests.test_living_codec import CLOCK  # noqa: E402
from tests.test_local_text import without_texts  # noqa: E402

# Kind of the source -> its pack, a file of it and what stands there. Each has two passages or more, but for a unit, which is one.
KINDS = {
    "code": ("code-repo", "pay/charge.py", 'LIMIT = 3\n\n\ndef charge(amount):\n    """Takes money."""\n    return amount\n\n\nclass Till:\n    def open(self):\n        return LIMIT\n'),
    "doc": ("code-repo", "guide/leave.md", "# Leave\n\nTwenty five days a year.\n\nAsk your lead.\n\n# Leave\n\nTwenty five days a year.\n"),
    "law": ("policy-docs", "rules/loan.md", "# Loans\neffective_from: 2025-03-01\nversion: v2\n\n## 제1조 (기간)\n21일로 한다.\n\n## 제2조 (연장)\n한 번 연장한다.\n"),
    "design": ("ui-design", "screens/home.unit.md", "# Home\nunit_id: home\nunit_kind: screen\nconnector: figma\n\nShows the books of today.\n\nA button opens the till.\n"),
    "log": ("work-log", "2026/day.md", "# Day\n\n- one thing\n  and its rest\n- another\n- one thing\n  and its rest\n"),
    "paper": ("policy-docs", "more/lamps_v2.txt", "[[page 1]]\nLamps are bright.\n\nLamps are bright.\n\n[[page 2]]\nLamps need oil.\n"),
    "web": ("policy-docs", "more/parcel.md", "Parcels leave on Monday.\n\nRead more.\n\nA parcel needs\nan address.\n\nRead more.\n"),
}
RULES = (ChunkerRule("papers", "paper", ("*.txt", "*.md"), "paper_paragraphs"), ChunkerRule("pages", "web", ("*.txt", "*.md"), "web_sections"))
ADDRESS = "https://shop.example.invalid/parcels"


class TextsComeBackCase(unittest.TestCase):
    def setUp(self) -> None:
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.repo, self.fs = self.home / "originals", LocalFS(ROOT)
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.git, folder = GitVersionControl(), NoneVersionControl()
        self.vcs: dict[str, Any] = {"code": self.git, "none": folder}
        self.adapters: dict[str, Any] = {"code": CodeEvidenceAdapter(self.git), "doc": DocEvidenceAdapter(), "doc_lines": DocLinesAdapter(), "law": LawEvidenceAdapter(), "design": DesignEvidenceAdapter(), "paper": PaperEvidenceAdapter()}

    def write(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            (self.repo / name).write_text(text, encoding="utf-8", newline="\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-qm", "texts")

    def read_first(self, kind: str, text: str = "", beside: str = "") -> Rows:
        """The rows of a new wiki that took in one source of this kind, as the program makes them. `beside`: a file of a second one."""
        pack, file, usual = KINDS[kind]
        self.kb, self.pack = self.home / f"wiki-{kind}", TomlPackLoader().load(str(ROOT / "packs" / pack))
        if kind in ("paper", "web"):  # no pack of ours cuts them
            self.pack = replace(self.pack, chunkers=RULES, evidence_kinds={**self.pack.evidence_kinds, kind: EvidenceKindSpec(kind, kind)})
        (self.kb / "dumps").mkdir(parents=True)
        first = RowsFirst(lambda: self.home / f"cache-{kind}", self.pack)
        self.codec, self.database = LivingCodec(SqlDumpCodec(clock=CLOCK, first=first), first, CLOCK), first.databases()[0]
        self.write({f"{kind}/{file}": text or usual} | ({f"beside/{file}": beside} if beside else {}))
        if kind == "web":  # its pages lie in the wiki
            self.write({f"web/{file}.meta.json": json.dumps({"url": ADDRESS, "retrieved_at": "2026-12-21"})})
            (self.kb / "snapshots").symlink_to(self.repo / "web")
        rows = Rows()
        rows.set_table("source", [
            {"name": name, "kind": kind, "location": ADDRESS if kind == "web" else str(self.repo / folder), "main_branch": None, "settings_json": "{}"}
            for name, folder in (("s", kind), ("t", "beside")) if folder == kind or beside])
        made, outcome = chunk_rows(self.fs, self.pack, self.vcs, self.adapters, rows, kb_dir=str(self.kb))
        self.assertEqual((outcome.ok, outcome.errors), (True, []))
        return made

    def forget_texts(self, rows: Rows) -> None:
        """The wiki as another computer has it that took its files: every place, and no text."""
        self.known = {str(c["chunk_id"]): str(c["text"]) for c in rows.table("chunk")}
        dumps = str(self.kb / "dumps")
        WikiCodec().write(dumps, rows)
        way, state = self.codec.way(self.database, dumps), said_by_files(dumps)
        found = stamps.look(Path(dumps), {}, way.clock, stamps.migrations(Path(dumps)))
        with self.database.become(without_texts(rows), state.uids, None, lambda db: way.say(db, found.stamps, "1"))[0]:
            pass

    def bring(self, closed: dict[str, str] | None = None, **how: Any) -> TextsOutcome:
        return bring_texts(
            self.codec, self.codec, self.fs, self.pack, self.vcs, self.adapters, self.git,
            kb_dir=str(self.kb), dump_dir=str(self.kb / "dumps"), closed=closed or {}, **how)

    def texts(self) -> dict[str, str | None]:
        with self.codec.look(str(self.kb / "dumps")) as look:
            return {c["chunk_id"]: c["text"] for c in look.find("chunk")}

    def why(self, outcome: TextsOutcome) -> dict[str, tuple[str, int]]:
        return {one.source: (one.reason, one.count) for one in outcome.tried}


class TextsComeBackTest(TextsComeBackCase):
    def test_text_comes_back_equal(self) -> None:
        for kind in KINDS:
            with self.subTest(kind):
                self.forget_texts(self.read_first(kind))
                self.assertEqual(set(self.texts().values()), {None})
                self.assertEqual(self.bring(), TextsOutcome(len(self.known), ()))
                self.assertEqual(self.texts(), self.known)

    def test_a_second_run_does_no_work(self) -> None:
        rows = self.read_first("code")
        rows.set_table("chunk", [_with(c, "anchor_json", blob_sha="12" * 20) if n else c for n, c in enumerate(rows.table("chunk"))])
        self.forget_texts(rows)
        outcome = self.bring()
        self.assertEqual((outcome.kept, self.why(outcome)), (1, {"s": (NOT_HELD, len(self.known) - 1)}))
        with mock.patch.object(self.git, "contents_here", side_effect=AssertionError("looked again")), \
                mock.patch.object(self.codec, "keep_texts", side_effect=AssertionError("written again")):
            self.assertEqual(self.bring(), TextsOutcome(0, outcome.tried))
        with mock.patch.object(self.git, "contents_here", wraps=self.git.contents_here) as asked:
            self.bring(again=True)
            self.write({"code/other.py": "NEW = 1\n"})
            self.bring()
        self.assertEqual(asked.call_count, 2)

    def test_other_text_is_not_kept(self) -> None:
        rows = self.read_first("code")
        places = [json.loads(str(c["locator_json"])) for c in rows.table("chunk")]
        rows.set_table("chunk", [_with(c, "locator_json", line_end=p["line_end"] + 1) for c, p in zip(rows.table("chunk"), places)])
        self.forget_texts(rows)
        outcome = self.bring()
        self.assertEqual((outcome.kept, self.why(outcome)), (0, {"s": (OTHER_TEXT, len(self.known))}))
        self.assertEqual(set(self.texts().values()), {None})

    def test_a_missing_blob_leaves_the_others(self) -> None:
        rows = self.read_first("code")
        gone, *others = rows.table("chunk")
        rows.set_table("chunk", [_with(gone, "anchor_json", blob_sha="12" * 20), *others])
        self.forget_texts(rows)
        self.assertEqual(self.why(self.bring()), {"s": (NOT_HELD, 1)})
        self.assertEqual(self.texts(), {**self.known, gone["chunk_id"]: None})

    def test_personal_data_is_not_kept(self) -> None:
        """What the first reading refuses is not kept either, whoever wrote its row."""
        rows = self.read_first("code")
        text = 'def sign_in():\n    return "ghp_' + "a1B2" * 9 + '"\n'
        self.write({"code/pay/sign.py": text})
        body, like = text.rstrip("\n"), dict(rows.table("chunk")[0])
        rows.upsert("chunk", {
            **like, "chunk_id": "chk.0000000000000001", "text": "x",
            "locator_json": json.dumps({"path": "pay/sign.py", "line": 1, "line_end": 2, "symbol": "sign_in"}),
            "anchor_json": json.dumps({
                "commit": git(self.repo, "rev-parse", "HEAD"), "blob_sha": git(self.repo, "rev-parse", "HEAD:code/pay/sign.py"),
                "sha256": hashlib.sha256(body.encode()).hexdigest()})})
        self.forget_texts(rows)
        self.assertEqual(self.why(self.bring()), {"s": (SENSITIVE, 1)})
        self.assertIsNone(self.texts()["chk.0000000000000001"])

    def test_a_document_that_changed_gives_its_text_from_history(self) -> None:
        for how in ("changed", "gone"):
            with self.subTest(how):
                self.setUp()
                self.forget_texts(self.read_first("doc"))
                _, file, text = KINDS["doc"]
                for n in range(12):  # more than one question to git takes
                    self.write({f"doc/{file}": f"# Leave\n\nNumber {n}.\n"})
                if how == "gone":
                    (self.repo / "doc" / file).unlink()
                    self.write({"doc/other.md": "Something else.\n"})
                self.assertEqual(self.bring(), TextsOutcome(len(self.known), ()))
                self.assertEqual(self.texts(), self.known)

    def test_a_paper_comes_back(self) -> None:
        self.forget_texts(self.read_first("paper"))
        self.assertEqual(self.bring(), TextsOutcome(3, ()))
        self.assertEqual(self.texts(), self.known)

    def test_a_page_comes_back(self) -> None:
        """Each block of it, also one that stands there twice."""
        self.forget_texts(self.read_first("web"))
        self.assertEqual(self.bring(), TextsOutcome(4, ()))
        self.assertEqual(self.texts(), self.known)

    def test_a_page_that_changed_gives_its_text_from_history(self) -> None:
        self.forget_texts(self.read_first("web"))
        self.write({"web/more/parcel.md": "Parcels do not leave any more.\n"})
        self.assertEqual(self.bring(), TextsOutcome(4, ()))
        self.assertEqual(self.texts(), self.known)

    def test_a_passage_that_does_not_name_its_page_is_looked_for_in_all(self) -> None:
        rows = self.read_first("web")
        rows.set_table("chunk", [{**c, "anchor_json": '{"sha256":"ab"}'} for c in rows.table("chunk")])
        self.write({"web/another.txt": "Something else.\n"})
        self.forget_texts(rows)
        self.assertEqual(self.bring(), TextsOutcome(4, ()))
        self.assertEqual(self.texts(), self.known)

    def test_a_page_that_is_not_there_is_named(self) -> None:
        rows = self.read_first("web")
        self.write({"outside.md": KINDS["web"][2]})
        first, *others = rows.table("chunk")
        rows.set_table("chunk", [_with(first, "anchor_json", snapshot="../outside.md"), *(_with(c, "anchor_json", snapshot="gone.md") for c in others)])
        self.forget_texts(rows)
        self.assertEqual(self.why(self.bring())["s"][1], 4)  # no place outside the folder of the pages is opened
        rows.set_table("chunk", [_with(c, "anchor_json", snapshot="gone.md") for c in rows.table("chunk")])
        self.forget_texts(rows)
        self.assertEqual(self.why(self.bring()), {"s": (FILE_GONE, 4)})
        (self.kb / "snapshots").unlink()
        self.assertEqual(self.why(self.bring()), {"s": (FILE_GONE, 4)})

    def test_a_page_with_personal_data_is_not_kept(self) -> None:
        with mock.patch("gungye_wiki.domain.pieces.find_personal", return_value=[]):  # as a program without this screen took it in
            self.forget_texts(self.read_first("web", "Write to min.su@bookshop-hana.co.kr.\n\nOpen from nine.\n"))
        self.assertEqual(self.why(self.bring()), {"s": (SENSITIVE, 2)})
        self.assertEqual(set(self.texts().values()), {None})

    def test_a_document_without_a_history_that_says_it(self) -> None:
        rows = self.read_first("doc")
        rows.set_table("chunk", [{**c, "chunk_id": f"chk.{n:016}", "anchor_json": '{"sha256":"ab"}'} for n, c in enumerate(rows.table("chunk"))])
        self.forget_texts(rows)
        self.assertEqual(self.why(self.bring()), {"s": (OTHER_TEXT, 3)})
        (self.repo / "doc" / KINDS["doc"][1]).unlink()
        self.write({"doc/other.md": "Something else.\n"})
        self.assertEqual(self.why(self.bring()), {"s": (FILE_GONE, 3)})

    def test_a_document_with_personal_data_is_not_kept(self) -> None:
        text = "# Desk\n\nWrite to min.su@bookshop-hana.co.kr.\n\nOpen from nine.\n"
        with mock.patch("gungye_wiki.domain.pieces.find_personal", return_value=[]):  # as a program without this screen took it in
            self.forget_texts(self.read_first("doc", text))
        self.assertEqual(self.why(self.bring()), {"s": (SENSITIVE, 2)})
        (self.kb / "kb.toml").write_text(
            'pack = "packs/code-repo"\n[[personal_data.allowed]]\nsource = "s"\ndocument = "guide/leave.md"\nreason = "the desk"\n', encoding="utf-8")
        self.assertEqual(self.bring(), TextsOutcome(2, ()))  # the setting is part of the state

    def test_an_untrusted_source_gets_no_git_call(self) -> None:
        for kind in KINDS:
            self.forget_texts(self.read_first(kind))
            with self.subTest(kind), mock.patch.object(git_env.subprocess, "run", side_effect=AssertionError("git was started")), \
                    mock.patch.object(git_env.subprocess, "Popen", side_effect=AssertionError("git was started")):
                self.assertEqual(self.why(self.bring({"s": "not accepted"})), {"s": ("not accepted", len(self.known))})
                self.assertEqual(set(self.texts().values()), {None})

    def test_a_source_that_is_not_here_is_named(self) -> None:
        self.forget_texts(self.read_first("code"))
        self.repo.rename(self.home / "elsewhere")
        self.assertEqual(self.why(self.bring()), {"s": (FOLDER_AWAY, len(self.known))})
        (self.home / "elsewhere").rename(self.repo)
        self.assertEqual(self.why(self.bring()), {})

    def test_a_kind_that_is_not_read_again_is_named(self) -> None:
        self.forget_texts(self.read_first("doc"))
        with mock.patch.dict(texts_uc.FILE_IN, clear=True):
            self.assertEqual(self.why(self.bring()), {"s": (OTHER_KIND, len(self.known))})

    def test_all_code_of_a_repository_is_read_by_one_process(self) -> None:
        self.forget_texts(self.read_first("code", beside="def b():\n    return 1\n"))
        self.assertGreater(len(self.known), 3)
        with mock.patch.object(GitVersionControl, "_bytes", side_effect=GitVersionControl._bytes) as asked:
            outcome = self.bring()
        self.assertEqual((outcome.kept, outcome.tried), (len(self.known), ()))
        self.assertEqual([call.args[1][:2] for call in asked.call_args_list], [["cat-file", "--batch"]])


def _with(row: dict[str, Any], column: str, **parts: Any) -> dict[str, Any]:
    return {**row, column: json.dumps({**json.loads(row[column]), **parts})}


if __name__ == "__main__":
    unittest.main()
