"""Check explicit document and version-control ports and their application callers."""

from __future__ import annotations

import tests  # noqa: F401

import ast
import tempfile
import unittest
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from pathlib import Path
from unittest.mock import Mock, patch

from kagkit.adapters.codec.document_cache import DocumentCache
from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.adapters.fs import LocalFS
from kagkit.adapters.pack_toml import TomlPackLoader
from kagkit.adapters.store.first import RowsFirst
from kagkit.adapters.store.living_codec import LivingCodec, LocalDocumentCodec
from kagkit.adapters.vcs.cited_git import CitedGit
from kagkit.adapters.vcs.git_facts import command_scope
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.adapters.vcs.none_vcs import NoneVersionControl
from kagkit.application.cut_files import Cutting, StoredPieces, cut_files
from kagkit.application.ingest_uc import IngestOutcome
from kagkit.application.restore_docs_uc import restore_local_documents
from kagkit.domain.model import Rows, Source, SourceUnreachableError
from kagkit.domain.pack_schema import ChunkerRule
from kagkit.domain.personal_data import Settings
from kagkit.ports.protocols import DocumentPassageCodec, SourceSnapshotter, VersionControl
from kagkit.ports.rows import Row
from scripts._wiring import make_vcs_by_kind
from tests.living_codec import LivingCodec as TestCodec
from tests.rows_contract import CLOCK, PACK, ROOT, source
from tests.test_fresh_read import GitKBCase, git


class HexagonalPortsTest(unittest.TestCase):
    def test_application_uses_ports_directly(self) -> None:
        modules = ("view_uc", "build_uc", "ingest_uc", "cut_files", "sources", "documents_uc", "refresh_uc")
        for module in modules:
            path = ROOT / "kagkit" / "application" / f"{module}.py"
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
                self.assertIsInstance(codec, DocumentPassageCodec)
                self.assertIs(codec.document_pack, pack)
                self.assertEqual(codec.indexed_local_documents(Rows.empty()), set())

    def test_version_control_defaults(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            src = Source("guide", "doc", folder, None, "{}")
            implementations: tuple[VersionControl, ...] = (NoneVersionControl(), GitVersionControl())
            for vcs in implementations:
                with self.subTest(vcs=type(vcs)):
                    self.assertEqual(vcs.cited_commit_state(src, "a" * 40), "")
                    self.assertEqual(tuple(vcs.closed_folders(src)), ())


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
            "kagkit.application.restore_docs_uc.ingest_sources", return_value=IngestOutcome(True, 1, []),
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


class CacheSizeTest(unittest.TestCase):
    def test_disk_cache_only_reads_and_writes_large_documents(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            src = Source("guide", "doc", str(base), None, "{}")
            prefix = "# Guide\n\n"
            for name, size in (("small.md", 16 * 1024 - 1), ("large.md", 16 * 1024)):
                text = prefix + "é" * ((size - len(prefix)) // 2)
                text += "a" * (size - len(text.encode("utf-8")))
                (base / name).write_bytes(text.encode("utf-8"))
            cache = DocumentCache(base / "cache", "policy")
            stored = StoredPieces(Rows.empty(), Settings(), (), cache)
            rule = ChunkerRule("guide", "doc", ("*.md",), "markdown_sections")
            vcs = NoneVersionControl()
            with patch.object(cache, "pieces", wraps=cache.pieces) as pieces, patch.object(vcs, "show", wraps=vcs.show) as show:
                first = Cutting()
                cut_files(first, stored, src, "doc", [rule], vcs, {}, on_disk=True)
                self.assertEqual(first.errors, [])
                self.assertEqual({call.args[3] for call in pieces.call_args_list}, {"large.md"})
                self.assertEqual([len(call.args) for call in pieces.call_args_list], [4, 5])
                self.assertEqual({call.args[2] for call in show.call_args_list}, {"small.md", "large.md"})
                pieces.reset_mock()
                show.reset_mock()

                second = Cutting()
                cut_files(second, stored, src, "doc", [rule], vcs, {}, on_disk=True)
                self.assertEqual(first.pieces, second.pieces)
                pieces.assert_called_once()
                self.assertEqual(pieces.call_args.args[3], "large.md")
                self.assertEqual(len(pieces.call_args.args), 4)
                show.assert_called_once_with(src, "", "small.md")
