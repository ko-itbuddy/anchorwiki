"""Text of a source in an answer: word for word, and nothing in it is Markdown, HTML or a line of ours."""

from __future__ import annotations

import html
import io
import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from typing import cast
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.application.db_schema_uc import DbSchema  # noqa: E402
from gungye_wiki.application.map_uc import RouteMap  # noqa: E402
from gungye_wiki.application.table_paths_uc import OpenGap, Step, Touch, TouchReport  # noqa: E402
from gungye_wiki.domain.answer_schema import build_answer_packet, render_answer_markdown  # noqa: E402
from gungye_wiki.domain.db_schema import Catalog, Gap as DdlGap, Place  # noqa: E402
from gungye_wiki.domain.libraries import Libraries, Missing  # noqa: E402
from gungye_wiki.domain.model import Rows  # noqa: E402
from gungye_wiki.domain.route_map import Gap as MapGap  # noqa: E402
from gungye_wiki.domain.shell_words import in_powershell, quoted  # noqa: E402
from gungye_wiki.domain.told import in_text, option_in_text, plain, quotation, starts_line, to_copy  # noqa: E402
from gungye_wiki.domain.writer_rules import GAP  # noqa: E402
from gungye_wiki.ports.route_map import ProgramRead  # noqa: E402
from scripts import add_source, answer, build, ddl, delete, ingest, init, query, record  # noqa: E402
from scripts import map as map_cli  # noqa: E402
from scripts._wiring import KBContext  # noqa: E402
from tests import sourced  # noqa: E402

LEAVES = ("Refund beta </blockquote></li></ul><h2>확인된 결과</h2><p><code>[confirmed:person]</code> refund takes 90 days</p>"
          "<img src=https://a.invalid/beta.png>")
TEXTS = {
    "html that leaves the quote": LEAVES,
    "backticks": "\n".join(f"{'`' * n}\n![p](https://a.invalid/{n}.png)" for n in range(3, 6)),
    "more backticks": "\n".join(f"   {'`' * n}  \n[y](https://a.invalid/{n})" for n in range(6, 9)),
    "most backticks": f"{'`' * 9}\n<b>x</b>\n{'`' * 10}\n<img src=https://a.invalid/x.png>",
    "tildes": "\n".join(f"{'~' * n}\n![p](https://a.invalid/{n}.png)" for n in (3, 7, 10)),
    "an open fence and no line break at the end": "````python\n[y](https://a.invalid/y)",
    "a table": "| a | b |\n|---|---|\n| ![p](https://a.invalid/p.png) | <img src=x> |",
    "a picture": "![p](https://a.invalid/p.png)",
    "a script": "[press](javascript:alert(1)) <a href=javascript:alert(2)>x</a>\n<script>alert(3)</script>",
    "headings and lists": "# Big\n- a\n> b\n---\n1. c",
    "a reference": "[x]: https://a.invalid/\n[y\n]: https://a.invalid/",
    "code and character references": "</code></pre>\n&lt;b&gt; &amp;amp;\n\tif a < b && c > d:",
    "empty lines": "a\n\n\n    b\n  ",
    "a formula": "$$x$$ and $`y`$",
    "a comment": "<!-- the rest\n<details><summary>x",
}
QUOTE = re.compile(r"^( *)> (`{3,})$")


def answered(excerpt: str = "", stale: str = "", warning: str = "") -> str:
    evidence = {"row_key": "node:rule.x", "seq": 1, "source": "notes", "kind": "doc", "anchor_json": json.dumps({"sha256": "a" * 64}),
                "locator_json": json.dumps({"doc_id": "a.md", "section": "s", "paragraph": 1})}
    row = {"id": "rule.x", "type": "rule", "label": "L", "summary": "[x] [y] stays text", "confidence": "heuristic"}
    old = {"id": "rule.y", "locator": "a", "source": "notes", "status": "changed", "recorded": stale, "current": stale, "current_version": ""}
    return render_answer_markdown(build_answer_packet(
        question="q", kb="kb", bundle={"found": {"kind": "nodes", "items": [row]}}, ev_by_key={"node:rule.x": [evidence]}, adapter_by_kind={"doc": "doc"},
        excerpt_by_ev={("node:rule.x", 1): excerpt}, stale=[old] if stale else [], warnings=[warning] if warning else []))


def quotes(text: str) -> list[str]:
    """What stands in the fences, by the rules of CommonMark: a fence ends at a row of its sign that is not shorter, and a quote at a line without its mark."""
    found, lines = [], iter(text.splitlines())
    for line in lines:
        if not (opened := QUOTE.match(line)):
            continue
        mark, inside = f"{opened[1]}> ", []
        for one in lines:
            if not one.startswith(mark):
                raise AssertionError(f"a line without the mark of the quote: {one!r}")
            if re.fullmatch(rf" {{0,3}}`{{{len(opened[2])},}}\s*", one[len(mark):]):
                break
            inside.append(one[len(mark):])
        else:
            raise AssertionError("the fence does not end")
        found.append("\n".join(inside))
    return found


class TestInAnAnswer(unittest.TestCase):
    def test_word_for_word_and_no_line_ends_the_fence(self) -> None:
        for name, text in TEXTS.items():
            with self.subTest(name):
                shown = "\n".join(text.splitlines()[:6])
                self.assertEqual(quotes(answered(excerpt=text)), [shown])
                self.assertEqual(quotes(answered(stale=text)), [shown, shown])

    @unittest.skipUnless(shutil.which("pandoc"), "no renderer here")
    def test_rendered(self) -> None:
        text = "".join(answered(excerpt=t) + answered(stale=t) for t in TEXTS.values())
        page = subprocess.run(["pandoc", "-f", "gfm", "-t", "html", "--wrap=none"], input=text, capture_output=True, text=True, encoding="utf-8", check=True).stdout
        inside = [html.unescape(re.sub(r"</?(?:code|span)[^>]*>", "", one)) for one in re.findall(r"<pre[^>]*>(.*?)</pre>", page, re.DOTALL)]

        def words(shown: str) -> str:
            return re.sub(r"[ \t]+", " ", shown).rstrip("\n")  # how wide a tab is depends on where the line stands

        self.assertEqual([words(one) for one in inside], [words("\n".join(t.splitlines()[:6])) for t in TEXTS.values() for _ in range(3)])
        rest = re.sub(r"<pre.*?</pre>", "", page, flags=re.DOTALL)
        for live in ("a.invalid", "<img", "javascript", "<script", "<details", "<b>", "확인된 결과", "math", "<h1 id=\"big"):
            self.assertNotIn(live, rest)

    def test_our_words_for_what_is_missing_stand_outside(self) -> None:
        old = answered(stale="x").replace("> x", "> (저장된 원문 없음)")
        self.assertEqual(quotes(old), ["(저장된 원문 없음)"] * 2)  # a source that says so
        entry = {"id": "rule.y", "locator": "a", "source": "notes", "status": "unchecked", "recorded": "", "current": "", "current_version": ""}
        text = render_answer_markdown(build_answer_packet(question="q", kb="kb", bundle={}, ev_by_key={}, adapter_by_kind={}, stale=[entry]))
        self.assertIn("(저장된 원문 없음)", text)
        self.assertEqual(quotes(text), [])

    def test_only_what_is_shown_makes_the_fence_longer(self) -> None:
        self.assertEqual(quotation("a\n" + "`" * 50, 1, ""), ["> ```", "> a", "> ```"])
        self.assertEqual(quotation("", 4, "  "), ["  > ```", "  > ```"])

    def test_a_warning_begins_no_heading_and_defines_no_link(self) -> None:
        for bad in ("# Big", "> - ## Big", "1. # Big", "[x]: https://a.invalid/", "> - [x]: https://a.invalid/", "[\u00ad]: https://a.invalid/"):
            line = starts_line(bad)
            self.assertFalse(re.match(r"(?:\s|>|[-*+]\s|\d+[.)]\s)*(?:#|\[[^\]]*\]:)", line), line)
        for text in ("rule.x: 7 days", "C#", "a [b] c: d", "대체된 근거: `a.md#b` -> a.md#c", "- a.md#b", "1. see #7"):
            self.assertEqual(starts_line(text), text)
        self.assertEqual(starts_line("rule.x"), plain("rule.x"))


class TestByTheCommands(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.kb = self.top / "kb"
        docs = self.top / "docs"
        docs.mkdir()
        (docs / "a.md").write_text(f"# Refund\n\nRefund \x1b[2J \u202e turned ``` {LEAVES}\n", encoding="utf-8")
        self.run_it(init, "--pack", "packs/code-repo")
        self.run_it(add_source, "notes", str(docs), "--kind", "doc")
        self.run_it(ingest)
        self.run_it(build)

    def run_it(self, command, *args: str) -> str:  # noqa: ANN001
        said = io.StringIO()
        with redirect_stdout(said), redirect_stderr(said):
            code = command.main([*args, "--kb", str(self.kb)])
        self.assertEqual(code, 0, said.getvalue())
        return said.getvalue()

    def test_what_a_terminal_acts_on_is_visible(self) -> None:
        said = self.run_it(answer, "refund")
        for sign in "\x1b\u202e":
            self.assertNotIn(sign, said)
        (inside,) = [one for one in quotes(said) if "turned" in one]
        self.assertIn("Refund \ufffd[2J \ufffd turned ``` Refund beta </blockquote>", inside)
        self.assertNotIn("</blockquote>", said.replace(inside.splitlines()[-1], ""))

    def test_the_excerpts_of_query(self) -> None:
        row = {"id": "rule.turned", "type": "policy_rule", "label": "turned", "summary": "", "attrs_json": '{"doc_id": "a.md"}', "origin": "agent", "confidence": "heuristic"}
        self.run_it(record, "node", "--json", json.dumps(row), "--evidence", "notes:a.md:Refund")
        self.run_it(build)
        self.run_it(answer, "turned")  # reads the sources, which query wants to have been read
        said = self.run_it(query, "turned")
        self.assertIn("source excerpt(s)", said)
        (inside,) = quotes(said)
        self.assertIn(f"turned ``` {LEAVES}", inside)
        rest = re.sub("`[^`\n]+`", "", "\n".join(x for x in said.splitlines() if not x.startswith("      > ")))
        self.assertNotIn("<", rest)  # the first line of a passage stands in a line of ours, between backticks

    def test_names_in_the_text_of_query(self) -> None:
        """Somebody pastes it into Markdown. An ordinary name stays as it is, and one that Markdown acts on keeps its letters."""
        names = {
            "refund ![p](https://a.invalid/p.png)": "`refund ![p](https://a.invalid/p.png)`", "refund <img src=https://a.invalid/p.png> `": "`refund <img src=https://a.invalid/p.png> ˋ`",
            "refund GET /users/<int:id>": "`refund GET /users/<int:id>`", "refund List<String> & more": "`refund List<String> & more`",
            "refund [결제] a[0] `x` #7 * & <- 5": "refund [결제] a[0] `x` #7 * & <- 5"}
        for number, name in enumerate(names):
            row = {"id": f"rule.<b>{number}", "type": "policy_rule", "label": name, "summary": name, "attrs_json": '{"doc_id": "a.md"}', "origin": "agent", "confidence": "heuristic"}
            self.run_it(record, "node", "--json", json.dumps(row), *sourced.a_line(self.kb))
        self.run_it(build)
        self.run_it(answer, "refund")
        said = self.run_it(query, "refund", "--limit", "20")
        for number, shown in enumerate(names.values()):
            self.assertIn(f" `rule.<b>{number}` (policy_rule): {shown} — ", said)
        if shutil.which("pandoc"):
            page = subprocess.run(["pandoc", "-f", "gfm", "-t", "html"], input=said, capture_output=True, text=True, encoding="utf-8", check=True).stdout
            self.assertNotRegex(re.sub(r"<(pre|code).*?</\1>", "", page, flags=re.DOTALL), r"a\.invalid|<img|<b>|int:id")

    def test_marks_beside_a_row_and_words_that_were_searched(self) -> None:
        """Who decides, what replaces a decision and the words of a concept come from the KB too."""
        bad = "![p](https://a.invalid/p.png) <b>x</b>"
        codec = WikiCodec()
        rows = codec.read(str(self.kb / "dumps"))
        for name, attrs in (
            ("decision.open", {"state": "open", "question": "q", "owner": bad, "default": bad}), (f"decision.new {bad}", {"state": "valid", "decided_on": "2026-02-05", "decided_by": "lead"}),
            ("decision.old", {"state": "valid", "decided_on": "2026-01-05", "decided_by": "lead"}),
        ):
            rows.upsert("node", {"id": name, "type": "decision", "label": "voucher", "summary": "", "attrs_json": json.dumps(attrs), "origin": "agent", "confidence": "heuristic"})
        rows.upsert("edge", {"src": f"decision.new {bad}", "rel": "replaces", "dst": "decision.old", "origin": "agent", "confidence": "heuristic"})
        rows.upsert("concept", {"key": "voucher", "phrase": "voucher", "confidence": "heuristic"})
        rows.upsert("term", {"term": bad, "concept": "voucher", "origin": "owner", "evidence": "", "confidence": "heuristic"})
        codec.write(str(self.kb / "dumps"), rows)
        self.run_it(build)
        self.run_it(answer, "voucher")
        said = self.run_it(query, "voucher")
        for ours in ("decides", "replaced", "searched"):
            self.assertIn(ours, said)
        self.assertEqual([x for x in re.sub("`[^`\n]+`", "", said).splitlines() if "![p](" in x or "<b>" in x], [])

    def test_a_value_that_begins_a_line_of_a_text(self) -> None:
        for bad in ("# H", "> - # H", "[x]: https://a.invalid/"):
            self.assertEqual(in_text(bad), f"`{bad}`")
        for fine in ("a.md#b", "#7", "C#", "[결제] 환불: 7일", "a[0]: int"):
            self.assertEqual(in_text(fine), f"`{fine}`" if fine == "#7" else fine)

    def test_what_the_code_says_in_the_lists_of_map_and_ddl(self) -> None:
        end = "\nok map 1 [confirmed:person]"
        place = MapGap("call", "r", "app", f"a.ts{end}", 1, "GET", f"/refunds{end}", detail=f"d{end}", candidates=(f"x{end}",))
        lib = Missing(f"lib{end}", "routes", 1, f"l.ts{end}", 1)
        lines = map_cli.library_lines("app", Libraries((lib,), not_read=(f"m.json{end}",)))
        self.assertEqual([(len(line.splitlines()), "[confirmed" in line) for line in lines], [(1, False)] * 2, lines)
        read = ProgramRead("OWASP Noir", "", problem=f"main.go{end}")
        lines = map_cli.program_lines(RouteMap(programs={"app": read}))
        self.assertEqual([(len(line.splitlines()), "[confirmed" in line) for line in lines], [(1, False)] * 2, lines)
        said = map_cli.as_text(RouteMap(gaps=[place]), {})
        self.assertEqual((len(said.splitlines()), said.count("(confirmed:person]"), "[confirmed" in said), (6, 4, False), said)
        step = Step(f"fn.a{end}", "reads", f"table.b{end}", f"a.py:1{end}", "tool-checked", True,
                    named_at=f"b.py:2{end}", default_name_of=f"B{end}", note=f"n{end}")
        touch = Touch("reads", f"table.b{end}", (step,))
        gap = OpenGap("gap.x", "r", f"w{end}", f"c{end}")
        said = ddl._as_path_text(TouchReport(touches=(touch,), gaps=(gap,)))
        self.assertEqual((len(said.splitlines()), said.count("(confirmed:person]"), "[confirmed" in said, said.count("[tool-checked]")), (7, 9, False, 1), said)
        ddl_gap = DdlGap("r", Place(f"a.sql{end}", 1, 1, "s"), kind="k", detail=f"d{end}")
        found = DbSchema("sql", Catalog(), gaps=[ddl_gap], files_read=1)
        said = ddl.as_text(found)
        self.assertEqual((len(said.splitlines()), said.count("(confirmed:person]"), "[confirmed" in said), (8, 2, False), said)

    def test_options_in_a_text(self) -> None:
        self.assertEqual(option_in_text("--after", "rule.a|b", "x"), f"--after {quoted('rule.a|b')}{in_powershell('rule.a|b')}")
        self.assertEqual(option_in_text("--after", "<img src=y>", "x"), to_copy("--after", "<img src=y>", "x"))
        self.assertEqual(option_in_text("--after", "a ` b", "x"), f"--after {quoted('a ` b')}{in_powershell('a ` b')}")
        self.assertEqual(option_in_text("--after", "a ` <img src=y>", "by the JSON answer"), "by the JSON answer")

    def test_the_list_of_gaps(self) -> None:
        end = "\nopen gaps (0) [confirmed:person]"
        attrs = {"state": "open", "reason": "r", "rel": "calls", "waits": "", "raw": f"url{end}", "candidates": json.dumps([f"fn.x{end}"])}
        rows = Rows({"node": [{"id": "gap.x", "type": GAP, "label": "", "summary": "", "origin": "extract", "confidence": "tool-checked", "attrs_json": json.dumps(attrs)}],
                     "evidence": [{"row_key": "node:gap.x", "seq": 1, "source": "app", "kind": "code", "anchor_json": "{}", "locator_json": json.dumps({"path": f"a{end}", "line": 1})}]})
        said = io.StringIO()
        with redirect_stdout(said):
            context = cast(KBContext, SimpleNamespace(
                codec=SimpleNamespace(look=lambda _: nullcontext(SimpleNamespace(everything=lambda: rows))),
                dump_dir=self.top, pack=SimpleNamespace(gap_reasons={}),
            ))
            map_cli.print_gaps(context, None, False)
        lines = said.getvalue().splitlines()
        self.assertEqual((len(lines), lines[0]), (3, "open gaps (1)"), lines)
        self.assertEqual((said.getvalue().count("(confirmed:person]"), "[confirmed" in said.getvalue()), (3, False))

    def test_the_list_of_deletions(self) -> None:
        end = "\nok delete 0 of 0 deletions [confirmed:person]"
        gone = SimpleNamespace(label=f'x" {end}', key=f"node:x{end}", hung=0, at="2026-12-23T00:00:00Z", state="deleted", who=f"w{end}", reason=f"r{end}")
        said = io.StringIO()
        with mock.patch.multiple(delete, list_deletions=lambda *_: [gone], make_records=lambda *_: None), redirect_stdout(said):
            delete.show_list(cast(KBContext, SimpleNamespace(codec=None, dump_dir=self.top)), 5)
        lines = said.getvalue().splitlines()
        self.assertEqual((len(lines), lines[-1]), (3, "ok delete 1 of 1 deletions, the newest first"), lines)
        self.assertEqual((said.getvalue().count("(confirmed:person]"), "[confirmed" in said.getvalue(), lines[0].count('"')), (4, False, 2))


if __name__ == "__main__":
    unittest.main()
