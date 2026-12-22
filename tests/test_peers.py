"""Who a KB says it is, and the user's own list of KBs."""

from __future__ import annotations

import contextlib
import io
import os
import re
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest import mock

from kagkit.adapters.fs import LocalFS
from kagkit.adapters.peers import list_file, read_identity, read_list
from kagkit.domain.peers import Identity
from scripts import add_source, init, peers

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
        settings = mock.patch.dict(os.environ, {"KAG_CONFIG_DIR": str(self.tmp / "settings")})
        settings.start()
        self.addCleanup(settings.stop)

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


if __name__ == "__main__":
    unittest.main()
