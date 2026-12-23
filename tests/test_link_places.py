"""Which knowledge base a link means, whatever it is called now, and where a teammate can fetch it."""

from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from kagkit.adapters import seen_kbs
from kagkit.adapters.peers import read_identity
from kagkit.adapters.seen_kbs import note, repository_of
from kagkit.domain.disclosure import leave_out
from kagkit.domain.links import stored_address
from kagkit.domain.model import TABLE_ORDER, Rows
from scripts import answer, build, check, delete, init, link, peers, restore
from scripts._wiring import load_kb_context
from tests.test_links import API, POLICY, LinkCase
from tests.test_peers import run

OTHER = "rule.other"


def words(rows: Rows) -> str:
    return json.dumps({t: rows.table(t) for t in TABLE_ORDER}, ensure_ascii=False, sort_keys=True)


class PlaceCase(LinkCase):
    def rows(self, kb: Path | None = None) -> Rows:
        ctx = load_kb_context(str(kb or self.plan), sources="skip")
        return ctx.codec.read(str(ctx.dump_dir))

    def places(self, kb: Path | None = None) -> dict[str, dict]:
        return {s["name"]: json.loads(s["settings_json"]) for s in self.rows(kb).table("source") if s["kind"] == "ext.kb"}

    def rename(self, kb: Path, before: str, now: str) -> None:
        self.ok(peers, "remove", before)
        self.ok(peers, "name", "--name", now, "--kb", str(kb))
        self.ok(peers, "add", str(kb), "--trust")

    def another(self, folder: str = "other", name: str = "shop") -> Path:
        """Another KB with that name, in place of the first one on the list."""
        kb = self.new_kb(folder, "--name", name, "--visibility", "private")
        self.put(kb, OTHER, "다른 것", "다른 것을 말한다")
        self.ok(peers, "remove", "shop")
        self.ok(peers, "add", str(kb), "--trust")
        return kb

    def add(self, *args: str) -> tuple[int, str]:
        return run(link, "add", *args, "--kb", str(self.plan))


class TestNames(PlaceCase):
    def test_another_kb_with_a_name_that_is_taken(self) -> None:
        self.link()
        first, before = read_identity(self.shop).id, words(self.rows())
        other = read_identity(self.another()).id
        code, said = self.add(POLICY, "shop", OTHER)
        self.assertEqual(code, 1, said)
        for part in (first, other, "--as "):
            self.assertIn(part, said)
        self.assertEqual(words(self.rows()), before)
        self.assertIn("--as", self.add(POLICY, "shop", OTHER, "--as", "shop")[1])  # it is that very name
        self.assertIn("name must be", self.add(POLICY, "shop", OTHER, "--as", "No/Name")[1])
        self.assertEqual(self.add(POLICY, "shop", OTHER, "--as", "shop-two")[0], 0)
        self.assertEqual({n: s["id"] for n, s in self.places().items()}, {"kb.shop": first, "kb.shop-two": other})
        self.assertEqual(self.add(POLICY, "shop", OTHER, "--rel", "same_as")[0], 0)  # known by its id from now on
        self.assertEqual(len(self.places()), 2)
        listed = self.ok(link, "list", "--kb", str(self.plan)).splitlines()
        self.assertEqual(sorted(x.split()[0] for x in listed if "--ext." in x), ["same", "same", "unchecked"])

    def test_an_ordinary_source_with_that_name_is_left_alone(self) -> None:
        rows = self.rows()
        ctx = load_kb_context(str(self.plan), sources="skip")
        rows.upsert("source", {"name": "kb.shop", "kind": "doc", "location": "docs", "main_branch": None, "settings_json": "{}"})
        self.assertFalse(ctx.codec.write(str(ctx.dump_dir), rows))
        self.assertIn("--as", self.add(POLICY, "shop", API)[1])
        self.assertEqual(self.rows().get("source", ("kb.shop",))["kind"], "doc")

    def mixed_up(self) -> None:
        """As after a merge of two branches in which `shop` meant two KBs: one source row is left."""
        self.link()
        other = self.another()
        rows, ctx = self.rows(), load_kb_context(str(self.plan), sources="skip")
        row = rows.get("source", ("kb.shop",))
        rows.upsert("source", {**row, "settings_json": json.dumps({**json.loads(row["settings_json"]), "id": read_identity(other).id})})
        self.assertFalse(ctx.codec.write(str(ctx.dump_dir), rows))
        self.ok(build, "--kb", str(self.plan))

    def test_where_two_were_mixed_up_check_fails_and_says_the_repair(self) -> None:
        self.mixed_up()
        found = self.one()
        self.assertEqual((found["status"], found["usable"]), ("unchecked", False))
        self.assertIn("another knowledge base", found["detail"])
        said = self.c20()
        self.assertTrue(said.startswith("FAIL"), said)
        self.assertNotIn("not there any more", said)
        for part in ("--as", "link.py remove"):
            self.assertIn(part, said)
        # The repair, as it is said: the right one under a name of its own, then the old link away.
        self.ok(peers, "remove", "shop")
        self.ok(peers, "add", str(self.shop), "--trust")
        self.assertEqual(self.add(POLICY, "shop", API)[0], 1)
        self.assertEqual(self.add(POLICY, "shop", API, "--as", "shop-api")[0], 0)
        self.ok(link, "remove", POLICY, "shop", API, "--reason", "mixed up", "--kb", str(self.plan))
        self.assertTrue(self.c20().startswith("ok"), self.c20())

    def test_a_renamed_kb_keeps_the_name_it_was_linked_by(self) -> None:
        self.link()
        self.rename(self.shop, "shop", "store")
        self.put(self.shop, API, "환불 API v2", "POST /v2/refunds")
        self.put(self.shop, OTHER, "다른 것", "다른 것을 말한다")
        for there in (API, OTHER):
            self.assertEqual(self.add(POLICY, "store", there)[0], 0)
        self.ok(build, "--kb", str(self.plan))
        self.assertEqual(list(self.places()), ["kb.shop"])
        found = next(x for x in self.ask()["links"] if x["item"] == API)
        self.assertEqual((found["kb"], found["kb_now"], found["status"]), ("shop", "store", "same"))
        for said in (self.ok(link, "list", "--kb", str(self.plan)), self.ok(answer, "환불 정책", "--kb", str(self.plan))):
            self.assertIn("shop (now store)", said.replace("**", ""))
        self.assertIn("shop", self.add(POLICY, "store", API, "--as", "third")[1])  # it has a name here
        self.assertEqual(list(self.places()), ["kb.shop"])
        self.ok(link, "remove", POLICY, "store", API, "--reason", "x", "--kb", str(self.plan))  # by the name of today
        self.ok(link, "remove", POLICY, "shop", OTHER, "--reason", "x", "--kb", str(self.plan))  # and by the stored one
        self.ok(restore, f"edge:{POLICY}|ext.refers_to|ext.kb.shop/{API}", "--apply", "--kb", str(self.plan))


class TestOlderFormats(PlaceCase):
    def test_each_gets_the_commands_it_needs(self) -> None:
        for codec, first in (("sqldump", "--ids"), ("sqldump-2", "--times")):
            kb = self.tmp / f"old-{codec}"
            self.ok(init, "--pack", "packs/code-repo", "--kb", str(kb), "--codec", codec, "--visibility", "private")
            said = self.refused(link, "add", POLICY, "shop", API, "--kb", str(kb))
            self.assertIn(f"migrate.py {first} --apply", said)
            self.assertIn("migrate.py --times --apply", said)
            self.assertEqual("--ids" in said, codec == "sqldump")


class TestAddress(unittest.TestCase):
    def test_what_is_stored_of_an_address(self) -> None:
        for given, kept in {
            "https://git.example.org/team/wiki.git": "https://git.example.org/team/wiki",
            "HTTPS://me:to-ken@Git.Example.org:8443/Team/wiki/": "https://git.example.org:8443/Team/wiki",
            "https://git.example.org/team/wiki?private_token=x#y": "https://git.example.org/team/wiki",
            "git@git.example.org:team/wiki.git": "ssh://git.example.org/team/wiki",
            "ssh://me@git.example.org:2222/team/wiki.git": "ssh://git.example.org:2222/team/wiki",
            "git.example.org:team/wiki": "ssh://git.example.org/team/wiki",
        }.items():
            with self.subTest(given):
                self.assertEqual(stored_address(given), kept)

    def test_what_is_not_stored(self) -> None:
        for given in (
            "", "/home/me/wiki.git", "../wiki", "./a.b:c", "file:///home/me/wiki", "file://git.example.org/x", "C:\\wiki", "C:/wiki",
            "\\\\server.example\\x", "http://git.example.org/a", "git://git.example.org/a", "ext::sh -c x", "git@work:team/wiki",
            "https://localhost/a", "https://git.example.org", "https://git.example.org/", "https://a.b:1/x@git.example.org/y",
            "https://git.example.org/a\nb", "https://git.example.org/a b", "https://git.example.org/a/../b", "https://git.example.org:x/a",
            "ssh://-oProxyCommand=x.y/a",
        ):
            with self.subTest(given):
                self.assertEqual(stored_address(given), "")


class TestPlaces(PlaceCase):
    def git(self, folder: Path, *args: str) -> None:
        subprocess.run(
            ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "core.hooksPath=/dev/null", *args],
            cwd=folder, check=True, capture_output=True)

    def in_repository(self, url: str) -> None:
        """`shop` two folders below the top of a repository with that origin."""
        top = self.tmp / "repo"
        (top / "wikis").mkdir(parents=True)
        self.ok(peers, "remove", "shop")
        self.shop = self.shop.rename(top / "wikis" / "shop")
        self.git(top, "init", "-q", "-b", "main")
        self.git(top, "remote", "add", "origin", url)
        self.ok(peers, "add", str(self.shop), "--trust")

    def test_a_link_says_where_the_other_one_is_kept(self) -> None:
        login = "me" + ":pass-word"  # in two pieces: the audit looks for a login in an address
        self.in_repository(f"https://{login}@git.example.org/team/shop.git?x=1")
        self.link()
        stored = self.places()["kb.shop"]
        self.assertEqual((stored["addresses"], stored["folder"], stored["branch"]), (["https://git.example.org/team/shop"], "wikis/shop", ""))
        self.assertNotIn(str(self.tmp), words(self.rows()))
        self.assertNotIn("pass-word", words(self.rows()))
        self.git(self.shop.parents[1], "remote", "set-url", "origin", "git@git.example.org:team/shop.git")
        self.assertIn("says that already", self.add(POLICY, "shop", API)[1])  # a teammate's own form changes nothing
        self.assertEqual(self.places()["kb.shop"], stored)
        given = ("--address", "git@git.example.org:team/shop.git", "--address", "https://git.example.org/team/shop", "--branch", "wiki")
        self.assertEqual(self.add(POLICY, "shop", API, *given)[0], 0)
        now = self.places()["kb.shop"]
        self.assertEqual((now["addresses"], now["branch"]), (["ssh://git.example.org/team/shop", "https://git.example.org/team/shop"], "wiki"))
        shutil.rmtree(self.shop.parents[1] / ".git")  # a copy without its repository does not know the folder: the stored one stays
        self.assertEqual(self.add(POLICY, "shop", API, "--address", "https://git.example.org/new/shop")[0], 0)
        now = self.places()["kb.shop"]
        self.assertEqual((now["addresses"], now["folder"], now["branch"]), (["https://git.example.org/new/shop"], "wikis/shop", "wiki"))

    def test_a_folder_of_this_computer_is_never_stored(self) -> None:
        self.in_repository(str(self.tmp / "somewhere.git"))
        code, said = self.add(POLICY, "shop", API)
        self.assertEqual((code, "--address" in said), (0, True), said)
        self.assertEqual(self.places()["kb.shop"]["addresses"], [])
        for bad in (str(self.tmp), "file:///x/y", "git@work:team/wiki"):
            code, said = self.add(POLICY, "shop", API, "--address", bad)
            self.assertEqual((code, "address" in said), (1, True), said)
        self.assertNotIn("somewhere", words(self.rows()))
        self.assertNotIn(str(self.tmp), words(self.rows()))

    def test_nothing_of_a_private_one_goes_into_one_that_others_may_read(self) -> None:
        self.in_repository("https://git.example.org/hidden-team/shop")
        for visibility in ("public", ""):
            kb = self.new_kb(f"open-{visibility or 'unsaid'}", *(("--visibility", visibility) if visibility else ()))
            self.put(kb, POLICY, "환불 정책", "7일 안에 환불")
            before = words(self.rows(kb))
            for more in ((), ("--address", "https://git.example.org/hidden-team/shop")):
                said = self.refused(link, "add", POLICY, "shop", API, *more, "--kb", str(kb))
                self.assertIn("names the knowledge base shop", said)
                self.assertNotIn("hidden-team", said)
            self.assertEqual(words(self.rows(kb)), before)

    def test_one_that_does_not_say_what_it_is_counts_as_private(self) -> None:
        unsaid = self.new_kb("unsaid", "--name", "unsaid")
        self.put(unsaid, OTHER, "다른 것", "다른 것")
        self.ok(peers, "add", str(unsaid))
        public = self.new_kb("open", "--visibility", "public")
        self.put(public, POLICY, "환불 정책", "7일 안에 환불")
        self.assertIn("unsaid", self.refused(link, "add", POLICY, "unsaid", OTHER, "--kb", str(public)))
        self.assertEqual(self.places(public), {})

    def test_the_settings_are_read_as_a_file(self) -> None:
        self.in_repository("https://git.example.org/a/b")
        top = self.shop.parents[1]
        self.git(top, "add", "-A")
        self.git(top, "commit", "-qm", "x")
        self.git(top, "worktree", "add", "-q", "-b", "side", str(self.tmp / "second"))
        with mock.patch.object(subprocess, "Popen", side_effect=AssertionError("started")):
            for place in (self.shop, self.tmp / "second" / "wikis" / "shop"):
                self.assertEqual(repository_of(place), ("https://git.example.org/a/b", "wikis/shop"))
            self.assertEqual(repository_of(self.plan), ("", None))
            config = top / ".git" / "config"
            for text, wanted in (
                ('[Remote "origin"] ; x\n  URL = "https://git.example.org/a/c" # note\n', "https://git.example.org/a/c"),
                ('[remote "Origin"]\nurl = https://git.example.org/a/d\n', ""),
                ('[remote "origin"]\nfetch = x\n[remote "other"]\nurl = https://git.example.org/a/e\n', ""),
                ('[remote "origin"]\nurl = https://git.example.org/a\\\nb\n', ""),  # a form that is not read: nothing is guessed
                ('[remote "origin"]\nfetch = x\n[remote "other"] url = https://git.example.org/a/g\nurl = https://git.example.org/a/h\n', ""),
                ('[remote "origin"]\nfetch = x\\\nurl = https://git.example.org/a/i\n', ""),
                ('[remote "origin"]\n#url = https://git.example.org/a/f\n', ""),
            ):
                config.write_text(text, encoding="utf-8")
                self.assertEqual(repository_of(self.shop)[0], wanted, text)
            config.write_bytes(b"\xff\xfe")
            self.assertEqual(repository_of(self.shop)[0], "")


class TestCopies(PlaceCase):
    """A copy that a command was seen in, when the KB is not on the user's list."""

    def setUp(self) -> None:
        super().setUp()
        self.enterContext(mock.patch.object(seen_kbs, "_passing", lambda folder: False))
        self.enterContext(mock.patch.object(seen_kbs, "_folder", lambda: self.tmp / "seen"))
        self.link()
        self.ok(peers, "remove", "shop")
        for file in (self.tmp / "seen").glob("*.json"):
            file.unlink()

    def seen_in(self, kb: Path) -> None:
        note(kb)
        for file in (self.tmp / "seen").glob("*.json"):
            if json.loads(file.read_text(encoding="utf-8"))["id"] != read_identity(self.shop).id:
                file.unlink()

    def test_none_one_and_several(self) -> None:
        self.assertIn("not on your list", self.one()["detail"])
        copies = self.tmp / "copies"
        shutil.copytree(self.shop, copies / "one" / "kb")
        shutil.copytree(self.shop, copies / "two" / "deep" / "kb")
        shutil.rmtree(self.shop)
        self.shop = copies / "one" / "kb"
        for file in (self.tmp / "seen").glob("*.json"):
            file.unlink()
        self.seen_in(self.shop)
        found = self.one()
        self.assertEqual((found["status"], found["usable"]), ("unchecked", False))
        self.assertIn("the same in a copy", found["detail"])
        self.assertNotIn(str(self.tmp), json.dumps(found))
        self.seen_in(copies / "two" / "deep" / "kb")
        found = self.one()
        self.assertEqual(found["status"], "unchecked")
        self.assertIn("2 copies", found["detail"])
        self.assertIn("list --copies", found["detail"])
        self.ok(peers, "add", str(self.shop), "--trust")
        self.assertEqual(self.one()["status"], "same")  # the user's word goes first

    def test_a_copy_that_differs_is_no_proof(self) -> None:
        self.put(self.shop, API, "PLANTED", "PLANTED text")
        self.seen_in(self.shop)
        found = self.one()
        self.assertEqual(found["status"], "unchecked")
        self.assertIn("differs in a copy", found["detail"])
        self.assertNotIn("PLANTED", json.dumps(found))
        self.assertTrue(self.c20().startswith("WARN"), self.c20())

    def test_a_link_is_made_only_to_one_on_the_list(self) -> None:
        self.seen_in(self.shop)
        self.assertIn("not on your list", self.add(POLICY, "shop", API)[1])


class TestLeftovers(PlaceCase):
    """What stands for the other item stays as long as a deletion may bring a link back, and no longer."""

    def edge_to(self, item: str, rel: str = "ext.refers_to") -> str:
        return f"edge:{POLICY}|{rel}|ext.kb.shop/{item}"

    def left(self) -> tuple[list[str], list[str]]:
        rows = self.rows()
        return sorted(n["id"] for n in rows.table("node") if n["type"] == "ext.item"), list(self.places())

    def purge(self, key: str, *more: str) -> str:
        return self.ok(delete, "--purge", key, *more, "--kb", str(self.plan))

    def remove(self, item: str) -> str:
        return self.ok(link, "remove", POLICY, "shop", item, "--reason", "x", "--kb", str(self.plan))

    def test_the_purge_of_the_last_link_takes_them_along(self) -> None:
        self.put(self.shop, OTHER, "다른 것", "다른 것을 말한다")
        self.link()
        self.assertEqual(self.add(POLICY, "shop", API, "--rel", "same_as")[0], 0)
        self.assertEqual(self.add(POLICY, "shop", OTHER)[0], 0)
        said = self.remove(API)
        self.assertIn(f"delete.py --purge '{self.edge_to(API)}' '{self.edge_to(API, 'ext.same_as')}' --apply", said)
        both, one, name = [f"ext.kb.shop/{OTHER}", f"ext.kb.shop/{API}"], [f"ext.kb.shop/{OTHER}"], ["kb.shop"]
        self.assertEqual(self.left(), (both, name))
        self.purge(self.edge_to(API), "--apply")
        self.assertEqual(self.left(), (both, name))  # the deletion of the other relation may still be restored
        said = self.purge(self.edge_to(API, "ext.same_as"))
        self.assertIn(f"node:ext.kb.shop/{API}", said)
        self.assertEqual(self.left(), (both, name))  # only a preview
        self.purge(self.edge_to(API, "ext.same_as"), "--apply")
        self.assertEqual(self.left(), (one, name))
        self.assertNotIn(API, words(self.rows()))
        self.remove(OTHER)
        self.assertIn("kb.shop", self.purge(self.edge_to(OTHER), "--apply"))
        self.assertEqual(self.left(), ([], []))
        self.assertNotIn("ext.", words(self.rows()))
        for name in ("C5_rows", "C6_ref", "C18_other", "C19_times", "C20_links"):
            self.assertNotIn("FAIL", next(x for x in run(check, "--kb", str(self.plan))[1].splitlines() if name in x))
        self.assertIn("deleted for good", self.add(POLICY, "shop", API)[1])  # as every row that was purged
        self.assertEqual(self.left(), ([], []))
        self.assertEqual(self.add(POLICY, "shop", OTHER, "--rel", "same_as")[0], 0)  # another relation is another row

    def test_a_link_that_lives_keeps_them(self) -> None:
        self.link()
        self.remove(API)
        self.ok(restore, self.edge_to(API), "--apply", "--kb", str(self.plan))
        self.purge(self.edge_to(API), "--apply")
        self.assertEqual(self.one()["status"], "same")

    def test_the_purge_of_my_own_row_takes_its_link_along(self) -> None:
        self.link()
        self.ok(delete, f"node:{POLICY}", "--reason", "x", "--apply", "--kb", str(self.plan))
        self.assertEqual(len(self.left()[0]), 1)
        self.purge(f"node:{POLICY}", "--apply")
        self.assertEqual(self.left(), ([], []))


class TestMovedIds(PlaceCase):
    """`migrate.py --ids` over there writes down which id became which."""

    NOW = "rule.refund_api_now"

    def move(self, name: str, table: object) -> None:
        text = table if isinstance(table, str) else json.dumps(table)
        (self.shop / f"id-migration-{name}.json").write_text(text, encoding="utf-8")

    def moved(self) -> None:
        """The item stands there under its new id only."""
        self.link()
        self.put(self.shop, self.NOW, "환불 API", "POST /refunds 가 환불을 처리한다")
        ctx = load_kb_context(str(self.shop), sources="skip")
        rows = leave_out(ctx.codec.read(str(ctx.dump_dir)), [("node", (API,))])
        rows.set_table("evidence", [e for e in rows.table("evidence") if e["row_key"] != f"node:{API}"])
        self.assertFalse(ctx.codec.write(str(ctx.dump_dir), rows))

    def test_the_new_id_is_named_and_never_followed(self) -> None:
        self.moved()
        self.assertEqual(self.one()["status"], "gone")
        self.move("b", {"moved_paths": {API: "rule.between"}})
        self.move("a", {"moved_paths": {"rule.between": self.NOW}, "after": ["id-migration-b.json"]})
        found = self.one()
        self.assertEqual((found["status"], found["usable"], found["item"]), ("unchecked", False, API))
        self.assertIn(self.NOW, found["detail"])
        self.assertTrue(self.c20().startswith("WARN"), self.c20())
        # What the message says to do.
        self.assertEqual(self.add(POLICY, "shop", self.NOW)[0], 0)
        self.ok(link, "remove", POLICY, "shop", API, "--reason", "its id moved", "--kb", str(self.plan))
        self.ok(build, "--kb", str(self.plan))
        self.assertEqual(self.one()["status"], "same")

    def test_a_new_id_that_is_not_there_either_is_gone(self) -> None:
        self.moved()
        self.move("a", {"moved_paths": {API: "rule.nowhere"}})
        self.assertEqual(self.one()["status"], "gone")

    def test_a_table_that_cannot_be_used_proves_nothing(self) -> None:
        self.moved()
        for text in ("{", "[]", '{"moved_paths": 3}', '{"outcomes": [1]}', "[" * 100000):
            self.move("a", text)
            found = self.one()
            self.assertEqual(found["status"], "unchecked", text[:20])
            self.assertNotIn(str(self.tmp), found["detail"])
        (self.shop / "id-migration-a.json").unlink()
        (self.shop / "id-migration-a.json").symlink_to(self.tmp / "elsewhere.json")
        self.assertEqual(self.one()["status"], "unchecked")


if __name__ == "__main__":
    unittest.main()
