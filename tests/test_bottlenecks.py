"""Regression tests for v0.9.1 major CPU/IO bottleneck fixes."""

from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - isolated settings
from kagkit.adapters.cache import layer_cache  # noqa: E402
from kagkit.adapters.codec.sqldump import Apart  # noqa: E402
from kagkit.adapters.codec.sqldump6 import parse_insert, parse_values  # noqa: E402
from kagkit.adapters.store import living  # noqa: E402
from kagkit.adapters.store.apart import StoredApart  # noqa: E402
from kagkit.adapters.store.following import FollowingStore  # noqa: E402
from kagkit.adapters.store.sqlite_store import faults_of  # noqa: E402
from kagkit.application.check_uc import run_checks  # noqa: E402
from kagkit.domain.derived import compute_fingerprint  # noqa: E402
from kagkit.domain.layer_rules import check_module_imports  # noqa: E402
from kagkit.domain.model import DumpState, Rows  # noqa: E402
from kagkit.domain.pack_schema import EvidenceKindSpec, NodeTypeSpec, Pack  # noqa: E402
from kagkit.domain.removal import Deletions  # noqa: E402


def _tiny_pack(raw_fingerprint: str = "fp") -> Pack:
    return Pack(
        name="p",
        version="1",
        description_ko="test",
        checklist_version="1",
        max_steps=4,
        max_rows=100,
        node_types={"thing": NodeTypeSpec(key="thing", label_ko="t")},
        rels={},
        concept_rels=(),
        evidence_kinds={"doc": EvidenceKindSpec(key="doc", adapter="markdown")},
        chunkers=(),
        extractors=(),
        term_rules=(),
        term_seeds=(),
        reviewer_md="",
        migrations=(),
        has_examples=False,
        has_eval=False,
        raw_fingerprint=raw_fingerprint,
    )


def _make_repo(base: Path) -> Path:
    dirs = {
        "domain": base / "kagkit" / "domain",
        "ports": base / "kagkit" / "ports",
        "application": base / "kagkit" / "application",
        "adapters": base / "kagkit" / "adapters",
        "scripts": base / "scripts",
    }
    for folder in dirs.values():
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "__init__.py").write_text("", encoding="utf-8")
    (dirs["domain"] / "pure.py").write_text("from dataclasses import dataclass\n\n@dataclass\nclass X:\n    a: int\n", encoding="utf-8")
    (dirs["ports"] / "p.py").write_text("from dataclasses import dataclass\n", encoding="utf-8")
    (dirs["application"] / "u.py").write_text("from kagkit.domain.pure import X\n", encoding="utf-8")
    (dirs["adapters"] / "a.py").write_text("import os\n", encoding="utf-8")
    (dirs["scripts"] / "s.py").write_text("import sys\n", encoding="utf-8")
    return base


class LayerCacheTest(unittest.TestCase):
    def test_warm_hit_skips_parse_and_edit_invalidates(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = _make_repo(Path(tmp) / "repo")
            cache_dir = Path(tmp) / "cache"
            with mock.patch.dict(os.environ, {"KAG_CACHE_DIR": str(cache_dir)}):
                viols, count = layer_cache.cached_layer_check(root)
                self.assertEqual((viols, count), ([], 5))
                with mock.patch.object(layer_cache, "check_module_imports", side_effect=AssertionError("should hit cache")):
                    viols2, count2 = layer_cache.cached_layer_check(root)
                self.assertEqual((viols2, count2), ([], 5))

                pure = root / "kagkit" / "domain" / "pure.py"
                pure.write_text("def f():\n    import os\n    return os\n", encoding="utf-8")
                viols3, count3 = layer_cache.cached_layer_check(root)
                self.assertEqual(count3, 5)
                self.assertEqual(len(viols3), 1)
                self.assertEqual(viols3[0].imported, "os")

                pure.write_text('def f():\n    return __import__("os")\n', encoding="utf-8")
                viols4, _ = layer_cache.cached_layer_check(root)
                self.assertEqual(len(viols4), 1)
                self.assertEqual(viols4[0].imported, "__import__")

                pure.write_text("def broken(:\n", encoding="utf-8")
                viols5, _ = layer_cache.cached_layer_check(root)
                self.assertEqual(len(viols5), 1)
                self.assertEqual(viols5[0].imported, "<syntax>")

                (root / "kagkit" / "domain" / "extra.py").write_text("X = 1\n", encoding="utf-8")
                _, count6 = layer_cache.cached_layer_check(root)
                self.assertEqual(count6, 6)

                (root / "kagkit" / "domain" / "extra.py").unlink()
                pure.unlink()
                viols7, count7 = layer_cache.cached_layer_check(root)
                self.assertEqual(count7, 4)
                self.assertEqual(len(viols7), 1)
                self.assertEqual(viols7[0].module, "<empty>")

    def test_statement_walker_finds_nested_and_syntax_errors(self) -> None:
        src = (
            "def f(flag):\n"
            "    if flag:\n"
            "        try:\n"
            "            from pathlib import Path\n"
            "        except Exception:\n"
            "            import sqlite3\n"
        )
        viols = check_module_imports("domain", "nested.py", src)
        self.assertEqual([v.imported for v in viols], ["pathlib", "sqlite3"])
        self.assertEqual(check_module_imports("domain", "bad.py", "def (:\n")[0].imported, "<syntax>")


class Sqldump6FastParseTest(unittest.TestCase):
    def test_parse_insert_and_values_edge_cases(self) -> None:
        row = parse_insert(
            'INSERT INTO "node" ("id", "a""b", "n", "flag", "neg", "f", "s") '
            "VALUES ('it''s', 'line1' || char(10) || 'line2' || char(13), NULL, TRUE, -42, -3.5, 'ok');",
            "node",
        )
        self.assertEqual(
            row,
            {"id": "it's", 'a"b': "line1\nline2\r", "n": None, "flag": True, "neg": -42, "f": -3.5, "s": "ok"},
        )
        # Column name containing ') VALUES (' falls back to sequential scan cleanly.
        tricky = parse_insert('INSERT INTO "node" ("col) VALUES (x") VALUES (\'v\');', "node")
        self.assertEqual(tricky, {"col) VALUES (x": "v"})
        self.assertEqual(parse_values("  FALSE ,  12 ,  'a''b' "), [False, 12, "a'b"])
        with self.assertRaisesRegex(ValueError, "expected ','"):
            parse_values("12 34")
        with self.assertRaisesRegex(ValueError, "unexpected SQL literal"):
            parse_values("nope")


class ApartOnlyTablesTest(unittest.TestCase):
    def test_rows_in_only_filters_tables_and_apart_caches_format(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            living_dir = Path(tmp) / "living"
            dumps_dir = Path(tmp) / "dumps"
            dumps_dir.mkdir(parents=True)
            pack = _tiny_pack("fp")
            rows = Rows({
                "source": [{"name": "s1", "kind": "doc", "location": ".", "main_branch": "main", "settings_json": "{}"}],
                "node": [{"id": "thing.a", "type": "thing", "label": "A", "summary": "S", "origin": "agent", "confidence": "heuristic", "attrs_json": "{}"}],
            })
            db = living.LivingDatabase(living_dir, pack)
            db.bring_up("dump-fp", lambda: (rows, "dump-fp", {}, None))
            with db.reading() as conn:
                subset, _ = living.rows_in(conn, only=("source",))
                self.assertEqual(len(subset.table("source")), 1)
                self.assertEqual(subset.table("node"), [])

            stored = StoredApart(living_dir, dumps_dir, "")
            with mock.patch("kagkit.adapters.store.apart._of_these_files") as ctx_mock, \
                 mock.patch("kagkit.adapters.store.apart.kept", return_value={}), \
                 mock.patch("kagkit.adapters.store.apart.state_of", return_value=""), \
                 mock.patch("kagkit.adapters.store.apart.rows_in", wraps=living.rows_in) as spy:
                with db.reading() as conn:
                    ctx_mock.return_value.__enter__.return_value = conn
                    ctx_mock.return_value.__exit__.return_value = False
                    out = stored.rows("source")
                self.assertEqual(len(out["source"]), 1)
                self.assertNotIn("node", out)
                spy.assert_called_once()
                self.assertEqual(spy.call_args.args[1], ("source",))

            apart = Apart({"node_thing.sql": b""}, {})
            with mock.patch("kagkit.adapters.codec.sqldump6.has_sqldump6_files", return_value=True) as detect:
                self.assertTrue(apart._is_six())
                self.assertTrue(apart._is_six())
                self.assertEqual(detect.call_count, 1)


class _StubFS:
    def __init__(self) -> None:
        self.repo_root = ROOT

    def exists(self, path: str) -> bool:
        return False

    def is_dir(self, path: str) -> bool:
        return False

    def read_text(self, path: str) -> str:
        return ""

    def list_files(self, folder: str, pattern: str = "*") -> list[str]:
        return []

    def read_json(self, path: str) -> dict[str, object]:
        return {}

    def read_kept(self, folder: str, name: str) -> str:
        return ""

    def join_path(self, *parts: str) -> str:
        return str(Path(*parts))

    def resolve_path(self, base: str, rel: str) -> str:
        return str((Path(base) / rel).resolve())

    def load_layer_sources(self) -> dict[str, dict[str, str]]:
        return {layer: {"a.py": "X = 1\n"} for layer in ("domain", "ports", "application", "adapters", "scripts")}


class _StubCodec:
    dump_format = "sqldump-6"

    def __init__(self, state: DumpState) -> None:
        self._state = state

    def look(self, dump_dir: str):
        state = self._state

        class _Ctx:
            def __enter__(self):
                class _Look:
                    def whole(self):
                        return state
                return _Look()

            def __exit__(self, *_: object) -> bool:
                return False

        return _Ctx()

    def settled(self, dumps: DumpState):
        class _Del:
            def held(self):
                return []

            def purged_keys(self):
                return frozenset()

        return _Del()


class VerifiedC5FastPathTest(unittest.TestCase):
    def test_verified_store_skips_trial_but_tampered_or_custom_checker_runs_it(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            living_dir = base / "living"
            kb_db = base / "kb.db"
            pack = _tiny_pack("pack-fp")
            rows = Rows({
                "source": [{"name": "s1", "kind": "doc", "location": ".", "main_branch": "main", "settings_json": "{}"}],
                "node": [{"id": "thing.a", "type": "thing", "label": "A", "summary": "S", "origin": "agent", "confidence": "heuristic", "attrs_json": "{}"}],
            })
            dump_fp = "dump-fp"
            expected_fp = compute_fingerprint(pack.raw_fingerprint, dump_fp)
            store = FollowingStore(str(kb_db), lambda: living_dir)
            store.rebuild(rows, pack, expected_fp)
            self.assertTrue(store.verified_for(expected_fp, pack))
            self.assertFalse(store.verified_for("other-fp", pack))

            state = DumpState(rows=rows, fingerprint=dump_fp, format_errors=[], times={}, deletions=Deletions(()))
            with mock.patch("kagkit.adapters.store.sqlite_store.refusal_of", side_effect=AssertionError("should skip")):
                res = run_checks(
                    fs=_StubFS(),  # type: ignore[arg-type]
                    codec=_StubCodec(state),  # type: ignore[arg-type]
                    store=store,
                    pack=pack,
                    check_rows=faults_of,
                    kb_dir=str(base),
                    dump_dir=str(base / "dumps"),
                )
            c5 = next(r for r in res if r.name == "C5_rows_match_pack")
            self.assertTrue(c5.ok)

            # Custom check_rows must never be bypassed.
            called = []

            def custom_check(r: Rows, p: Pack) -> list[str]:
                called.append(True)
                return ["custom failure"]

            res_custom = run_checks(
                fs=_StubFS(),  # type: ignore[arg-type]
                codec=_StubCodec(state),  # type: ignore[arg-type]
                store=store,
                pack=pack,
                check_rows=custom_check,
                kb_dir=str(base),
                dump_dir=str(base / "dumps"),
            )
            self.assertTrue(called)
            c5_custom = next(r for r in res_custom if r.name == "C5_rows_match_pack")
            self.assertFalse(c5_custom.ok)

            # Tampered checksum forces fallback to full check_rows.
            raw = bytearray(kb_db.read_bytes())
            raw[60] ^= 0xFF
            kb_db.write_bytes(raw)
            self.assertFalse(FollowingStore(str(kb_db), lambda: living_dir).verified_for(expected_fp, pack))


if __name__ == "__main__":
    unittest.main()
