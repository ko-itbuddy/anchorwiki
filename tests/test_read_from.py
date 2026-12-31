"""Code evidence says from which repository and branch it was read, and what is already stored keeps its reviews and times."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.codec.sqldump import SqlDumpCodec  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.domain.answer_schema import validate_ai_response_markdown  # noqa: E402
from gungye_wiki.domain.model import canonical_json  # noqa: E402
from gungye_wiki.domain.read_from import branch_in, read_from, repository_names, with_branch  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256  # noqa: E402
from scripts import add_source, answer, init, query, update  # noqa: E402
from hosted import HOST, use_host  # noqa: E402
from test_peers import run  # noqa: E402

CODE = "def parcel_fee(weight):\n    return weight * {}\n"
LOGIN = "someone:" + "hush@"  # invented; in two parts, so that no look for logins stops at it


def git(folder: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(folder), "-c", "user.name=a", "-c", "user.email=a@example.invalid", *args], check=True, capture_output=True, text=True).stdout.strip()


def source(name: str, address: str = "") -> dict[str, str]:
    return {"name": name, "kind": "code", "settings_json": json.dumps({"repository": {"address": address, "folder": ""}} if address else {})}


class NamesTest(unittest.TestCase):
    def test_a_repository_goes_by_the_end_of_its_address(self) -> None:
        names = repository_names([source("a", "https://git.example.invalid/north/desk"), source("b", "https://git.example.invalid/north/post"), source("c")])
        self.assertEqual(names, {"a": "desk", "b": "post", "c": "c"})

    def test_two_that_end_alike_show_more_of_it_and_two_sources_of_one_do_not(self) -> None:
        north, south = "https://git.example.invalid/north/desk", "https://git.example.invalid/south/desk"
        self.assertEqual(repository_names([source("a", north), source("b", south), source("c", south)]), {"a": "north/desk", "b": "south/desk", "c": "south/desk"})

    def test_what_is_not_known_is_not_said(self) -> None:
        self.assertEqual(read_from("a", {"commit": "1" * 40}, {"a": "a"}), "")
        self.assertEqual(read_from("a", {"commit": "1" * 40}, {"a": "desk"}), "desk")
        self.assertEqual(read_from("a", {"revision": "branch 7"}, {"a": "desk"}), "")

    def test_the_branch_stands_beside_the_note_of_a_history_written_anew(self) -> None:
        anchor = with_branch({"commit": "1" * 40, "revision": "taken over from 22 on 2026-01-02"}, "main")
        self.assertEqual(anchor["revision"], "branch main; taken over from 22 on 2026-01-02")
        self.assertEqual((branch_in(anchor), branch_in(with_branch(anchor, "develop"))), ("main", "develop"))
        self.assertEqual(with_branch(anchor, "")["revision"], "taken over from 22 on 2026-01-02")

    def test_the_hash_of_a_review_does_not_count_the_branch(self) -> None:
        def hashed(branch: str) -> str:
            anchor = with_branch({"commit": "1" * 40, "sha256": "3" * 64}, branch)
            proof = {"row_key": "node:x", "seq": 1, "kind": "code", "source": "a", "locator_json": "{}", "anchor_json": canonical_json(anchor)}
            return compute_row_sha256("node", {"id": "x"}, [proof])

        self.assertEqual(hashed(""), hashed("main"))


class VersionTest(unittest.TestCase):
    def test_a_branch_is_no_version_of_a_cited_place(self) -> None:
        for place in ("desk@main fees.py:1", "north/desk@release/2026-01 fees.py:1-2"):
            with self.subTest(place):
                self.assertFalse(validate_ai_response_markdown(f"- [heuristic:미확인] The fee doubles. `{place}`")[0])
                self.assertTrue(validate_ai_response_markdown(f"- [heuristic:미확인] The fee doubles. `{place}` `git:{'1' * 12}`")[0])
                self.assertTrue(validate_ai_response_markdown(f"- [heuristic:미확인] The fee doubles. `{place}@1234567`")[0])
        self.assertTrue(validate_ai_response_markdown("- [heuristic:미확인] Both. `fees.py:1@1234567` fees.py:2")[0])


class ReadFromTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.top = Path(folder.name).resolve()
        environ = mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(self.top / "c"), GUNGYE_WIKI_CACHE_DIR=str(self.top / "k"))
        environ.start()
        self.addCleanup(environ.stop)
        use_host(self, self.top)
        self.kb = self.top / "kb"

    def ok(self, command, *args: str, code: int | None = 0) -> str:  # noqa: ANN001
        got, out = run(command, *args, "--kb", str(self.kb))
        if code is not None:
            self.assertEqual(got, code, out)
        return out

    def new_kb(self, visibility: str = "private") -> None:
        self.ok(init, "--pack", str(ROOT / "packs/code-repo"), "--name", "desk-wiki", "--visibility", visibility)

    def repository(self, name: str, factor: int = 2) -> Path:
        """A clone of a hosted repository with a branch `main` and an equal `develop`."""
        git(self.top, "init", "-q", "--bare", "-b", "main", str(self.top / f"{name}.git"))
        work = self.top / f"{name}-work"
        git(self.top, "clone", "-q", f"{HOST}{name}.git", str(work))
        git(work, "checkout", "-qB", "main")
        self.push(work, CODE.format(factor), "main", "main:develop")
        return self.clone(name, name)

    def push(self, work: Path, text: str, *refs: str) -> None:
        (work / "fees.py").write_text(text, encoding="utf-8")
        git(work, "add", "fees.py")
        git(work, "commit", "-qm", "fees")
        git(work, "push", "-q", "origin", *refs)

    def clone(self, name: str, folder: str) -> Path:
        git(self.top, "clone", "-q", f"{HOST}{name}.git", str(self.top / folder))
        return self.top / folder

    def rows(self, table: str) -> list[dict]:
        return WikiCodec().read(str(self.kb / "dumps")).table(table)

    def branches(self) -> set[str]:
        return {branch_in(json.loads(r["anchor_json"])) for t in ("evidence", "chunk") for r in self.rows(t)}

    def files(self) -> dict[str, bytes]:
        return {p.name: p.read_bytes() for p in (self.kb / "dumps").glob("*.sql")}

    def forget(self, old_commit: bool = False) -> None:
        """The KB as it was before anybody wrote down a branch."""
        codec = WikiCodec()
        rows = codec.read(str(self.kb / "dumps"))
        for table in ("evidence", "chunk"):
            rows.set_table(table, [{**r, "anchor_json": canonical_json(with_branch(json.loads(r["anchor_json"]), ""))} for r in rows.table(table)])
        rows.set_table("source", [{**s, "main_branch": None, "settings_json": "{}"} for s in rows.table("source")])
        codec.write(str(self.kb / "dumps"), rows)

    def test_new_evidence_and_its_source_say_where_they_were_read(self) -> None:
        self.new_kb()
        clone = self.repository("desk")
        git(clone, "remote", "set-url", "origin", f"https://{LOGIN}git.example.invalid/desk.git")
        with mock.patch.dict(os.environ):  # the address with a login is still the one of the test
            Path(os.environ["GIT_CONFIG_GLOBAL"]).write_text(
                f'[url "{self.top.as_uri()}/"]\n\tinsteadOf = {HOST}\n\tinsteadOf = https://{LOGIN}git.example.invalid/\n', encoding="utf-8")
            self.ok(add_source, "fees", str(clone), "--kind", "code")
            self.ok(update, "--no-map", code=None)
        self.assertEqual(self.branches(), {"main"})
        (row,) = self.rows("source")
        self.assertEqual(row["main_branch"], "main")
        self.assertEqual(json.loads(row["settings_json"])["repository"]["address"], "https://git.example.invalid/desk")
        self.assertNotIn(b"hush", b"".join(self.files().values()))

    def test_another_branch_is_written_into_what_is_read_from_it(self) -> None:
        self.new_kb()
        clone = str(self.repository("desk"))
        self.ok(add_source, "fees", clone, "--kind", "code")
        self.ok(update, "--no-map", code=None)
        ids = {n["id"] for n in self.rows("node")}
        self.ok(add_source, "fees", clone, "--kind", "code", "--branch", "develop")
        self.ok(update, "--no-map", code=None)
        self.assertEqual(self.branches(), {"develop"})
        self.assertEqual({n["id"] for n in self.rows("node")}, ids)

    def test_old_evidence_gets_the_branch_only_where_it_cites_the_commit_that_is_read(self) -> None:
        self.new_kb()
        self.ok(add_source, "fees", str(self.repository("desk")), "--kind", "code")
        self.ok(update, "--no-map", code=None)
        self.forget()
        times = self.rows_of("row_time")
        out = self.ok(update, "--no-map", code=None)
        self.assertIn("the branch was added to", out)
        self.assertEqual(self.branches(), {"main"})
        self.assertEqual([t for t in self.rows_of("row_time") if not t["row_key"].startswith("source:")], [t for t in times if not t["row_key"].startswith("source:")])
        before = self.files()
        self.ok(update, "--no-map", code=None)
        self.assertEqual(self.files(), before)
        # Another file moves the branch on; nobody recorded where the evidence of an older commit came from.
        self.forget()
        work = self.top / "desk-work"
        (work / "other.py").write_text("def stamp_price():\n    return 1\n", encoding="utf-8")
        git(work, "add", "other.py")
        git(work, "commit", "-qm", "other")
        git(work, "push", "-q", "origin", "main")
        self.ok(update, "--no-map", code=None)
        of_file = {json.loads(r["locator_json"])["path"]: branch_in(json.loads(r["anchor_json"])) for r in self.rows("evidence")}
        self.assertEqual(of_file, {"fees.py": "", "other.py": "main"})

    def rows_of(self, table: str) -> list[dict]:
        return SqlDumpCodec().parse_table(table, (self.kb / "dumps" / f"{table}.sql").read_text(encoding="utf-8"))

    def test_a_public_wiki_does_not_store_the_address_and_says_so_once(self) -> None:
        self.new_kb()
        self.ok(add_source, "fees", str(self.repository("desk")), "--kind", "code")
        self.forget()
        config = self.kb / "kb.toml"
        config.write_text(config.read_text(encoding="utf-8").replace('"private"', '"public"'), encoding="utf-8")
        out = self.ok(update, "--no-map", code=None)
        self.assertIn("the address of the repository of fees is not stored", out)
        self.assertNotIn(b"git.example.invalid", b"".join(self.files().values()))
        self.assertNotIn("is not stored", self.ok(update, "--no-map", code=None))

    def test_one_repository_is_named_once_and_two_with_each_piece(self) -> None:
        self.new_kb()
        self.ok(add_source, "fees", str(self.repository("desk")), "--kind", "code")
        self.ok(update, "--no-map", code=None)
        one = self.ok(answer, "parcel_fee", "--no-align")
        self.assertEqual(one.count("desk@main"), 1, one)
        self.assertEqual(self.ok(query, "parcel_fee").count("desk@main"), 1)
        self.ok(add_source, "stamps", str(self.repository("post", 3)), "--kind", "code")
        self.ok(add_source, "stamps-next", str(self.repository("mail", 4)), "--kind", "code", "--branch", "develop")  # two branches of one repository are one thing in a wiki
        self.ok(update, "--no-map", code=None)
        nodes = [n["id"] for n in self.rows("node") if n["type"] == "function"]
        self.assertEqual(sorted(nodes), ["fn.fees/fees.py::parcel_fee", "fn.stamps-next/fees.py::parcel_fee", "fn.stamps/fees.py::parcel_fee"])
        places = ("desk@main fees.py:1", "post@main fees.py:1", "mail@develop fees.py:1")
        for out in (self.ok(answer, "parcel_fee"), self.ok(query, "parcel_fee")):
            for place in places:
                self.assertIn(place, out)
        packet = json.loads(self.ok(answer, "parcel_fee", "--format", "json").partition("\nWARN")[0])
        said = {f["id"]: {e["read_from"] for e in f["evidence"]} for f in packet["facts"] if f["type"] == "function"}
        self.assertEqual(said, {"fn.fees/fees.py::parcel_fee": {"desk@main"}, "fn.stamps/fees.py::parcel_fee": {"post@main"}, "fn.stamps-next/fees.py::parcel_fee": {"mail@develop"}})


if __name__ == "__main__":
    unittest.main()
