"""Search finds Korean inside compounds, lookups use indexes, and nothing is read twice."""

from __future__ import annotations

import collections
import hashlib
import io
import json
import re
import os
import sqlite3
import sys
import tempfile
import unicodedata
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.clock import FixedClock, SystemClock  # noqa: E402
from tests.living_codec import WITH_TEXT, WikiCodec  # noqa: E402
from tests.test_files_opened import reading  # noqa: E402
from gungye_wiki.adapters.evidence.design_adapter import DesignEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.law_adapter import LawEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.evidence.paper_adapter import PaperEvidenceAdapter  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.domain import derived  # noqa: E402
from gungye_wiki.domain.chunking import (  # noqa: E402
    chunk_design_units,
    chunk_law_articles,
    chunk_markdown_sections,
    chunk_paper_paragraphs,
)
from gungye_wiki.domain.model import Anchor, Locator, Rows, Source, canonical_json  # noqa: E402
from hosted import accept_places  # noqa: E402
from scripts import _wiring, query  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from test_query_alignment import _shop_kb_copy  # noqa: E402


def _rows(texts: dict[str, tuple[str, str]], nodes: int = 0) -> Rows:
    """`texts`: chunk id -> (section, text). Nodes call each other in a ring."""
    rows = Rows.empty()
    rows.upsert(
        "source",
        {"name": "docs", "kind": "doc", "location": "../docs", "main_branch": None, "settings_json": "{}"},
    )
    rows.set_table(
        "chunk",
        [
            {
                "chunk_id": cid,
                "source": "docs",
                "locator_json": canonical_json({"doc_id": "d.md", "section": section, "paragraph": 1}),
                "anchor_json": '{"sha256":"0"}',
                "parent_id": None,
                "text": text,
            }
            for cid, (section, text) in texts.items()
        ],
    )
    rows.set_table(
        "node",
        [
            {
                "id": f"fn.n{i}",
                "type": "function",
                "label": f"rule_{i}",
                "summary": "자동환불처리 규칙",
                "attrs_json": canonical_json({"path": "a.py", "symbol": f"rule_{i}"}),
                "origin": "extract",
                "confidence": "heuristic",
            }
            for i in range(nodes)
        ],
    )
    rows.set_table(
        "edge",
        [
            {
                "src": f"fn.n{i}",
                "rel": "calls",
                "dst": f"fn.n{(i + 1) % nodes}",
                "origin": "extract",
                "confidence": "heuristic",
            }
            for i in range(nodes)
        ],
    )
    return rows


class _TempCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.pack = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))

    def store(self, rows: Rows) -> SqliteStore:
        store = SqliteStore(str(self.tmp / "test.db"))
        store.rebuild(rows, self.pack, "fp", discard=True)
        return store


class KoreanSearchTest(_TempCase):
    def found(self, store: SqliteStore, term: str) -> set[str]:
        return {hit["chunk_id"] for hit in store.search_chunks([term])}

    def test_a_word_is_found_wherever_it_stands_in_a_compound(self) -> None:
        store = self.store(
            _rows(
                {
                    "compound": ("root", "자동환불처리는 접수 뒤에 한다"),
                    "end": ("root", "부분환불"),
                    "alone": ("root", "환불 안내"),
                    "decomposed": ("root", unicodedata.normalize("NFD", "즉시환불됨")),
                    "other": ("root", "환율 안내, 교환 불가"),
                }
            )
        )
        self.assertEqual(self.found(store, "환불"), {"compound", "end", "alone", "decomposed"})
        self.assertEqual(self.found(store, "환불처리"), {"compound"})
        self.assertEqual(self.found(store, "불"), {"compound", "end", "alone", "decomposed", "other"})

    def test_pieces_of_two_words_are_not_one_word(self) -> None:
        store = self.store(_rows({"apart": ("root", "가나 나다"), "joined": ("root", "가나다")}))
        self.assertEqual(self.found(store, "가나다"), {"joined"})

    def test_latin_words_keep_prefix_search_and_mix_with_korean(self) -> None:
        store = self.store(
            _rows({"mixed": ("root", "API키를 바꾼다"), "code": ("root", "check_refund_window(order)")})
        )
        self.assertEqual(self.found(store, "api"), {"mixed"})
        self.assertEqual(self.found(store, "키"), {"mixed"})
        self.assertEqual(self.found(store, "API키"), {"mixed"})
        self.assertEqual(self.found(store, "refu"), {"code"})
        self.assertEqual(self.found(store, "check_refund"), {"code"})
        self.assertEqual(self.found(store, '" * ('), set())

    def test_nodes_are_searched_the_same_way(self) -> None:
        self.assertEqual(len(self.store(_rows({}, nodes=3)).search_nodes(["환불"])), 3)

    def test_the_title_is_searched_and_counts_more_than_the_body(self) -> None:
        store = self.store(
            _rows(
                {
                    "a_body": ("안내", "환불 접수 순서 정리"),
                    "b_title": ("환불", "접수 순서 정리 안내"),
                    "c_none": ("root", "배송 접수 순서 정리"),
                }
            )
        )
        self.assertEqual([h["chunk_id"] for h in store.search_chunks(["환불"])], ["b_title", "a_body"])
        self.assertEqual(self.found(store, "root"), set())

    def test_chunk_titles(self) -> None:
        def title(locator: dict, text: str = "본문") -> str:
            return derived.chunk_title({"locator_json": json.dumps(locator), "text": text})

        self.assertEqual(title({"symbol": "OrderService"}), "OrderService order service")
        self.assertEqual(title({"act": "규정", "article": "제3조", "title": "환불"}), "규정 제3조 환불")
        self.assertEqual(title({"unit_id": "u1"}, "# 결제 화면\n설명"), "결제 화면")
        self.assertEqual(title({"path": "a.py", "symbol": None}), "")


class QueryPlanTest(_TempCase):
    def plans(self, store: SqliteStore, call) -> list[str]:
        """The plan of every SELECT the store really runs during `call`."""
        statements: list[str] = []
        connect = store._connect

        def traced() -> sqlite3.Connection:
            conn = connect()
            conn.set_trace_callback(statements.append)
            return conn

        with mock.patch.object(store, "_connect", traced):
            call()
        conn = connect()
        try:
            selects = [s for s in statements if s.startswith("SELECT")]
            self.assertTrue(selects)
            return [str(row[3]) for s in selects for row in conn.execute(f"EXPLAIN QUERY PLAN {s}")]
        finally:
            conn.close()

    def test_no_lookup_scans_a_table(self) -> None:
        store = self.store(_rows({"c1": ("root", "환불 안내")}, nodes=5))
        calls = {
            "chunks": lambda: store.search_chunks(["환불"]),
            "nodes": lambda: store.search_nodes(["환불"], types=["function"]),
            **{
                f"{direction}/{rel}": lambda d=direction, r=rel: store.neighbours(["fn.n1"], rel=r, direction=d)
                for direction in ("in", "out", "both")
                for rel in (None, "calls")
            },
        }
        for name, call in calls.items():
            with self.subTest(name):
                plan = self.plans(store, call)
                # Full-text search is a "scan" of its own index, plus one read of its settings. The letters after the number of the
                # index say what it is asked with; without them the whole table is read.
                scans = [p for p in plan if p.startswith("SCAN") and not re.search(r" VIRTUAL TABLE INDEX \d+:.", p)]
                scans = [p for p in scans if not p.endswith("_fts_config") and not p.startswith("SCAN json_each ")]  # the list that the caller gives
                self.assertEqual(scans, [], plan)
                if name.startswith(("in", "both")):
                    self.assertTrue(any("edge_by_dst" in p for p in plan), plan)


class ReadOnceTest(_TempCase):
    def count_reads(self) -> collections.Counter[str]:
        """Count file reads by file name from here to the end of the test."""
        reads: collections.Counter[str] = collections.Counter()
        for method in ("read_text", "read_bytes"):
            real = getattr(Path, method)

            def counted(path, *args, _real=real, **kwargs):
                reads[path.name] += 1
                return _real(path, *args, **kwargs)

            patcher = mock.patch.object(Path, method, counted)
            patcher.start()
            self.addCleanup(patcher.stop)
        return reads

    def test_a_search_reads_the_store_once_over_one_connection(self) -> None:
        kb, _, _ = _shop_kb_copy(self)
        accept_places(self, kb, ROOT / "examples" / "shop" / "code", ROOT / "examples" / "shop" / "docs")
        said, count = [], collections.Counter()
        loaded, connected, built = SqliteStore.load_all, SqliteStore._connect, SqliteStore.rebuild

        def counted(name, real):
            def call(*args, **more):
                count[name] += 1
                return real(*args, **more)
            return call

        with mock.patch.dict(os.environ, GUNGYE_WIKI_CACHE_DIR=str(kb.parent / "cache")), \
                mock.patch.object(_wiring, "SystemClock", return_value=FixedClock(datetime.now(timezone.utc))), \
                mock.patch.object(SqliteStore, "load_all", counted("load_all", loaded)), \
                mock.patch.object(SqliteStore, "_connect", counted("connect", connected)), \
                mock.patch.object(SqliteStore, "rebuild", counted("rebuild", built)):
            for _ in range(2):  # the second one opens the kept view
                count.clear()
                out = io.StringIO()
                with redirect_stdout(out), redirect_stderr(io.StringIO()):
                    self.assertEqual(query.main(["환불 기간", "--kb", str(kb)]), 0)
                said.append(out.getvalue())
        self.assertEqual(said[0], said[1])
        self.assertIn("refund", said[1])
        self.assertEqual(count, {"load_all": 1, "connect": 1})

    def test_reads_in_one_go_see_one_state_and_close_the_file(self) -> None:
        store = self.store(_rows({"c1": ("root", "환불 안내")}))
        with store.reading():
            with store.reading():
                self.assertEqual(len(store.search_chunks(["환불"])), 1)
            opened = store._shared
            self.assertEqual(len(store.load_all().table("chunk")), 1)
            self.assertIs(store._shared, opened)
        with self.assertRaises(sqlite3.ProgrammingError):
            opened.execute("SELECT 1")
        self.assertEqual(len(store.search_chunks(["환불"])), 1)
        with self.assertRaises(ZeroDivisionError), store.reading():
            raise ZeroDivisionError
        self.assertIsNone(store._shared)

    def test_a_build_reads_each_dump_file_once(self) -> None:
        codec, folder = WikiCodec(), str(self.tmp / "tables")
        codec.write(folder, _rows({"c1": ("root", "환불 안내")}, nodes=3))
        store = SqliteStore(str(self.tmp / "test.db"))
        self.assertTrue(build_kb(codec, store, SystemClock(), folder, self.pack).applied_migrations)
        self.assertEqual(
            store.fingerprint(), derived.compute_fingerprint(self.pack.raw_fingerprint, codec.fingerprint(folder))
        )
        with reading(Path(folder)) as known:
            self.assertTrue(build_kb(codec, store, SystemClock(), folder, self.pack).ok)
        self.assertEqual(known, {}, "the database has them")
        with reading(Path(folder)) as anew:
            self.assertTrue(build_kb(WikiCodec(), store, SystemClock(), folder, self.pack).ok)
        self.assertEqual(anew, dict.fromkeys((path.name for path in Path(folder).glob("*.sql")), 1))

    def test_evidence_checks_read_each_source_file_once(self) -> None:
        documents = {
            "doc": (
                DocEvidenceAdapter(),
                {f"d{f}.md": "".join(f"## 절 {n}\n\n내용 {f}-{n}\n\n" for n in range(6)) for f in range(2)},
                chunk_markdown_sections,
            ),
            "law": (
                LawEvidenceAdapter(),
                {
                    f"l{f}.md": f"# 규정{f}\neffective_from: 2026-01-01\n\n"
                    + "".join(f"## 제{n}조 (항목)\n내용 {f}-{n}\n\n" for n in range(1, 7))
                    for f in range(2)
                },
                chunk_law_articles,
            ),
            "paper": (
                PaperEvidenceAdapter(),
                {"p_v1.txt": "[[page 1]]\n" + "\n\n".join(f"문단 {n}" for n in range(6))},
                chunk_paper_paragraphs,
            ),
            "design": (
                DesignEvidenceAdapter(),
                {f"u{f}.unit.md": f"---\nunit_id: u{f}\n---\n# 화면 {f}\n설명 {f}\n" for f in range(4)},
                chunk_design_units,
            ),
        }
        reads = self.count_reads()
        for kind, (adapter, files, chunker) in documents.items():
            with self.subTest(kind), command_scope():
                folder = self.tmp / kind
                folder.mkdir()
                for name, text in files.items():
                    (folder / name).write_text(text, encoding="utf-8")
                src = Source(name=kind, kind=kind, location=str(folder), main_branch=None, settings_json="{}")
                reads.clear()
                checked = 0
                for name, text in files.items():
                    for chunk in chunker(kind, name, text):
                        loc = Locator(kind=kind, data=dict(chunk.locator))
                        anchor = adapter.anchor(src, loc)
                        self.assertEqual(adapter.is_current(src, loc, anchor).status.value, "same")
                        self.assertTrue(adapter.is_servable(src, anchor))
                        checked += 1
                self.assertGreaterEqual(checked, 4)
                self.assertEqual(dict(reads), {name: 1 for name in files})

    def test_loading_the_kb_again_sees_changed_files(self) -> None:
        """`sync.py watch` is one command that loads the KB on every run."""
        doc = self.tmp / "d.md"
        doc.write_text("## 절\n\n처음\n", encoding="utf-8")
        src = Source(name="docs", kind="doc", location=str(self.tmp), main_branch=None, settings_json="{}")
        adapter = DocEvidenceAdapter()
        loc = Locator(kind="doc", data={"doc_id": "d.md", "section": "절", "paragraph": 1})
        with command_scope():
            anchor = adapter.anchor(src, loc)
            doc.write_text("## 절\n\n나중\n", encoding="utf-8")
            self.assertEqual(adapter.is_current(src, loc, anchor).status.value, "same")
            load_kb_context(str(ROOT / "examples" / "shop" / "kb"), sources="skip")
            self.assertEqual(adapter.is_current(src, loc, anchor).status.value, "changed")

    def test_blocks_under_a_repeated_heading_stay_current(self) -> None:
        (self.tmp / "d.md").write_text("# 절\n\n하나\n\n# 절\n\n둘\n", encoding="utf-8")
        src = Source(name="docs", kind="doc", location=str(self.tmp), main_branch=None, settings_json="{}")
        loc = Locator(kind="doc", data={"doc_id": "d.md", "section": "절", "paragraph": 1})
        for text, status in (("하나", "same"), ("둘", "same"), ("셋", "changed")):
            anchor = Anchor(kind="doc", data={"sha256": hashlib.sha256(text.encode("utf-8")).hexdigest()})
            self.assertEqual(DocEvidenceAdapter().is_current(src, loc, anchor).status.value, status, text)


class DumpStateTest(_TempCase):
    def test_load_agrees_with_the_single_purpose_reads(self) -> None:
        codec, folder = WikiCodec(dump_format=WITH_TEXT), self.tmp / "tables"
        rows = _rows({"c1": ("root", "it's ''quoted''\r\n둘째 줄 || char(10)\u2028끝'")}, nodes=3)
        codec.write(str(folder), rows)
        state = codec.load(str(folder))
        self.assertEqual(state.rows.to_dict(), rows.to_dict())
        self.assertEqual(state.fingerprint, codec.fingerprint(str(folder)))
        self.assertEqual((state.format_errors, codec.check_format(str(folder))), ([], []))
        for path in folder.glob("*.sql"):  # a Windows checkout
            path.write_bytes(path.read_bytes().replace(b"\n", b"\r\n"))
        windows = codec.load(str(folder))
        self.assertEqual(windows.rows.to_dict(), rows.to_dict())
        self.assertEqual(windows.fingerprint, state.fingerprint)

    def test_broken_dumps_are_reported(self) -> None:
        codec, folder = WikiCodec(), self.tmp / "tables"
        codec.write(str(folder), _rows({}, nodes=3))
        table = folder / "node.sql"
        lines = table.read_text(encoding="utf-8").splitlines()
        table.write_text("\n".join(reversed(lines)), encoding="utf-8")
        errors = codec.load(str(folder)).format_errors
        self.assertTrue(any("missing trailing newline" in e for e in errors), errors)
        self.assertTrue(any("not strictly sorted" in e for e in errors), errors)
        table.write_text(lines[0].replace("');", ");") + "\n", encoding="utf-8")
        self.assertTrue(any("node.sql:1: unterminated" in e for e in codec.check_format(str(folder))))
        with self.assertRaisesRegex(ValueError, "node.sql:1: unterminated"):
            codec.load(str(folder))
        self.assertEqual(codec.load(str(self.tmp / "none")).format_errors, ["empty input"])

    def test_a_database_with_another_index_version_reads_as_stale(self) -> None:
        now = derived.compute_fingerprint("p", "d")
        with mock.patch.object(derived, "INDEX_VERSION", derived.INDEX_VERSION - 1):
            self.assertNotEqual(derived.compute_fingerprint("p", "d"), now)


if __name__ == "__main__":
    unittest.main()
