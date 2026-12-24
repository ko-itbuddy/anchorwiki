"""A fact whose original has changed: the old and the new text are shown, and each way on works as it is printed."""

from __future__ import annotations

import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for entry in (str(ROOT), str(ROOT / "tests")):
    if entry not in sys.path:
        sys.path.insert(0, entry)

import tests  # noqa: E402, F401 - settings of its own
from tests import in_program  # noqa: E402
from invented_keys import github_token  # noqa: E402
from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter  # noqa: E402
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter  # noqa: E402
from kagkit.domain.model import Anchor, Locator, Rows, Source  # noqa: E402
from kagkit.domain.redaction import MASK  # noqa: E402
from scripts import review  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from hosted import hosted_at  # noqa: E402
from test_fresh_read import GitKBCase, commit_push, git  # noqa: E402
from tests.hashes import read_of  # noqa: E402

THIRTY = "The refund window is thirty days."
FOURTEEN = "The refund window is fourteen days."
MONDAY = "Parcels leave on Monday."
RULES = f"# Refund rule\n\n{THIRTY}\n\n# Delivery\n\n{MONDAY}\n"
RATES = "def rate(x):\n    base = x\n    return base\n"


def _words(command: str) -> list[str]:
    """As the shell reads it that the command is written for: on Windows PowerShell, where a backslash is a letter."""
    if os.name != "nt":
        return shlex.split(command)
    return [quoted.replace("''", "'") if quoted else bare for quoted, bare in re.findall(r"'((?:[^']|'')+)'|([^\s']+)", command)]


def _shop(tmp: Path) -> None:
    """The first commit, then the files of the shop, pushed by the author and pulled by the user."""
    GitKBCase.start(tmp)
    with hosted_at(tmp):
        commit_push(tmp / "author", {"code/rates.py": RATES, "docs/rules.md": RULES}, "change")
        git(tmp / "user", "pull", "-q", "origin", "main")


class WikiCase(GitKBCase):
    """A confirmed or new row on a document or a function of an invented shop, and the change of its original."""

    start = staticmethod(_shop)

    def setUp(self) -> None:
        super().setUp()
        self.register()

    def _write_kb_toml(self, pack: Path) -> None:  # the format of a new KB, which keeps deletions
        (self.kb / "kb.toml").write_text(f'pack = "{pack.as_posix()}"\nstore = "sqlite"\ncodec = "sqldump-4"\ncache = "null"\n', encoding="utf-8")

    def publish(self, files: dict[str, str]) -> None:
        commit_push(self.author, files, "change")
        git(self.user, "pull", "-q", "origin", "main")

    def record(self, row: dict, *evidence: str) -> str:
        args = ["node", "--json", json.dumps(row)]
        for place in evidence:
            args += ["--evidence", place]
        self.ok("record", *args)
        return f"node:{row['id']}"

    def rule(self, *places: str, name: str = "rule.refund", summary: str = "a refund can be asked for in time") -> str:
        row = {"id": name, "type": "policy_rule", "label": name, "summary": summary, "origin": "agent",
               "confidence": "heuristic", "attrs_json": json.dumps({"doc_id": "rules.md"})}
        return self.record(row, *(places or ("guide:rules.md:Refund rule",)))

    def function(self) -> str:
        row = {"id": "fn.rate", "type": "function", "label": "rate", "summary": "gives the rate back", "origin": "agent",
               "confidence": "heuristic", "attrs_json": json.dumps({"path": "rates.py", "symbol": "rate"})}
        return self.record(row, "app:rates.py:1-3")

    def confirm(self, key: str) -> None:
        self.ok("review", "add", "--row-key", key, *read_of(self.kb, key), "--verdict", "pass", "--reason", "read")
        self.ok("promote", key)

    def changed(self, *args: str) -> dict:
        out = self.ok("review", "changed", *args)
        return json.loads(out) if out.startswith("{") else {"rows": [], "said": out}

    def only(self, key: str) -> dict:
        rows = self.changed("--row-key", key)["rows"]
        self.assertEqual([row["row_key"] for row in rows], [key])
        return rows[0]

    def run_printed(self, command: str, **values: str) -> subprocess.CompletedProcess[str]:
        """The command of a way, as a person pastes it; a part in angle brackets is what they fill in."""
        words = _words(command)
        self.assertEqual(words[:2], ["uv", "run"])
        words = [values.get(word, word) for word in words[2:]]
        self.assertFalse([word for word in words if word.startswith("<")], command)
        env = dict(os.environ, TMPDIR=str(self.scratch), TEMP=str(self.scratch), TMP=str(self.scratch))
        self.assertEqual(Path(words[0]).parent, Path("scripts"), command)
        return in_program.start(Path(words[0]).name, words[1:], env)

    def done(self, command: str, **values: str) -> str:
        cp = self.run_printed(command, **values)
        self.assertEqual(cp.returncode, 0, f"{command}: {cp.stdout}{cp.stderr}")
        return cp.stdout

    def stored(self) -> Rows:
        ctx = load_kb_context(str(self.kb), sources="skip")
        return ctx.codec.read(str(ctx.dump_dir))

    def evidence_of(self, key: str) -> list[dict]:
        return [ev for ev in self.stored().table("evidence") if ev["row_key"] == key]

    def confirmed_then_changed(self, after: str = RULES.replace(THIRTY, FOURTEEN)) -> str:
        key = self.rule()
        self.confirm(key)
        self.publish({"docs/rules.md": after})
        self.ok("refresh")
        return key

    def confirm_after(self, key: str, commands: list[str]) -> None:
        show, write = commands
        row = self.done(show).strip()
        self.done(write, **{"<that row>": row})
        item = json.loads(self.ok("review", "next", "--row-key", key))
        self.assertEqual(item["row_key"], key)
        self.confirm(key)

    def confidence(self, key: str) -> str:
        return self.stored().get("node", (key[5:],))["confidence"]

    def refused(self, key: str, *args: str) -> str:
        row = self.ok("record", "show", "--row", key).strip()
        before = self.dumps()
        cp = self.cli("record", "node", "--json", row, *args)
        self.assertEqual(cp.returncode, 1, cp.stdout + cp.stderr)
        self.assertEqual(self.dumps(), before)
        return cp.stderr


class ShownTest(WikiCase):
    def test_a_sentence_of_a_document_in_git(self) -> None:
        key = self.rule()
        day = git(self.author, "log", "-1", "--format=%cs")
        self.publish({"docs/rules.md": RULES.replace(THIRTY, FOURTEEN)})
        piece = self.only(key)["changed"][0]
        self.assertEqual((piece["then"], piece["now"], piece["then_day"]), (THIRTY, FOURTEEN, day))
        self.assertEqual((piece["seq"], piece["source"], piece["kind"], piece["place"]), (1, "guide", "doc", "guide:rules.md#Refund rule:1"))
        self.assertIn("changed", piece["why"])

    def test_a_document_in_a_folder_without_git(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "note.md").write_text(f"# Refund rule\n\n{THIRTY}\n", encoding="utf-8")
        self.ok("add_source", "plain", str(plain), "--kind", "doc")
        for script in ("fetch", "ingest"):
            self.ok(script)
        key = self.rule("plain:note.md:Refund rule")
        (plain / "note.md").write_text(f"# Refund rule\n\n{FOURTEEN}\n", encoding="utf-8")
        piece = self.only(key)["changed"][0]
        self.assertEqual((piece["then"], piece["then_day"], piece["now"]), ("", "", FOURTEEN))
        self.assertIn("cannot be read", piece["then_note"])

    def test_a_line_of_a_function(self) -> None:
        key = self.function()
        day = git(self.author, "log", "-1", "--format=%cs")
        self.publish({"code/rates.py": RATES.replace("base = x", "base = x + 1")})
        piece = self.only(key)["changed"][0]
        self.assertEqual((piece["then"], piece["then_day"]), (RATES.rstrip("\n"), day))
        self.assertEqual(piece["now"], RATES.replace("base = x", "base = x + 1").rstrip("\n"))
        self.assertTrue(piece["place"].startswith("app:rates.py:1") and "@" not in piece["place"], piece["place"])

    def test_a_commit_that_is_not_there_gives_no_text_of_now(self) -> None:
        src = Source("app", "code", str(self.user / "code"), "main", "{}")
        loc = Locator("code", {"path": "rates.py", "line": 1, "line_end": 3})
        sha = hashlib.sha256(RATES.rstrip("\n").encode()).hexdigest()
        adapter = CodeEvidenceAdapter()
        here = adapter.anchor(src, loc).data["commit"]
        self.assertEqual(adapter.text_then(src, loc, Anchor("code", {"commit": here, "sha256": sha}))[0], RATES.rstrip("\n"))
        self.assertIsNone(adapter.text_then(src, loc, Anchor("code", {"commit": "0" * 40, "sha256": sha})))
        self.assertIsNone(adapter.text_then(src, loc, Anchor("code", {"commit": here, "sha256": "0" * 64})))
        self.assertIsNone(adapter.text_then(src, loc, Anchor("code", {"sha256": sha})))
        doc = Source("guide", "doc", str(self.user / "docs"), None, "{}")
        where = Locator("doc", {"doc_id": "rules.md", "section": "Refund rule", "paragraph": 1})
        self.assertIsNone(DocEvidenceAdapter().text_then(doc, where, Anchor("doc", {"sha256": "0" * 64})))

    def test_a_file_that_is_gone(self) -> None:
        key = self.rule()
        (self.author / "docs" / "rules.md").unlink()
        self.publish({"docs/other.md": "# Other\n\nNothing about it.\n"})
        row = self.only(key)
        self.assertEqual((row["changed"][0]["now"], row["changed"][0]["then"]), (None, THIRTY))
        self.assertEqual(sorted(row["ways"]), ["no_longer_true", "stands_elsewhere"])

    def test_of_two_pieces_only_the_changed_one_is_listed(self) -> None:
        key = self.rule("guide:rules.md:Refund rule", "guide:rules.md:Delivery")
        self.publish({"docs/rules.md": RULES.replace(THIRTY, FOURTEEN)})
        row = self.only(key)
        self.assertEqual([p["seq"] for p in row["changed"]], [1])
        self.confirm_after(key, row["ways"]["still_true"])
        kept = self.evidence_of(key)
        self.assertEqual(len(kept), 2, kept)

    def test_rows_of_a_tool_are_counted_and_a_key_is_masked(self) -> None:
        secret = github_token()
        self.publish({"docs/rules.md": RULES.replace(THIRTY, f"The token is {secret} today.")})
        key = self.rule()
        self.publish({"docs/rules.md": RULES, "code/app.py": "def apply_refund(amount):\n    return amount - 1\n"})
        out = self.ok("review", "changed")
        self.assertNotIn(secret, out)
        shown = json.loads(out)
        self.assertEqual([row["row_key"] for row in shown["rows"]], [key])
        self.assertIn(MASK, shown["rows"][0]["changed"][0]["then"])
        self.assertGreater(shown["rows_of_tools_left_out"], 0)
        self.assertNotIn("origin", json.dumps(shown["rows"]))

    def test_long_texts_are_cut_and_the_rest_is_counted(self) -> None:
        long = "word " * 700
        self.publish({"docs/rules.md": RULES.replace(THIRTY, long.strip())})
        first, second = self.rule(), self.rule("guide:rules.md:Delivery", name="rule.delivery")
        self.publish({"docs/rules.md": RULES.replace(THIRTY, FOURTEEN).replace(MONDAY, "Parcels leave on Friday.")})
        shown = self.changed("--limit", "1")
        self.assertEqual(([row["row_key"] for row in shown["rows"]], shown["rows_not_shown"]), ([second], 1))
        then = self.only(first)["changed"][0]["then"]
        self.assertLess(len(then), 2100)
        self.assertIn("cut", then)

    def test_nothing_changed(self) -> None:
        self.rule()
        self.assertEqual(self.ok("review", "changed").strip(), "ok review changed none")


class ActedTest(WikiCase):
    def test_still_true(self) -> None:
        key = self.confirmed_then_changed()
        self.assertIn("none", self.ok("review", "next", "--row-key", key))
        row = self.only(key)
        ways = row["ways"]
        self.assertEqual(row.get("ways_are_for"), "PowerShell" if os.name == "nt" else None)
        self.assertNotIn("PowerShell", str(ways))  # a program runs these as they stand
        self.confirm_after(key, ways["still_true"])
        self.assertIn("confirmed", self.confidence(key))
        self.assertEqual(len(self.evidence_of(key)), 1)
        said = self.ok("review", "changed")
        self.assertTrue(said.startswith("ok review changed none"), said)  # only the row of the document itself waits for update.py

    def test_still_true_for_a_function(self) -> None:
        key = self.function()
        self.confirm(key)
        self.publish({"code/rates.py": RATES.replace("base = x", "base = x + 1")})
        self.ok("refresh")
        self.confirm_after(key, self.only(key)["ways"]["still_true"])
        self.assertEqual(len(self.evidence_of(key)), 1)

    def test_says_something_else(self) -> None:
        key = self.confirmed_then_changed()
        show, write = self.only(key)["ways"]["says_something_else"]
        row = json.loads(self.done(show))
        row["summary"] = "a refund can be asked for within fourteen days"
        self.done(write, **{"<that row, corrected>": json.dumps(row)})
        item = json.loads(self.ok("review", "next", "--row-key", key))
        self.assertEqual(item["row"]["summary"], row["summary"])
        self.confirm(key)

    def test_stands_elsewhere(self) -> None:
        key = self.confirmed_then_changed(RULES.replace(THIRTY, "See the terms.") + f"\n# Terms\n\n{THIRTY}\n")
        show, write = self.only(key)["ways"]["stands_elsewhere"]
        row = self.done(show).strip()
        self.done(write, **{"<that row>": row, "<new place>": "guide:rules.md:Terms"})
        stored = self.evidence_of(key)
        self.assertEqual(len(stored), 1, stored)
        self.assertIn("Terms", str(stored[0]["locator_json"]))
        self.assertIn("heuristic", self.confidence(key))
        self.confirm(key)

    def test_no_longer_true(self) -> None:
        key = self.confirmed_then_changed()
        command = self.only(key)["ways"]["no_longer_true"][0]
        before = self.dumps()
        self.assertIn("preview", self.done(command, **{"<why>": "the rule was dropped"}))
        self.assertEqual(self.dumps(), before)

    def test_instead_of_takes_a_changed_piece_and_old_reviews_no_longer_count(self) -> None:
        key = self.rule()
        self.confirm(key)
        self.publish({"docs/rules.md": RULES.replace(THIRTY, FOURTEEN)})
        row = self.ok("record", "show", "--row", key).strip()
        self.ok("record", "node", "--json", row, "--evidence", "guide:rules.md:Delivery", "--instead-of", "1")
        stored = self.evidence_of(key)
        self.assertEqual(len(stored), 1, stored)
        self.assertIn("Delivery", str(stored[0]["locator_json"]))
        self.assertIn("heuristic", self.confidence(key))
        self.assertEqual(json.loads(self.ok("review", "next", "--row-key", key))["next_round"], 2)

    def test_evidence_that_holds_is_never_taken_away(self) -> None:
        key = self.rule()
        self.assertIn("still says", self.refused(key, "--evidence", "guide:rules.md:Delivery", "--instead-of", "1"))
        self.assertIn("no evidence with number 7", self.refused(key, "--evidence", "guide:rules.md:Delivery", "--instead-of", "7"))
        self.publish({"docs/rules.md": "# Start\n\nRead on.\n\n" + RULES})
        self.assertIn("still says", self.refused(key, "--evidence", "guide:rules.md:Delivery", "--instead-of", "1"))
        fn = self.function()
        self.publish({"code/rates.py": "# rates\n\n\n" + RATES})  # the same lines, further down
        self.assertIn("still says", self.refused(fn, "--evidence", "guide:rules.md:Delivery", "--instead-of", "1"))

    def test_one_piece_that_holds_refuses_the_whole_write(self) -> None:
        key = self.rule("guide:rules.md:Refund rule", "guide:rules.md:Delivery")
        self.publish({"docs/rules.md": RULES.replace(THIRTY, FOURTEEN)})
        said = self.refused(key, "--evidence", "guide:rules.md:Refund rule", "--instead-of", "1", "--instead-of", "2")
        self.assertIn("piece 2 still says", said)

    def test_a_source_that_cannot_be_read(self) -> None:
        plain = self.tmp / "plain"
        plain.mkdir()
        (plain / "note.md").write_text(f"# Refund rule\n\n{THIRTY}\n", encoding="utf-8")
        self.ok("add_source", "plain", str(plain), "--kind", "doc")
        for script in ("fetch", "ingest"):
            self.ok(script)
        key = self.rule("plain:note.md:Refund rule")
        shutil.rmtree(plain)
        self.assertIn("cannot be compared", self.refused(key, "--evidence", "guide:rules.md:Delivery", "--instead-of", "1"))
        shown = self.ok("review", "changed")
        self.assertTrue(shown.startswith("ok review changed none"), shown)
        self.assertIn(f"not compared: {key}", shown)

    def test_instead_of_goes_with_evidence_of_a_node_or_edge(self) -> None:
        key = self.rule()
        row = self.ok("record", "show", "--row", key).strip()
        for args in (("node", "--json", row, "--instead-of", "1"),
                     ("term", "--json", "{}", "--evidence", "guide:rules.md:Delivery", "--instead-of", "1")):
            self.assertEqual(self.cli("record", *args).returncode, 2, args)

    def test_next_and_add_name_the_command(self) -> None:
        key = self.confirmed_then_changed()
        said = f"see the old and the new text and what can be done: uv run scripts/review.py changed --row-key {key} --kb "
        self.assertIn(said, self.ok("review", "next", "--row-key", key))
        cp = self.cli("review", "add", "--row-key", key, *read_of(self.kb, key), "--verdict", "pass", "--reason", "read")
        self.assertEqual(cp.returncode, 1)
        self.assertIn("evidence is changed at the source", cp.stderr)
        self.assertEqual(cp.stderr.count(said), 1, cp.stderr)
        other = self.rule("guide:rules.md:Delivery", name="rule.delivery")
        self.assertNotIn("review.py changed", self.ok("review", "next", "--row-key", other))

    def test_next_alone_reads_no_original(self) -> None:
        self.confirmed_then_changed()
        self.rule("guide:rules.md:Delivery", name="rule.delivery")
        with mock.patch.object(review, "make_evidence_adapters", side_effect=AssertionError("an original was read")):
            self.assertEqual(review.main(["next", "--kb", str(self.kb)]), 0)

    def test_update_names_the_command_once(self) -> None:
        for name in ("rule.refund", "rule.delivery"):
            self.confirm(self.rule("guide:rules.md:Refund rule", name=name))
        self.publish({"docs/rules.md": RULES.replace(THIRTY, FOURTEEN)})
        out = self.cli("update", "--no-map").stdout  # its check then fails on the two rows that are not confirmed any more
        self.assertEqual(out.count("no longer confirmed, its text changed"), 2, out)
        said = "what they said and say now: uv run scripts/review.py changed --kb "
        self.assertEqual(out.count(said), 1, out)
        self.assertGreater(out.index(said), out.rindex("no longer confirmed, its text changed"))


if __name__ == "__main__":
    unittest.main()
