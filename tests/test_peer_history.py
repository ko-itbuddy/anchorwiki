"""What the git history of the files of rows still says of other knowledge bases and of repositories, in every way rows were ever written."""

from __future__ import annotations

import functools
import json
import subprocess
import tempfile
import unittest
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters import peer_history
from gungye_wiki.adapters.codec import sqldump6
from gungye_wiki.adapters.codec.sqldump import _encoded
from gungye_wiki.adapters.peer_history import Told, look_through
from gungye_wiki.domain import tsid
from gungye_wiki.domain.model import DUMP_FORMATS, SIDE_SPECS, TABLE_ORDER, TABLE_SPECS, local_columns
from gungye_wiki.domain.removal import Content

ID = "01SHOPSHOPSHOPSHOPSHOPSHOP"
OPEN, CLOSED = "https://git.example/open/app", "https://git.example/closed/app"
NOW = "sqldump-6"
Rows = dict[str, list[dict[str, Any]]]


def row(table: str, **said: Any) -> dict[str, Any]:
    return {column: {"seq": 1, "round": 1}.get(column, "") for column in TABLE_SPECS[table][0]} | said


def source(name: str = "app", kind: str = "code", **settings: Any) -> Rows:
    return {"source": [row("source", name=name, kind=kind, settings_json=json.dumps(settings))]}


def code_at(address: str, public: bool | None) -> Rows:
    return source(repository={"address": address} | ({} if public is None else {"public": public}), root="../app")


def node(node_id: str = "rule.own", node_type: str = "rule", **attrs: Any) -> Rows:
    return {"node": [row("node", id=node_id, type=node_type, attrs_json=json.dumps(attrs))]}


THERE = "ext.kb.shop/rule.refund"
SHOP = source("kb.shop", "ext.kb", id=ID, visibility="private")
NAMES = {  # each says the name of the other knowledge base in one place
    "the source": SHOP,
    "the id of an item": node(THERE, "ext.item"),
    "an attribute": node(note=f"as {THERE} says"),
    "an attribute of a type whose name is no plain word": node(node_type="house rule!", note=f"as {THERE} says"),
    "a list in an attribute": node(also=["one", {"see": THERE}]),
    "an attribute whose name is no plain word": node(**{"see also": THERE}),
    "the start of a relation": {"edge": [row("edge", src=THERE, rel="rel.x", dst="rule.own")]},
    "the end of a relation": {"edge": [row("edge", src="rule.own", rel="rel.x", dst=THERE)]},
    "the evidence": {"evidence": [row("evidence", row_key="node:rule.own", kind="ext.kb_item", source="kb.shop")]},
    "the row that evidence is for": {"evidence": [row("evidence", row_key=f"edge:{THERE}|rel.x|rule.own", kind="code", source="app")]},
    "a review": {"review": [row("review", row_key=f"node:{THERE}")]},
    "a term": {"node_concept": [row("node_concept", node_id=THERE)]},
}
KEPT_BY_A_DELETION = ("the id of an item", "an attribute", "a list in an attribute", "the end of a relation", "the evidence", "a review")


def written(rows: Rows, form: str, deleted: Rows | None = None, key: str = "node:rule.gone") -> dict[str, bytes]:
    """File -> what it holds when a program that writes this format saves the rows, and a deletion that keeps `deleted`."""
    uids = {table: [tsid.to_text(1000 * at + n + 1) for n in range(len(rows.get(table, ())))] for at, table in enumerate(TABLE_ORDER)}
    gone = []
    if deleted is not None:
        gone = [{column: "" for column in SIDE_SPECS["deleted_row"][0]} | {
            "row_key": key, "n": 1, "deleted_at": "2026-01-01T00:00:00Z", "content": Content(rows=deleted).to_json() if deleted else None,
            "moves": "[]", "row_uid": tsid.to_text(7), "uid": tsid.to_text(8)}]
    if form == NOW:
        return sqldump6.encode_tables({t: rows.get(t, []) for t in TABLE_ORDER}, uids, deleted_lines=gone)
    found = {}
    for table in TABLE_ORDER:
        columns = tuple(c for c in TABLE_SPECS[table][0] if c not in local_columns(form, table))
        found[table] = "".join(f"{line}\n" for line in _encoded(table, columns, rows.get(table, []))).encode()
    if gone:
        columns = tuple(SIDE_SPECS["deleted_row"][0])
        found["deleted_row"] = "".join(f"{line}\n" for line in _encoded("deleted_row", columns, gone)).encode()
    return found


def in_every_format(test: Callable[[PeerHistoryTest, str], None]) -> Callable[[PeerHistoryTest], None]:
    @functools.wraps(test)
    def each(self: PeerHistoryTest) -> None:
        for form in DUMP_FORMATS:
            with self.subTest(form=form):
                self.again()
                test(self, form)

    del each.__wrapped__  # type: ignore[attr-defined] # its one argument is `self`
    return each


class PeerHistoryTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name)
        self.again()

    def again(self) -> None:
        """A new repository with a wiki in a folder of it."""
        self.repo = Path(tempfile.mkdtemp(dir=self.top))
        self.kb = self.repo / "docs" / "kb"
        (self.kb / "dumps").mkdir(parents=True)
        self.git("init", "-q", "-b", "main")

    def git(self, *args: str) -> str:
        who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "-c", "core.autocrlf=false")
        return subprocess.run(["git", *who, *args], cwd=self.repo, capture_output=True, text=True, check=True).stdout

    def commit(self, files: dict[str, bytes]) -> str:
        """These are all files of rows then. Gives what the walk calls this commit."""
        for path in sorted((self.kb / "dumps").rglob("*.sql")):
            path.unlink()
        for name, held in files.items():
            path = self.kb / "dumps" / f"{name}.sql"
            path.parent.mkdir(exist_ok=True)
            path.write_bytes(held)
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        return self.git("rev-parse", "HEAD")[:10]

    def told(self, *public: str) -> Told:
        found = look_through(self.kb, {ID.encode(): "shop"}, public)
        self.assertFalse(found.broken)
        return found

    @in_every_format
    def test_a_name_is_told_wherever_it_stood(self, form: str) -> None:
        for place, rows in NAMES.items():
            with self.subTest(place=place):
                self.again()
                self.commit(written({}, form))
                bad = self.commit(written(rows, form))
                self.commit(written({}, form))
                found = self.told()
                self.assertEqual((found.names, found.unread), ({"shop": bad}, {}))

    @in_every_format
    def test_a_name_that_a_deletion_kept_is_told(self, form: str) -> None:
        for place in KEPT_BY_A_DELETION:
            with self.subTest(place=place):
                self.again()
                bad = self.commit(written({}, form, deleted=NAMES[place]))
                self.commit(written({}, form))
                found = self.told()
                self.assertEqual((found.names, found.unread), ({"shop": bad}, {}))

    @in_every_format
    def test_the_key_of_a_purged_deletion_is_told(self, form: str) -> None:
        bad = self.commit(written({}, form, deleted={}, key=f"node:{THERE}"))
        self.commit(written({}, form))
        self.assertEqual(self.told().names, {"shop": bad})

    @in_every_format
    def test_words_that_only_look_like_a_name_are_not_told(self, form: str) -> None:
        rows = node(note="kb.toml and kb.shop, a repository of kb files") | source("kb.toml", "code", root="kb") | {
            "evidence": [row("evidence", row_key="node:rule.own", kind="code", source="kb.toml", excerpt="kb")]}
        self.commit(written(rows, form, deleted={table: rows[table] for table in ("node", "evidence")}))
        found = self.told()
        self.assertEqual((found.names, found.ids, found.addresses, found.unread), ({}, {}, {}, {}))

    @in_every_format
    def test_an_id_is_told_and_what_the_rows_said_of_its_owner(self, form: str) -> None:
        bad = self.commit(written(SHOP, form))
        self.commit(written({}, form))
        found = self.told()
        self.assertEqual((found.ids, found.claims), ({"shop": bad}, {"shop": {(ID, "private")}}))

    @in_every_format
    def test_an_address_not_known_to_be_public_is_told_with_the_commit_that_brought_it(self, form: str) -> None:
        for public in (False, None):
            with self.subTest(public=public):
                self.again()
                self.commit(written(code_at(OPEN, True), form))
                bad = self.commit(written(code_at(CLOSED, public), form))
                self.commit(written(code_at(CLOSED, public) | node("rule.more"), form))
                self.commit(written(code_at(OPEN, True), form))
                found = self.told(OPEN)
                self.assertEqual((found.addresses, found.unread), ({"app": bad}, {}))

    @in_every_format
    def test_an_address_that_was_public_or_is_known_as_public_now_is_not_told(self, form: str) -> None:
        self.commit(written(code_at(OPEN, True), form))
        self.commit(written(code_at(CLOSED, False), form))
        self.commit(written({}, form))
        self.assertEqual(self.told(CLOSED).addresses, {})

    @in_every_format
    def test_an_address_that_lost_its_mark_is_told_though_no_line_of_it_was_added(self, form: str) -> None:
        self.commit(written(code_at(OPEN, True), form))
        bad = self.commit(written(code_at(OPEN, None), form))
        self.assertEqual(self.told().addresses, {"app": bad})

    @in_every_format
    def test_a_source_that_a_deletion_kept_is_read_or_told_as_not_read(self, form: str) -> None:
        """No command deletes a source into a deletion, and before the newest format nothing reads one there."""
        bad = self.commit(written({}, form, deleted={"source": SHOP["source"] + code_at(CLOSED, False)["source"]}))
        self.commit(written({}, form))
        found = self.told()
        self.assertEqual(found.ids, {"shop": bad})
        if form == NOW:
            self.assertEqual((found.names, found.addresses, found.unread), ({"shop": bad}, {"app": bad}, {}))
            self.assertEqual(self.told(CLOSED).addresses, {})
        else:
            self.assertEqual(found.unread, {"deleted_row.sql": bad})

    def test_a_deletion_that_keeps_settings_or_attributes_as_one_text_is_read(self) -> None:
        """As this format was written at first; today each value has a line of its own."""
        for title, column, start, kept in (("closed", "settings_json", "setting:", code_at(CLOSED, False)), ("open", "settings_json", "setting:", code_at(OPEN, True)),
                                           ("a name", "attrs_json", "attr:", NAMES["a list in an attribute"])):
            with self.subTest(title):
                self.again()
                files = written({}, NOW, deleted=kept)
                lines = files["deleted_row_field"].decode().splitlines(keepends=True)
                apart = [line for line in lines if f"'{start}" in line]
                [[whole]] = [[one[column] for one in rows] for rows in kept.values()]
                of_this_row = apart[0].partition(f"'{start}")[0]
                files["deleted_row_field"] = "".join(
                    [line for line in lines if line not in apart] + [f"{of_this_row}'{column}', 'str', '{whole}', NULL, NULL);\n"]).encode()
                bad = self.commit(files)
                self.commit(written({}, NOW))
                found = self.told()
                self.assertEqual((found.addresses, found.names, found.unread),
                                 ({"app": bad} if title == "closed" else {}, {"shop": bad} if title == "a name" else {}, {}))

    @in_every_format
    def test_an_address_that_only_a_merge_brought_is_told(self, form: str) -> None:
        self.commit(written(code_at(OPEN, True), form))
        self.git("checkout", "-q", "-b", "side")
        self.commit(written(code_at(OPEN, True) | node("rule.side"), form))
        self.git("checkout", "-q", "main")
        self.commit(written(code_at(OPEN, True) | {"review": [row("review", row_key="node:rule.own")]}, form))
        self.git("merge", "-q", "--no-ff", "--no-commit", "side")
        bad = self.commit(written(code_at(CLOSED, False), form))
        self.assertEqual(len(self.git("rev-list", "--parents", "-1", "HEAD").split()), 3, "no merge")
        self.commit(written({}, form))
        self.assertEqual(self.told(OPEN).addresses, {"app": bad})

    def test_a_history_that_goes_on_in_the_newest_format_is_read_in_both(self) -> None:
        old, new = SHOP | node(note=THERE), code_at(CLOSED, False)
        for before in set(DUMP_FORMATS) - {NOW}:
            with self.subTest(before=before):
                self.again()
                named = self.commit(written(old, before))
                self.commit(written({}, before))
                kept = self.commit(written(new, NOW))
                self.commit(written({}, NOW))
                found = self.told()
                self.assertEqual((found.names, found.ids, found.addresses, found.unread), ({"shop": named}, {"shop": named}, {"app": kept}, {}))
                self.again()
                kept = self.commit(written(new, before))
                self.commit(written(new, NOW))  # only written anew
                named = self.commit(written(old, NOW))
                found = self.told()
                self.assertEqual((found.names, found.ids, found.addresses, found.unread), ({"shop": named}, {"shop": named}, {"app": kept}, {}))

    def test_a_large_table_in_parts_is_read(self) -> None:
        held = written(NAMES["the id of an item"] | SHOP, NOW)
        bad = self.commit({"node/0a": held["node"], "source/3": held["source"], "source_setting/3": held["source_setting"]})
        self.commit(written({}, NOW))
        found = self.told()
        self.assertEqual((found.names, found.claims, found.unread), ({"shop": bad}, {"shop": {(ID, "private")}}, {}))

    def test_what_cannot_be_read_is_told_and_the_rest_is_looked_through(self) -> None:
        good = written(NAMES["a review"], NOW)["review"]
        settings = b"".join(line for line in written(code_at(CLOSED, False), NOW)["source_setting"].splitlines(True) if b"'dict'" not in line)
        for name, held in {
            "node": b"<<<<<<< of kb\n",
            "edge": b'INSERT INTO "edge" ("src", "dst") VALUES (\'ext.kb.shop/a\'\n',
            "evidence": b'INSERT INTO "evidence" ("kind") VALUES (\'ext.kb_item\');\n',
            "table_of_a_later_version": b'INSERT INTO "table_of_a_later_version" ("says") VALUES (\'ext.kb.shop/a\');\n',
            "source": b"no kb here\n",
            "source_setting": settings,
            "deleted_row": b'INSERT INTO "deleted_row" ("row_key", "content") VALUES (\'node:kb\', \'{"rows": 7}\');\n',
            "deleted_row_field": b"".join(line for line in written({}, NOW, deleted=SHOP)["deleted_row_field"].splitlines(True) if b"'kind'" not in line),
            "chunk": b"kb \xff\n",
        }.items():
            with self.subTest(file=name):
                self.again()
                bad = self.commit({name: held, "review": good})
                self.commit({})
                found = self.told()
                self.assertEqual(found.unread, {f"{name}.sql": bad})
                self.assertEqual(found.names, {"shop": bad})

    def test_a_file_that_git_does_not_show_is_told(self) -> None:
        (self.repo / ".gitattributes").write_text("*.sql -diff\n", encoding="utf-8")
        bad = self.commit({"node": written(NAMES["an attribute"], "sqldump-5")["node"]})
        self.assertEqual(self.told().unread, {"node.sql": bad})

    @in_every_format
    def test_line_ends_of_windows_change_nothing(self, form: str) -> None:
        bad = self.commit({name: held.replace(b"\n", b"\r\n") for name, held in written(SHOP | node() | code_at(CLOSED, False), form).items()})
        found = self.told()
        self.assertEqual((found.addresses, found.unread), ({"app": bad}, {}))

    def test_no_answer_of_git_is_no_clean_history(self) -> None:
        self.commit(written(code_at(CLOSED, False), NOW))
        real = peer_history.run_git
        for command in ("log", "cat-file"):
            def broken(at: Path, args: list[str], *more: Any, _command: str = command, **also: Any) -> Any:
                done = real(at, args, *more, **also)
                return subprocess.CompletedProcess(args, 1, done.stdout[:-9], b"") if args[0] == _command else done

            with self.subTest(command=command), mock.patch.object(peer_history, "run_git", broken):
                self.assertTrue(look_through(self.kb, {}, ()).broken)


if __name__ == "__main__":
    unittest.main()
