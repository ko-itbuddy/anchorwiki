"""Which code draws which stored design: stored only where Code Connect states it. All designs and code are invented."""

from __future__ import annotations

import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from gungye_wiki.adapters.figma_connect import FigmaConnectReader
from gungye_wiki.domain.design_unit import DesignUnitSpec, render_unit_markdown
from gungye_wiki.domain.drawn_screens import (
    A_BRANCH, NO_COMPONENT, NO_NODE, NOT_FIGMA, NOT_STORED, NOT_WRITTEN_OUT, STORED_TWICE, address_of, pairs, stored_views,
)
from gungye_wiki.domain.model import TOOL_CHECKED
from scripts import add_source, extract, fetch, ingest, init, map as map_script, pack as pack_script, promote, record, review
from scripts._wiring import load_kb_context
from tests.test_map_kb import run
from tests.hashes import read_of  # noqa: E402
from tests.living_codec import read_rows  # noqa: E402

FILE = "AbCdEf123456"
IMPORT = 'import figma from "@figma/code-connect";\n'


def url(node: str, more: str = "") -> str:
    return f"https://www.figma.com/design/{FILE}/Shop{more}?node-id={node.replace(':', '-')}"


def connect(name: str, node: str) -> str:
    return f'figma.connect({name}, "{url(node)}", {{ example: () => null }});\n'


class Reading(unittest.TestCase):
    def read(self, **files: str):
        made, unread = FigmaConnectReader().stated("web", {name.replace("__", "/") + ".tsx": body for name, body in files.items()})
        self.assertEqual(unread, {})
        return [(s.name, s.component.path if s.component else "", s.component.qualname if s.component else "", s.reason) for s in made]

    def test_the_component_is_followed_to_its_definition(self) -> None:
        cases = {
            "by name": ("export function Button() { return null; }", 'import { Button } from "./Button";', "Button"),
            "under another name": ("export const Button = () => null;", 'import { Button as Big } from "./Button";', "Big"),
            "default": ("export default function Button() { return null; }", 'import B from "./Button";', "B"),
            "a class": ("export class Button { render() { return null; } }", 'import { Button } from "./Button";', "Button"),
        }
        for label, (there, line, name) in cases.items():
            with self.subTest(label):
                found = self.read(Button=there, Button_figma=IMPORT + line + "\n" + connect(name, "1:2"))
                self.assertEqual(found, [(name, "Button.tsx", "Button", "")])

    def test_a_name_that_a_folder_passes_on(self) -> None:
        found = self.read(
            ui__Button="export function Button() { return null; }", ui__index='import { Button } from "./Button";\nexport { Button };',
            Button_figma=IMPORT + 'import { Button } from "./ui";\n' + connect("Button", "1:2"),
        )
        self.assertEqual(found, [("Button", "ui/Button.tsx", "Button", "")])

    def test_what_is_not_certain_has_a_reason_and_no_component(self) -> None:
        cases = {
            "of a library": ('import { Button } from "other-ui";\n' + connect("Button", "1:2"), "no such name in this source"),
            "wrapped": ("const Wrapped = memo(function Inner() { return null; });\n" + connect("Wrapped", "1:2"), "no such name in this source"),
            "defined twice": ("function A() { return null; }\nfunction A() { return 1; }\n" + connect("A", "1:2"), "more than one definition"),
            "a member": ('import * as Ui from "./ui";\n' + connect("Ui.Button", "1:2"), NO_COMPONENT),
            "no component": (f'figma.connect("{url("1:2")}", {{}});\n', NO_COMPONENT),
            "worked out": ("function A() { return null; }\nfigma.connect(A, BASE + '1-2');\n", NOT_WRITTEN_OUT),
            "a placeholder": ("function A() { return null; }\nfigma.connect(A, '<FIGMA_A>');\n", NOT_FIGMA),
        }
        for label, (body, reason) in cases.items():
            with self.subTest(label):
                (found,) = self.read(A_figma=IMPORT + body)
                self.assertEqual((found[1], found[3]), ("", reason))

    def test_what_is_no_statement_of_code_connect(self) -> None:
        own = "function A() { return null; }\n"
        for label, body in {
            "a comment": IMPORT + own + f"// {connect('A', '1:2')}/* {connect('A', '1:2')} */\n",
            "a text": IMPORT + own + f"const help = `{connect('A', '1:2')}`;\n",
            "another figma": 'import figma from "./mine";\n// not @figma/code-connect\n' + own + connect("A", "1:2"),
            "an address in a comment": IMPORT + f"// old design: {url('1:2')}\n" + own,
        }.items():
            with self.subTest(label):
                self.assertEqual(self.read(A=body), [])

    def test_a_file_that_cannot_be_read_is_told(self) -> None:
        made, unread = FigmaConnectReader().stated("web", {"A.figma.tsx": IMPORT + "x" * 5001})
        self.assertEqual((made, unread), ([], {"A.figma.tsx": "generated_file"}))

    def test_addresses(self) -> None:
        self.assertEqual(address_of(url("1:2")), ((FILE, "1:2"), ""))
        for given, why in ((url("1:2", "/branch/Xy9/Shop"), A_BRANCH), (f"https://www.figma.com/design/{FILE}/Shop", NO_NODE),
                           ("https://example.org/design/a?node-id=1-2", NOT_FIGMA)):
            self.assertEqual(address_of(given), (None, why))


class InAWiki(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.tmp = Path(folder.name).resolve()
        self.kb, self.web, self.designs = self.tmp / "kb", self.tmp / "web", self.tmp / "designs"
        self.web.mkdir()
        self.designs.mkdir()
        self.git("init", "-q", "-b", "main")
        self.ok(init, "--kb", str(self.kb), "--pack", "packs/code-repo")
        self.ok(pack_script, "add", "packs/ui-design", "--kb", str(self.kb))
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('\n[fallback_ok]\nweb = "no language server in this test"\n')

    def git(self, *args: str) -> None:
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.org", *args], cwd=self.web, check=True, capture_output=True)

    def ok(self, script, *args: str) -> str:
        code, out, err = run(script.main, *args)
        self.assertEqual(code, 0, out + err)
        return out + err

    def code(self, **files: str) -> None:
        for name, body in files.items():
            (self.web / f"{name}.tsx").write_text(body, encoding="utf-8")
        self.git("add", "-A")
        self.git("commit", "-qm", "code")

    def design(self, name: str, node: str, title: str, *, kind: str = "screen", body: str = "환불을 신청합니다") -> None:
        spec = DesignUnitSpec(
            unit_id=name, title=title, unit_kind=kind, connector="figma", origin_url=url(node), file_key=FILE, node_id=node,
            body=f"## {title}\n\n{body}\n",
        )
        (self.designs / f"{name}.unit.md").write_text(render_unit_markdown(spec), encoding="utf-8")

    def register(self) -> None:
        self.ok(add_source, "web", str(self.web), "--kind", "code", "--kb", str(self.kb))
        self.ok(add_source, "designs", str(self.designs), "--kind", "design", "--kb", str(self.kb))
        self.ok(fetch, "--kb", str(self.kb))
        self.stores()

    def stores(self) -> None:
        self.ok(ingest, "--kb", str(self.kb))
        self.ok(extract, "--kb", str(self.kb))

    def draw(self) -> str:
        return self.ok(map_script, "--kb", str(self.kb), "--servers", "off")

    def rows(self):
        ctx = load_kb_context(str(self.kb), sources="skip")
        return read_rows(ctx.codec, str(ctx.dump_dir))

    def drawn(self) -> dict[tuple[str, str], tuple[str, str]]:
        return {(e["src"], e["dst"]): (e["origin"], e["confidence"]) for e in self.rows().table("edge") if e["rel"] == "draws"}

    def one_button(self) -> tuple[str, str]:
        self.design("button", "1:2", "버튼", kind="component")
        self.code(Button="export function Button() { return null; }\nexport function Page() { return Button(); }\n",
                  Button_figma=IMPORT + 'import { Button } from "./Button";\n' + connect("Button", "1:2"))
        self.register()
        return "fn.web/Button.tsx::Button", "component.button"

    def by_hand(self, pair: tuple[str, str], origin: str) -> tuple[int, str]:
        row = {"src": pair[0], "rel": "draws", "dst": pair[1], "origin": origin, "confidence": "heuristic"}
        code, out, err = run(record.main, "edge", "--json", json.dumps(row), "--evidence", "web:Button.tsx:1", "--kb", str(self.kb))
        return code, out + err


class Storing(InAWiki):
    def test_a_stated_pair_is_stored_with_a_proof_of_both_ends(self) -> None:
        pair = self.one_button()
        self.assertIn("statements=1 drawn=1", self.draw())
        self.assertEqual(self.drawn(), {pair: ("extract", TOOL_CHECKED)})
        proof = [e for e in self.rows().table("evidence") if e["row_key"].startswith("edge:") and "|draws|" in e["row_key"]]
        self.assertEqual([(e["kind"], e["source"]) for e in proof], [("code", "web"), ("design", "designs")])
        self.assertEqual(json.loads(proof[0]["locator_json"]), {"path": "Button_figma.tsx", "line": 3, "line_end": 3})

    def test_a_second_run_changes_nothing(self) -> None:
        self.one_button()
        self.draw()
        before = {p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir() if p.is_file()}
        self.draw()
        self.assertEqual({p.name: p.read_bytes() for p in (self.kb / "dumps").iterdir() if p.is_file()}, before)

    def test_variants_are_one_relation_with_every_place(self) -> None:
        self.design("button", "1:2", "버튼", kind="component")
        self.code(Button="export function Button() { return null; }\n",
                  Button_figma=IMPORT + 'import { Button } from "./Button";\n' + connect("Button", "1:2") * 2)
        self.register()
        self.assertIn("statements=2 drawn=1", self.draw())
        lines = [json.loads(e["locator_json"]).get("line") for e in self.rows().table("evidence") if "|draws|" in e["row_key"]]
        self.assertEqual(lines, [3, 4, None])

    def test_a_design_that_is_not_stored_is_told_and_gives_nothing(self) -> None:
        self.one_button()
        self.code(Button_figma=IMPORT + 'import { Button } from "./Button";\n' + connect("Button", "9:9"))
        out = self.draw()
        self.assertIn(f"{NOT_STORED} ({FILE} node 9:9)", out)
        self.assertEqual(self.drawn(), {})

    def test_a_statement_that_is_gone_takes_its_relation_along(self) -> None:
        pair = self.one_button()
        self.draw()
        self.code(Button_figma=IMPORT)
        self.assertIn("deleted=1", self.draw())
        self.assertNotIn(pair, self.drawn())

    def test_a_source_that_is_away_takes_nothing_along(self) -> None:
        pair = self.one_button()
        self.draw()
        self.web.rename(self.tmp / "elsewhere")
        run(map_script.main, "--kb", str(self.kb), "--servers", "off")
        self.assertIn(pair, self.drawn())

    def test_a_file_that_cannot_be_read_now_takes_nothing_along(self) -> None:
        pair = self.one_button()
        self.draw()
        self.code(Button_figma=IMPORT + "x" * 5001)
        self.assertIn("what it states is not known", self.draw())
        self.assertIn(pair, self.drawn())

    def test_the_relation_falls_with_either_original(self) -> None:
        for end in ("code", "design"):
            with self.subTest(end):
                self.setUp()
                pair = self.one_button()
                self.draw()
                self.assertEqual(self.changed(pair), [])
                if end == "code":
                    self.code(Button_figma=IMPORT + 'import { Button } from "./Button";\n' + connect("Button", "7:7"))
                else:
                    self.design("button", "1:2", "버튼", kind="component", body="이제 다른 글자입니다")
                self.assertEqual(self.changed(pair), [end])

    def changed(self, pair: tuple[str, str]) -> list[str]:
        """The kinds of proof of `pair` that no longer hold."""
        from gungye_wiki.application.sources import resolve_source
        from gungye_wiki.domain.model import Anchor, DriftStatus, Locator
        from scripts._wiring import make_evidence_adapters
        ctx, rows = load_kb_context(str(self.kb), sources="skip"), self.rows()
        sources = {s["name"]: resolve_source(s, str(ctx.kb_dir), ctx.fs) for s in rows.table("source")}
        adapters = make_evidence_adapters(ctx.kb_dir)
        return [
            e["kind"] for e in rows.table("evidence") if e["row_key"] == f"edge:{pair[0]}|draws|{pair[1]}"
            and adapters[e["kind"]].is_current(
                sources[e["source"]], Locator(kind=e["kind"], data=json.loads(e["locator_json"])),
                Anchor(kind=e["kind"], data=json.loads(e["anchor_json"]))).status not in (DriftStatus.SAME, DriftStatus.MOVED)
        ]

    def test_what_a_hand_wrote_is_left_alone(self) -> None:
        for stated in (True, False):
            with self.subTest(stated=stated):
                self.setUp()
                pair = self.one_button()
                if not stated:
                    self.code(Button_figma=IMPORT)
                self.draw()
                if stated:  # the row of the program goes, so that the hand is first
                    self.code(Button_figma=IMPORT)
                    self.draw()
                code, said = self.by_hand(pair, "agent")
                self.assertEqual(code, 0, said)
                if stated:
                    self.code(Button_figma=IMPORT + 'import { Button } from "./Button";\n' + connect("Button", "1:2"))
                before = [dict(e) for e in self.rows().table("evidence") if "|draws|" in e["row_key"]]
                self.draw()
                self.assertEqual(self.drawn(), {pair: ("agent", "heuristic")})
                self.assertEqual([dict(e) for e in self.rows().table("evidence") if "|draws|" in e["row_key"]], before)

    def passes_review(self, pair: tuple[str, str]) -> None:
        self.ok(review, "add", "--row-key", f"edge:{pair[0]}|draws|{pair[1]}", *read_of(self.kb, f"edge:{pair[0]}|draws|{pair[1]}"), "--verdict", "pass", "--reason", "read both", "--kb", str(self.kb))
        self.ok(promote, f"edge:{pair[0]}|draws|{pair[1]}", "--kb", str(self.kb))
        self.assertEqual(self.drawn(), {pair: ("extract", "confirmed")})

    def test_a_confirmed_relation_stays_confirmed_while_it_is_stated(self) -> None:
        pair = self.one_button()
        self.draw()
        self.passes_review(pair)
        self.code(Button_figma="// a line more\n" + IMPORT + 'import { Button } from "./Button";\n' + connect("Button", "1:2"))
        self.draw()
        self.assertEqual(self.drawn(), {pair: ("extract", "confirmed")})

    def test_a_reviewed_relation_that_nobody_states_any_longer_is_kept_as_unconfirmed(self) -> None:
        pair = self.one_button()
        self.draw()
        self.passes_review(pair)
        self.code(Button_figma=IMPORT)
        self.assertIn("deleted=0 lowered=1", self.draw())
        self.assertEqual(self.drawn(), {pair: ("extract", "heuristic")})

    def test_one_source_away_takes_nothing_along_while_the_other_is_read(self) -> None:
        pair = self.one_button()
        self.draw()
        web, self.web = self.web, self.tmp / "other"
        self.web.mkdir()
        self.git("init", "-q", "-b", "main")
        self.code(Other="export function Other() { return null; }\n")
        self.ok(add_source, "other", str(self.web), "--kind", "code", "--kb", str(self.kb))
        self.ok(fetch, "--kb", str(self.kb))
        with (self.kb / "kb.toml").open("a", encoding="utf-8") as settings:
            settings.write('other = "no language server in this test"\n')
        web.rename(self.tmp / "elsewhere")
        _, out, err = run(map_script.main, "--kb", str(self.kb), "--servers", "off")
        self.assertIn("FAIL screens web", err, out)
        self.assertIn(pair, self.drawn())

    def test_a_dry_run_writes_nothing(self) -> None:
        self.one_button()
        self.assertIn("ok screens (dry run, nothing written)", self.ok(map_script, "--kb", str(self.kb), "--servers", "off", "--dry-run"))
        self.assertEqual(self.drawn(), {})

    def test_two_units_of_one_design_give_no_pair(self) -> None:
        self.one_button()
        self.design("button-again", "1:2", "버튼", kind="component")
        self.stores()
        self.assertIn(STORED_TWICE, self.draw())
        self.assertEqual(self.drawn(), {})


# title of the design, node, kind, component that draws it, whether Code Connect states it
SET = (
    ("환불 신청", "10:1", "screen", "RefundRequest", True),
    ("환불 신청 완료", "10:2", "screen", "RefundRequestDone", True),
    ("환불 내역", "10:3", "screen", "RefundList", False),
    ("주문 목록", "10:4", "screen", "OrderList", True),
    ("주문 상세", "10:5", "screen", "OrderDetail", True),
    ("배송 조회", "10:6", "screen", "Tracking", False),
    ("장바구니", "10:7", "screen", "Cart", True),
    ("버튼", "10:8", "component", "Button", True),
    ("약관", "10:9", "screen", "", False),  # no code draws it
    ("로그인", "10:10", "screen", "SignIn", True),  # wrapped, and so not followed
)


class Measure(InAWiki):
    def test_ten_designs(self) -> None:
        """Of 9 designs with code 6 are joined, none wrongly; 2 are stated nowhere, 1 is stated but not followed."""
        files = {"Settings": "export function Settings() { return null; }\n"}  # code without a design
        for title, node, kind, name, stated in SET:
            self.design(f"d{node.replace(':', '-')}", node, title, kind=kind)
            if not name:
                continue
            files[name] = (f"// 디자인: {url(node)}\n" + (
                f"export const {name} = memo(() => null);\n" if name == "SignIn" else f"export function {name}() {{ return null; }}\n"))
            if stated:
                files[f"{name}_figma"] = IMPORT + f'import {{ {name} }} from "./{name}";\n' + connect(name, node)
        self.code(**files)
        self.register()
        out = self.draw()
        right = {(f"fn.web/{name}.tsx::{name}", f"{kind}.d{node.replace(':', '-')}") for _, node, kind, name, _ in SET if name}
        found = set(self.drawn())
        self.assertEqual((len(found & right), len(found - right), len(right - found)), (6, 0, 3), out)
        self.assertIn("without_a_pair=1", out)


if __name__ == "__main__":
    unittest.main()
