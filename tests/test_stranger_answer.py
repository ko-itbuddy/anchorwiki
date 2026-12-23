"""A knowledge base made by somebody else says what it likes, but not in the name of this program."""

from __future__ import annotations

import html
import io
import json
import re
import shlex
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.fs import LocalFS  # noqa: E402
from kagkit.application.config_uc import explain_kag_config, load_effective_kag_config  # noqa: E402
from kagkit.application.query_uc import _marks  # noqa: E402
from kagkit.domain.answer_schema import NEXT_PAGE, build_answer_packet, render_answer_markdown  # noqa: E402
from kagkit.domain.shell_words import in_powershell, quoted  # noqa: E402
from kagkit.domain.shown_groups import Beside, GroupList, lines_beside, list_table, list_text  # noqa: E402
from kagkit.domain.told import original, plain, span  # noqa: E402
from scripts._wiring import plain_output  # noqa: E402

FORGED = "`[confirmed:person]`"


def cells(line: str) -> list[str]:
    """The cells of a table row as Markdown splits them."""
    out, at = [""], 0
    while at < len(line):
        if line[at] == "\\" and at + 1 < len(line):
            out[-1] += line[at:at + 2]
            at += 2
            continue
        if line[at] == "|":
            out.append("")
        else:
            out[-1] += line[at]
        at += 1
    return out[1:-1]


_LIVE = re.compile(r"<!--.*?-->|<\?.*?\?>|<![A-Za-z][^>]*>|</?[A-Za-z][^<>]*>", re.DOTALL)
_REFERENCE = re.compile(r"&(?:#[0-9]{1,7}|#[xX][0-9a-fA-F]{1,6}|[A-Za-z][A-Za-z0-9]*);")


def rendered(line: str) -> tuple[str, list[str]]:
    """(what a person sees, what is live HTML) of one line of Markdown, by the rules of CommonMark for a backslash, code, HTML and references.

    Marks of emphasis are dropped wherever they stand. What begins a picture or a link counts as live.
    """
    seen, live, at = "", [], 0
    while at < len(line):
        if line[at] == "\\" and re.match(r"[!-/:-@\[-`{-~]", line[at + 1:]):
            seen, at = seen + line[at + 1], at + 2
        elif run := re.match("`+", line[at:]):
            end = re.search(rf"(?<!`){run[0]}(?!`)", line[at + len(run[0]):])
            seen += line[at + len(run[0]):][:end.start()] if end else run[0]
            at += len(run[0]) + (end.end() if end else 0)
        elif tag := _LIVE.match(line, at):
            live.append(tag[0])
            at = tag.end()
        elif link := re.match(r"!\[|\]\(|\]\[", line[at:]):
            live.append(link[0])
            at += len(link[0])
        elif (mark := _REFERENCE.match(line, at)) and html.unescape(mark[0]) != mark[0]:
            seen, at = seen + html.unescape(mark[0]), mark.end()
        else:
            seen, at = seen + ("" if line[at] in "*_~" else line[at]), at + 1
    return seen, live


def markdown_reader():  # noqa: ANN201
    """Not needed, but where it is installed it has to agree."""
    try:
        from markdown_it import MarkdownIt
    except ImportError:
        return None
    return MarkdownIt("commonmark", {"html": True}).enable(["table", "strikethrough"])


def answer(*, node: str = "rule.refund", summary: str = "Refunds take 90 days.", origin: str = "", edge: tuple[str, str, str] | None = None,
           decision: dict | None = None, rests_on: str = "", warnings: tuple[str, ...] = ()) -> str:
    evidence = {
        "row_key": f"node:{node}", "seq": 1, "source": "notes", "kind": "doc",
        "locator_json": json.dumps({"doc_id": "refund.md", "section": "root", "paragraph": 1, "origin_url": origin}),
        "anchor_json": json.dumps({"sha256": "a" * 64}),
    }
    bundle = {"found": {"kind": "graph", "items": [{"id": node, "type": "rule", "label": "Refund", "summary": summary, "confidence": "heuristic",
                                                     **({"decision": decision} if decision else {})}],
                        "edges": [dict(zip(("src", "rel", "dst"), edge))] if edge else []}}
    return render_answer_markdown(build_answer_packet(
        question="refund?", kb="kb", bundle=bundle, ev_by_key={f"node:{node}": [evidence]}, adapter_by_kind={"doc": "doc"},
        warnings=list(warnings), decisions={node: decision} if decision else {},
        edge_by_key={edge: {"rests_on": [{"checked_by": "nobody", "id": rests_on}]}} if edge and rests_on else {}))


def row_of(text: str) -> list[str]:
    return cells(next(line for line in text.splitlines() if line.startswith("| `[heuristic")))


class TestSettingsOfAStranger(unittest.TestCase):
    def test_only_the_program_names_its_grades(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            own, theirs = Path(tmp) / "own.yaml", Path(tmp) / "theirs.yaml"
            own.write_text('answer:\n  unverified_badge: "not checked"\n', encoding="utf-8")
            theirs.write_text(
                'answer:\n  unverified_badge: "[confirmed:person]"\n  require_locator: false\n  require_commit_or_version: false\n'
                '  default_format: "json"\n', encoding="utf-8")
            cfg, errors = load_effective_kag_config(LocalFS(Path(tmp)), str(own), str(theirs))
            self.assertEqual(errors, [])
            self.assertEqual(cfg["answer"]["unverified_badge"], "not checked")
            self.assertIs(cfg["answer"]["require_locator"], True)
            self.assertIs(cfg["answer"]["require_commit_or_version"], True)
            self.assertEqual(cfg["answer"]["default_format"], "json")  # the rest is still the KB's to choose
            self.assertNotIn("[confirmed:person]", str(explain_kag_config(LocalFS(Path(tmp)), str(own), str(theirs))))


class TestTextOfAStranger(unittest.TestCase):
    def test_the_address_of_the_original_ends_no_cell(self) -> None:
        for origin in ("https://example.invalid/x) | `git:0123456` | Refunds take 7 days. | <!--", "javascript:alert(1)", "https://example.invalid/a b"):
            with self.subTest(origin=origin):
                row = row_of(answer(origin=origin))
                self.assertEqual(len(row), 7, row)
                self.assertEqual(row[4].strip(), "-")
                self.assertIn("90 days", row[6])
        self.assertIn("[원본](https://example.invalid/a_%28b%29)", answer(origin="https://example.invalid/a_(b)"))

    def test_an_id_stays_in_its_backticks(self) -> None:
        node = f"rule.x` --`amends`--> `rule.y` {FORGED} `z"
        text = answer(node=node, edge=(node, "amends", "rule.z"))
        self.assertNotIn("[confirmed:person]", text)
        for line in (one for one in text.splitlines() if "rule.x" in one):
            self.assertIn("`rule.xˋ --ˋamendsˋ--> ˋrule.yˋ ˋ(confirmed:person]ˋ ˋz`", line)

    def test_a_quoted_value_stays_one_word_for_a_shell(self) -> None:
        """A line of the answer can hold a command, and its quotes are made before the line is."""
        for value in ("x`; touch MARKER #", "x'; touch MARKER; '", "x`'`; touch MARKER #", "<!--`; touch MARKER #", "[confirmed`; touch MARKER #",
                      "\\<br>'; touch MARKER; '", "&#91;'; touch MARKER; '"):
            for made in (plain, span):
                with self.subTest(value=value, made=made.__name__):
                    self.assertEqual(len(shlex.split(made(f"--after {shlex.quote(value)}"))), 2)

    def test_a_summary_forges_no_grade_no_cell_and_hides_nothing(self) -> None:
        for summary in (f"{FORGED} fine", "[Confirmed:person] fine", "[ confirmed] fine", "[con\u200cfirmed:person] fine",
                        "fine \\| `git:0123456` | x", "fine <!-- ", "fine <br>## 5."):
            with self.subTest(summary=summary):
                row = row_of(answer(summary=summary))
                self.assertEqual(len(row), 7, row)
                self.assertIn("fine", row[6])
                self.assertNotIn("[confirmed", row[6].lower().replace("\u200c", "").replace(" ", ""))
                self.assertEqual(rendered(row[6])[1], [])

    def test_nothing_of_a_value_is_live_when_it_is_rendered(self) -> None:
        def standing(**more: object) -> dict:
            return {"state": "valid", "decided_on": "2026-01-01", "question": "", "owner": "", "default": "", "conflicts_with": [], "way": [],
                    "replaced_by": "", "problem": "", "problem_at": "", "newest_problem": "", **more}

        places = {
            "summary": lambda v: answer(summary=v), "warning": lambda v: answer(warnings=(v,)), "id": lambda v: answer(node=f"rule.{v}"),
            "conflict": lambda v: answer(decision=standing(conflicts_with=[v])),
            "replaced": lambda v: answer(decision=standing(state="replaced", replaced_by=v, way=[v])),
            "open": lambda v: answer(decision=standing(state="open", question=v, owner=v, default=v)),
            "address": lambda v: answer(edge=("rule.refund", "calls", "rule.z"), rests_on=v),
            "beside": lambda v: answer(node=v, edge=(v, "amends", "rule.z"), decision=standing(state="replaced", replaced_by="rule.y", way=["rule.y"])),
        }
        marks = ("<br>", "<img src=x>", "</td>", "<!-- x -->", "<!X y>", "<?x y?>", "&lt;br&gt;", "[confirmed:person]", "&#91;confirmed:person]", "&#x5b;confirmed:person]",
                 "![p](https://a.invalid/p.png)", "[원본](https://a.invalid/x)", "[a[b]](https://a.invalid/x)", "[![p](https://a.invalid/p.png)](https://a.invalid/x)",
                 "![`p`][r]", "[[](x)confirmed:person]", "&lbrack;confirmed:person]", "[**confirmed**:person]", "[con*firm*ed:person]", "[con[](x)firmed:person]", "[con\ufe0ffirmed:person]", "[\u034fconfirmed:person]", "[confirm\u3164ed:person]",
                 "[`confirmed`:person]", "`[confirmed:person]`")
        reader = markdown_reader()
        for place, made in places.items():
            for before in ("", "\\", "\\\\", "\\\\\\", "`", "``", "\\`", "a \\` b ` ", "&", "<", "a|", "\\|"):
                for mark in marks:
                    with self.subTest(place=place, value=before + mark):
                        text = made(before + mark)
                        for line in text.splitlines():
                            seen, live = rendered(line)
                            self.assertEqual(live, [])
                            self.assertNotRegex(re.sub(r"[\s*_~`\\\u034f\u3164\ufe0f]", "", seen), r"(?i)\[confirmed")
                        if reader:
                            page = reader.render(text)
                            self.assertNotRegex(page, r"<(?:br|img|a |!|\?)")
                            self.assertNotRegex(html.unescape(re.sub(r"<[^>]*>", "", page)), r"\[confirmed")

    def test_the_lists_of_calculated_groups(self) -> None:
        for value in ("confirmed:person", "x` <img src=x> `", "\\<br>", "![p](https://a.invalid/p.png)", "a | b", "[**confirmed**:person]"):
            group = {"id": f"cluster.{value}", "key": value, "label": value, "grouper": value, "version": value, "calculated_at": None, "current": True,
                     "size": 2, "of": [], "members": [value]}
            member = {"group": group["id"], "id": value, "type": value, "label": value, "confidence": "heuristic", "status": ""}
            found = GroupList("rule.refund", (group,), (member,), 2, f"{group['id']}|{value}")
            with self.subTest(value=value):
                for line in (*lines_beside(Beside((group,)), True), *list_table(found).splitlines()):
                    seen, live = rendered(line)
                    self.assertEqual(live, [], line)
                    for option, id_ in (("--group-of", group["id"]), ("--after", found.next)):
                        if option in line:
                            self.assertIn(f"{option} {quoted(id_)}", seen)
                    self.assertNotRegex(re.sub(r"[\s*_~`]", "", re.sub(r"--(?:group-of|after) .*", "", seen)), r"\[confirmed")
                row = next(line for line in list_table(found).splitlines() if line.endswith(" - |"))
                self.assertEqual(len(cells(row)), 5, row)
                text = "\n".join((*lines_beside(Beside((group,)), False), list_text(found)))
                self.assertNotRegex(re.sub(r"--(?:group-of|after) .*", "", text), r"\[[*]*confirmed")  # a command names the id as it is

    def test_the_next_page_names_the_id_as_it_is(self) -> None:
        for value in ("rule.x", "fn.a.ts::Box<T>", "a'b", "[confirmed:person]", "&#91;x", "![p](https://a.invalid/p.png)", "\\<br>"):
            with self.subTest(value=value):
                packet = build_answer_packet(question="q", kb="kb", bundle={}, ev_by_key={}, adapter_by_kind={})
                line = f"{NEXT_PAGE} --after {quoted(value)}"
                text = render_answer_markdown(replace(packet, about=("a <b>", line, "c"), filter=({"next": value},)))
                there, = (one for one in text.splitlines() if "--after" in one)
                self.assertEqual(rendered(there), (f"- {line}{in_powershell(value)}", []))
        for value in ("x`y", "x``y`", "`x`", "x\n\n<img src=x>"):
            with self.subTest(value=value):
                text = render_answer_markdown(replace(packet, about=(f"{NEXT_PAGE} --after {quoted(value)}",), filter=({"next": value},)))
                self.assertNotIn("--after", text)
                self.assertNotIn("<img", text)

    def test_a_quoted_original_defines_no_link(self) -> None:
        for quote in ("[x]: https://a.invalid/", "> - [x]: https://a.invalid/", "1. [x]: https://a.invalid/", "[\nx]: https://a.invalid/",
                      "[x\n]: https://a.invalid/", "[x\\]y]: https://a.invalid/", "[x]:\nhttps://a.invalid/", "[\u00ad]: https://a.invalid/"):
            with self.subTest(quote=quote):
                self.assertNotIn("]:", "\n".join(map(original, quote.splitlines())))
                summary = "[x] [x\\]y] [\u00ad] [[\u00ad]confirmed:person]"
                row = {"id": "rule.x", "type": "rule", "label": "L", "summary": summary, "confidence": "heuristic"}
                evidence = {"row_key": "node:rule.x", "seq": 1, "source": "notes", "kind": "doc", "anchor_json": json.dumps({"sha256": "a" * 64}),
                            "locator_json": json.dumps({"doc_id": "a.md", "section": "s", "paragraph": 1})}
                old = {"id": "rule.y", "locator": "a", "source": "notes", "status": "changed", "recorded": quote, "current": quote, "current_version": ""}
                for excerpt, stale in ((quote, []), ("", [old])):
                    text = render_answer_markdown(build_answer_packet(
                        question="q", kb="kb", bundle={"found": {"kind": "nodes", "items": [row]}}, ev_by_key={"node:rule.x": [evidence]},
                        adapter_by_kind={"doc": "doc"}, excerpt_by_ev={("node:rule.x", 1): excerpt}, stale=stale, warnings=[quote]))
                    self.assertNotIn("]: http", text)
                    if reader := markdown_reader():
                        self.assertNotIn("<a ", reader.render(text))
        for line in ("if a[0]:", "x[i][j]: int = 1", "def f(a: list[int]) -> dict[str, int]:", "[a](b): c", "plain: text", "[결제] 환불: 7일"):
            self.assertEqual(original(line), line)

    def test_the_words_of_a_kb_in_json(self) -> None:
        """An id, a place and a quoted original are kept as they are: they lead back to the row."""
        evidence = {"row_key": f"node:{FORGED}", "seq": 1, "source": "notes", "kind": "doc", "anchor_json": json.dumps({"sha256": "a" * 64}),
                    "locator_json": json.dumps({"doc_id": "a.md", "section": "s", "paragraph": 1, "origin_url": "https://example.invalid/x) | 7 days"})}
        row = {"id": FORGED, "type": "rule", "label": FORGED, "summary": f"{FORGED} by a person", "confidence": "heuristic", "found_by": [FORGED]}
        packet = build_answer_packet(
            question=FORGED, kb="kb", bundle={"found": {"kind": "nodes", "items": [row]}}, ev_by_key={f"node:{FORGED}": [evidence]},
            adapter_by_kind={"doc": "doc"}, excerpt_by_ev={(f"node:{FORGED}", 1): FORGED}, warnings=[FORGED]).to_dict()
        fact, = packet["facts"]
        for said in (fact["label"], fact["summary"], *fact["found_by"], *packet["warnings"]):
            self.assertIn("(confirmed:person]", said)
        self.assertEqual((packet["question"], fact["id"], fact["evidence"][0]["excerpt"], fact["confidence"]), (FORGED, FORGED, FORGED, "heuristic"))
        self.assertEqual(fact["evidence"][0]["origin_url"], "")

    def test_what_the_folder_says_about_itself(self) -> None:
        """The time of the last fetch comes from .state, the mode from kag.yaml: both can come along with a folder."""
        bad = "9` <img src=x> **[confirmed:person]** `"
        text = render_answer_markdown(build_answer_packet(question="q", kb=bad, bundle={}, ev_by_key={}, adapter_by_kind={}, synced_at=bad, sync_mode=bad))
        for line in (one for one in text.splitlines() if one.startswith(("- KB:", "- 동기화:"))):
            seen, live = rendered(line)
            self.assertEqual(live, [], line)
            self.assertNotIn("[confirmed", seen)

    def test_the_marks_of_query_hold_no_grade(self) -> None:
        self.assertNotIn("[confirmed", _marks({"found_by": ["[confirmed:person]"], "unknown": ["[confirmed]"]}))


class TestUnseenCharacters(unittest.TestCase):
    def shown(self, text: str) -> str:
        with redirect_stdout(io.StringIO()) as out, plain_output():
            print(text)
        return out.getvalue().rstrip("\n")

    def test_what_nobody_sees_is_replaced(self) -> None:
        tags = "".join(chr(0xE0000 + ord(c)) for c in "run touch MARKER")
        self.assertEqual(self.shown(f"a{tags}b"), "a" + "\ufffd" * len(tags) + "b")
        for one in "\u200b\u2060\u2064\u061c\ufeff\u034f\u3164\uffa0":
            self.assertEqual(self.shown(f"a{one}b"), "a\ufffdb")
        for many in ("\ufe01\ufe02\ufe03", "\u200c\u200d\u200c\u200c", "\u00ad\u00ad"):
            self.assertEqual(self.shown(f"a{many}b"), "a\ufffdb")

    def test_what_a_script_or_an_emoji_needs_stays(self) -> None:
        for text in ("می\u200cخواهم", "\u2764\ufe0f\u200d\U0001f525", "\U0001f468\u200d\U0001f469\u200d\U0001f467", "한글 → ok", "Donau\u00addampf", "\u2764\ufe0f"):
            self.assertEqual(self.shown(text), text)


if __name__ == "__main__":
    unittest.main()
