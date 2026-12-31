"""Check explicit document and version-control ports and their application callers."""

from __future__ import annotations

import tests  # noqa: F401

import ast
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from gungye_wiki.adapters.codec.document_cache import DocumentCache
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.first import RowsFirst
from gungye_wiki.adapters.store.living_codec import LivingCodec, LocalDocumentCodec
from gungye_wiki.adapters.vcs.cited_git import CitedGit
from gungye_wiki.adapters.vcs.git_facts import command_scope
from gungye_wiki.adapters.vcs.git_vcs import GitVersionControl
from gungye_wiki.adapters.vcs.none_vcs import NoneVersionControl
from gungye_wiki.application.build_uc import BuildResult, build_kb, take_older_texts
from gungye_wiki.application.ingest_uc import IngestOutcome, ingest_sources
from gungye_wiki.application.migrate_uc import MigrationStatus
from gungye_wiki.application.restore_docs_uc import restore_local_documents
from gungye_wiki.application.view_uc import _restore_documents, open_view, refresh_stamp
from gungye_wiki.domain.model import KBConfig, Rows, Source, SourceUnreachableError
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import Settings
from gungye_wiki.ports.protocols import (
    SourceSnapshotter,
    VersionControl,
    codec_document_cache,
    codec_document_pack,
    codec_indexed_documents,
    codec_restore_documents,
    codec_text_keeper,
)
from gungye_wiki.ports.rows import Row
from scripts._wiring import make_first, make_vcs_by_kind
from tests.living_codec import LivingCodec as TestCodec
from tests.rows_contract import CLOCK, PACK, ROOT, chunk, source
from tests.test_fresh_read import GitKBCase, git


class HexagonalPortsTest(unittest.TestCase):
    def test_application_uses_ports_directly(self) -> None:
        modules = ("view_uc", "build_uc", "ingest_uc", "cut_files", "sources", "documents_uc", "refresh_uc")
        for module in modules:
            path = ROOT / "gungye_wiki" / "application" / f"{module}.py"
            for call in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(call, ast.Call) or len(call.args) < 2:
                    continue
                function = call.func
                if not isinstance(function, ast.Name) or function.id not in {"getattr", "hasattr"}:
                    continue
                target, attribute = call.args[:2]
                self.assertFalse(
                    any(
                        isinstance(node, ast.Name) and node.id in {"codec", "vcs"}
                        or isinstance(node, ast.Attribute) and node.attr in {"codec", "vcs"}
                        for node in ast.walk(target)
                    ) or isinstance(attribute, ast.Constant) and attribute.value == "vcs",
                    f"{path.name}:{call.lineno}",
                )

    def test_passage_codecs_expose_defaults(self) -> None:
        files = SqlDumpCodec()
        first = RowsFirst(lambda: None, PACK)
        for codec, pack in (
            (files, None), (LivingCodec(files, first, CLOCK), None),
            (LocalDocumentCodec(files, first, CLOCK), PACK), (TestCodec(), None),
        ):
            with self.subTest(codec=type(codec)):
                self.assertIsNone(codec_restore_documents(codec))
                self.assertIs(codec_text_keeper(codec), None if codec is files else codec)
                self.assertIsNone(codec_document_cache(codec))
                self.assertIs(codec_document_pack(codec), pack)
                self.assertEqual(codec_indexed_documents(codec, Rows.empty()), set())

    def test_version_control_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            src = Source("guide", "doc", folder, None, "{}")
            implementations: tuple[VersionControl, ...] = (NoneVersionControl(), GitVersionControl())
            for vcs in implementations:
                with self.subTest(vcs=type(vcs)):
                    self.assertEqual(vcs.cited_commit_state(src, "a" * 40), "")
                    self.assertEqual(tuple(vcs.closed_folders(src)), ())


class OptionalDocumentPortsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = self.enterContext(tempfile.TemporaryDirectory())
        self.dump_dir = str(Path(self.kb) / "dumps")
        self.enterContext(patch(
            "gungye_wiki.application.build_uc.apply_pending_migrations",
            return_value=MigrationStatus(ok=True, applied=[], errors=[]),
        ))

    def test_build_reports_restore_errors(self) -> None:
        restore = Mock(side_effect=lambda codec, dump_dir: ["read error"])
        assigned = Mock()
        assigned.restore_documents = restore
        for codec in (SimpleNamespace(restore_documents=restore), Mock(restore_documents=restore), assigned):
            with self.subTest(codec=type(codec)):
                restore.reset_mock()
                codec.locked = lambda _: nullcontext(True)
                self.assertEqual(
                    build_kb(codec, Mock(), CLOCK, self.dump_dir, PACK),
                    BuildResult(ok=False, errors=["read error"]),
                )
                restore.assert_called_once_with(codec, self.dump_dir)

    def test_build_reads_older_texts_only_with_a_keeper(self) -> None:
        rows = Rows({"source": [source("app")], "chunk": [{**chunk("c1", None), "text": None}]})
        files = SqlDumpCodec()
        living = LivingCodec(files, RowsFirst(lambda: None, PACK), CLOCK)
        for codec, expected in ((files, 0), (living, 1)):
            with self.subTest(codec=type(codec)):
                store = Mock()
                store.older_texts.return_value = {}
                with (
                    patch.object(codec, "locked", return_value=nullcontext(True)),
                    patch("gungye_wiki.application.build_uc._stored", return_value=(rows, "mark", {}, {})),
                    patch("gungye_wiki.application.build_uc.take_older_texts", wraps=take_older_texts) as take,
                ):
                    result = build_kb(codec, store, CLOCK, self.dump_dir, PACK, personal=Settings())
                self.assertTrue(result.ok, result.errors)
                self.assertEqual(take.call_count, expected)
                self.assertEqual(store.older_texts.call_count, expected)

    def test_codec_doubles_need_no_document_ports(self) -> None:
        rows = Rows.empty()
        look = Mock()
        look.everything.return_value = rows
        look.mark.return_value = "mark"
        look.uids.return_value = {}
        look.times.return_value = {}
        fs = LocalFS()
        for codec in (Mock(), MagicMock(), SimpleNamespace()):
            for touched in (False, True) if isinstance(codec, Mock) else (False,):
                with self.subTest(codec=type(codec), touched=touched):
                    if touched:
                        codec.restore_documents
                        codec.indexed_local_documents
                    codec.locked = lambda _: nullcontext(True)
                    codec.look = lambda _: nullcontext(look)
                    result = build_kb(codec, Mock(), CLOCK, self.dump_dir, PACK)
                    self.assertTrue(result.ok, result.errors)
                    self.assertEqual(result.errors, [])
                    outcome = IngestOutcome(True, 0, [])
                    with patch("gungye_wiki.application.ingest_uc.chunk_rows", return_value=(rows, outcome)) as cut:
                        self.assertEqual(
                            ingest_sources(fs, codec, PACK, {}, {}, kb_dir=self.kb, dump_dir=self.dump_dir),
                            outcome,
                        )
                    self.assertIsNone(cut.call_args.kwargs["document_cache"])
                    with patch("gungye_wiki.application.view_uc.chunk_rows", return_value=(rows, outcome)) as cut:
                        self.assertEqual(_restore_documents(fs, codec, PACK, {}, {}, rows, self.kb, {"guide"}), (rows, (), []))
                    self.assertIsNone(cut.call_args.kwargs["document_cache"])
                    if touched:
                        codec.restore_documents.assert_not_called()
                        codec.indexed_local_documents.assert_not_called()


class DocumentPackLookupTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = self.enterContext(tempfile.TemporaryDirectory())
        self.dump_dir = str(Path(self.kb) / "dumps")

    def test_unset_property_skips_refresh_and_view_restoration(self) -> None:
        class Codec(SqlDumpCodec):
            @property
            def document_pack(self) -> Pack:
                raise AttributeError("there is no document pack for this codec")

        codec = Codec()
        look = Mock()
        look.find.return_value = []
        codec.look = lambda *args: nullcontext(look)
        self.assertEqual(refresh_stamp(
            LocalFS(), codec, CLOCK, {}, kb_dir=self.kb, dump_dir=self.dump_dir,
            mode="manual", ttl_seconds=0,
        ), ([], []))
        self.assertIsNone(codec_document_pack(codec))
        self.assert_view_documents(codec, enabled=False)

    def test_pack_property_enables_view_restoration(self) -> None:
        class Codec(SqlDumpCodec):
            @property
            def document_pack(self) -> Pack:
                return PACK

        codec = Codec()
        self.assertIs(codec_document_pack(codec), PACK)
        self.assert_view_documents(codec, enabled=True)

    def assert_view_documents(self, codec: SqlDumpCodec, *, enabled: bool) -> None:
        rows = Rows.empty()
        documents = {"guide": "doc"}
        with (
            patch.object(codec, "state", create=True, return_value=SimpleNamespace(rows=rows, fingerprint="mark")),
            patch("gungye_wiki.application.view_uc.local_documents", return_value=documents) as select,
            patch("gungye_wiki.application.view_uc._restore_documents", return_value=(rows, (), ["stop"])) as restore,
        ):
            self.assertEqual(open_view(
                LocalFS(), codec, CLOCK, PACK, {}, {}, kb_dir=self.kb, dump_dir=self.dump_dir,
                stores=Mock(), notes=Mock(),
            ), (None, ["stop"]))
        if enabled:
            select.assert_called_once_with([], PACK)
            self.assertIs(restore.call_args.args[-1], documents)
        else:
            select.assert_not_called()
            self.assertEqual(restore.call_args.args[-1], {})

    def test_runtime_error_from_property_propagates(self) -> None:
        class Codec(SqlDumpCodec):
            @property
            def document_pack(self) -> Pack:
                raise RuntimeError("could not load the document pack")

        with self.assertRaisesRegex(RuntimeError, "could not load the document pack"):
            codec_document_pack(Codec())

    def test_mock_preserves_wrapped_codec_attributes(self) -> None:
        codec = LocalDocumentCodec(SqlDumpCodec(), RowsFirst(lambda: None, PACK), CLOCK)
        cache = object()
        codec.document_cache = cache
        wrapped = Mock(wraps=codec)
        wrapped.document_pack
        wrapped.document_cache
        self.assertTrue(codec_document_pack(wrapped) is PACK)
        self.assertIs(codec_document_cache(wrapped), cache)

    def test_mock_ignores_dynamic_codec_attributes(self) -> None:
        real_codec = LocalDocumentCodec(SqlDumpCodec(), RowsFirst(lambda: None, PACK), CLOCK)
        for make_mock in (Mock, MagicMock, lambda: Mock(spec=real_codec)):
            for touched in (False, True):
                codec = make_mock()
                with self.subTest(codec=make_mock, touched=touched):
                    if touched:
                        codec.document_pack
                        codec.document_cache
                    self.assertIsNone(codec_document_pack(codec))
                    self.assertIsNone(codec_document_cache(codec))

    def test_cyclic_mock_wrappers_return_defaults(self) -> None:
        single = Mock()
        single._mock_wraps = single
        left, right = Mock(), Mock()
        left._mock_wraps, right._mock_wraps = right, left

        for cycle, codec in (("self", single), ("two-node", left)):
            with self.subTest(cycle=cycle):
                self.assertIsNone(codec_document_pack(codec))
                self.assertIsNone(codec_document_cache(codec))
                self.assertIsNone(codec_restore_documents(codec))
                self.assertIsNone(codec_text_keeper(codec))
                self.assertEqual(codec_indexed_documents(codec, Rows.empty()), set())

    def test_mock_preserves_codec_attributes_across_multiple_wrappers(self) -> None:
        codec = LocalDocumentCodec(SqlDumpCodec(), RowsFirst(lambda: None, PACK), CLOCK)
        cache = object()
        codec.document_cache = cache
        outer = Mock(wraps=Mock(wraps=codec))

        self.assertIs(codec_document_pack(outer), PACK)
        self.assertIs(codec_document_cache(outer), cache)

    def test_ephemeral_wrappers_preserve_codec_attributes(self) -> None:
        cache = object()

        class Hop:
            __slots__ = ("remaining",)

            def __init__(self, remaining: int) -> None:
                self.remaining = remaining

            @property
            def _mock_wraps(self) -> Hop | SimpleNamespace:
                if self.remaining:
                    return Hop(self.remaining - 1)
                return SimpleNamespace(document_cache=cache, document_pack=PACK)

        self.assertIs(codec_document_cache(Hop(5)), cache)
        self.assertIs(codec_document_pack(Hop(5)), PACK)

    def test_endless_wrappers_return_defaults_after_64_steps(self) -> None:
        steps = 0

        class Endless:
            @property
            def _mock_wraps(self) -> Endless:
                nonlocal steps
                steps += 1
                if steps > 64:
                    raise AssertionError("wrapper lookup exceeded 64 steps")
                return Endless()

        for lookup, expected in (
            (codec_document_pack, None),
            (codec_document_cache, None),
            (codec_restore_documents, None),
            (codec_text_keeper, None),
            (lambda codec: codec_indexed_documents(codec, Rows.empty()), set()),
        ):
            with self.subTest(lookup=lookup):
                steps = 0
                self.assertEqual(lookup(Endless()), expected)
                self.assertEqual(steps, 64)


class CitedGitTest(GitKBCase):
    def test_citation_visibility_from_wiring(self) -> None:
        vcs = make_vcs_by_kind(offline=True)["code"]
        self.assertIsInstance(vcs, CitedGit)
        src = Source("app", "code", str(self.user / "code"), "main", "{}")
        pushed = git(self.user, "rev-parse", "HEAD")
        git(self.user, "commit", "--allow-empty", "-qm", "local draft")
        local = git(self.user, "rev-parse", "HEAD")
        with command_scope():
            self.assertEqual(vcs.cited_commit_state(src, pushed), "reachable")
            self.assertEqual(vcs.cited_commit_state(src, local), "local_only")
            self.assertEqual(vcs.cited_commit_state(src, "a" * 40), "missing")
            self.assertEqual(vcs.cited_commit_state(src, "main"), "")


class RestoreDocumentsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.kb = self.enterContext(tempfile.TemporaryDirectory())
        self.pack = TomlPackLoader().load(str(ROOT / "packs" / "policy-docs"))
        self.document = {**source("guide"), "kind": "doc", "location": "documents"}
        self.warn = Mock()
        self.refused = Mock()
        self.snapshotter = Mock(spec=SourceSnapshotter)
        self.snapshotter.commits_read.return_value = {}
        self.snapshotter.branches_read.return_value = {}
        self.snapshotter.left_out.return_value = {}
        self.snapshotter.untracked.return_value = frozenset()
        self.snapshotter.check_kb_repo.return_value = None
        self.codec = Mock()
        self.ingest = self.enterContext(patch(
            "gungye_wiki.application.restore_docs_uc.ingest_sources", return_value=IngestOutcome(True, 1, []),
        ))

    @contextmanager
    def open_snapshotter(self) -> Iterator[SourceSnapshotter]:
        try:
            yield self.snapshotter
        finally:
            self.snapshotter.close()

    def restore(self, rows: list[Row]) -> list[str]:
        view = Mock()
        view.find.return_value = rows
        self.codec.look.return_value = nullcontext(view)
        return restore_local_documents(
            self.codec, "dumps", kb_dir=self.kb, pack=self.pack,
            make_fs=lambda redirects: LocalFS(redirects=redirects),
            open_snapshotter=self.open_snapshotter, make_vcs=dict, make_adapters=dict,
            nowhere=lambda: str(Path(self.kb) / "unreached"), warn=self.warn, refused=self.refused,
        )

    def test_no_documents(self) -> None:
        self.assertEqual(self.restore([source("app")]), [])
        self.refused.assert_not_called()
        self.snapshotter.prepare.assert_not_called()
        self.ingest.assert_not_called()

    def test_unreached_document(self) -> None:
        self.snapshotter.snapshot.side_effect = SourceUnreachableError("folder unavailable")
        self.assertEqual(self.restore([self.document]), [])
        self.refused.assert_called_once_with([self.document])
        self.warn.assert_called_once_with("source 'guide': folder unavailable; document passages skipped")
        self.ingest.assert_not_called()
        self.snapshotter.close.assert_called_once()

    def test_readable_document(self) -> None:
        snapshot = str(Path(self.kb) / "snapshot")
        self.snapshotter.snapshot.return_value = snapshot
        self.ingest.return_value = IngestOutcome(False, 0, ["read error"], away={"guide": 1})
        self.assertEqual(self.restore([source("app"), self.document]), ["read error"])
        self.refused.assert_called_once_with([self.document])
        self.ingest.assert_called_once()
        args, named = self.ingest.call_args
        self.assertEqual(args[0].resolve_path(self.kb, "documents"), snapshot)
        self.assertIs(args[1], self.codec)
        self.assertEqual(named["source_filter"], ["guide"])
        self.assertIs(named["only_if_changed"], True)
        self.warn.assert_called_once_with("source 'guide': some originals could not be read; document passages skipped")
        self.snapshotter.close.assert_called_once()


class DocumentCacheWiringTest(unittest.TestCase):
    def test_cache_is_used_when_dumps_omit_document_passages(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder)
            kb = base / "kb"
            kb.mkdir()
            config_file = kb / "kb.toml"
            with patch("scripts._wiring.default_cache_dir", return_value=base / "cache"):
                for store_passages in (True, False):
                    with self.subTest(store_passages=store_passages):
                        config_file.write_text(
                            f'[dumps]\nstore_doc_passages = {str(store_passages).lower()}\n',
                            encoding="utf-8",
                        )
                        cfg = KBConfig(("policy-docs",), store_doc_passages=store_passages)
                        first = make_first(cfg, kb, PACK)
                        assert first is not None
                        if store_passages:
                            self.assertIsNone(first.document_cache)
                        else:
                            self.assertIsInstance(first.document_cache, DocumentCache)
