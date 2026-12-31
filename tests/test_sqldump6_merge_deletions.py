"""Split-file `sqldump-6` git merges interacting with deletions, orphan/missing detail rows, and type changes."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: F401 - isolated settings
from gungye_wiki.adapters.clock import FixedClock
from gungye_wiki.adapters.codec import sqldump6
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.sqlite_store import faults_of
from gungye_wiki.application.gateway import init_kb
from gungye_wiki.application.removal_uc import delete_rows, restore_rows
from gungye_wiki.domain.row_uids import COLUMN as UID
from scripts import build, check, migrate, restore, update
from tests.living_codec import WikiCodec, read_rows, whole_state, write_rows
from tests.test_map_kb import commit as git_commit_src, git as git_src, run

START = datetime(2026, 12, 2, 3, 4, 5, tzinfo=timezone.utc)
MINE = (
    "-c", "user.name=t",
    "-c", "user.email=t@example.invalid",
    "-c", "commit.gpgsign=false",
    "-c", "core.autocrlf=false",
    "-c", "gc.auto=0",
    "-c", "maintenance.auto=false",
)


class _Clock:
    def __init__(self) -> None:
        self.at = START

    def now(self) -> datetime:
        self.at += timedelta(minutes=1)
        return self.at


def _make_pack(tmp: Path) -> tuple[Path, Any]:
    pack_dir = tmp / "pack"
    shutil.copytree(ROOT / "packs" / "code-repo", pack_dir)
    types_toml = pack_dir / "types.toml"
    types_toml.write_text(
        types_toml.read_text(encoding="utf-8")
        + '\n[types.rule]\nlabel_ko = "규칙"\nfields = {}\n'
        + '\n[types.note_item]\nlabel_ko = "메모"\nfields = { tag = "text?" }\n'
        + '\n[rels.ties]\nlabel_ko = "연결"\nsrc = ["module", "function", "rule", "note_item"]\n'
        + 'dst = ["module", "function", "rule", "note_item"]\nfields = { note = "text?", rank = "int?" }\n',
        encoding="utf-8",
    )
    return pack_dir, TomlPackLoader().load(str(pack_dir))


def _mod(nid: str, summary: str = "summary", path: str = "src/a.py", **extra: Any) -> dict[str, Any]:
    attrs: dict[str, Any] = {"path": path, "language": "py", **extra}
    return {
        "id": nid,
        "type": "module",
        "label": nid,
        "summary": summary,
        "attrs_json": json.dumps(attrs, ensure_ascii=False, sort_keys=True),
        "origin": "owner",
        "confidence": "heuristic",
    }


def _fn(nid: str, summary: str = "fn summary", path: str = "src/a.py", symbol: str = "f") -> dict[str, Any]:
    return {
        "id": nid,
        "type": "function",
        "label": nid,
        "summary": summary,
        "attrs_json": json.dumps({"path": path, "symbol": symbol}, ensure_ascii=False, sort_keys=True),
        "origin": "owner",
        "confidence": "heuristic",
    }


def _rule(nid: str, summary: str = "rule summary") -> dict[str, Any]:
    return {
        "id": nid,
        "type": "rule",
        "label": nid,
        "summary": summary,
        "attrs_json": "{}",
        "origin": "owner",
        "confidence": "heuristic",
    }


def _note_item(nid: str, summary: str = "note summary", tag: str | None = None) -> dict[str, Any]:
    attrs = {} if tag is None else {"tag": tag}
    return {
        "id": nid,
        "type": "note_item",
        "label": nid,
        "summary": summary,
        "attrs_json": json.dumps(attrs, ensure_ascii=False, sort_keys=True),
        "origin": "owner",
        "confidence": "heuristic",
    }


def _tie(src: str, dst: str, note: str = "tied", **extra: Any) -> dict[str, Any]:
    attrs: dict[str, Any] = {"note": note, **extra}
    return {
        "src": src,
        "rel": "ties",
        "dst": dst,
        "attrs_json": json.dumps(attrs, ensure_ascii=False, sort_keys=True),
        "origin": "owner",
        "confidence": "heuristic",
    }


def _edit_sql_line(path: Path, predicate: Any, mutator: Any) -> None:
    table = path.stem
    lines = path.read_text(encoding="utf-8").splitlines()
    out: list[str] = []
    changed = False
    for line in lines:
        row = sqldump6.parse_insert(line, table)
        if predicate(row):
            cols = list(row.keys())
            new_row = mutator(dict(row))
            if new_row is not None:
                out.append(sqldump6.format_insert(table, cols, new_row))
            changed = True
        else:
            out.append(line)
    if not changed:
        raise AssertionError(f"no line matched in {path.name}")
    path.write_text("".join(f"{ln}\n" for ln in out), encoding="utf-8", newline="\n")


def _drop_sql_lines_if_present(path: Path, predicate: Any) -> None:
    if not path.exists():
        return
    table = path.stem
    lines = path.read_text(encoding="utf-8").splitlines()
    out = [line for line in lines if not predicate(sqldump6.parse_insert(line, table))]
    if len(out) != len(lines):
        path.write_text("".join(f"{ln}\n" for ln in out), encoding="utf-8", newline="\n")


class _RepoCase(unittest.TestCase):
    _tmpl_dir: tempfile.TemporaryDirectory[str]
    _tmpl_root: Path
    _tmpl_pack_dir: Path
    _tmpl_pack: Any
    _tmpl_src: Path
    _tmpl_src2: Path
    _tmpl_a_sha: str
    _tmpl_a_commit: str

    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        cls._tmpl_dir = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls._tmpl_dir.cleanup)
        root = Path(cls._tmpl_dir.name).resolve()
        cls._tmpl_root = root
        cls._tmpl_pack_dir, cls._tmpl_pack = _make_pack(root)
        cls._tmpl_src = root / "code"
        cls._tmpl_src.mkdir()
        git_src(cls._tmpl_src, "init", "-b", "main")
        a_text = "def run():\n    return 1\n"
        cls._tmpl_a_sha = hashlib.sha256(a_text.encode("utf-8")).hexdigest()
        cls._tmpl_a_commit = git_commit_src(cls._tmpl_src, {"a.py": a_text, "b.py": "def other():\n    return 2\n"})
        cls._tmpl_src2 = root / "code2"
        cls._tmpl_src2.mkdir()
        git_src(cls._tmpl_src2, "init", "-b", "main")
        git_commit_src(cls._tmpl_src2, {"a.py": a_text, "c.py": "def third():\n    return 3\n"})
        kb = root / "kb"
        dumps = kb / "dumps"
        clock = _Clock()
        codec = WikiCodec(clock=clock, pack=cls._tmpl_pack, dump_format="sqldump-6")
        with mock.patch.dict(
            os.environ,
            {
                "GUNGYE_WIKI_CONFIG_DIR": str(root / "settings"),
                "GUNGYE_WIKI_CACHE_DIR": str(root / "cache"),
            },
        ):
            init_kb(
                LocalFS(root),
                TomlPackLoader(),
                codec,
                FixedClock(START),
                kb_dir=str(kb),
                pack_rel="../pack",
                pack_abs=str(cls._tmpl_pack_dir),
            )
            rows = read_rows(codec, str(dumps))
            rows.upsert("source", {
                "name": "app",
                "kind": "code",
                "location": str(cls._tmpl_src),
                "main_branch": "main",
                "settings_json": json.dumps({"branch": "main", "include": ["*.py"]}, sort_keys=True),
            })
            rows.upsert("source", {
                "name": "app2",
                "kind": "code",
                "location": str(cls._tmpl_src2),
                "main_branch": "main",
                "settings_json": "{}",
            })
            rows.upsert("node", _mod("m1", summary="mod 1", path="a.py", language="py", titles=None))
            rows.upsert("node", _mod("m2", summary="mod 2", path="b.py", language="py"))
            rows.upsert("node", _note_item("n1", summary="empty note"))
            rows.upsert("edge", _tie("m1", "m2", note="alpha", rank=1))
            rows.upsert("evidence", {
                "row_key": "node:m1",
                "seq": 1,
                "kind": "code",
                "source": "app",
                "locator_json": json.dumps({"path": "a.py", "line": 1, "line_end": 2}, sort_keys=True),
                "anchor_json": json.dumps({"sha256": cls._tmpl_a_sha, "commit": cls._tmpl_a_commit}, sort_keys=True),
            })
            rows.upsert("chunk", {
                "chunk_id": "app:a.py#0",
                "source": "app",
                "locator_json": json.dumps({"path": "a.py", "line": 1, "line_end": 2}, sort_keys=True),
                "anchor_json": json.dumps({"sha256": cls._tmpl_a_sha, "commit": cls._tmpl_a_commit}, sort_keys=True),
                "parent_id": None,
                "text": "def run():\n    return 1\n",
            })
            assert write_rows(codec, str(dumps), rows) == ()
            subprocess.run(["git", *MINE, "init", "-q", "-b", "base"], cwd=kb, check=True)
            (kb / ".gitignore").write_text(".state/\n*.db*\n", encoding="utf-8")
            code, out, err = run(update.main, "--no-map", "--kb", str(kb))
            assert code == 0, out + err
            subprocess.run(["git", *MINE, "add", "-A"], cwd=kb, check=True)
            subprocess.run(["git", *MINE, "commit", "-qm", "base", "--allow-empty"], cwd=kb, check=True)
        shutil.copytree(kb, root / "kb_bak", ignore=shutil.ignore_patterns("maintenance.lock", "gc.pid", "gc.log.lock"))
        if (root / "cache").exists():
            shutil.copytree(root / "cache", root / "cache_bak")
        if (root / "settings").exists():
            shutil.copytree(root / "settings", root / "settings_bak")

    def setUp(self) -> None:
        self.tmp = self._tmpl_root
        self.pack_dir = self._tmpl_pack_dir
        self.pack = self._tmpl_pack
        self.src = self._tmpl_src
        self.src2 = self._tmpl_src2
        self.a_sha = self._tmpl_a_sha
        self.a_commit = self._tmpl_a_commit
        self.kb = self.tmp / "kb"
        for name in ("kb", "cache", "settings"):
            cur = self.tmp / name
            bak = self.tmp / f"{name}_bak"
            if cur.exists():
                def _on_err(func, path, _exc):
                    os.chmod(path, 0o700)
                    func(path)
                shutil.rmtree(cur, onerror=_on_err)
            if bak.exists():
                shutil.copytree(bak, cur)
        self.enterContext(
            mock.patch.dict(
                os.environ,
                {
                    "GUNGYE_WIKI_CONFIG_DIR": str(self.tmp / "settings"),
                    "GUNGYE_WIKI_CACHE_DIR": str(self.tmp / "cache"),
                },
            )
        )
        self.dumps = self.kb / "dumps"
        self.clock = _Clock()
        self.codec = WikiCodec(clock=self.clock, pack=self.pack, dump_format="sqldump-6")

    def first_chunk_id(self, source: str = "app") -> str:
        rows = read_rows(self.codec, str(self.dumps))
        return next(str(c["chunk_id"]) for c in rows.table("chunk") if c["source"] == source)

    def git(self, *args: str, code: int | None = 0) -> subprocess.CompletedProcess[str]:
        done = subprocess.run(
            ["git", *MINE, *args],
            cwd=self.kb,
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if code is not None:
            self.assertEqual(done.returncode, code, done.stdout + done.stderr)
        return done

    def commit(self, msg: str) -> None:
        self.git("add", "-A")
        self.git("commit", "-qm", msg, "--allow-empty")

    def branch(self, name: str, from_ref: str = "base") -> None:
        self.git("checkout", "-q", "-f", "-B", name, from_ref)
        self.git("clean", "-qfd")

    def delete(self, key: str) -> None:
        res = delete_rows(self.codec, str(self.dumps), self.pack, self.clock, [key], reason="cleanup", apply=True)
        self.assertTrue(res.ok, res.error)

    def restore(self, key: str) -> None:
        res = restore_rows(self.codec, str(self.dumps), self.pack, self.clock, [key], faults_of, apply=True)
        self.assertTrue(res.ok, res.error)

    def run_cli(self, mod: Any, *args: str) -> tuple[int, str]:
        code, out, err = run(mod.main, *args, "--kb", str(self.kb))
        return code, out + err

    def assert_clean_refusal(self, sql_file: str, key_or_uid: str) -> None:
        for name, mod, args in (
            ("check", check, ("--offline",)),
            ("build", build, ()),
            ("check --as-merged", check, ("--as-merged", "--may-be-unread", "app")),
        ):
            with self.subTest(cmd=name, file=sql_file):
                code, output = self.run_cli(mod, *args)
                self.assertNotEqual(code, 0, f"{name} unexpectedly passed:\n{output}")
                self.assertNotIn("Traceback", output)
                self.assertIn(sql_file, output)
                self.assertRegex(output, rf"{sql_file}:\d+")
                self.assertIn(key_or_uid, output)
                self.assertIn("migrate.py --merge", output)

    def uid_of(self, table: str, pk: tuple[Any, ...]) -> str:
        from gungye_wiki.domain import tsid

        return tsid.to_text(whole_state(self.codec, str(self.dumps)).uids[(table, pk)])

    def assert_merge_cycle_ok(self, restore_key: str) -> None:
        code, out = self.run_cli(update, "--no-map")
        self.assertEqual(code, 0, out)
        code, out = self.run_cli(check, "--offline")
        self.assertEqual(code, 0, out)
        code, out = self.run_cli(check, "--as-merged", "--may-be-unread", "app", "--may-be-unread", "app2")
        self.assertEqual(code, 0, out)
        code, out = self.run_cli(restore, restore_key, "--apply")
        self.assertEqual(code, 0, out)


class TestSplitMergeDeletions(_RepoCase):
    def test_r2_move_beside_delete_preserves_required_subtype_fields(self) -> None:
        self.branch("one")
        self.delete("node:m1")
        self.commit("delete m1")

        self.branch("two")
        rows = read_rows(self.codec, str(self.dumps))
        rows.set_table("node", [{**n, "id": "c2"} if n["id"] == "m1" else n for n in rows.table("node")])
        rows.set_table("edge", [{**e, "src": "c2"} if e["src"] == "m1" else e for e in rows.table("edge")])
        rows.set_table("evidence", [{**ev, "row_key": "node:c2"} if ev["row_key"] == "node:m1" else ev for ev in rows.table("evidence")])
        (self.kb / "id-migration-1.json").write_text(
            json.dumps({"outcomes": [{"table": "node", "key": ["m1"], "outcome": "mapped", "to": "node:c2"}], "held": {}}),
            encoding="utf-8",
        )
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows, moved={"node:c2": ["node:m1"]}), ())
        self.commit("move m1 to c2")

        self.branch("merged", "one")
        done = self.git("merge", "-q", "--no-edit", "two", code=None)
        if done.returncode != 0:
            stops = self.git("diff", "--name-only", "--diff-filter=U").stdout.split()
            self.assertNotIn("dumps/node_module.sql", stops)
            for stop in stops:
                self.git("checkout", "--theirs", stop)
                self.git("add", stop)
            self.commit("resolve edge/evidence conflicts keeping theirs")
        self.assert_merge_cycle_ok("node:c2")
        restored = read_rows(self.codec, str(self.dumps)).get("node", ("c2",))
        attrs = json.loads(restored["attrs_json"])
        self.assertEqual((attrs["path"], attrs["language"], attrs["titles"]), ("a.py", "py", None))

    def test_r4_core_edit_beside_delete_keeps_subtype_fields_and_new_summary(self) -> None:
        self.branch("one")
        self.delete("node:m1")
        self.commit("delete m1")

        self.branch("two")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", _mod("m1", summary="updated summary", path="a.py", language="py", titles=None))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("edit summary")

        self.branch("merged-theirs", "one")
        done = self.git("merge", "-q", "--no-edit", "two", code=None)
        if done.returncode != 0:
            self.git("checkout", "--theirs", "dumps/node.sql")
            self.git("add", "dumps/node.sql")
            self.commit("keep theirs node.sql")
        self.assert_merge_cycle_ok("node:m1")
        restored = read_rows(self.codec, str(self.dumps)).get("node", ("m1",))
        self.assertEqual(restored["summary"], "updated summary")
        attrs = json.loads(restored["attrs_json"])
        self.assertEqual((attrs["path"], attrs["language"], attrs["titles"]), ("a.py", "py", None))

    def test_reverse_orphan_detail_edit_beside_delete_absorbs_and_restores(self) -> None:
        self.branch("one")
        self.delete("node:m1")
        self.commit("delete m1")

        self.branch("two")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", _mod("m1", summary="mod 1", path="renamed/a.py", language="py", titles=None))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("edit path only")

        self.branch("merged-theirs", "one")
        done = self.git("merge", "-q", "--no-edit", "two", code=None)
        if done.returncode != 0:
            for stop in self.git("diff", "--name-only", "--diff-filter=U").stdout.split():
                side = "--theirs" if stop == "dumps/node_module.sql" else "--ours"
                self.git("checkout", side, stop)
                self.git("add", stop)
            self.commit("keep theirs node_module.sql")
        self.assert_merge_cycle_ok("node:m1")
        restored = read_rows(self.codec, str(self.dumps)).get("node", ("m1",))
        attrs = json.loads(restored["attrs_json"])
        self.assertEqual((attrs["path"], attrs["language"], attrs["titles"]), ("renamed/a.py", "py", None))

    def test_deleted_row_field_has_zero_json(self) -> None:
        self.delete("node:m1")
        data = (self.dumps / "deleted_row_field.sql").read_bytes()
        for forbidden in (b"'attrs_json'", b"'locator_json'", b"'anchor_json'", b"'settings_json'"):
            self.assertNotIn(forbidden, data)
        for expected in (b"'attr:path'", b"'locator:path'", b"'anchor:sha256'"):
            self.assertIn(expected, data)


class TestNoDeletionFaults(_RepoCase):
    def test_missing_detail_rows_report_file_line_key_and_command(self) -> None:
        ev_uid = self.uid_of("evidence", ("node:m1", 1))
        ch_id = self.first_chunk_id()
        ch_uid = self.uid_of("chunk", (ch_id,))
        cases = [
            ("node_module.sql", "m1", "node.sql", "m1", lambda r: r["node_uid"] == self.uid_of("node", ("m1",))),
            ("evidence_locator.sql", "node:m1|1", "evidence.sql", "node:m1|1", lambda r: r["evidence_uid"] == ev_uid),
            ("evidence_anchor.sql", "node:m1|1", "evidence.sql", "node:m1|1", lambda r: r["evidence_uid"] == ev_uid),
            ("chunk_locator.sql", ch_id, "chunk.sql", ch_id, lambda r: r["chunk_uid"] == ch_uid),
            ("chunk_anchor.sql", ch_id, "chunk.sql", ch_id, lambda r: r["chunk_uid"] == ch_uid),
        ]
        for child_file, _label, core_file, key_hint, pred in cases:
            with self.subTest(missing=child_file):
                self.branch("fault")
                _edit_sql_line(self.dumps / child_file, pred, lambda _: None)
                self.assert_clean_refusal(core_file, key_hint)

    def test_orphan_detail_rows_report_file_line_uid_and_command(self) -> None:
        ghost = "ZZZZZZZZZZZZZ"
        cases = [
            ("node_module.sql", "node_uid", {"node_uid": ghost, "path": "ghost.py", "language": "py"}),
            ("node_attr_extra.sql", "node_uid", {"node_uid": ghost, "field": "titles", "val_type": "null", "val_text": None, "val_int": None, "val_real": None}),
            ("edge_ties.sql", "edge_uid", {"edge_uid": ghost, "note": "ghost", "rank": 1}),
            ("edge_attr_extra.sql", "edge_uid", {"edge_uid": ghost, "field": "note", "val_type": "str", "val_text": "ghost", "val_int": None, "val_real": None}),
            ("evidence_locator.sql", "evidence_uid", {"evidence_uid": ghost, "path": "a.py"}),
            ("evidence_anchor.sql", "evidence_uid", {"evidence_uid": ghost, "sha256": "b" * 64}),
            ("chunk_locator.sql", "chunk_uid", {"chunk_uid": ghost, "path": "a.py"}),
            ("chunk_anchor.sql", "chunk_uid", {"chunk_uid": ghost, "sha256": "b" * 64}),
            ("source_setting.sql", "source_uid", {"source_uid": ghost, "entry_id": 1, "parent_id": None, "key_name": "branch", "seq": None, "val_type": "str", "val_text": "main", "val_int": None, "val_real": None}),
        ]
        for child_file, _fk, row in cases:
            with self.subTest(orphan=child_file):
                self.branch("fault")
                path = self.dumps / child_file
                table = path.stem
                existing = path.read_text(encoding="utf-8") if path.exists() else ""
                if existing:
                    cols = list(sqldump6.parse_insert(existing.splitlines()[0], table).keys())
                else:
                    cols = list(row.keys())
                full = {c: row.get(c) for c in cols}
                path.write_text(existing + sqldump6.format_insert(table, cols, full) + "\n", encoding="utf-8", newline="\n")
                self.assert_clean_refusal(child_file, ghost)


class TestTypeChangeMerges(_RepoCase):
    def test_module_to_function_and_rule_conflicts_are_refused_and_resolvable(self) -> None:
        m2_uid = self.uid_of("node", ("m2",))
        for label, new_row in (("function", _fn("m2")), ("rule", _rule("m2"))):
            with self.subTest(target=label):
                self.branch("one")
                rows = read_rows(self.codec, str(self.dumps))
                rows.upsert("node", new_row)
                self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
                self.commit(f"change m2 to {label}")

                self.branch("two")
                rows = read_rows(self.codec, str(self.dumps))
                rows.upsert("node", _mod("m2", summary="mod 2", path="other.py", language="py"))
                self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
                self.commit("edit module path")

                self.branch("broken", "one")
                done = self.git("merge", "-q", "--no-edit", "two", code=None)
                self.assertNotEqual(done.returncode, 0)
                for stop in self.git("diff", "--name-only", "--diff-filter=U").stdout.split():
                    side = "--theirs" if stop == "dumps/node_module.sql" else "--ours"
                    self.git("checkout", side, stop)
                    self.git("add", stop)
                self.commit("force theirs node_module.sql")
                if label == "function":
                    self.assert_clean_refusal("node_module.sql", "node:m2")
                else:
                    self.assert_clean_refusal("node.sql", "m2")

                for side in ("ours", "theirs"):
                    with self.subTest(target=label, take=side):
                        self.branch(f"resolve-{label}-{side}", "one")
                        self.git("merge", "-q", "--no-edit", "two", code=1)
                        code, out = self.run_cli(migrate, "--merge", "--take", f"node:m2={side}", "--apply")
                        self.assertEqual(code, 0, out)
                        code, out = self.run_cli(check, "--offline")
                        self.assertEqual(code, 0, out)
                        self.assertEqual(self.uid_of("node", ("m2",)), m2_uid)

    def test_clean_merge_empty_note_type_change_vs_new_attr(self) -> None:
        self.branch("one")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", _rule("n1", summary="now rule"))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("note_item to rule")

        self.branch("two")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", _note_item("n1", summary="empty note", tag="v1"))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("add tag to note_item")

        self.branch("clean-mismatch", "one")
        done = self.git("merge", "-q", "--no-edit", "two", code=None)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("dumps/node.sql", self.git("diff", "--name-only", "--diff-filter=U").stdout.split())
        self.git("checkout", "--ours", "dumps/node.sql")
        self.git("add", "dumps/node.sql")
        self.commit("force ours node.sql leaving orphan node_note_item.sql")
        for name, mod, args in (
            ("check", check, ("--offline",)),
            ("build", build, ()),
            ("check --as-merged", check, ("--as-merged", "--may-be-unread", "app")),
        ):
            with self.subTest(cmd=name):
                code, output = self.run_cli(mod, *args)
                self.assertNotEqual(code, 0, output)
                self.assertNotIn("Traceback", output)
                self.assertRegex(output, r"node\.sql:\d+")
                self.assertRegex(output, r"node_note_item\.sql:\d+")
                self.assertIn("detail_sha", output)
                self.assertIn("migrate.py --merge", output)

        self.branch("resolve-mismatch", "one")
        self.git("merge", "-q", "--no-edit", "two", code=1)
        code, out = self.run_cli(migrate, "--merge", "--take", "node:n1=theirs", "--apply")
        self.assertEqual(code, 0, out)
        self.assertEqual(read_rows(self.codec, str(self.dumps)).get("node", ("n1",))["type"], "note_item")


class TestAllChildTablesMatrix(_RepoCase):
    def _merge_resolve(self, branch_one: str, branch_two: str, take: str, conflict_file: str) -> None:
        self.branch(f"m-{branch_one}-{branch_two}-{take}", branch_one)
        done = self.git("merge", "-q", "--no-edit", branch_two, code=None)
        if done.returncode != 0:
            stops = self.git("diff", "--name-only", "--diff-filter=U").stdout.split()
            for stop in stops:
                if stop == conflict_file:
                    self.git("checkout", f"--{take}", stop)
                else:
                    self.git("checkout", "--theirs", stop)
                self.git("add", stop)
            self.commit(f"resolve {take} on {conflict_file}")

    def test_deletable_child_tables_matrix(self) -> None:
        cases = [
            ("node_module_core", "node:m1", "dumps/node.sql", lambda r: r.upsert("node", _mod("m1", summary="new sum", path="a.py", language="py", titles=None))),
            ("node_module_child", "node:m1", "dumps/node_module.sql", lambda r: r.upsert("node", _mod("m1", summary="mod 1", path="new.py", language="py", titles=None))),
            ("node_attr_extra_child", "node:m1", "dumps/node_attr_extra.sql", lambda r: r.upsert("node", _mod("m1", summary="mod 1", path="a.py", language="py", titles="T"))),
            ("edge_ties_child", "edge:m1|ties|m2", "dumps/edge_ties.sql", lambda r: r.upsert("edge", _tie("m1", "m2", note="beta", rank=2))),
            ("edge_ties_core", "edge:m1|ties|m2", "dumps/edge.sql", lambda r: r.upsert("edge", {**_tie("m1", "m2", note="alpha", rank=1), "confidence": "heuristic", "origin": "agent"})),
            ("edge_attr_extra_child", "edge:m1|ties|m2", "dumps/edge_attr_extra.sql", lambda r: r.upsert("edge", _tie("m1", "m2", note="alpha", rank=None))),
            ("evidence_core", "node:m1", "dumps/evidence.sql", lambda r: r.upsert("evidence", {**r.get("evidence", ("node:m1", 1)), "source": "app2"})),
            ("evidence_locator", "node:m1", "dumps/evidence_locator.sql", lambda r: r.upsert("evidence", {**r.get("evidence", ("node:m1", 1)), "locator_json": json.dumps({"path": "a.py", "line": 2, "line_end": 2}, sort_keys=True)})),
            ("evidence_anchor", "node:m1", "dumps/evidence_anchor.sql", lambda r: r.upsert("evidence", {**r.get("evidence", ("node:m1", 1)), "anchor_json": json.dumps({"sha256": "c" * 64, "commit": "2" * 40}, sort_keys=True)})),
        ]
        for label, del_key, conflict_file, mutate in cases:
            for side in ("ours", "theirs"):
                with self.subTest(case=label, side=side):
                    self.branch("one")
                    self.delete(del_key)
                    self.commit(f"delete {del_key}")

                    self.branch("two")
                    rows = read_rows(self.codec, str(self.dumps))
                    mutate(rows)
                    self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
                    self.commit(f"edit {label}")

                    self._merge_resolve("one", "two", side, conflict_file)
                    code, out = self.run_cli(update, "--no-map")
                    self.assertEqual(code, 0, out)
                    code, out = self.run_cli(check, "--offline")
                    self.assertEqual(code, 0, out)
                    code, out = self.run_cli(check, "--as-merged", "--may-be-unread", "app", "--may-be-unread", "app2")
                    self.assertEqual(code, 0, out)
                    self.restore(del_key)
                    after = read_rows(self.codec, str(self.dumps))
                    if del_key == "node:m1":
                        n = after.get("node", ("m1",))
                        self.assertIsNotNone(n)
                        self.assertIn("path", json.loads(n["attrs_json"]))
                    else:
                        e = after.get("edge", ("m1", "ties", "m2"))
                        self.assertIsNotNone(e)
                        self.assertIn("note", json.loads(e["attrs_json"]))

    def test_non_deletable_child_tables_matrix(self) -> None:
        ch_uid = self.uid_of("chunk", (self.first_chunk_id(),))
        src_uid = self.uid_of("source", ("app",))
        cases = [
            ("chunk_locator", "chunk.sql", "chunk_locator.sql", ("chunk_locator.sql", "chunk_locator_extra.sql", "chunk_anchor.sql", "chunk_anchor_extra.sql"), "chunk_uid", ch_uid, {"chunk_uid": ch_uid, "path": "a.py", "line": 2, "line_end": 2}),
            ("chunk_anchor", "chunk.sql", "chunk_anchor.sql", ("chunk_locator.sql", "chunk_locator_extra.sql", "chunk_anchor.sql", "chunk_anchor_extra.sql"), "chunk_uid", ch_uid, {"chunk_uid": ch_uid, "sha256": "d" * 64, "commit": "3" * 40}),
            ("source_setting", "source.sql", "source_setting.sql", ("source_setting.sql",), "source_uid", src_uid, {"source_uid": src_uid, "entry_id": 1, "parent_id": None, "key_name": "branch", "seq": None, "val_type": "str", "val_text": "main", "val_int": None, "val_real": None}),
        ]
        for label, core_file, child_file, all_children, fk_col, target_uid, new_child in cases:
            with self.subTest(case=label):
                self.branch("one")
                _edit_sql_line(self.dumps / core_file, lambda r: r[UID] == target_uid, lambda _: None)
                for cf in all_children:
                    _drop_sql_lines_if_present(self.dumps / cf, lambda r: r[fk_col] == target_uid)
                self.commit(f"remove {label}")

                self.branch("two")
                _edit_sql_line(self.dumps / child_file, lambda r: r[fk_col] == target_uid, lambda r: {**r, **new_child})
                self.commit(f"edit {label}")

                self.branch(f"split-{label}", "one")
                done = self.git("merge", "-q", "--no-edit", "two", code=None)
                if done.returncode != 0:
                    self.git("checkout", "--theirs", f"dumps/{child_file}")
                    self.git("add", f"dumps/{child_file}")
                    self.commit(f"keep orphan {child_file}")
                self.assert_clean_refusal(child_file, target_uid)


class TestDeletionItemWithoutFieldsAndMultiPart(_RepoCase):
    def test_item_without_fields_refused_when_row_gone_and_named_when_live(self) -> None:
        self.branch("del-no-fields")
        self.delete("node:m1")
        _edit_sql_line(
            self.dumps / "deleted_row_field.sql",
            lambda r: r["tbl"] == "node" and r["item_key"] == "node:m1",
            lambda _: None,
        )
        for name, mod, args in (
            ("check", check, ("--offline",)),
            ("build", build, ()),
            ("restore", restore, ("node:m1", "--apply")),
        ):
            with self.subTest(cmd=name):
                code, output = self.run_cli(mod, *args)
                self.assertNotEqual(code, 0, f"{name} unexpectedly passed:\n{output}")
                self.assertNotIn("Traceback", output)
                self.assertRegex(output, r"deleted_row_item\.sql:\d+")
                self.assertIn("migrate.py --merge", output)

        # Rule (a): when the live row of the same uid is still in node.sql, leave item out AND name it.
        self.branch("del-beside-live")
        base_node = (self.dumps / "node.sql").read_text(encoding="utf-8")
        self.delete("node:m1")
        _edit_sql_line(
            self.dumps / "deleted_row_field.sql",
            lambda r: r["tbl"] == "node" and r["item_key"] == "node:m1",
            lambda _: None,
        )
        (self.dumps / "node.sql").write_text(base_node, encoding="utf-8", newline="\n")
        files = {p.stem: p.read_bytes() for p in self.dumps.glob("*.sql")}
        _, errs = sqldump6.parse_files(files, strict=True, uids={})
        self.assertTrue(any("deleted_row_item.sql:" in e and "node:m1" in e for e in errs), errs)

    def test_two_part_table_reports_exact_part_and_line_numbers(self) -> None:
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import DumpFormatError
        from gungye_wiki.domain.table_files import names_of
        from gungye_wiki.domain.table_parts import file_of_row

        u_a = tsid.to_text(tsid.from_key("node", ["a"], 1))
        u_b = tsid.to_text(tsid.from_key("node", ["b"], 1))
        cols = sqldump6.core_columns("node")
        sha_a = sqldump6.detail_digest("node", {"attrs_json": '{"path":"a.py"}'})
        sha_b = sqldump6.detail_digest("node", {"attrs_json": '{"path":"b.py"}'})
        part_a = sqldump6.format_insert("node", cols, {
            UID: u_a, "id": "a", "type": "module", "label": "A", "summary": "s", "origin": "owner", "confidence": "heuristic", sqldump6.DETAIL_SHA: sha_a,
        }) + "\n"
        part_b_1 = sqldump6.format_insert("node", cols, {
            UID: u_b, "id": "b", "type": "module", "label": "B1", "summary": "s", "origin": "owner", "confidence": "heuristic", sqldump6.DETAIL_SHA: sha_b,
        }) + "\n"
        part_b_2 = sqldump6.format_insert("node", cols, {
            UID: u_b, "id": "b", "type": "module", "label": "B2", "summary": "s", "origin": "owner", "confidence": "heuristic", sqldump6.DETAIL_SHA: sha_b,
        }) + "\n"
        sub = (
            sqldump6.format_insert("node_module", ("node_uid", "path"), {"node_uid": u_a, "path": "a.py"}) + "\n"
            + sqldump6.format_insert("node_module", ("node_uid", "path"), {"node_uid": u_b, "path": "b.py"}) + "\n"
        )
        name_a = file_of_row("node", {"id": "a"}, 1)
        name_b = file_of_row("node", {"id": "b"}, 1)
        files = {n: b"" for n in names_of("node", 1)}
        files[name_a] = files[name_a] + part_a.encode("utf-8")
        files[name_b] = files[name_b] + (part_b_1 + part_b_2).encode("utf-8")
        files["node_module"] = sub.encode("utf-8")
        with self.assertRaisesRegex(DumpFormatError, rf"{name_b}\.sql: lines \d+ and \d+"):
            sqldump6.parse_files(files, strict=True, uids={})


class TestDetailShaIntegrity(_RepoCase):
    def test_missing_optional_only_subtype_line_and_null_digest(self) -> None:
        node_lines = [sqldump6.parse_insert(line, "node") for line in (self.dumps / "node.sql").read_text(encoding="utf-8").splitlines()]
        n1_row = next(r for r in node_lines if r["id"] == "n1")
        self.assertIsNone(n1_row[sqldump6.DETAIL_SHA])

        self.branch("opt-only")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", _note_item("n1", summary="with tag", tag="v1"))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("give n1 optional tag")

        _edit_sql_line(
            self.dumps / "node_note_item.sql",
            lambda r: r["node_uid"] == self.uid_of("node", ("n1",)),
            lambda _: None,
        )
        for name, mod, args in (
            ("check", check, ("--offline",)),
            ("build", build, ()),
            ("check --as-merged", check, ("--as-merged", "--may-be-unread", "app", "--may-be-unread", "app2")),
        ):
            with self.subTest(cmd=name):
                code, output = self.run_cli(mod, *args)
                self.assertNotEqual(code, 0, output)
                self.assertNotIn("Traceback", output)
                self.assertRegex(output, r"node\.sql:\d+")
                self.assertIn("detail_sha", output)
                self.assertIn("migrate.py --merge", output)

    def test_mutated_detail_line_names_core_and_detail_places(self) -> None:
        m1_uid = self.uid_of("node", ("m1",))
        ev_uid = self.uid_of("evidence", ("node:m1", 1))
        cases = [
            ("node", "node.sql", "node_module.sql", lambda r: r["node_uid"] == m1_uid, lambda r: {**r, "path": "tampered.py"}),
            ("evidence", "evidence.sql", "evidence_locator.sql", lambda r: r["evidence_uid"] == ev_uid, lambda r: {**r, "line": 99}),
        ]
        for label, core_file, detail_file, pred, mut in cases:
            with self.subTest(table=label):
                self.branch(f"tamper-{label}")
                _edit_sql_line(self.dumps / detail_file, pred, mut)
                for name, mod, args in (
                    ("check", check, ("--offline",)),
                    ("build", build, ()),
                    ("check --as-merged", check, ("--as-merged", "--may-be-unread", "app", "--may-be-unread", "app2")),
                ):
                    with self.subTest(table=label, cmd=name):
                        code, output = self.run_cli(mod, *args)
                        self.assertNotEqual(code, 0, output)
                        self.assertNotIn("Traceback", output)
                        self.assertRegex(output, rf"{core_file}:\d+")
                        self.assertRegex(output, rf"{detail_file}:\d+")
                        self.assertIn("detail_sha", output)
                        self.assertIn("migrate.py --merge", output)

    def test_trial_1b_moved_uid_evidence_splice_stops_and_settles(self) -> None:
        from gungye_wiki.domain.model import DumpFormatError

        self.branch("one")
        rows = read_rows(self.codec, str(self.dumps))
        rows.set_table("node", [{**n, "id": "m1_moved", "label": "m1_moved"} if n["id"] == "m1" else n for n in rows.table("node")])
        rows.set_table("edge", [{**e, "src": "m1_moved"} if e["src"] == "m1" else e for e in rows.table("edge")])
        rows.set_table("evidence", [{**ev, "row_key": "node:m1_moved"} if ev["row_key"] == "node:m1" else ev for ev in rows.table("evidence")])
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows, moved={"node:m1_moved": ["node:m1"]}), ())
        self.commit("move m1 to m1_moved keeping evidence uid")

        self.branch("two")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", _mod("m1", summary="new m1", path="a.py", language="py", titles=None))
        rows.upsert("evidence", {
            "row_key": "node:m1",
            "seq": 1,
            "kind": "code",
            "source": "app",
            "locator_json": json.dumps({"path": "b.py", "line": 1, "line_end": 2}, sort_keys=True),
            "anchor_json": json.dumps({"sha256": "f" * 64, "commit": "2" * 40}, sort_keys=True),
        })
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("replace m1 proof")

        for into, other in (("one", "two"), ("two", "one")):
            with self.subTest(into=into, other=other):
                self.branch(f"ev-naive-{into}-{other}", into)
                done = self.git("merge", "-q", "--no-edit", other, code=None)
                self.assertNotEqual(done.returncode, 0)
                stops = self.git("diff", "--name-only", "--diff-filter=U").stdout.split()
                self.assertIn("dumps/evidence.sql", stops)
                self.assertIn("dumps/node.sql", stops)
                for cf in stops:
                    path = self.kb / cf
                    lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
                    path.write_text("".join(ln for ln in lines if not ln.startswith(("<<<<<<< ", "=======", ">>>>>>> "))), encoding="utf-8", newline="\n")
                files = {p.stem: p.read_bytes() for p in self.dumps.glob("*.sql")}
                with self.assertRaises(DumpFormatError):
                    sqldump6.parse_files(files, strict=True, uids={})

                self.branch(f"ev-ok-{into}-{other}", into)
                self.git("merge", "-q", "--no-edit", other, code=1)
                code, out = self.run_cli(migrate, "--merge")
                self.assertEqual(code, 5, out)
                self.assertIn("open: node:m1", out)
                code, out = self.run_cli(migrate, "--merge", "--take", "node:m1=ours" if into == "one" else "node:m1=theirs", "--apply")
                self.assertEqual(code, 0, out)
                code, out = self.run_cli(check, "--offline")
                self.assertEqual(code, 0, out)
                after = read_rows(self.codec, str(self.dumps))
                for ev in after.table("evidence"):
                    if ev["row_key"] == "node:m1_moved":
                        self.assertEqual(json.loads(ev["locator_json"])["path"], "a.py")
                    elif ev["row_key"] == "node:m1":
                        self.assertEqual(json.loads(ev["locator_json"])["path"], "b.py")

    def test_trial_2_node_label_vs_detail_stops_and_settles(self) -> None:
        self.branch("one")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", {**rows.get("node", ("m2",)), "label": "M2-renamed"})
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("edit m2 label")

        self.branch("two")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", _mod("m2", summary="mod 2", path="other.py", language="py"))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("edit m2 path")

        for into, other in (("one", "two"), ("two", "one")):
            for take in ("ours", "theirs"):
                with self.subTest(into=into, other=other, take=take):
                    self.branch(f"n2-{into}-{other}-{take}", into)
                    done = self.git("merge", "-q", "--no-edit", other, code=None)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn("dumps/node.sql", self.git("diff", "--name-only", "--diff-filter=U").stdout.split())
                    code, out = self.run_cli(migrate, "--merge")
                    self.assertNotEqual(code, 0, out)
                    self.assertIn("node:m2", out)
                    code, out = self.run_cli(migrate, "--merge", "--take", f"node:m2={take}", "--apply")
                    self.assertEqual(code, 0, out)
                    code, out = self.run_cli(check, "--offline")
                    self.assertEqual(code, 0, out)

    def test_trial_3_edge_core_vs_detail_stops_and_settles(self) -> None:
        self.branch("one")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("edge", {**rows.get("edge", ("m1", "ties", "m2")), "origin": "agent", "confidence": "heuristic"})
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("edit edge origin")

        self.branch("two")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("edge", _tie("m1", "m2", note="beta", rank=1))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("edit edge note")

        for into, other in (("one", "two"), ("two", "one")):
            for take in ("ours", "theirs"):
                with self.subTest(into=into, other=other, take=take):
                    self.branch(f"e3-{into}-{other}-{take}", into)
                    done = self.git("merge", "-q", "--no-edit", other, code=None)
                    self.assertNotEqual(done.returncode, 0)
                    self.assertIn("dumps/edge.sql", self.git("diff", "--name-only", "--diff-filter=U").stdout.split())
                    code, out = self.run_cli(migrate, "--merge")
                    self.assertNotEqual(code, 0, out)
                    self.assertIn("edge:m1|ties|m2", out)
                    code, out = self.run_cli(migrate, "--merge", "--take", f"edge:m1|ties|m2={take}", "--apply")
                    self.assertEqual(code, 0, out)
                    code, out = self.run_cli(check, "--offline")
                    self.assertEqual(code, 0, out)

    def test_same_detail_value_on_both_branches_merges_cleanly(self) -> None:
        for br in ("one", "two"):
            self.branch(br)
            rows = read_rows(self.codec, str(self.dumps))
            rows.upsert("node", _mod("m2", summary="mod 2", path="same.py", language="py"))
            self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
            self.commit(f"{br}: same path")

        for into, other in (("one", "two"), ("two", "one")):
            with self.subTest(into=into, other=other):
                self.branch(f"same-{into}-{other}", into)
                self.git("merge", "-q", "--no-edit", other, code=0)
                code, out = self.run_cli(build)
                self.assertEqual(code, 0, out)
                code, out = self.run_cli(check, "--offline")
                self.assertEqual(code, 0, out)
                attrs = json.loads(read_rows(self.codec, str(self.dumps)).get("node", ("m2",))["attrs_json"])
                self.assertEqual(attrs["path"], "same.py")

    def test_delete_vs_detail_edit_stops_on_core_and_detail(self) -> None:
        self.branch("one")
        self.delete("node:m2")
        self.commit("delete m2")

        self.branch("two")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", _mod("m2", summary="mod 2", path="edited.py", language="py"))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("edit m2 path")

        for into, other in (("one", "two"), ("two", "one")):
            for take in ("ours", "theirs"):
                with self.subTest(into=into, other=other, take=take):
                    self.branch(f"del-det-{into}-{other}-{take}", into)
                    done = self.git("merge", "-q", "--no-edit", other, code=None)
                    self.assertNotEqual(done.returncode, 0)
                    stops = self.git("diff", "--name-only", "--diff-filter=U").stdout.split()
                    self.assertIn("dumps/node.sql", stops)
                    self.assertIn("dumps/node_module.sql", stops)
                    code, out = self.run_cli(migrate, "--merge", "--take", f"node:m2={take}", "--apply")
                    self.assertEqual(code, 0, out)
                    code, out = self.run_cli(check, "--offline")
                    self.assertEqual(code, 0, out)

    def test_cross_part_duplicate_pk_and_uid_refuse_with_both_places(self) -> None:
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import DumpFormatError
        from gungye_wiki.domain.table_files import names_of

        u1 = tsid.to_text(tsid.from_key("node", ["dup"], 1))
        u2 = tsid.to_text(tsid.from_key("node", ["dup2"], 1))
        cols = sqldump6.core_columns("node")
        sha_a = sqldump6.detail_digest("node", {"attrs_json": '{"path":"a.py"}'})
        sha_b = sqldump6.detail_digest("node", {"attrs_json": '{"path":"b.py"}'})
        base_parts = {n: b"" for n in names_of("node", 1)}

        # (i) Same PK across node/a.sql and node/b.sql
        files_pk = {
            **base_parts,
            "node/a": (sqldump6.format_insert("node", cols, {UID: u1, "id": "dup", "type": "module", "label": "A", "summary": "s", "origin": "owner", "confidence": "heuristic", sqldump6.DETAIL_SHA: sha_a}) + "\n").encode("utf-8"),
            "node/b": (sqldump6.format_insert("node", cols, {UID: u2, "id": "dup", "type": "module", "label": "A", "summary": "s", "origin": "owner", "confidence": "heuristic", sqldump6.DETAIL_SHA: sha_a}) + "\n").encode("utf-8"),
            "node_module": (
                sqldump6.format_insert("node_module", ("node_uid", "path"), {"node_uid": u1, "path": "a.py"}) + "\n"
                + sqldump6.format_insert("node_module", ("node_uid", "path"), {"node_uid": u2, "path": "a.py"}) + "\n"
            ).encode("utf-8"),
        }
        with mock.patch.object(sqldump6, "file_of_row", lambda t, r, d: "node/a" if r.get(UID) == u1 else "node/b"):
            with self.assertRaisesRegex(DumpFormatError, r"node/a\.sql:1 and node/b\.sql:1"):
                sqldump6.parse_files(files_pk, strict=True, uids={})

        # (ii) Different PKs, same UID across node/a.sql and node/b.sql
        files_uid = {
            **base_parts,
            "node/a": (sqldump6.format_insert("node", cols, {UID: u1, "id": "n_a", "type": "module", "label": "A", "summary": "s", "origin": "owner", "confidence": "heuristic", sqldump6.DETAIL_SHA: sha_a}) + "\n").encode("utf-8"),
            "node/b": (sqldump6.format_insert("node", cols, {UID: u1, "id": "n_b", "type": "module", "label": "B", "summary": "s", "origin": "owner", "confidence": "heuristic", sqldump6.DETAIL_SHA: sha_b}) + "\n").encode("utf-8"),
            "node_module": (sqldump6.format_insert("node_module", ("node_uid", "path"), {"node_uid": u1, "path": "a.py"}) + "\n").encode("utf-8"),
        }
        with mock.patch.object(sqldump6, "file_of_row", lambda t, r, d: "node/a" if r.get("id") == "n_a" else "node/b"):
            with self.assertRaises(DumpFormatError) as ctx:
                sqldump6.parse_files(files_uid, strict=True, uids={})
        self.assertIn("node/a.sql:1", str(ctx.exception))
        self.assertIn("node/b.sql:1", str(ctx.exception))


class TestDeletedRowDetailSha(_RepoCase):
    def test_missing_deleted_fields_and_migration_are_refused(self) -> None:
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.model import DumpFormatError
        from gungye_wiki.domain.removal import Content

        self.branch("del-fields")
        self.delete("node:m2")
        del_path = self.dumps / "deleted_row.sql"
        del_lines = [sqldump6.parse_insert(ln, "deleted_row") for ln in del_path.read_text(encoding="utf-8").splitlines()]
        self.assertTrue(del_lines)
        self.assertIsNotNone(del_lines[0][sqldump6.DETAIL_SHA])

        # Drop 5 field lines for m2's deletion while leaving the rest.
        field_path = self.dumps / "deleted_row_field.sql"
        field_lines = field_path.read_text(encoding="utf-8").splitlines(keepends=True)
        self.assertGreater(len(field_lines), 5)
        field_path.write_text("".join(field_lines[5:]), encoding="utf-8", newline="\n")
        code, output = self.run_cli(check, "--offline")
        self.assertNotEqual(code, 0, output)
        self.assertNotIn("Traceback", output)
        self.assertRegex(output, r"deleted_row\.sql:\d+")
        self.assertRegex(output, r"deleted_row_field\.sql:\d+")
        self.assertIn("detail_sha", output)
        self.assertIn("migrate.py --merge", output)

        # Unit check: dropping deleted_row_migration, deleted_row_move, or deleted_row_filled is refused;
        # restore and purge markers without details get detail_sha = NULL.
        duid = tsid.to_text(tsid.from_key("node", ["gone"], 1))
        ruid = tsid.to_text(tsid.from_key("node", ["gone"], 2))
        content = Content(
            rows={"node": [_mod("gone", summary="s", path="g.py", language="py")]},
            filled={"gap.1": "node:gone"},
            applied=["0001-init"],
            uids={"node:gone": {"row": ruid}},
        )
        del_row = {
            "row_key": "node:gone", "n": 1, "deleted_at": "2026-12-01T00:00:00+00:00", "reason": "r",
            "restored_at": None, "purged_at": None, "row_uid": ruid,
            "moves": '["id-migration-0001.json"]', "content": content.to_json(), UID: duid,
        }
        restore_marker = {
            "row_key": "node:gone", "n": 2, "deleted_at": None, "reason": None,
            "restored_at": "2026-12-02T00:00:00+00:00", "purged_at": None, "row_uid": ruid,
            "moves": "[]", "content": None, UID: tsid.to_text(tsid.from_key("node", ["gone"], 3)),
        }
        purge_marker = {
            "row_key": "node:other", "n": 1, "deleted_at": None, "reason": None,
            "restored_at": None, "purged_at": "2026-12-02T00:00:00+00:00", "row_uid": None,
            "moves": "[]", "content": None, UID: tsid.to_text(tsid.from_key("node", ["other"], 1)),
        }
        files = sqldump6.encode_tables({}, {}, deleted_lines=[del_row, restore_marker, purge_marker])
        parsed_markers = [sqldump6.parse_insert(ln, "deleted_row") for ln in files["deleted_row"].decode("utf-8").splitlines()]
        self.assertIsNone(parsed_markers[1][sqldump6.DETAIL_SHA])
        self.assertIsNone(parsed_markers[2][sqldump6.DETAIL_SHA])
        self.assertIsNotNone(parsed_markers[0][sqldump6.DETAIL_SHA])

        for dropped in ("deleted_row_migration", "deleted_row_move", "deleted_row_filled"):
            with self.subTest(dropped=dropped):
                damaged = {k: v for k, v in files.items() if k != dropped}
                with self.assertRaisesRegex(DumpFormatError, r"deleted_row\.sql:1.*detail_sha"):
                    sqldump6.parse_files(damaged, strict=True, uids={})

    def test_restore_x_purge_with_partial_deleted_fields_is_settled_not_refused(self) -> None:
        from gungye_wiki.domain import tsid
        from gungye_wiki.domain.removal import Content

        ruid = self.uid_of("node", ("m2",))
        duid_1 = tsid.to_text(tsid.from_key("node", ["m2"], 2))
        duid_2 = tsid.to_text(tsid.from_key("node", ["m2"], 3))
        duid_3 = tsid.to_text(tsid.from_key("node", ["m2"], 4))
        content = Content(
            rows={"node": [_mod("m2", summary="mod 2", path="b.py", language="py")]},
            uids={"node:m2": {"row": ruid}},
        )
        del_1 = {
            "row_key": "node:m2", "n": 1, "deleted_at": "2026-12-01T00:00:00+00:00", "reason": "gone",
            "restored_at": None, "purged_at": None, "row_uid": ruid,
            "moves": "[]", "content": content.to_json(), UID: duid_1,
        }
        rest_2 = {
            "row_key": "node:m2", "n": 2, "deleted_at": None, "reason": None,
            "restored_at": "2026-12-02T00:00:00+00:00", "purged_at": None, "row_uid": ruid,
            "moves": "[]", "content": None, UID: duid_2,
        }
        purge_3 = {
            "row_key": "node:m2", "n": 3, "deleted_at": None, "reason": None,
            "restored_at": None, "purged_at": "2026-12-03T00:00:00+00:00", "row_uid": ruid,
            "moves": "[]", "content": None, UID: duid_3,
        }
        # Union merge left del_1 with missing field lines beside purge_3.
        files = sqldump6.encode_tables({}, {}, deleted_lines=[del_1, rest_2, purge_3])
        field_lines = files["deleted_row_field"].decode("utf-8").splitlines(keepends=True)
        files["deleted_row_field"] = "".join(field_lines[3:]).encode("utf-8")
        parsed, errs = sqldump6.parse_files(files, strict=True, uids={})
        self.assertEqual(len(parsed["deleted_row"]), 3, errs)
        self.assertEqual([e for e in errs if "detail_sha" in e], [])


class TestTakeFromCommit(_RepoCase):
    def test_torn_row_after_merge_later_squash_and_rebase(self) -> None:
        # Branch side_a edits edge detail (rank/note); branch side_b leaves edge alone.
        # Construct a real committed torn state where edge.sql has side_a's digest/core and edge_ties.sql has base.
        self.branch("side-a")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("edge", _tie("m1", "m2", note="alpha", rank=2))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("side-a edge edit")
        sha_a = self.git("rev-parse", "HEAD").stdout.strip()

        self.branch("side-b")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", _note_item("n2", summary="side-b note"))
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("side-b node edit")
        sha_b = self.git("rev-parse", "HEAD").stdout.strip()

        # Simulate a merge commit where edge.sql came from side-a while edge_ties.sql stayed from side-b.
        self.branch("torn-merge", "side-b")
        self.git("merge", "-q", "--no-ff", "--no-commit", "side-a")
        self.git("checkout", sha_b, "--", "dumps/edge_ties.sql")
        self.git("add", "dumps")
        self.git("commit", "-q", "-m", "torn merge")
        sha_torn = self.git("rev-parse", "HEAD").stdout.strip()

        # (1) merge commit is HEAD
        # (2) one commit later
        self.branch("later", sha_torn)
        self.git("commit", "-q", "--allow-empty", "-m", "later")
        # (3) after a squash
        self.branch("squashed", sha_b)
        self.git("merge", "-q", "--squash", sha_a)
        self.git("checkout", sha_b, "--", "dumps/edge_ties.sql")
        self.git("add", "dumps")
        self.git("commit", "-q", "-m", "squash")
        # (4) after a rebase
        self.branch("rebased", sha_b)
        self.git("cherry-pick", "--no-commit", sha_a)
        self.git("checkout", sha_b, "--", "dumps/edge_ties.sql")
        self.git("add", "dumps")
        self.git("commit", "-q", "-m", "rebase")

        for label, br in (
            ("merge commit is HEAD", "torn-merge"),
            ("one commit later", "later"),
            ("after a squash", "squashed"),
            ("after a rebase", "rebased"),
        ):
            with self.subTest(state=label):
                self.git("checkout", "-q", br)
                # (A & B) Refusal from check names the key and migrate --merge WITHOUT choosing a commit,
                # and parse_files does not invoke git at all.
                raw_files = {p.stem: p.read_bytes() for p in self.dumps.rglob("*.sql")}
                with mock.patch("subprocess.Popen", side_effect=AssertionError("git started inside parse_files")):
                    _, perrs = sqldump6.parse_files(raw_files, strict=False, uids={}, kb_dir=self.kb)
                self.assertTrue(any("detail_sha" in e for e in perrs), perrs)
                code_c, out_c = self.run_cli(check, "--offline")
                self.assertNotEqual(code_c, 0, out_c)
                self.assertIn("edge:m1|ties|m2", out_c)
                self.assertIn("migrate.py --merge --kb", out_c)
                self.assertNotIn("migrate.py --merge --take", out_c)
                # When the torn merge commit is HEAD, StoppedMerge can cleanly 3-way merge both parents.
                # One commit later, after a squash, or after a rebase, migrate --merge lists both whole commits without picking one.
                code_m, out_m = self.run_cli(migrate, "--merge")
                if label == "merge commit is HEAD":
                    self.assertEqual(code_m, 0, out_m)
                    self.assertIn("preview migrate --merge", out_m)
                else:
                    self.assertEqual(code_m, 5, out_m)
                    self.assertIn("open: edge:m1|ties|m2", out_m)
                    self.assertIn(sha_a[:12], out_m)
                    self.assertIn(sha_b[:12], out_m)
                    self.assertIn(f"to take {sha_a[:12]}", out_m)
                    self.assertIn(f"to take {sha_b[:12]}", out_m)

        # Preview with --take KEY=COMMIT writes nothing.
        self.git("checkout", "-q", "later")
        before = {p.name: p.read_bytes() for p in self.dumps.rglob("*.sql")}
        code_p, out_p = self.run_cli(migrate, "--merge", "--take", f"edge:m1|ties|m2={sha_a[:12]}")
        self.assertEqual(code_p, 0, out_p)
        self.assertIn("preview migrate --merge", out_p)
        self.assertEqual({p.name: p.read_bytes() for p in self.dumps.rglob("*.sql")}, before)

        # Apply repairs the row whole from sha_a.
        code_a, out_a = self.run_cli(migrate, "--merge", "--take", f"edge:m1|ties|m2={sha_a[:12]}", "--apply")
        self.assertEqual(code_a, 0, out_a)
        self.assertEqual(self.run_cli(build)[0], 0)
        self.assertEqual(self.run_cli(check, "--offline")[0], 0)
        repaired_edge = read_rows(self.codec, str(self.dumps)).get("edge", ("m1", "ties", "m2"))
        self.assertEqual(json.loads(repaired_edge["attrs_json"]), {"note": "alpha", "rank": 2})

    def test_purged_row_cannot_be_taken_from_older_commit(self) -> None:
        from scripts import delete as delete_cmd

        token = "ERASED_UNIQUE_PURGE_TOKEN_98765"
        self.branch("with-token")
        rows = read_rows(self.codec, str(self.dumps))
        rows.upsert("node", {**rows.get("node", ("m2",)), "summary": f"secret {token}"})
        self.assertEqual(write_rows(self.codec, str(self.dumps), rows), ())
        self.commit("add erased token")
        old_sha = self.git("rev-parse", "HEAD").stdout.strip()

        self.delete("node:m2")
        pcode, pout = self.run_cli(delete_cmd, "node:m2", "--purge", "--apply")
        self.assertEqual(pcode, 0, pout)
        self.commit("purge m2")

        code, out = self.run_cli(migrate, "--merge", "--take", f"node:m2={old_sha[:12]}", "--apply")
        self.assertEqual(code, 1, out)
        self.assertIn("purged", out.lower())
        all_sql = "".join(p.read_text(encoding="utf-8", errors="ignore") for p in self.dumps.rglob("*.sql"))
        self.assertNotIn(token, all_sql)

    def test_take_from_commit_screens_secret_in_older_summary(self) -> None:
        from gungye_wiki.domain.redaction import find_values

        secret = "ghp_" + "a1b2c3d4e5f6" * 3
        self.assertTrue(find_values(secret), "test fixture must trigger find_values")
        self.branch("old-secret")
        # Write the invented secret straight into node.sql so it stands in git history.
        _edit_sql_line(
            self.dumps / "node.sql",
            lambda r: r["id"] == "m2",
            lambda r: {**r, "summary": f"leaked {secret}"},
        )
        self.commit("commit with invented secret")
        sec_sha = self.git("rev-parse", "HEAD").stdout.strip()

        self.branch("clean-now")
        before = {p.name: p.read_bytes() for p in self.dumps.rglob("*.sql")}
        code, out = self.run_cli(migrate, "--merge", "--take", f"node:m2={sec_sha[:12]}", "--apply")
        self.assertEqual(code, 1, out)
        self.assertNotIn(secret, out)
        self.assertEqual({p.name: p.read_bytes() for p in self.dumps.rglob("*.sql")}, before)

    def test_take_deleted_node_preview_notes_restore_for_companions(self) -> None:
        self.branch("before-del")
        old_sha = self.git("rev-parse", "HEAD").stdout.strip()
        self.delete("node:m2")
        self.commit("delete m2")
        code, out = self.run_cli(migrate, "--merge", "--take", f"node:m2={old_sha[:12]}")
        self.assertEqual(code, 0, out)
        self.assertIn("deletion record still hides it", out)
        self.assertIn("restore.py", out)

    def test_partial_take_with_two_torn_rows_refuses_without_writing(self) -> None:
        self.branch("whole-base")
        base_sha = self.git("rev-parse", "HEAD").stdout.strip()
        self.branch("two-torn")
        m1_uid = self.uid_of("node", ("m1",))
        ev_uid = self.uid_of("evidence", ("node:m1", 1))
        _edit_sql_line(self.dumps / "node_module.sql", lambda r: r["node_uid"] == m1_uid, lambda r: {**r, "path": "bad.py"})
        _edit_sql_line(self.dumps / "evidence_locator.sql", lambda r: r["evidence_uid"] == ev_uid, lambda r: {**r, "line": 999})
        before = {p.name: p.read_bytes() for p in self.dumps.rglob("*.sql")}
        code, out = self.run_cli(migrate, "--merge", "--take", f"node:m1={base_sha[:12]}", "--apply")
        self.assertEqual(code, 5, out)
        self.assertIn("open: evidence:node:m1|1", out)
        self.assertEqual({p.name: p.read_bytes() for p in self.dumps.rglob("*.sql")}, before)

    def test_purge_settles_across_id_migration_both_directions(self) -> None:
        """B4: _rehydrate_deletions populates moves before _purged_row_keys."""
        from gungye_wiki.adapters.codec import sqldump6

        mig_name = "id-migration-1.json"
        (self.kb / mig_name).write_text(
            json.dumps({"outcomes": [{"table": "node", "outcome": "mapped", "key": ["mod:old.py"], "to": "node:mod:new.py"}]}),
            encoding="utf-8",
        )
        del_cols = sqldump6.core_columns("deleted_row")
        for direction, (key_del, moves_del, key_purge, moves_purge) in (
            ("del_new_purge_old", ("node:mod:new.py", [mig_name], "node:mod:old.py", [])),
            ("del_old_purge_new", ("node:mod:old.py", [], "node:mod:new.py", [mig_name])),
        ):
            with self.subTest(direction=direction):
                raw_del = {"row_key": key_del, "n": 1, "deleted_at": "2026-12-01T00:00:00Z", "purged_at": None, "reason": "r", "moved_at": None, "row_uid": None, "detail_sha": "deadbeefdeadbeef", "uid": "0000000000010"}
                raw_purge = {"row_key": key_purge, "n": 2, "deleted_at": None, "purged_at": "2026-12-02T00:00:00Z", "reason": None, "moved_at": None, "row_uid": None, "detail_sha": None, "uid": "0000000000011"}
                files = {
                    "deleted_row": (
                        sqldump6.format_insert("deleted_row", del_cols, raw_del) + "\n"
                        + sqldump6.format_insert("deleted_row", del_cols, raw_purge) + "\n"
                    ).encode("utf-8"),
                }
                move_lines = []
                for duid, mvs in (("0000000000010", moves_del), ("0000000000011", moves_purge)):
                    for seq, mv in enumerate(mvs):
                        move_lines.append(sqldump6.format_insert("deleted_row_move", ("deleted_row_uid", "seq", "move_name"), {"deleted_row_uid": duid, "seq": seq, "move_name": mv}))
                if move_lines:
                    files["deleted_row_move"] = ("\n".join(move_lines) + "\n").encode("utf-8")
                parsed, errs = sqldump6.parse_files(files, strict=True, kb_dir=self.kb)
                self.assertEqual(errs, ["empty input"], direction)
                self.assertEqual(len(parsed["deleted_row"]), 2)

    def test_take_evidence_accepts_hash_separator(self) -> None:
        """M1: plan_commit_takes matches evidence:<row_key>#<seq> against torn evidence row."""
        from gungye_wiki.adapters.git_merge import plan_commit_takes
        from scripts._wiring import codec_apart, load_kb_context

        self.branch("ev-base")
        base_sha = self.git("rev-parse", "HEAD").stdout.strip()
        self.branch("ev-torn")
        ev_uid = self.uid_of("evidence", ("node:m1", 1))
        _edit_sql_line(self.dumps / "evidence_locator.sql", lambda r: r["evidence_uid"] == ev_uid, lambda r: {**r, "line": 999})
        ctx = load_kb_context(str(self.kb), sources="skip")
        files, open_torn, _, errs = plan_commit_takes(
            self.kb, "sqldump-6", lambda: codec_apart(ctx), {"evidence:node:m1#1": base_sha},
        )
        self.assertEqual((open_torn, errs), ([], []))
        self.assertIn("evidence_locator", files)


if __name__ == "__main__":
    unittest.main()
