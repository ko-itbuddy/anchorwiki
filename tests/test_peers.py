"""Who a KB says it is, and the user's own list of KBs."""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec, of_the_format_before, pack_that_takes, plant_rows, read_rows, write_rows
from gungye_wiki.adapters import peers as of_peers, state_lock
from gungye_wiki.adapters.store.first import RowsFirst
from gungye_wiki.adapters.fs import LocalFS
from gungye_wiki.adapters.own_source import _whole
from gungye_wiki.adapters.peers import list_file, read_identity, read_list
from gungye_wiki.application.removal_uc import delete_rows
from gungye_wiki.domain.common_words import only_common
from gungye_wiki.domain.model import TABLE_ORDER, Rows
from gungye_wiki.domain.peers import Identity
from scripts import add_source, check, delete, design_unit, ingest, init, link, peers, query, record, review
from scripts._wiring import load_kb_context
from tests.sourced import a_line

ROOT = Path(__file__).resolve().parents[1]
ID = "0123456789abcdef" * 2


def run(command, *args: str) -> tuple[int, str]:  # noqa: ANN001
    out = io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
        try:
            code = command.main(list(args))
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, out.getvalue()


class PeersCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        settings = mock.patch.dict(os.environ, {"GUNGYE_WIKI_CONFIG_DIR": str(self.tmp / "settings")})
        settings.start()
        self.addCleanup(settings.stop)
        for command in (init, peers):  # the person of these tests says yes; the question itself: test_public_push
            self.enterContext(mock.patch.object(command, "may_declare_public", return_value=True))

    def new_kb(self, folder: str, *args: str) -> Path:
        kb = self.tmp / folder
        code, out = run(init, "--pack", "packs/code-repo", "--kb", str(kb), *args)
        self.assertEqual(code, 0, out)
        return kb

    def ok(self, command, *args: str) -> str:  # noqa: ANN001
        code, out = run(command, *args)
        self.assertEqual(code, 0, out)
        return out

    def refused(self, command, *args: str) -> str:  # noqa: ANN001
        code, out = run(command, *args)
        self.assertNotEqual(code, 0, out)
        return out


class TestIdentity(PeersCase):
    def test_init_gives_an_id_and_guesses_nothing_else(self) -> None:
        one, two = read_identity(self.new_kb("one")), read_identity(self.new_kb("two"))
        self.assertRegex(one.id, r"\A[0-9a-f]{32}\Z")
        self.assertNotEqual(one.id, two.id)
        self.assertEqual((one.name, one.visibility), ("", ""))
        three = self.new_kb("three", "--name", "shop", "--visibility", "private")
        self.assertEqual(LocalFS(ROOT).read_kb_config(str(three)).identity, Identity(read_identity(three).id, "shop", "private"))

    def test_starting_over_keeps_the_identity(self) -> None:
        kb = self.new_kb("one", "--name", "shop", "--visibility", "private")
        before = read_identity(kb)
        self.new_kb("one", "--force")
        self.assertEqual(read_identity(kb), before)
        self.new_kb("one", "--force", "--name", "shop", "--visibility", "private")
        self.assertEqual(read_identity(kb), before)
        for more in (("--name", "shop-open"), ("--visibility", "public")):
            out = self.ok(init, "--pack", "packs/code-repo", "--kb", str(kb), "--force", *more)
            now = read_identity(kb)
            self.assertNotEqual(now.id, before.id)
            self.assertIn(f"with the new id {now.id}", out)
            before = now
        broken = (kb / "kb.toml").read_text(encoding="utf-8").replace(before.id, "short")
        (kb / "kb.toml").write_text(broken, encoding="utf-8")
        self.assertIn("nothing changed", self.refused(init, "--pack", "packs/code-repo", "--kb", str(kb), "--force"))
        self.assertEqual((kb / "kb.toml").read_text(encoding="utf-8"), broken)

    def test_a_mistake_states_nothing_and_is_named(self) -> None:
        kb = self.new_kb("one")
        plain = (kb / "kb.toml").read_text(encoding="utf-8").partition("[kb]")[0]
        for table, said in (
            (f'[kb]\nid = "{ID}"\nvisibility = "internal"\n', "visibility must be private or public"),
            (f'[kb]\nid = "{ID}"\nvisibility = true\n', "visibility must be"),
            (f'[kb]\nid = "{ID}"\nname = "Shop"\n', "name must be"),
            (f'[kb]\nid = "{ID}"\nname = "shop\\n"\n', "name must be"),
            ('[kb]\nid = "x"\n', "id must be"),
        ):
            with self.subTest(table=table):
                (kb / "kb.toml").write_text(plain + table, encoding="utf-8")
                cfg = LocalFS(ROOT).read_kb_config(str(kb))
                self.assertEqual(cfg.identity, Identity())
                self.assertIn(said, " ".join(cfg.identity_problems))
                self.assertIn(said, self.refused(peers, "name", "--kb", str(kb)))
        (kb / "kb.toml").write_text("kb = 1\n" + plain, encoding="utf-8")
        self.assertIn("not a table", " ".join(LocalFS(ROOT).read_kb_config(str(kb)).identity_problems))

    def test_unknown_words_are_refused_on_the_command_line(self) -> None:
        kb = self.new_kb("one")
        before = (kb / "kb.toml").read_bytes()
        self.refused(peers, "name", "--visibility", "internal", "--kb", str(kb))
        for name in ("Shop", "a b", "-a", "a-", "a.b", "", "a" * 41):
            self.assertIn("name must be", self.refused(peers, "name", f"--name={name}", "--kb", str(kb)))
            self.assertIn("name must be", self.refused(init, "--pack", "packs/code-repo", "--kb", str(self.tmp / "x"), f"--name={name}"))
        self.assertEqual((kb / "kb.toml").read_bytes(), before)
        self.assertFalse((self.tmp / "x").exists())

    def test_an_existing_kb_is_named_and_the_rest_of_its_file_stays(self) -> None:
        kb = self.new_kb("one")
        old = '# ours\npack = "packs/code-repo"  # why\n\n[fallback_ok]\napi = "no server"\n'
        (kb / "kb.toml").write_text(old, encoding="utf-8")
        self.assertEqual(LocalFS(ROOT).read_kb_config(str(kb)).identity, Identity())
        self.ok(peers, "name", "--name", "shop", "--kb", str(kb))
        named = read_identity(kb)
        self.assertTrue((kb / "kb.toml").read_text(encoding="utf-8").startswith(old))
        self.ok(peers, "name", "--visibility", "public", "--kb", str(kb))
        self.assertEqual(read_identity(kb), Identity(named.id, "shop", "public"))
        before = (kb / "kb.toml").read_bytes()
        self.ok(peers, "name", "--kb", str(kb))
        self.assertEqual((kb / "kb.toml").read_bytes(), before)

    def test_a_name_is_written_alone_and_over_nothing_newer(self) -> None:
        kb = self.new_kb("one")
        file, write, alone = kb / "kb.toml", of_peers.replace_file, []

        def seen(path: Path, text: str) -> None:
            alone.append(not state_lock._held()[kb / ".state" / "dumps.lock"].shared)
            write(path, text)

        with mock.patch.object(of_peers, "replace_file", seen):
            self.ok(peers, "name", "--name", "shop", "--kb", str(kb))
        self.assertEqual(alone, [True])  # so no pack comes or goes between the reading and the writing

        def edited(identity: Identity) -> str:
            file.write_text(f"team = true\n{file.read_text(encoding='utf-8')}", encoding="utf-8")
            return lines(identity)

        lines = of_peers.identity_lines
        with mock.patch.object(of_peers, "identity_lines", edited):  # an editor takes no lock
            self.assertIn("run this again", self.refused(peers, "name", "--name", "store", "--kb", str(kb)))
        self.assertEqual((tomllib.loads(file.read_text(encoding="utf-8"))["team"], read_identity(kb).name), (True, "shop"))

    def test_a_table_in_the_middle_keeps_its_own_lines(self) -> None:
        kb = self.new_kb("one")
        text = f'pack = "packs/code-repo"\n[kb] # who\n# note\nid = "{ID}"\nowner = "team"\n\n[fallback_ok]\napi = "x"\n'
        (kb / "kb.toml").write_text(text, encoding="utf-8")
        self.ok(peers, "name", "--name", "shop", "--kb", str(kb))
        new = (kb / "kb.toml").read_text(encoding="utf-8")
        self.assertIn("# note\n", new)
        self.assertEqual(tomllib.loads(new)["kb"], {"id": ID, "name": "shop", "owner": "team"})
        self.assertEqual(tomllib.loads(new)["fallback_ok"], {"api": "x"})
        inline = f'kb = {{ id = "{ID}" }}\npack = "packs/code-repo"\n'
        (kb / "kb.toml").write_text(inline, encoding="utf-8")
        self.assertIn("by hand", self.refused(peers, "name", "--name", "shop", "--kb", str(kb)))
        self.assertEqual((kb / "kb.toml").read_text(encoding="utf-8"), inline)

    def test_source_names_of_other_kbs_are_kept_free(self) -> None:
        kb = self.new_kb("one")
        (self.tmp / "docs").mkdir()
        self.assertIn("kept for other", self.refused(add_source, "kb.shop", str(self.tmp / "docs"), "--kind", "doc", "--kb", str(kb)))


class TestList(PeersCase):
    def test_add_list_remove(self) -> None:
        kb = self.new_kb("one", "--name", "shop")
        files = {p: p.read_bytes() for p in kb.rglob("*") if p.is_file()}
        self.assertIn("no KB is listed", self.ok(peers, "list"))
        self.assertFalse(list_file().exists())
        self.assertIn("treated as private", self.ok(peers, "add", str(kb)))
        entry = read_list()[0]
        self.assertEqual((entry.name, entry.path, entry.id, entry.trust), ("shop", str(kb), read_identity(kb).id, False))
        self.ok(peers, "add", str(kb), "--trust")
        self.ok(peers, "add", str(kb))
        self.assertTrue(read_list()[0].trust)
        self.assertIn("ok shop", self.ok(peers, "list"))
        self.assertEqual({p: p.read_bytes() for p in kb.rglob("*") if p.is_file()}, files)
        self.ok(peers, "remove", "shop")
        self.assertEqual(read_list(), ())
        self.assertIn("no KB is listed as shop", self.refused(peers, "remove", "shop"))

    def test_a_kb_without_a_name_or_with_a_taken_one_is_not_listed(self) -> None:
        self.assertIn("peers.py name", self.refused(peers, "add", str(self.new_kb("one"))))
        self.ok(peers, "add", str(self.new_kb("two", "--name", "shop")))
        self.assertIn("another KB is listed as shop", self.refused(peers, "add", str(self.new_kb("three", "--name", "shop"))))
        self.ok(peers, "name", "--name", "store", "--kb", str(self.tmp / "two"))
        self.assertIn("remove shop", self.refused(peers, "add", str(self.tmp / "two")))
        self.assertIn("calls itself store", self.refused(peers, "list"))

    def test_a_copy_does_not_inherit_trust(self) -> None:
        kb = self.new_kb("one", "--name", "shop")
        self.ok(peers, "add", str(kb), "--trust")
        other = self.new_kb("two")
        (other / "kb.toml").write_bytes((kb / "kb.toml").read_bytes())
        self.assertIn("trust=no", self.ok(peers, "add", str(other)))
        self.assertFalse(read_list()[0].trust)

    def test_an_entry_that_went_wrong_is_shown(self) -> None:
        kb = self.new_kb("one", "--name", "shop")
        self.ok(peers, "add", str(kb))
        text = (kb / "kb.toml").read_text(encoding="utf-8")
        (kb / "kb.toml").write_text(re.sub(r'id = "\w+"', f'id = "{ID}"', text), encoding="utf-8")
        self.assertIn("another KB lies in this folder", self.refused(peers, "list"))
        (kb / "kb.toml").unlink()
        self.assertIn("cannot be read", self.refused(peers, "list"))

    def test_a_list_that_cannot_be_used_is_not_an_empty_one(self) -> None:
        self.ok(peers, "add", str(self.new_kb("one", "--name", "shop")))
        good = list_file().read_text(encoding="utf-8")
        for bad in (
            "[shop",
            good.replace('id = "', 'id = "x'),
            good.replace("[shop]", '["Shop x"]'),
            good.replace("trust = false", 'trust = "no"'),
            f'[shop]\npath = "one"\nid = "{ID}"\n',
            "shop = 1\n",
        ):
            with self.subTest(bad=bad):
                list_file().write_text(bad, encoding="utf-8")
                self.assertIn("FAIL", self.refused(peers, "list"))
                self.refused(peers, "remove", "shop")
                self.assertEqual(list_file().read_text(encoding="utf-8"), bad)
        list_file().write_text(good, encoding="utf-8")
        if hasattr(os, "getuid"):
            self.assertEqual(list_file().stat().st_mode & 0o777, 0o600)
            for place in (list_file(), list_file().parent):
                mode = place.stat().st_mode & 0o777
                place.chmod(mode | 0o020)
                self.assertIn("written by others", self.refused(peers, "list"))
                place.chmod(mode)
        self.ok(peers, "list")


def a_node(node_id: str, **more: str) -> dict[str, str]:
    row = {"id": node_id, "type": "policy_rule", "label": "a rule", "summary": "", "attrs_json": "{}", "origin": "agent", "confidence": "heuristic", **more}
    if row["type"] == "policy_rule":  # a row is stored only with the fields its type requires
        row["attrs_json"] = json.dumps({"doc_id": "d", **json.loads(row["attrs_json"])}, ensure_ascii=False)
    return row


# the type and fields of a row that evidence of code can support
FUNCTION = {"type": "function", "attrs_json": '{"path":"app/refunds.py","symbol":"approve_refund_now"}'}


def a_module(path: str) -> dict[str, str]:
    return {"type": "module", "attrs_json": json.dumps({"path": path})}


def an_edge(src: str, dst: str) -> dict[str, str]:
    return {"src": src, "rel": "implements", "dst": dst, "origin": "agent", "confidence": "heuristic"}


class NamingCase(PeersCase):
    """`home` is the KB that is written to; `shop` is another one."""

    def peer_source(self, visibility: str, peer_id: str = ID, name: str = "kb.shop") -> dict:
        settings = json.dumps({"id": peer_id, "visibility": visibility})
        return {"name": name, "kind": "ext.kb", "location": "", "main_branch": None, "settings_json": settings}

    def link(self, visibility: str, peer_id: str = ID) -> Rows:
        """What a link to a rule of `shop` will look like."""
        rows = Rows.empty()
        rows.upsert("source", self.peer_source(visibility, peer_id))
        rows.upsert("node", a_node("rule.own"))
        item = json.dumps({"kb": "shop", "item": "rule.refund", "item_type": "policy_rule"})
        rows.upsert("node", a_node("ext.kb.shop/rule.refund", type="ext.item", attrs_json=item))
        rows.upsert("edge", {**an_edge("rule.own", "ext.kb.shop/rule.refund"), "rel": "ext.refers_to"})
        for key in ("node:ext.kb.shop/rule.refund", "edge:rule.own|ext.refers_to|ext.kb.shop/rule.refund"):
            rows.upsert("evidence", {"row_key": key, "seq": 1, "kind": "ext.kb_item", "source": "kb.shop", "locator_json": "{}", "anchor_json": "{}"})
        return rows

    def write(self, kb: Path, rows: Rows) -> tuple[Rows, str]:
        """What arrived of `rows` besides what `init` wrote, and what was refused."""
        ctx = load_kb_context(str(kb), sources="skip")
        stored = read_rows(ctx.codec, str(ctx.dump_dir))
        for table in TABLE_ORDER:
            for row in rows.table(table):
                stored.upsert(table, row)
        codec = ctx.codec.checked_by(RowsFirst(lambda: None, pack_that_takes(stored, ctx.pack)))  # what is refused is refused for what it names
        refused = write_rows(codec, str(ctx.dump_dir), stored)
        return read_rows(ctx.codec, str(ctx.dump_dir)), "\n".join(r.format() for r in refused)


class TestNamingAnotherKB(NamingCase):
    def test_a_private_kb_may_name_any(self) -> None:
        for visibility in ("private", "public", ""):
            kb = self.new_kb(f"home-{visibility}", "--visibility", "private")
            rows, refused = self.write(kb, self.link(visibility))
            self.assertEqual(refused, "")
            self.assertEqual(len(rows.table("evidence")), 2)

    def test_any_other_names_only_what_is_stated_to_be_public(self) -> None:
        for mine in (("--visibility", "public"), ()):
            for theirs in ("private", "", "Public", "internal"):
                with self.subTest(mine=mine, theirs=theirs):
                    kb = self.new_kb(f"home{len(mine)}-{theirs}", *mine)
                    rows, refused = self.write(kb, self.link(theirs))
                    self.assertIn("names the knowledge base shop", refused)
                    self.assertEqual([str(n["id"]) for n in rows.table("node")], ["rule.own"])
                    for table in ("source", "edge", "evidence"):
                        self.assertEqual(rows.table(table), [], table)
            kb = self.new_kb(f"open{len(mine)}", *mine)
            self.assertEqual(self.write(kb, self.link("public"))[1], "")

    def test_a_stand_in_without_a_statement_is_refused(self) -> None:
        rows = Rows.empty()
        rows.upsert("node", a_node("ext.kb.shop/x"))
        rows.upsert("node", a_node("rule.a", attrs_json='{"candidates":"[\\"ext.kb.shop/x\\"]"}'))
        rows.upsert("source", {**self.peer_source("public", name="other")})
        kept, refused = self.write(self.new_kb("home"), rows)
        self.assertEqual((kept.table("node"), kept.table("source")), ([], []), refused)

    def test_the_users_list_is_asked_too(self) -> None:
        shop = self.new_kb("shop", "--name", "shop", "--visibility", "public")
        real = read_identity(shop).id
        self.ok(peers, "add", str(shop))
        home = self.new_kb("home", "--visibility", "public")
        self.assertEqual(self.write(home, self.link("public", real))[1], "")
        self.assertIn("another id", self.write(self.new_kb("home2"), self.link("public"))[1])
        self.ok(peers, "name", "--visibility", "private", "--kb", str(shop))
        self.assertIn("does not state that it is public", self.write(self.new_kb("home3"), self.link("public", real))[1])
        (shop / "kb.toml").unlink()
        self.assertIn("cannot be read", self.write(self.new_kb("home4"), self.link("public", real))[1])
        list_file().write_text("[shop", encoding="utf-8")
        self.assertIn("cannot be used", self.write(self.new_kb("home5"), self.link("public", real))[1])

    def test_words_that_only_look_like_it_are_no_names(self) -> None:
        rows = Rows.empty()
        rows.upsert("source", {**self.peer_source("private", name="app"), "kind": "code"})
        rows.upsert("node", a_node("rule.a", label="kb.toml and kb.shop", summary="see kb.toml"))
        rows.upsert("node", a_node("ext.kbx/y"))
        rows.upsert("term", {"term": "x", "concept": "refund", "origin": "agent", "evidence": "kb.toml:3", "confidence": "heuristic"})
        self.assertEqual(self.write(self.new_kb("home"), rows)[1], "")

    def test_rows_that_came_by_another_way_are_not_shown(self) -> None:
        """A merge or an editor does not pass the guard. The view reads as if they were not there."""
        kb = self.new_kb("home", "--visibility", "private")
        linked = Rows.empty()
        code = {"type": "function", "label": "refund", "attrs_json": '{"language":"python","path":"a.py","symbol":"refund"}'}
        linked.upsert("node", a_node("ext.kb.shop/refund", **code))
        linked.upsert("node", a_node("fn.own/a.py::refund", **code))
        linked.upsert("edge", {**an_edge("fn.own/a.py::refund", "ext.kb.shop/refund"), "rel": "calls"})
        self.assertEqual(self.write(kb, linked)[1], "")
        self.assertIn("ext.kb.shop/refund", self.ok(query, "refund", "--include-stale", "--kb", str(kb)))
        private = load_kb_context(str(kb), sources="skip")
        rows = read_rows(private.codec, str(private.dump_dir))
        self.assertEqual(len(private.peers.readable(rows).table("node")), 2)
        self.ok(peers, "name", "--visibility", "public", "--kb", str(kb))
        public = load_kb_context(str(kb), sources="skip")
        self.assertNotEqual(private.peers.state(), public.peers.state())
        left = public.peers.readable(rows)
        self.assertEqual([n["id"] for n in left.table("node")], ["fn.own/a.py::refund"])
        self.assertEqual(left.table("edge"), [])
        self.assertEqual(len(left.table("term")), len(rows.table("term")))
        self.assertNotIn("ext.kb.", self.ok(query, "refund", "--include-stale", "--kb", str(kb)))
        # They stay in the file until someone takes them out, and nothing new joins them.
        kept, refused = self.write(kb, Rows.empty())
        self.assertEqual((len(kept.table("node")), refused), (2, ""))


PRIVATE_COMMIT = "0123456789" * 4


class TestTellingOfAPrivateKB(NamingCase):
    def setUp(self) -> None:
        super().setUp()
        self.shop = self.new_kb("shop", "--name", "shop", "--visibility", "private")
        rows = Rows.empty()
        rows.upsert("source", {"name": "store-api", "kind": "code", "location": "../api", "main_branch": "main", "settings_json": "{}"})
        rows.upsert("node", a_node("fn.store-api/app/refunds.py::approve_refund_now", label="approve_refund_now", origin="extract"))
        rows.upsert("node", a_node("rule.x", label="환불 승인은 팀장이 한다", **a_module("app/refunds.py")))
        rows.upsert("node", a_node("order", label="Order", **a_module("main.py")))
        rows.upsert("evidence", {
            "row_key": "node:rule.x", "seq": 1, "kind": "code", "source": "store-api",
            "locator_json": '{"line":3,"line_end":3,"path":"app/refunds.py","symbol":"approve_refund_now"}',
            "anchor_json": json.dumps({"commit": PRIVATE_COMMIT, "sha256": "0" * 64}),
        })
        rows.upsert("evidence", {
            "row_key": "node:order", "seq": 1, "kind": "code", "source": "store-api",
            "locator_json": '{"line":1,"line_end":1,"path":"main.py"}', "anchor_json": "{}",
        })
        self.assertEqual(self.write(self.shop, rows)[1], "")
        self.ok(peers, "add", str(self.shop))
        self.before = {p: p.read_bytes() for p in self.shop.rglob("*") if p.is_file()}

    def tearDown(self) -> None:
        now = {p: p.read_bytes() for p in self.shop.rglob("*") if p.is_file()}
        self.assertEqual(now, self.before, "the other KB is only read")

    def one(self, table: str = "node", **row: object) -> Rows:
        rows = Rows.empty()
        rows.upsert(table, a_node("rule.a", **row) if table == "node" else row)
        return rows

    def test_what_identifies_something_there_is_refused(self) -> None:
        shop_id = read_identity(self.shop).id
        for mine in ("public", ""):
            home = self.new_kb(f"home{mine}", *(("--visibility", mine) if mine else ()))
            for text in (
                f"copied from {shop_id}",
                "see fn.store-api/app/refunds.py::approve_refund_now",
                "as in app/refunds.py",
                "as in App\\Refunds.py:3",
                f"main.py:1@{PRIVATE_COMMIT[:7]}",
                f"at {PRIVATE_COMMIT}",
                "calls approve_refund_now()",
                "there `환불  승인은\n팀장이 한다`고 적혀 있다",
                "rule.x",
            ):
                with self.subTest(mine=mine, text=text):
                    for rows in (
                        self.one(summary=text),
                        self.one(attrs_json=json.dumps({"note": text})),
                        self.one("review", row_key="node:rule.b", round=1, verdict="pass", row_sha256="0" * 64, reason=text,
                                 reviewer_checklist_version="1", reviewed_at=""),
                    ):
                        kept, refused = self.write(home, rows)
                        self.assertIn("of the knowledge base shop", refused)
                        self.assertEqual((kept.table("node"), kept.table("review")), ([], []))

    def test_common_words_and_parts_of_words_are_not(self) -> None:
        home = self.new_kb("home")
        for text in ("order", "Order", "main.py:1", "main.py:1@89abcde", "refunds.py", "xapp/refunds.pyx", "approve_refund_nowhere",
                     "팀장이 한다", "store-api", "shop"):
            with self.subTest(text=text):
                self.assertEqual(self.write(home, self.one(summary=text))[1], "")

    def test_a_private_kb_may_hold_it(self) -> None:
        home = self.new_kb("home", "--visibility", "private")
        self.assertEqual(self.write(home, self.one(summary="app/refunds.py"))[1], "")

    def test_a_public_one_on_the_list_is_not_compared(self) -> None:
        text = (self.shop / "kb.toml").read_text(encoding="utf-8")
        (self.shop / "kb.toml").write_text(text.replace('"private"', '"public"'), encoding="utf-8")
        self.before[self.shop / "kb.toml"] = (self.shop / "kb.toml").read_bytes()
        self.assertEqual(self.write(self.new_kb("home"), self.one(summary="app/refunds.py"))[1], "")

    def test_two_kbs_that_read_the_same_repository(self) -> None:
        """What this KB has from its own sources it may say."""
        own = Rows.empty()
        own.upsert("source", {"name": "api", "kind": "code", "location": "../api", "main_branch": "main", "settings_json": "{}"})
        own.upsert("node", a_node(
            "fn.api/app/refunds.py::approve_refund_now", label="approve_refund_now", origin="extract", confidence="tool-checked", **FUNCTION))
        own.upsert("evidence", {
            "row_key": "node:fn.api/app/refunds.py::approve_refund_now", "seq": 1, "kind": "code", "source": "api",
            "locator_json": '{"line":3,"line_end":3,"path":"app/refunds.py"}', "anchor_json": json.dumps({"commit": PRIVATE_COMMIT}),
        })
        own.upsert("chunk", {
            "chunk_id": "c1", "source": "api", "locator_json": "{}", "anchor_json": "{}", "parent_id": None, "text": "환불 승인은 팀장이 한다.",
        })
        home = self.new_kb("home")
        of_the_format_before(home)  # the original is not here, so the text has to stand in the files
        self.assertEqual(self.write(home, own)[1], "")
        text = f"app/refunds.py:3@{PRIVATE_COMMIT[:9]} approve_refund_now: 환불 승인은 팀장이 한다"
        self.assertEqual(self.write(home, self.one(summary=text))[1], "")
        self.assertIn("rule.x", self.write(home, self.one(label="rule.x"))[1])

    def test_a_row_that_slipped_in_does_not_let_a_second_one_pass(self) -> None:
        home = self.new_kb("home", "--visibility", "private")
        self.assertEqual(self.write(home, self.one(summary="app/refunds.py"))[1], "")
        self.ok(peers, "name", "--visibility", "public", "--kb", str(home))
        second = Rows.empty()
        second.upsert("node", a_node("rule.b", summary="app/refunds.py"))
        kept, refused = self.write(home, second)
        self.assertIn("rule.b", refused)
        self.assertEqual([n["id"] for n in kept.table("node")], ["rule.a"])

    def test_through_the_command_and_whatever_origin_is_given(self) -> None:
        home = self.new_kb("home")
        concept = json.dumps({"key": "k", "phrase": "approve_refund_now", "confidence": "heuristic"})
        out = self.refused(record, "concept", "--json", concept, "--kb", str(home))
        self.assertIn("approve_refund_now", out)
        self.ok(record, "concept", "--json", concept.replace("_now", "_late"), "--kb", str(home))
        for origin in ("agent", "extract"):
            term = json.dumps({"term": "app/refunds.py", "concept": "k", "origin": origin, "evidence": "", "confidence": "heuristic"})
            self.assertIn("of the knowledge base shop", self.refused(record, "term", "--json", term, "--kb", str(home)))
        (self.tmp / "app").mkdir()
        (self.tmp / "app" / "refunds.py").mkdir()
        self.assertIn("shop", self.refused(add_source, "x", str(self.tmp / "app/refunds.py"), "--kind", "code", "--kb", str(home)))

    def test_what_cannot_be_read_is_not_taken_for_harmless(self) -> None:
        home = self.new_kb("home")
        tool = self.one(origin="extract", summary="app/refunds.py")
        dumps = self.shop / "dumps"
        dumps.rename(self.shop / "away")
        try:
            refused = self.write(home, self.one())[1]
            self.assertIn("peers.py remove shop", refused)
            self.assertIn(str(self.shop), refused)
            self.assertEqual(self.write(home, tool)[1], "", "tools write on")
            private = self.new_kb("private", "--visibility", "private")
            self.assertEqual(self.write(private, self.one())[1], "")
        finally:
            (self.shop / "away").rename(dumps)
        self.ok(peers, "remove", "shop")
        self.assertEqual(self.write(home, self.one(summary="app/refunds.py"))[1], "")
        list_file().write_text("[shop", encoding="utf-8")
        self.assertIn("cannot be compared", self.write(home, self.one(summary="other"))[1])

    def test_a_write_that_waits_there_is_read_and_left_alone(self) -> None:
        after, journal = self.tmp / "after" / "dumps", self.shop / ".state" / "dumps-journal"
        shutil.copytree(self.shop, after.parent, ignore=tests.AS_IN_GIT)
        rows = read_rows(WikiCodec(), str(after))
        rows.upsert("node", a_node("rule.new/one"))
        plant_rows(str(after), rows)
        there = {p.name: p.read_bytes() for p in (self.shop / "dumps").glob("*.sql")}
        written = {p.name: p.read_bytes() for p in sorted(after.glob("*.sql")) if p.read_bytes() != there.get(p.name)}
        self.assertIn("node.sql", written)
        journal.mkdir(parents=True)
        for name, data in written.items():
            (journal / name).write_bytes(data)
        (journal / "COMMIT").write_text("\n".join(written), encoding="utf-8")
        self.before = {p: p.read_bytes() for p in self.shop.rglob("*") if p.is_file()}
        home = self.new_kb("home")
        for text in ("rule.new/one", "app/refunds.py"):
            with self.subTest(text):
                self.assertIn("of the knowledge base shop", self.write(home, self.one(summary=text))[1])

    def test_a_copy_is_the_same_kb_unless_the_listed_one_is_private(self) -> None:
        stated = (self.shop / "kb.toml").read_text(encoding="utf-8")
        for mine, refused in (("private", False), ("public", True), ("", True)):
            home = self.new_kb(f"fork-{mine}")
            (home / "kb.toml").write_text(stated.replace('visibility = "private"', f'visibility = "{mine}"' if mine else ""), encoding="utf-8")
            self.assertEqual("of the knowledge base shop" in self.write(home, self.one(summary="app/refunds.py"))[1], refused, mine)
        (self.shop / "kb.toml").write_text(stated.replace('visibility = "private"', ""), encoding="utf-8")
        self.before[self.shop / "kb.toml"] = (self.shop / "kb.toml").read_bytes()
        self.assertEqual(self.write(self.tmp / "fork-", self.one(summary="app/refunds.py"))[1], "", "neither says anything")

    def given(self, **more: object) -> tuple[Path, dict]:
        """A KB with a source of its own, and evidence from it as `record.py` takes it."""
        api = self.tmp / "own"
        if not api.exists():
            (api / "lib").mkdir(parents=True)
            (api / "lib" / "quartz.py").write_text("def own_helper():\n    return 1\n", encoding="utf-8")
            for args in (("init", "-q", "-b", "main"), ("add", "-A"),
                         ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", "commit", "-qm", "x")):
                subprocess.run(["git", *args], cwd=api, check=True, capture_output=True)
        home = self.tmp / "home"
        if not home.exists():
            self.new_kb("home", "--visibility", "public")
            self.ok(add_source, "own", str(api), "--kind", "code", "--kb", str(home))
        head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=api, check=True, capture_output=True, text=True).stdout.strip()
        text = "def own_helper():"
        place = {"path": "lib/quartz.py", "line": 1, "line_end": 1}
        anchor = {"commit": head, "sha256": hashlib.sha256(text.encode()).hexdigest()}
        for key, value in more.items():
            (anchor if key.startswith("anchor_") else place)[key.removeprefix("anchor_")] = value
        return home, {"kind": "code", "source": "own", "locator_json": json.dumps(place), "anchor_json": json.dumps(anchor)}

    def record(self, home: Path, key: str, phrase: str, evidence: dict) -> tuple[int, str]:
        row = json.dumps({"key": key, "phrase": phrase, "confidence": "heuristic"})
        return run(record, "concept", "--json", row, "--evidence", json.dumps(evidence), "--kb", str(home))

    def test_every_field_of_evidence_given_by_hand_is_compared(self) -> None:
        home, plain = self.given()
        self.assertEqual(self.record(home, "k", "one", plain)[0], 0)
        dumps = lambda: {p.name: p.read_bytes() for p in (home / "dumps").glob("*.sql")}  # noqa: E731
        stored = dumps()
        for number, more in enumerate((
            {"note": "see app/refunds.py"}, {"symbol": "approve_refund_now"}, {"url": "app/refunds.py"}, {"snapshot": "app/refunds.py"},
            {"anchor_seen": f"at {PRIVATE_COMMIT}"}, {"anchor_note": ["approve_refund_now"]}, {"note": {"approve_refund_now": 1}},
        )):
            with self.subTest(more=more):
                for key, phrase in ((f"new{number}", "two"), (f"new{number}", "as in app/refunds.py")):
                    code, out = self.record(home, key, phrase, self.given(**more)[1])
                    self.assertEqual(code, 1)
                    self.assertIn("of the knowledge base shop", out)
                # The same lines cited again: refused, or the stored evidence stays and what was added is dropped.
                code, out = self.record(home, "k", "one", self.given(**more)[1])
                if code:
                    self.assertEqual(code, 1)
                    self.assertIn("of the knowledge base shop", out)
                else:
                    for private in ("refunds.py", "approve_refund_now", PRIVATE_COMMIT):
                        self.assertNotIn(private, out)
                self.assertEqual(dumps(), stored)

    def test_evidence_that_slipped_in_is_found_and_makes_nothing_known(self) -> None:
        for more in ({"path": "app/refunds.py"}, {"url": "app/refunds.py"}, {"note": "app/refunds.py"}, {"anchor_commit": PRIVATE_COMMIT}):
            with self.subTest(more=more):
                home, evidence = self.given(**more)
                ctx = load_kb_context(str(home), sources="skip")
                rows = read_rows(ctx.codec, str(ctx.dump_dir))
                rows.upsert("concept", {"key": "k", "phrase": "one", "confidence": "heuristic"})
                rows.upsert("evidence", {**evidence, "row_key": "concept:k", "seq": 1})
                WikiCodec().write(str(ctx.dump_dir), rows)
                line = next(line for line in run(check, "--kb", str(home))[1].splitlines() if "C18_other_kbs" in line)
                self.assertIn("evidence:concept:k|1 tells", line)
                told = f"as in app/refunds.py at {PRIVATE_COMMIT[:8]}"
                self.assertIn("of the knowledge base shop", self.write(home, self.one(summary=told))[1])

    def test_a_file_and_a_commit_of_its_own_source_are_no_news(self) -> None:
        """Without a row of a tool that names them: the source itself is asked."""
        home, evidence = self.given()
        head = json.loads(evidence["anchor_json"])["commit"]
        rows = Rows.empty()
        rows.upsert("evidence", {**evidence, "row_key": "node:order", "seq": 2, "source": "store-api"})
        ctx = load_kb_context(str(self.shop), sources="skip")
        stored = read_rows(ctx.codec, str(ctx.dump_dir))
        stored.upsert("evidence", rows.table("evidence")[0])
        write_rows(ctx.codec, str(ctx.dump_dir), stored)
        self.before = {p: p.read_bytes() for p in self.shop.rglob("*") if p.is_file()}
        other = self.new_kb("other")
        self.assertIn("lib/quartz.py", self.write(other, self.one(summary=f"lib/quartz.py@{head[:9]}"))[1])
        self.assertIn(head[:9], self.write(other, self.one(summary=f"at {head[:9]}"))[1])
        self.assertEqual(self.write(home, self.one(summary=f"lib/quartz.py@{head[:9]}"))[1], "")
        self.assertEqual(self.record(home, "k", "one", evidence)[0], 0)

    def test_names_in_other_dress_are_found(self) -> None:
        home = self.new_kb("home")
        for text in ("__approve_refund_now__", "_approve_refund_now_", "**approve_refund_now**", "approve_\u200brefund_now", "\ufeffapprove_refund_now",
                     "approve_refund_now으로부터는", "approve_refund_now에서부터라도", "_approve_refund_now_에서", "app/refunds.py으로부터였다"):
            with self.subTest(text=text):
                self.assertIn("of the knowledge base shop", self.write(home, self.one(summary=text))[1])

    def test_the_address_of_its_repository_is_found_and_ones_own_is_not(self) -> None:
        def clone(folder: str, address: str) -> Path:
            place = self.tmp / folder
            place.mkdir()
            for args in (("init", "-q"), ("remote", "add", "origin", address)):
                subprocess.run(["git", *args], cwd=place, check=True, capture_output=True)
            return place

        clone("api", "git@git.example.com:quartz/refund-desk.git")  # where the source of the shop lies
        home = self.new_kb("home")
        written = ("https://git.example.com/quartz/refund-desk", "git@git.example.com:quartz/refund-desk.git", "clone Quartz/refund-desk first")
        for text in written:
            self.assertIn("of the knowledge base shop", self.write(home, self.one(summary=text))[1], text)
        self.assertEqual(self.write(home, self.one(summary="the refund-desk of quartz"))[1], "")
        self.ok(add_source, "mine", str(clone("mine", "https://git.example.com/quartz/refund-desk")), "--kind", "code", "--kb", str(home))
        for text in written:
            self.assertEqual(self.write(home, self.one(summary=text))[1], "", text)

    def test_a_row_that_only_says_it_is_from_a_tool_makes_nothing_known(self) -> None:
        """Written on a machine without the list, then merged here."""
        home = self.new_kb("home", "--visibility", "public")
        rows = Rows.empty()
        rows.upsert("node", a_node("fn.store-api/x::plain", label="approve_refund_now", origin="extract"))
        codec = WikiCodec()
        merged = codec.read(str(home / "dumps"))
        merged.upsert("node", rows.table("node")[0])
        self.assertFalse(codec.write(str(home / "dumps"), merged))  # no guard there
        line = next(line for line in run(check, "--kb", str(home))[1].splitlines() if "C18_other_kbs" in line)
        self.assertIn("x::plain tells 'approve_refund_now' of the knowledge base shop", line)
        self.assertIn("of the knowledge base shop", self.write(home, self.one(summary="see approve_refund_now"))[1])

    def test_what_a_tool_wrote_without_a_check_is_looked_up_in_the_file_it_names(self) -> None:
        home = self.new_kb("home", "--visibility", "public")
        code = self.tmp / "api"
        (code / "app").mkdir(parents=True)
        (code / "app" / "refunds.py").write_text("def approve_refund_now(order):\n    return order\n", encoding="utf-8")
        node_id = "fn.store-api/app/refunds.py::approve_refund_now"
        rows = Rows.empty()
        rows.upsert("source", {"name": "store-api", "kind": "code", "location": "../api", "main_branch": "main", "settings_json": "{}"})
        rows.upsert("node", a_node(node_id, label="approve_refund_now", origin="extract", **FUNCTION))
        rows.upsert("evidence", {
            "row_key": f"node:{node_id}", "seq": 1, "kind": "code", "source": "store-api",
            "locator_json": '{"line":1,"line_end":1,"path":"app/refunds.py","symbol":"approve_refund_now"}', "anchor_json": "{}",
        })
        self.assertEqual(self.write(home, rows)[1], "")
        c18 = lambda: next(x for x in run(check, "--kb", str(home))[1].splitlines() if "C18_other_kbs" in x)  # noqa: E731
        self.assertTrue(c18().startswith("ok"), c18())
        self.assertIn("2 that give a tool as origin without its check", c18())
        self.assertEqual(self.write(home, self.one(summary=f"see {node_id}"))[1], "")
        (code / "app" / "refunds.py").write_text("def other(order):\n    return order\n", encoding="utf-8")
        self.assertIn("approve_refund_now' of the knowledge base shop", c18())

    def test_a_part_of_a_longer_word_in_the_own_file_is_no_proof(self) -> None:
        for name, text, stands in (
            ("rate", "generate(x)", False), ("rate", "a rate of", True), ("net_value", "net_value_added = 1", False),
            ("net_value", "x.net_value = 1", True), ("net_value", "my_net_value", False), ("net_value", "the net value is", True),
            ("refund-desk", "refund-desk-old", False), ("load", "load_all()", False), ("환불", "환불창구", False), ("__init", "def __init(", True),
        ):
            with self.subTest(name, text=text):
                self.assertEqual(bool(_whole(name).search(text)), stands)

    def test_names_that_every_program_has_identify_nothing(self) -> None:
        shared = ("src/main/java/UserController.java", "lib/middleware/http.py", "docs/config.yml")
        names = ("parseJsonRequest", "ApiExceptionHandler", "test_get_user_repository", "handleSubmit")
        own = ("getCustomerById", "net_asset_value", "src/fraud/chargeback.py", "compute_chargeback_risk_score", "UserTurbineController")
        rows = Rows.empty()
        for number, name in enumerate((*names, *own)):
            rows.upsert("node", a_node(f"fn.store-api/x::{number}", label=name))
        for number, path in enumerate(shared):
            rows.upsert("evidence", {"row_key": "node:order", "seq": number + 5, "kind": "code", "source": "store-api",
                                     "locator_json": json.dumps({"path": path, "line": 1}), "anchor_json": "{}"})
        self.assertEqual(self.write(self.shop, rows)[1], "")
        self.before = {p: p.read_bytes() for p in self.shop.rglob("*") if p.is_file()}
        home = self.new_kb("home")
        for text in (*names, *shared):
            self.assertEqual(self.write(home, self.one(summary=f"see {text}"))[1], "", text)
        for text in own:
            self.assertIn("of the knowledge base shop", self.write(home, self.one(summary=f"see {text}"))[1], text)

    def test_a_unit_written_by_hand_is_compared_when_it_is_saved(self) -> None:
        home = self.new_kb("home", "--visibility", "public")
        (home / "units").mkdir()
        self.ok(add_source, "units", str(home / "units"), "--kind", "doc", "--kb", str(home))
        save = ("save", "--kb", str(home), "--source", "units", "--unit-id")
        for more in (("--title", "x", "--text", "see app/refunds.py"), ("--title", "approve_refund_now", "--text", "x"),
                     ("--title", "x", "--text", "x", "--keywords", "approve_refund_now")):
            out = self.refused(design_unit, *save, "u1", *more)
            self.assertIn("of the knowledge base shop", out)
        self.assertEqual(list((home / "units").iterdir()), [])
        self.ok(design_unit, *save, "u1", "--title", "x", "--text", "see docs/architecture.md")
        bundle = self.tmp / "bundle" / "u2"
        bundle.mkdir(parents=True)
        (bundle / "doc.md").write_text("see app/refunds.py", encoding="utf-8")
        out = self.refused(design_unit, "import-dir", str(bundle.parent), "--kb", str(home), "--source", "units")
        self.assertIn("of the knowledge base shop", out)


class TestLinkedByAPrivateKB(NamingCase):
    """A link stores the name of the item it names; that name comes from the KB of the item."""

    def setUp(self) -> None:
        super().setUp()
        self.shop = self.new_kb("shop", "--name", "shop", "--visibility", "private")
        self.bakery = self.new_kb("bakery", "--name", "bakery")
        for kb, row in ((self.bakery, a_node("rule.refunds", label="refund policy of the bakery")),
                        (self.shop, a_node("rule.counter", label="refunds at the shop counter"))):
            rows = Rows.empty()
            rows.upsert("node", row)
            self.assertEqual(self.write(kb, rows)[1], "")
            self.ok(peers, "add", str(kb))
        self.ok(link, "add", "rule.counter", "bakery", "rule.refunds", "--kb", str(self.shop))

    def change(self, summary: str, node_id: str = "rule.refunds") -> tuple[int, str]:
        row = a_node(node_id, label="refund policy of the bakery", summary=summary)
        return run(record, "node", "--json", json.dumps(row), *a_line(self.bakery), "--kb", str(self.bakery))

    def test_its_own_item_can_still_be_changed_and_checked(self) -> None:
        code, out = self.change("money back within a week")
        self.assertEqual(code, 0, out)
        out = run(check, "--kb", str(self.bakery))[1]  # the other rules want a build
        self.assertIn("ok C18_other_kbs", out)

    def test_what_the_private_one_named_itself_is_still_refused(self) -> None:
        code, out = self.change("as with refunds at the shop counter")
        self.assertEqual(code, 1, out)
        self.assertIn("'refunds at the shop counter' of the knowledge base shop", out)


class TestCommonWords(unittest.TestCase):
    def test_one_word_of_its_own_makes_a_name(self) -> None:
        for name in ("parseJsonRequest", "src/utils/http.py", "HTTPServerError2", "UserRepositories", "x", "42", "test_create_users"):
            self.assertTrue(only_common(name), name)
        for name in ("compute_chargeback_risk_score", "CustomsManifestParser", "calculate_demurrage_fee", "src/fraud/rules.py", "환불_api", "parsejsonrequest",
                     "net_asset_value", "OpenPositionLimit", "ReturnToSender", "costCenterOwner", "time_to_fill_rate"):
            self.assertFalse(only_common(name), name)


class TestOlderKB(NamingCase):
    def test_an_ordinary_source_with_such_a_name_stays_what_it_was(self) -> None:
        """An older KB may hold a source whose name begins with `kb.`. Without a list and without `[kb]`."""
        kb = self.new_kb("old")
        toml = kb / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8").split("[kb]")[0], encoding="utf-8")
        docs = self.tmp / "docs"
        docs.mkdir()
        (docs / "a.md").write_text("# Refund\n\nWithin seven days.\n", encoding="utf-8")
        rows = Rows.empty()
        rows.upsert("source", {"name": "kb.docs", "kind": "doc", "location": "../docs", "main_branch": None, "settings_json": "{}"})
        rows.upsert("node", a_node("ext.kb.tools", type="ext.item", attrs_json='{"item":"tools","item_type":"policy_rule","kb":"kb"}'))
        rows.upsert("node", a_node("rule.a"))
        rows.upsert("evidence", {"row_key": "node:rule.a", "seq": 1, "kind": "doc", "source": "kb.docs",
                                 "locator_json": '{"doc_id":"a.md","section":"Refund","paragraph":1}', "anchor_json": "{}"})
        kept, refused = self.write(kb, rows)
        self.assertEqual((refused, len(kept.table("evidence"))), ("", 1))
        self.ok(ingest, "--kb", str(kb))
        ctx = load_kb_context(str(kb), sources="skip")
        rows = read_rows(ctx.codec, str(ctx.dump_dir))
        self.assertTrue(rows.table("chunk"))
        left = ctx.peers.readable(rows)
        for table in TABLE_ORDER:
            self.assertEqual(left.table(table), rows.table(table), table)
        self.assertIn("ok C18_other_kbs", run(check, "--kb", str(kb))[1])
        self.refused(add_source, "kb.more", str(docs), "--kind", "doc", "--kb", str(kb))


class TestCheck(NamingCase):
    """C18 looks at every row and at the history: a merge or an editor passes no guard."""

    def setUp(self) -> None:
        super().setUp()
        self.home = self.new_kb("repo/home", "--visibility", "private")
        self.git("init", "-q", "-b", "main")
        self.save()

    def git(self, *args: str) -> str:
        who = ("-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false")
        done = subprocess.run(["git", *who, *args], cwd=self.tmp / "repo", capture_output=True, text=True, check=True)
        return done.stdout

    def save(self) -> str:
        self.git("add", "-A")
        self.git("commit", "-q", "--allow-empty", "-m", "x")
        return self.git("rev-parse", "HEAD").strip()

    def state(self, visibility: str) -> None:
        self.ok(peers, "name", "--visibility", visibility, "--kb", str(self.home))

    def c18(self) -> tuple[bool, str]:
        out = run(check, "--kb", str(self.home))[1]
        line = next(line for line in out.splitlines() if "C18_other_kbs" in line)
        return line.startswith("ok"), line

    def stored(self, kb: Path) -> Rows:
        return read_rows(load_kb_context(str(kb), sources="skip").codec, str(kb / "dumps"))

    def replace_rows(self, rows: Rows) -> None:
        """As an editor or a merge does it: no guard."""
        plant_rows(str(self.home / "dumps"), rows)

    def listed_shop(self, visibility: str = "private") -> str:
        shop = self.new_kb("shop", "--name", "shop", "--visibility", visibility)
        self.assertEqual(self.write(shop, self.rule("rule.one", "approve the refund by hand"))[1], "")
        self.ok(peers, "add", str(shop))
        return read_identity(shop).id

    def rule(self, node_id: str, label: str) -> Rows:
        rows = Rows.empty()
        rows.upsert("node", a_node(node_id, label=label))
        return rows

    def test_without_a_list_it_says_that_no_text_was_compared(self) -> None:
        self.state("public")
        fine, line = self.c18()
        self.assertTrue(fine, line)
        self.assertIn("text NOT compared", line)
        self.assertIn("git history looked through", line)

    def test_a_private_kb_passes_with_everything(self) -> None:
        self.listed_shop()
        self.replace_rows(self.link("private"))
        self.save()
        self.assertTrue(self.c18()[0])

    def test_a_mistake_in_the_table_fails(self) -> None:
        text = (self.home / "kb.toml").read_text(encoding="utf-8")
        (self.home / "kb.toml").write_text(text.replace('"private"', '"internal"'), encoding="utf-8")
        fine, line = self.c18()
        self.assertFalse(fine)
        self.assertIn("visibility must be", line)

    def test_a_name_in_the_rows_fails_without_a_list_and_a_public_one_passes(self) -> None:
        self.state("public")
        self.replace_rows(self.link("private"))
        fine, line = self.c18()
        self.assertFalse(fine)
        self.assertIn("names the knowledge base shop", line)
        self.replace_rows(self.link("public"))
        self.save()
        self.assertTrue(self.c18()[0], self.c18()[1])

    def test_a_row_with_evidence_that_is_not_shown_waits_until_that_is_repaired(self) -> None:
        """A verdict counts for all the evidence of a row, so nobody gives one who was shown a part of it."""
        rows = self.link("private")
        rows.upsert("node", a_node("rule.mine", label="a rule of this one"))
        for seq, source, kind in ((1, "docs", "doc"), (2, "kb.shop", "ext.kb_item")):
            if rows.get("source", (source,)) is None:
                rows.upsert("source", {"name": source, "kind": "doc", "location": "../docs", "main_branch": None, "settings_json": "{}"})
            rows.upsert("evidence", {"row_key": "node:rule.mine", "seq": seq, "kind": kind, "source": source, "locator_json": '{"doc_id":"a.md"}', "anchor_json": "{}"})
        self.replace_rows(rows)
        asked = ("next", "--row-key", "node:rule.mine", "--kb", str(self.home))
        self.assertIn("row_sha256", run(review, *asked)[1])
        self.state("public")
        code, out = run(review, *asked)
        self.assertEqual((code, out.splitlines()[0]), (0, "ok review next none"))
        self.assertIn("C18_other_kbs", out)
        self.assertNotIn("shop", out)

    def delete(self, kb: Path, *more: str) -> None:
        self.ok(delete, "node:rule.one", "--apply", "--kb", str(kb), *more)

    def test_what_a_private_kb_has_deleted_is_not_told_either(self) -> None:
        self.state("public")
        self.listed_shop()
        shop = self.tmp / "shop"
        told = self.rule("rule.two", "approve the refund by hand")
        self.assertIn("approve the refund by hand", self.write(self.home, told)[1])
        self.delete(shop, "--reason", "nobody orders by letter now")
        self.assertIn("approve the refund by hand", self.write(self.home, told)[1])
        self.assertEqual(self.write(self.home, self.rule("rule.mine", "a rule of this one"))[1], "")
        said = self.refused(delete, "node:rule.mine", "--reason", "we approve the refund by hand", "--apply", "--kb", str(self.home))
        self.assertIn("--reason is refused", said)
        self.delete(shop, "--purge")
        self.assertEqual(self.write(self.home, told)[1], "")

    def test_what_a_deletion_holds_is_looked_at(self) -> None:
        """The text of a private KB, deleted here before that KB was on the list."""
        self.state("public")
        self.assertEqual(self.write(self.home, self.rule("rule.one", "approve the refund by hand"))[1], "")
        self.delete(self.home, "--reason", "why")
        self.assertTrue(self.c18()[0], self.c18()[1])
        self.listed_shop()
        fine, line = self.c18()
        self.assertFalse(fine)
        self.assertIn("the deletion of node:rule.one: tells 'approve the refund by hand' of the knowledge base shop", line)
        self.delete(self.home, "--purge")
        self.assertTrue(self.c18()[0], self.c18()[1])

    def test_a_name_in_a_deletion_is_found_there_and_in_the_history(self) -> None:
        self.write(self.home, self.link("private"))
        ctx = load_kb_context(str(self.home), sources="skip")
        done = delete_rows(ctx.codec, str(ctx.dump_dir), ctx.pack, ctx.clock, ["node:rule.own"], reason="why", apply=True)
        self.assertEqual(done.error, "")
        rows = self.stored(self.home)
        for table in ("evidence", "edge"):
            rows.set_table(table, [])
        rows.set_table("node", [n for n in rows.table("node") if n["id"] != "ext.kb.shop/rule.refund"])
        self.replace_rows(rows)
        self.save()  # the only place left that names the KB, beside its source
        self.state("public")
        fine, line = self.c18()
        self.assertFalse(fine)
        self.assertIn("the deletion of node:rule.own: names the knowledge base shop", line)

    def test_a_claim_that_the_list_contradicts_fails(self) -> None:
        self.state("public")
        self.replace_rows(self.link("public", self.listed_shop()))
        fine, line = self.c18()
        self.assertFalse(fine)
        self.assertIn("on this machine it does not state", line)

    def test_text_that_slipped_in_fails_and_does_not_make_itself_known(self) -> None:
        self.listed_shop()
        self.state("public")
        fine, line = self.c18()
        self.assertTrue(fine, line)
        self.assertRegex(line, r"[0-9]+ hand-written row\(s\) compared with shop")
        self.replace_rows(self.rule("rule.mine", "Approve the refund by hand!"))
        fine, line = self.c18()
        self.assertFalse(fine)
        self.assertIn("rule.mine tells", line)

    def test_a_kb_of_the_list_that_cannot_be_read_fails(self) -> None:
        self.listed_shop()
        self.state("public")
        (self.tmp / "shop" / "dumps").rename(self.tmp / "shop" / "away")
        fine, line = self.c18()
        self.assertFalse(fine)
        self.assertIn("cannot be compared", line)

    def test_a_private_name_in_the_history_fails(self) -> None:
        shop_id = self.listed_shop()
        clean = WikiCodec().read(str(self.home / "dumps"))
        self.replace_rows(self.link("private", shop_id))
        bad = self.save()
        self.replace_rows(clean)
        self.save()
        self.state("public")
        fine, line = self.c18()
        self.assertFalse(fine)
        self.assertIn(f"commit {bad[:10]} in the git history names the knowledge base shop", line)
        self.assertIn(f"commit {bad[:10]} in the git history holds the id of the knowledge base shop", line)
        self.ok(peers, "remove", "shop")
        self.assertIn("names the knowledge base shop", self.c18()[1])

    def test_a_shallow_clone_is_no_clean_history(self) -> None:
        self.state("public")
        self.save()
        subprocess.run(["git", "clone", "-q", "--depth", "1", f"file://{self.tmp / 'repo'}", str(self.tmp / "cut")], check=True, capture_output=True)
        subprocess.run(["git", "remote", "set-url", "origin", "https://git.example.com/a/b"], cwd=self.tmp / "cut", check=True)
        self.home = self.tmp / "cut" / "home"
        line = self.c18()[1]
        self.assertTrue(line.startswith("WARN C18_other_kbs"), line)
        self.assertIn("git history NOT looked through: shallow clone (in GitHub Actions: fetch-depth: 0)", line)

    def test_a_repository_that_git_cannot_read_is_no_clean_history(self) -> None:
        self.state("public")
        self.save()
        repo = self.tmp / "repo"
        branch = subprocess.run(["git", "symbolic-ref", "HEAD"], cwd=repo, check=True, capture_output=True, text=True).stdout.strip()
        (repo / ".git" / "HEAD").write_text("ref: refs/heads/without-a-commit\n", encoding="utf-8")
        self.assertIn("no git history to look at", self.c18()[1])
        (repo / ".git" / "HEAD").write_text(f"ref: {branch}\n", encoding="utf-8")
        (repo / ".git" / branch).write_text("no number of a commit\n", encoding="utf-8")
        line = self.c18()[1]
        self.assertTrue(line.startswith("FAIL C18_other_kbs"), line)
        self.assertIn("the git history of the dumps could not be read to its end", line)

    def test_a_line_that_cannot_be_read_is_no_clean_history(self) -> None:
        self.state("public")
        self.save()
        lines = self.home / "dumps" / "node.sql"
        held = lines.read_bytes()
        lines.write_bytes(held + b"<<<<<<< kb\n")
        bad = self.save()
        lines.write_bytes(held)
        self.save()
        line = self.c18()[1]
        self.assertTrue(line.startswith("WARN C18_other_kbs"), line)
        self.assertIn(f"git history NOT looked through whole: something in node.sql of commit {bad[:10]} cannot be read by this version", line)

    def test_a_name_that_only_a_merge_brought_is_found(self) -> None:
        clean = WikiCodec().read(str(self.home / "dumps"))
        self.git("checkout", "-q", "-b", "other")
        self.save()
        self.git("checkout", "-q", "main")
        self.save()
        self.git("merge", "-q", "--no-ff", "--no-commit", "other")
        self.replace_rows(self.link("private"))
        self.save()
        self.replace_rows(clean)
        self.save()
        self.state("public")
        self.assertIn("names the knowledge base shop", self.c18()[1])

    def test_a_public_kb_that_was_linked_once_and_common_words_pass(self) -> None:
        clean = WikiCodec().read(str(self.home / "dumps"))
        self.replace_rows(self.link("public"))
        self.save()
        rows = self.rule("rule.mine", "see ext.kb.<name>/ and kb.toml of app")
        rows.upsert("source", {**self.peer_source("", name="app"), "kind": "code"})
        self.replace_rows(rows)
        self.save()
        self.replace_rows(clean)
        self.save()
        self.state("public")
        fine, line = self.c18()
        self.assertTrue(fine, line)



_ADDS = "import sys; from gungye_wiki.adapters.peers import ListedKB, write_list; write_list(lambda now: (*now, ListedKB('kb' + sys.argv[1], '/kb', sys.argv[1] * 32)))"


class SeveralWritersTest(PeersCase):
    def test_no_command_loses_the_entry_of_another(self) -> None:
        runs = [subprocess.Popen([sys.executable, "-c", _ADDS, str(n)], cwd=ROOT) for n in range(6)]
        self.assertEqual([one.wait() for one in runs], [0] * 6)
        self.assertEqual([kb.name for kb in read_list()], [f"kb{n}" for n in range(6)])
        self.assertEqual([p.name for p in list_file().parent.glob("*.tmp")], [])


if __name__ == "__main__":
    unittest.main()
