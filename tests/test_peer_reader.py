"""Reading another KB of the user's list: files only, without a trace there, and never `gone` for what was not read."""

from __future__ import annotations

import os
import json
import shutil
import threading
import unittest
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters import peer_folder
from gungye_wiki.adapters.peer_folder import PeerFolders
from gungye_wiki.adapters.peers import list_file, read_identity
from gungye_wiki.domain.model import DEFAULT_FORMAT, TABLE_ORDER, DriftStatus, Rows
from gungye_wiki.domain.peer_items import PeerItem, PeerReading, compared
from gungye_wiki.domain.row_hash import compute_row_sha256
from scripts import peers
from tests.test_peers import NamingCase, a_node, run

RULE = "rule.refund"
MARK = "zebra-only-they-know"  # stands in every text of the other KB


def everything_in(folder: Path) -> dict[str, tuple[int, int, bytes]]:
    """Each file with its content and the time it was last written, and each folder."""
    return {
        str(p.relative_to(folder)): (p.lstat().st_mode, p.lstat().st_mtime_ns, p.read_bytes() if p.is_file() and not p.is_symlink() else b"")
        for p in sorted(folder.rglob("*"))
    }


class ReaderCase(NamingCase):
    def setUp(self) -> None:
        super().setUp()
        self.shop = self.new_kb("shop", "--name", "shop")
        self.ids = {"shop": read_identity(self.shop).id}
        self.dumps = self.shop / "dumps"
        self.write(self.shop, self.content())
        self.ok(peers, "add", str(self.shop))

    def content(self) -> Rows:
        rows = Rows.empty()
        rows.upsert("source", {"name": "docs", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"})
        for node_id in (RULE, "rule.delivery"):
            rows.upsert("node", a_node(node_id, label=f"{MARK} {node_id}", summary=f"summary {MARK}"))
            rows.upsert("evidence", {
                "row_key": f"node:{node_id}", "seq": 1, "kind": "doc", "source": "docs",
                "locator_json": f'{{"path":"{MARK}.md","line":1}}', "anchor_json": '{"sha256":"00"}',
            })
        return rows

    def read(self, name: str = "shop") -> PeerReading:
        return PeerFolders().read(self.ids.get(name, name))

    def sha(self, item: str = RULE) -> str:
        return self.read().items[item].sha256

    def not_read(self, *words: str) -> str:
        """The KB says nothing of any item now, and the reason holds no text and no place of it."""
        reading = self.read()
        self.assertEqual(dict(reading.items), {})
        for item in (RULE, "rule.never"):
            drift = compared(reading, item, "00")
            self.assertEqual(drift.status, DriftStatus.UNCHECKED)
            self.assertEqual(drift.detail, reading.peer.problem)
        said = reading.peer.problem
        self.assertTrue(said)
        self.assertNotIn(MARK, said)
        self.assertNotIn(str(self.tmp), said)
        for word in words:
            self.assertIn(word, said)
        return said


class TestReading(ReaderCase):
    def test_items_with_what_a_link_needs(self) -> None:
        reading = self.read()
        self.assertEqual((reading.peer.name, reading.peer.id, reading.peer.problem), ("shop", read_identity(self.shop).id, ""))
        self.assertEqual(sorted(reading.items), ["rule.delivery", RULE])
        item = reading.items[RULE]
        rows, _ = self.write(self.shop, Rows.empty())
        node = rows.get("node", (RULE,))
        evidence = [e for e in rows.table("evidence") if e["row_key"] == f"node:{RULE}"]
        self.assertEqual(item, PeerItem(RULE, "policy_rule", node["label"], node["summary"], node["attrs_json"], "heuristic", "", False, compute_row_sha256("node", node, evidence), tuple(evidence)))

    def test_nothing_is_left_there_and_nothing_is_touched(self) -> None:
        shutil.rmtree(self.shop / ".state", ignore_errors=True)
        before = everything_in(self.shop)
        self.assertTrue(self.read().items)
        self.ok(peers, "list")
        self.assertEqual(everything_in(self.shop), before)
        waiting = self.shop / ".state" / "dumps-journal"
        waiting.mkdir(parents=True)
        (waiting / "node.sql").write_text("", encoding="utf-8")
        (waiting / "COMMIT").write_text("node.sql", encoding="utf-8")
        before = everything_in(self.shop)
        self.not_read("not finished")
        self.refused(peers, "list")
        self.assertEqual(everything_in(self.shop), before)

    def test_git_and_no_other_program_is_started(self) -> None:
        with mock.patch("subprocess.Popen", side_effect=AssertionError("a program was started")):
            self.assertTrue(self.read().items)

    def test_it_is_read_once(self) -> None:
        """All answers of one command speak of the same moment."""
        folders = PeerFolders()
        first = folders.read(self.ids["shop"])
        self.write(self.shop, self.one(label="another label"))
        self.assertIs(folders.read(self.ids["shop"]), first)
        self.assertNotEqual(self.read().items[RULE].sha256, first.items[RULE].sha256)

    def one(self, **more: str) -> Rows:
        rows = Rows.empty()
        rows.upsert("node", a_node(RULE, **more))
        return rows

    def test_what_is_no_item(self) -> None:
        rows = Rows.empty()
        gap = {"kind": "call", "reason": "no target", "rel": "calls", "waits": 0, "tool": "map", "state": "open"}
        index = {"source": "docs", "commit": "0" * 40, "tree": "0" * 40, "analyzers": "none", "coverage": "none"}
        binding = {"client": "web", "base": "api", "server": "api"}
        for node_id, kind, fields in (
            ("gap.x", "gap", gap), ("idx.x", "source_index", index), ("bind.x", "binding", binding),
            ("cluster.x", "cluster", {"grouper": "none", "key": "x"}), ("ext.kb.third/a", "ext.item", {}),
        ):
            rows.upsert("node", a_node(node_id, type=kind, attrs_json=json.dumps(fields)))
        self.write(self.shop, rows)
        self.assertEqual(sorted(self.read().items), ["rule.delivery", RULE])


class TestCompared(ReaderCase):
    def status(self, item: str, sha256: str) -> tuple[str, str]:
        drift = compared(self.read(), item, sha256)
        return drift.status.value, drift.detail

    def test_same_changed_gone(self) -> None:
        sha = self.sha()
        self.assertEqual(self.status(RULE, sha), ("same", ""))
        self.assertEqual(self.status("rule.never", sha)[0], "gone")
        rows = Rows.empty()
        rows.upsert("node", a_node(RULE, label="reworded"))
        self.write(self.shop, rows)
        self.assertEqual(self.status(RULE, sha)[0], "changed")

    def test_refuted_there(self) -> None:
        rows = Rows.empty()
        rows.upsert("review", {
            "row_key": f"node:{RULE}", "round": 1, "verdict": "refuted", "row_sha256": self.sha(), "reason": MARK,
            "reviewer_checklist_version": "1", "reviewed_at": "2026-01-01T00:00:00Z",
        })
        self.write(self.shop, rows)
        self.assertEqual(self.status(RULE, self.sha()), ("changed", "refuted there"))
        # The verdict was on the row as it was then.
        again = Rows.empty()
        again.upsert("node", a_node(RULE, label="reworded"))
        self.write(self.shop, again)
        self.assertEqual(self.status(RULE, self.sha()), ("same", ""))

    def test_a_grade_is_only_what_they_say(self) -> None:
        rows = Rows.empty()
        rows.upsert("node", a_node(RULE, confidence="confirmed"))
        self.write(self.shop, rows)
        item = self.read().items[RULE]
        self.assertEqual((item.claimed, item.doubt), ("confirmed", "missing review"))

    def test_files_that_do_not_fit_together_say_nothing_is_gone(self) -> None:
        """Half of the files is of another moment: evidence for a node that is not there."""
        lines = (self.dumps / "node.sql").read_text(encoding="utf-8").splitlines(keepends=True)
        (self.dumps / "node.sql").write_text("".join(line for line in lines if RULE not in line), encoding="utf-8")
        for text in (None, ""):
            if text is not None:
                (self.dumps / "node.sql").write_text(text, encoding="utf-8")
            for item in (RULE, "rule.never"):
                self.assertEqual(self.status(item, "00")[0], "unchecked")


class TestNotRead(ReaderCase):
    """Whatever keeps the program from reading: `unchecked` with a reason, never `gone`."""

    def test_the_folder_or_a_file_is_not_there(self) -> None:
        (self.dumps / "review.sql").rename(self.tmp / "review.sql")
        self.not_read("review.sql", "not there")
        self.dumps.rename(self.tmp / "elsewhere")
        self.not_read("dumps", "not there")
        (self.shop / "kb.toml").unlink()
        self.not_read("kb.toml")
        self.shop.rename(self.tmp / "gone")
        self.not_read("not there")

    def test_who_is_not_on_the_list(self) -> None:
        reading = self.read("store")
        self.assertEqual((reading.peer.id, dict(reading.items)), ("store", {}))
        self.assertIn("not on your list", reading.peer.problem)
        list_file().write_text("[shop", encoding="utf-8")
        self.not_read("your list")

    def test_another_kb_in_its_place(self) -> None:
        text = (self.shop / "kb.toml").read_text(encoding="utf-8")
        (self.shop / "kb.toml").write_text(text.replace(read_identity(self.shop).id, "f" * 32), encoding="utf-8")
        self.not_read("another KB")

    def test_a_newer_format(self) -> None:
        text = (self.shop / "kb.toml").read_text(encoding="utf-8")
        (self.shop / "kb.toml").write_text(text.replace(DEFAULT_FORMAT, f"sqldump-{MARK}"), encoding="utf-8")
        self.not_read("newer")
        (self.shop / "kb.toml").write_text(text, encoding="utf-8")
        self.assertTrue(self.read().items)
        (self.dumps / f"{MARK}.sql").write_text("", encoding="utf-8")
        self.not_read("newer")

    def test_files_that_are_not_what_this_program_writes(self) -> None:
        node = self.dumps / "node.sql"
        good = node.read_bytes()
        first, second = good.splitlines(keepends=True)
        fields = b"""'{"doc_id":"d"}'"""  # as a row of `good` holds them
        deep = "[" * 100_000
        for name, bad in {
            "a conflict": b"<<<<<<< HEAD\n" + first + b"=======\n" + second + b">>>>>>> theirs\n",
            "cut in the middle of a line": good[:-20],
            "cut before the last newline": good[:-1],
            "one row twice": first + first + second,
            "another order": second + first,
            "no text": b"\xff\xfe" + good,
            "a row of another table": good.replace(b'INTO "node"', b'INTO "chunk"'),
            "a column too many": good.replace(b'"confidence",', f'"{MARK}",'.encode()),
            "a column too few": good.replace(b'"id", ', b"").replace(b"('rule.refund', ", b"("),
            "a huge number": good.replace(fields, b"9" * 5000) if fields in good else good.replace(b"'heuristic'", b"9" * 5000),
        }.items():
            with self.subTest(name):
                self.assertNotEqual(bad, good)
                node.write_bytes(bad)
                self.not_read()
        node.write_bytes(good)
        if fields in good:
            for name, bad in {"broken JSON": good.replace(fields, f"'{{{MARK}'".encode()), "deep JSON": good.replace(fields, f"'{deep}'".encode())}.items():
                with self.subTest(name):
                    self.assertNotEqual(bad, good)
                    node.write_bytes(bad)
                    self.not_read()
            node.write_bytes(good)
        else:
            from gungye_wiki.adapters.codec import sqldump6

            first_uid = sqldump6.parse_insert(first.decode("utf-8").strip(), "node")["uid"]
            extra = self.dumps / "node_attr_extra.sql"
            try:
                for name, raw in {"broken JSON": f"{{{MARK}", "deep JSON": deep}.items():
                    with self.subTest(name):
                        line = sqldump6.format_insert(
                            "node_attr_extra",
                            ("node_uid", "field", "val_type", "val_text", "val_int", "val_real"),
                            {"node_uid": first_uid, "field": "x", "val_type": "text", "val_text": raw, "val_int": None, "val_real": None},
                        ) + "\n"
                        extra.write_bytes(line.encode("utf-8"))
                        self.not_read()
            finally:
                extra.unlink(missing_ok=True)
        for name, bad in {"no TOML": f"[{MARK}", "twice": f'[{MARK}]\n[{MARK}]\n', "no codec": "codec = 3\n", "deep": f"x = {deep}"}.items():
            with self.subTest(name):
                node.write_bytes(good)
                (self.shop / "kb.toml").write_text(bad, encoding="utf-8")
                self.not_read()

    def test_a_kb_without_a_row_does_not_say_that_all_is_gone(self) -> None:
        for name in TABLE_ORDER:
            (self.dumps / f"{name}.sql").write_text("", encoding="utf-8")
        self.not_read("empty")

    def test_no_link_is_followed(self) -> None:
        def link(place: Path, target: Path, folder: bool = False) -> None:
            try:
                place.symlink_to(target, target_is_directory=folder)
            except OSError:
                self.skipTest("links cannot be made here")

        for place in (self.dumps / "node.sql", self.shop / "kb.toml", self.dumps, self.shop / ".state"):
            with self.subTest(place.name):
                if not place.exists():
                    place.mkdir()
                for target in (self.tmp / "aside", place.parent / "aside"):  # out of the KB, and within it
                    place.rename(target)
                    link(place, target, target.is_dir())
                    self.not_read("link")
                    place.unlink()
                    target.rename(place)
                self.assertTrue(self.read().items)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no such thing here")
    def test_what_only_looks_like_a_file_does_not_make_it_wait(self) -> None:
        for place in (self.dumps / "node.sql", self.shop / "kb.toml"):
            good = place.read_bytes()
            place.unlink()
            os.mkfifo(place)
            reader = threading.Thread(target=lambda: self.not_read("not a file"), daemon=True)
            reader.start()
            reader.join()
            self.assertFalse(reader.is_alive())
            place.unlink()
            place.write_bytes(good)
        (self.dumps / "node.sql").unlink()
        (self.dumps / "node.sql").mkdir()
        self.not_read("not a file")

    def test_sizes_have_a_limit(self) -> None:
        from gungye_wiki.domain.table_files import by_table, name_of, path_of

        tables = (*peer_folder.TABLES, peer_folder.TIMES)
        names = [n for p in self.dumps.glob("*.sql") if (n := name_of(p.name)) is not None]
        there = by_table(names)
        wanted = [n for t in tables for n in there.get(t, ())]
        wanted.extend(peer_folder.detail_files_for(there, tables, DEFAULT_FORMAT))
        size = sum((self.dumps / path_of(name)).stat().st_size for name in wanted)
        with mock.patch.object(peer_folder, "MAX_DUMPS", size):
            self.assertTrue(self.read().items)
        with mock.patch.object(peer_folder, "MAX_DUMPS", size - 1):
            self.not_read("larger than")
        with (self.shop / "kb.toml").open("a", encoding="utf-8") as out:
            out.write("#" * peer_folder.MAX_SETTINGS)
        self.not_read("larger than")

    @unittest.skipIf(not hasattr(os, "getuid") or os.getuid() == 0, "no such rights here")
    def test_a_file_that_may_not_be_read(self) -> None:
        for place in (self.dumps / "node.sql", self.shop / "kb.toml", self.dumps):
            mode = place.stat().st_mode
            place.chmod(0)
            try:
                self.not_read()
            finally:
                place.chmod(mode)

    def test_a_write_that_goes_on_at_the_same_time(self) -> None:
        """The files are replaced one after another, so what was read may be half old and half new."""
        real, seen = peer_folder._bytes_of, []

        def slow(folder: Path, name: str, limit: int) -> bytes:
            data = real(folder, name, limit)
            if name == "node.sql" and len(seen) < busy:
                seen.append(name)
                os.utime(self.dumps / name, ns=((busy + len(seen)) * 1_000_000_000,) * 2)  # Windows keeps steps of 100 ns
            return data

        with mock.patch.object(peer_folder, "_bytes_of", slow):
            busy = 1
            self.assertTrue(self.read().items)
            seen.clear()
            busy = 1000
            self.not_read("being written")


class TestList(ReaderCase):
    def test_the_list_says_whether_it_can_be_read(self) -> None:
        self.assertIn("items=2", self.ok(peers, "list"))
        (self.dumps / "node.sql").write_text(MARK, encoding="utf-8")
        code, out = run(peers, "list")
        self.assertEqual(code, 1, out)
        self.assertIn("node.sql:1", out)
        self.assertNotIn(MARK, out)

    def test_a_new_kb_is_no_mistake(self) -> None:
        self.ok(peers, "add", str(self.new_kb("new", "--name", "new")))
        self.assertIn("nothing recorded yet", self.ok(peers, "list"))


if __name__ == "__main__":
    unittest.main()
