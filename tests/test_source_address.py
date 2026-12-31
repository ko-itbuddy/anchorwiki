"""The address of a source's repository in its row: no login, no folder, and in a KB that is not private only a public one."""

from __future__ import annotations

import json
import subprocess
import unittest
from pathlib import Path
from unittest import mock

from gungye_wiki.adapters.vcs.public_remote import AnonymousQuestion
from gungye_wiki.application.source_address_uc import place_to_keep
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.peers import Identity
from gungye_wiki.domain.publicity import Seen
from gungye_wiki.domain.repository import not_known_public, repository_in
from scripts import add_source, peers, record
from scripts._wiring import load_kb_context
from tests.test_peers import PeersCase, run
from tests import sourced  # noqa: E402
from tests.living_codec import read_rows  # noqa: E402

SHOWN = Seen(200, "application/x-git-upload-pack-advertisement")
URL = "https://git.example.org/shop/app"


class TestRule(unittest.TestCase):
    def test_what_is_kept(self) -> None:
        asked: list[str] = []

        class Server:
            def __init__(self, seen: Seen) -> None:
                self.seen = seen

            def ask(self, address: str) -> Seen:
                asked.append(address)
                return self.seen

        private, public, unsaid = Identity(visibility="private"), Identity(visibility="public"), Identity()
        self.assertEqual(place_to_keep(private, URL, "api", {}, Server(SHOWN))[0], {"address": URL, "folder": "api"})
        self.assertEqual(place_to_keep(private, "", None, {}, Server(SHOWN))[0], {})
        self.assertEqual(asked, [])  # a private one asks nobody
        for me in (public, unsaid):
            self.assertEqual(place_to_keep(me, URL, "", {}, Server(SHOWN))[0], {"address": URL, "folder": "", "public": True})
            for seen in (Seen(401), Seen(404), Seen(200, "text/html"), Seen(), Seen(500)):
                self.assertEqual(place_to_keep(me, URL, "", {"address": URL, "public": True}, Server(seen))[0], {}, seen)
            self.assertEqual(place_to_keep(me, URL, "", {}, None)[0], {})
            self.assertEqual(place_to_keep(me, URL, "", {"address": URL}, None)[0], {})
            self.assertEqual(place_to_keep(me, URL, "", {"address": URL + "2", "public": True}, None)[0], {})
            self.assertTrue(place_to_keep(me, URL, "", {"address": URL, "public": True}, None)[0])
        self.assertEqual(set(asked), {URL})

    def test_what_is_not_known(self) -> None:
        def row(value: object, kind: str = "code") -> dict[str, str]:
            return {"name": "app", "kind": kind, "settings_json": value if isinstance(value, str) else json.dumps(value)}

        for value in ("", "[", "[]", "{}", {"repository": "x"}, {"repository": {}}, {"repository": {"address": ""}}):
            self.assertEqual(repository_in(row(value)), {}, value)
        self.assertEqual(repository_in(row({"repository": {"address": URL}}, "ext.kb")), {})
        for said in ("yes", 1, "true", None, False):
            self.assertEqual(not_known_public([row({"repository": {"address": URL, "public": said}})]), {"app": URL}, said)
        self.assertEqual(not_known_public([row({"repository": {"address": URL, "public": True}})]), {})


class TestSource(PeersCase):
    def clone(self, name: str, address: str) -> Path:
        folder = self.tmp / name
        (folder / "api").mkdir(parents=True)
        (folder / "api/loans.py").write_text("def lend():\n    return 1\n", encoding="utf-8")
        git = ("git", "-C", str(folder), "-c", "user.name=t", "-c", "user.email=t@example.org")
        for args in (("init", "-q", "-b", "main"), ("add", "."), ("commit", "-qm", "x"), ("remote", "add", "origin", address)):
            subprocess.run([*git, *args], check=True, capture_output=True)
        return folder

    def settings(self, kb: Path, name: str = "app") -> dict:
        ctx = load_kb_context(str(kb), sources="skip")
        rows: Rows = read_rows(ctx.codec, str(ctx.dump_dir))
        return next(json.loads(s["settings_json"]) for s in rows.table("source") if s["name"] == name)

    def add(self, kb: Path, folder: Path, *more: str) -> str:
        return self.ok(add_source, "app", str(folder), "--kind", "code", "--kb", str(kb), *more)

    def look(self, kb: Path, seen: Seen) -> tuple[int, str]:
        with mock.patch.object(AnonymousQuestion, "ask", lambda _self, _address: seen):
            return run(add_source, "app", "--address", "--kb", str(kb))

    def test_a_private_kb_keeps_it_without_who_asks(self) -> None:
        kb = self.new_kb("home", "--name", "home", "--visibility", "private")
        folder = self.clone("app", "https://me:hidden-word" + "@git.example.org/shop/app.git")
        with mock.patch.object(AnonymousQuestion, "ask", side_effect=AssertionError("nobody is asked")):
            said = self.add(kb, folder / "api", "--settings", '{"allow_extensions": [".py"]}')
        self.assertEqual(self.settings(kb), {"allow_extensions": [".py"], "repository": {"address": URL, "folder": "api"}})
        self.assertNotIn("hidden-word", said + "".join(p.read_text(encoding="utf-8") for p in (kb / "dumps").glob("*.sql")))

    def test_a_folder_of_this_computer_is_no_address(self) -> None:
        kb = self.new_kb("home", "--name", "home", "--visibility", "private")
        for number, address in enumerate(("/home/someone/app.git", "../app", "file:///home/someone/app")):
            self.assertNotIn("note", self.add(kb, self.clone(f"c{number}", address), "--move"))
            self.assertEqual(self.settings(kb), {})
        (self.tmp / "plain").mkdir()
        self.add(kb, self.tmp / "plain", "--move")
        self.assertEqual(self.settings(kb), {})

    def test_one_that_is_not_private_keeps_only_what_everyone_can_read(self) -> None:
        folder = self.clone("app", "git@git.example.org:shop/app.git")
        for number, visibility in enumerate(((), ("--visibility", "public"))):
            kb = self.new_kb(f"open{number}", "--name", f"open{number}", *visibility)
            said = self.add(kb, folder)
            self.assertIn("--address", said)
            self.assertNotIn("git.example.org", said)
            self.assertEqual(self.settings(kb), {})
            for seen in (Seen(401), Seen(404), Seen()):
                code, said = self.look(kb, seen)
                self.assertEqual((code, self.settings(kb)), (1, {}), said)
            code, said = self.look(kb, SHOWN)
            kept = {"repository": {"address": "ssh://git.example.org/shop/app", "folder": "", "public": True}}
            self.assertEqual((code, self.settings(kb)), (0, kept), said)
            self.add(kb, folder)  # the same again keeps what is known
            self.assertEqual(self.settings(kb), kept)
            self.assertEqual(self.look(kb, Seen(401))[0], 1)  # closed since
            self.assertEqual(self.settings(kb), {})

    def test_no_other_way_writes_it(self) -> None:
        kb = self.new_kb("open", "--name", "open")
        folder = self.clone("app", URL)
        self.add(kb, folder)
        code, said = run(add_source, "app", str(folder), "--kind", "code", "--kb", str(kb), "--settings", json.dumps({"repository": {"address": URL, "public": True}}))
        self.assertEqual(code, 2, said)
        row = {"name": "app", "kind": "code", "location": str(folder), "main_branch": None, "settings_json": json.dumps({"repository": {"address": URL}})}
        code, said = run(record, "source", "--json", json.dumps(row), "--kb", str(kb))
        self.assertNotEqual(code, 0, said)
        self.assertEqual(self.settings(kb), {})

    def test_a_kb_that_becomes_public_is_told(self) -> None:
        kb = self.new_kb("home", "--name", "home", "--visibility", "private")
        self.add(kb, self.clone("app", URL))
        git = ("git", "-C", str(kb), "-c", "user.name=t", "-c", "user.email=t@example.org")

        def commit() -> None:
            for args in (("add", "."), ("commit", "-qm", "x")):
                subprocess.run([*git, *args], check=True, capture_output=True)

        subprocess.run([*git, "init", "-q", "-b", "main"], check=True, capture_output=True)
        commit()
        toml = kb / "kb.toml"
        toml.write_text(toml.read_text(encoding="utf-8").replace('visibility = "private"', 'visibility = "public"'), encoding="utf-8")

        def told() -> list[str]:
            ctx = load_kb_context(str(kb), sources="skip")  # what C18 of check.py says; that one would ask the server for the source
            said = "\n".join(ctx.peers.check(read_rows(ctx.codec, str(ctx.dump_dir)))[0])
            return [part for part in ("--address", "in the git history keeps the address") if part in said]

        self.assertEqual(told(), ["--address", "in the git history keeps the address"])
        self.assertEqual(self.look(kb, Seen(401))[0], 1)
        self.assertEqual(told(), ["in the git history keeps the address"])
        self.assertEqual(self.look(kb, SHOWN)[0], 0)
        self.assertEqual(told(), [])

    def test_the_address_of_a_private_kb_is_known_without_its_clone(self) -> None:
        shop = self.new_kb("shop", "--name", "shop", "--visibility", "private")
        folder = self.clone("app", URL)
        self.add(shop, folder)
        self.ok(peers, "add", str(shop))
        folder.rename(self.tmp / "away")
        kb = self.new_kb("open", "--name", "open")
        row = {"id": "rule.x", "type": "policy_rule", "label": "a rule", "summary": f"see {URL}", "attrs_json": '{"doc_id": "d", "section": "s"}', "origin": "agent", "confidence": "heuristic"}
        self.assertIn("shop", self.refused(record, "node", "--json", json.dumps(row), *sourced.a_line(kb), "--kb", str(kb)))

    def test_wrong_use(self) -> None:
        kb = self.new_kb("home", "--name", "home", "--visibility", "private")
        self.assertEqual(run(add_source, "app", "--address", "--kb", str(kb))[0], 1)
        for args in (("app",), ("app", "x"), ("app", "x", "--address"), ("app", "--kind", "code", "--address")):
            self.assertEqual(run(add_source, *args, "--kb", str(kb))[0], 2, args)


if __name__ == "__main__":
    unittest.main()
