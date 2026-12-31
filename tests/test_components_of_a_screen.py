"""Which stored components a stored screen shows, as the answer of Figma names them. All designs and code are invented."""

from __future__ import annotations

import json
import unittest

from gungye_wiki.adapters.connectors.figma import FigmaConnector
from gungye_wiki.adapters.figma_connect import FigmaConnectReader
from gungye_wiki.domain.design_unit import parse_unit_markdown
from gungye_wiki.domain.model import TOOL_CHECKED
from scripts import add_source, build, check, extract, fetch, ingest, promote, query, record, review
from tests.test_map_kb import run
from tests.test_screens_drawn_by_code import FILE, IMPORT, SET, InAWiki, connect, url
from tests.hashes import read_of  # noqa: E402


def layer(kind: str, nid: str, *children: dict, **more) -> dict:
    return {"id": nid, "name": nid, "type": kind, "children": list(children), **more}


def words(text: str) -> dict:
    return {"id": "0:1", "name": "t", "type": "TEXT", "characters": text}


def instance(of: str, *children: dict, **more) -> dict:
    return layer("INSTANCE", f"I{of}", *children, componentId=of, **more)


def named(name: str, *, remote: bool = False, group: str = "") -> dict:
    return {"key": "k", "name": name, "description": "", "documentationLinks": [], "remote": remote, **({"componentSetId": group} if group else {})}


class OfAScreen(InAWiki):
    version = "1"

    def sync(self, name: str, document: dict, components: dict | None = None, sets: dict | None = None) -> FigmaConnector:
        entry = {"document": document, "components": components or {}, "componentSets": sets or {}}

        def get(address: str, headers: dict) -> dict:
            if "/images/" in address:
                return {"images": {}}
            return {"version": self.version, "nodes": {document["id"]: entry}}

        conn = FigmaConnector(token="fake", http_get_json=get, http_get_bytes=lambda address, headers: b"")
        conn.sync_unit(conn.parse_target(url(document["id"])), source_name="designs", source_dir=str(self.designs), unit_id=name)
        return conn

    def screen(self, *children: dict, components: dict | None = None, sets: dict | None = None, text: str = "환불을 신청합니다") -> FigmaConnector:
        return self.sync("refund", layer("FRAME", "1:1", words(text), *children), components, sets)

    def button(self, node: str = "1:2", kind: str = "COMPONENT") -> None:
        self.sync("button", layer(kind, node, words("누르기")))

    def parts(self) -> tuple:
        return parse_unit_markdown((self.designs / "refund.unit.md").read_text(encoding="utf-8")).parts

    def shown(self) -> dict[tuple[str, str], tuple[str, str]]:
        return {(e["src"], e["dst"]): (e["origin"], e["confidence"]) for e in self.rows().table("edge") if e["rel"] == "uses_component"}


class InTheAnswer(OfAScreen):
    def test_an_instance_inside_an_instance_counts_and_a_hidden_one_does_not(self) -> None:
        known = {n: named(n) for n in ("1:2", "1:3", "1:4", "1:5")}
        self.screen(
            layer("GROUP", "2:1", instance("1:2", instance("1:3"))), instance("1:2"),
            instance("1:4", visible=False), layer("GROUP", "2:2", instance("1:5"), visible=False), components=known)
        self.assertEqual(self.parts(), (("1:2", ""), ("1:3", "")))

    def test_a_variant_carries_its_set(self) -> None:
        conn = self.screen(instance("1:2"), components={"1:2": named("크기=큰", group="1:9")}, sets={"1:9": {"name": "버튼"}})
        self.assertEqual(self.parts(), (("1:2", "1:9"),))
        self.assertIn("- 쓰인 부품: 버튼", (self.designs / "refund.unit.md").read_text(encoding="utf-8"))
        self.assertEqual(conn.left_out, ("화면 그림",))

    def test_what_belongs_to_another_file_or_is_not_described_is_said(self) -> None:
        conn = self.screen(instance("7:1"), instance("7:2"), components={"7:1": named("달력", remote=True)})
        self.assertEqual(self.parts(), ())
        self.assertEqual(conn.left_out, ("화면 그림", "다른 파일의 부품 1개 (달력)", "무엇인지 답에 없는 부품 1개"))


class InTheWiki(OfAScreen):
    PAIR = ("screen.refund", "component.button")

    def stored(self) -> None:
        self.screen(instance("1:2"), components={"1:2": named("버튼")})
        self.button()
        self.code(Button="export function Button() { return null; }\n")
        self.register()
        self.assertEqual(self.shown(), {self.PAIR: ("extract", TOOL_CHECKED)})

    def again(self) -> str:
        self.ok(ingest, "--kb", str(self.kb))
        return self.ok(extract, "--kb", str(self.kb))

    def confirmed(self) -> None:
        key = f"edge:{self.PAIR[0]}|uses_component|{self.PAIR[1]}"
        self.ok(review, "add", "--row-key", key, *read_of(self.kb, key), "--verdict", "pass", "--reason", "read both", "--kb", str(self.kb))
        self.ok(promote, key, "--kb", str(self.kb))
        self.assertEqual(self.shown(), {self.PAIR: ("extract", "confirmed")})

    def test_the_relation_has_a_proof_of_both_ends(self) -> None:
        self.stored()
        proof = [e for e in self.rows().table("evidence") if e["row_key"] == f"edge:{self.PAIR[0]}|uses_component|{self.PAIR[1]}"]
        self.assertEqual([json.loads(e["locator_json"])["unit_id"] for e in proof], ["refund", "button"])

    def test_a_component_that_is_not_stored_is_told_and_joined_once_it_is(self) -> None:
        self.screen(instance("1:2"), components={"1:2": named("크기=큰", group="1:9")}, sets={"1:9": {"name": "버튼"}})
        self.code(Button="export function Button() { return null; }\n")
        self.register()
        self.assertEqual(self.shown(), {})
        self.assertIn(f"open {FILE}/1:9: screen.refund shows this component", self.again())
        self.button("1:9", "COMPONENT_SET")
        self.assertNotIn("open ", self.again())
        self.assertEqual(self.shown(), {self.PAIR: ("extract", TOOL_CHECKED)})

    def test_the_relation_goes_when_the_screen_does_not_show_it_any_longer(self) -> None:
        self.stored()
        self.screen()
        self.again()
        self.assertEqual(self.shown(), {})
        self.assertEqual([e for e in self.rows().table("evidence") if "|uses_component|" in e["row_key"]], [])

    def test_a_reviewed_one_is_kept_as_unconfirmed(self) -> None:
        self.stored()
        self.confirmed()
        self.screen()
        self.again()
        self.assertEqual(self.shown(), {self.PAIR: ("extract", "heuristic")})

    def test_a_confirmed_one_stays_while_both_texts_do(self) -> None:
        self.stored()
        self.confirmed()
        self.version = "2"
        self.screen(instance("1:2"), components={"1:2": named("버튼")})
        self.again()
        self.assertEqual(self.shown(), {self.PAIR: ("extract", "confirmed")})
        _, out, err = run(check.main, "--kb", str(self.kb))
        self.assertIn("ok C9_confirmed_reviewed", out + err)

    def test_a_confirmed_one_is_no_longer_confirmed_when_a_text_changes(self) -> None:
        self.stored()
        self.confirmed()
        self.screen(instance("1:2"), components={"1:2": named("버튼")}, text="환불을 취소합니다")
        self.again()
        self.assertEqual(self.shown(), {self.PAIR: ("extract", TOOL_CHECKED)})

    def by_hand(self) -> None:
        row = {"src": self.PAIR[0], "rel": "uses_component", "dst": self.PAIR[1], "origin": "owner", "confidence": "heuristic"}
        code, out, err = run(record.main, "edge", "--json", json.dumps(row), "--evidence", "web:Button.tsx:1", "--kb", str(self.kb))
        self.assertEqual(code, 0, out + err)

    def test_what_a_hand_wrote_is_left_alone(self) -> None:
        self.stored()
        self.screen()
        self.again()
        self.by_hand()
        self.again()
        self.assertEqual(self.shown(), {self.PAIR: ("owner", "heuristic")})


    def test_what_a_hand_wrote_about_a_shown_part_is_left_alone(self) -> None:
        self.stored()
        self.screen()
        self.again()
        self.by_hand()
        self.screen(instance("1:2"), components={"1:2": named("버튼")})
        self.again()
        self.assertEqual(self.shown(), {self.PAIR: ("owner", "heuristic")})

    def test_a_confirmed_relation_of_a_hand_stays_when_the_screen_does_not_show_it(self) -> None:
        self.stored()
        self.screen()
        self.again()
        self.by_hand()
        key = f"edge:{self.PAIR[0]}|uses_component|{self.PAIR[1]}"
        self.ok(review, "add", "--row-key", key, *read_of(self.kb, key), "--verdict", "pass", "--reason", "read both", "--kb", str(self.kb))
        self.ok(promote, key, "--kb", str(self.kb))
        self.again()
        self.assertEqual(self.shown(), {self.PAIR: ("owner", "confirmed")})

    def test_a_screen_that_is_not_read_now_keeps_its_relation(self) -> None:
        self.stored()
        self.screen()
        other = self.tmp / "other"
        other.mkdir()
        (other / "button.unit.md").write_text((self.designs / "button.unit.md").read_text(encoding="utf-8").replace("1:2", "9:9"), encoding="utf-8")
        self.ok(add_source, "other", str(other), "--kind", "design", "--kb", str(self.kb))
        self.ok(fetch, "--kb", str(self.kb))
        self.ok(ingest, "--kb", str(self.kb))
        self.ok(extract, "--source", "other", "--kb", str(self.kb))
        self.assertEqual(self.shown(), {self.PAIR: ("extract", TOOL_CHECKED)})


class ByAnAlias(unittest.TestCase):
    def component(self, config: dict, written: str, at: str, **more: str) -> str:
        files = {
            "app/tsconfig.json": json.dumps({"compilerOptions": config}), at: "export function Button() { return null; }\n",
            "app/web/Button.figma.tsx": IMPORT + f'import {{ Button }} from "{written}";\n' + connect("Button", "1:2"), **more,
        }
        ((said,), unread) = FigmaConnectReader().stated("web", files)
        self.assertEqual(unread, {})
        return said.component.path if said.component else ""

    def test_the_nearest_config_says_where_an_import_leads(self) -> None:
        at = "app/lib/ui/Button.tsx"
        for config, written in (({"paths": {"@ui/*": ["./lib/ui/*"]}}, "@ui/Button"), ({"paths": {"#button": ["lib/ui/Button.tsx"]}}, "#button"),
                                ({"baseUrl": "./lib"}, "ui/Button"), ({"baseUrl": "lib", "paths": {"@/*": ["ui/*"]}}, "@/Button"),
                                ({"paths": {"@ui/*": ["none/*", "lib/ui/*"]}}, "@ui/Button")):
            with self.subTest(written=written, config=config):
                self.assertEqual(self.component(config, written, at), at)

    def test_the_longest_alias_wins_and_its_missing_file_is_not_guessed(self) -> None:
        paths = {"@/*": ["./src/*"], "@/ui/*": ["./gone/*"]}
        self.assertEqual(self.component({"paths": paths}, "@/ui/Button", "app/src/ui/Button.tsx"), "")
        self.assertEqual(self.component({"paths": {"@/*": ["./gone/*"]}}, "@/ui/Button", "src/ui/Button.tsx"), "")

    def test_a_config_that_extends_another_takes_its_aliases(self) -> None:
        base = json.dumps({"compilerOptions": {"paths": {"@ui/*": ["./lib/*"]}}})
        files = {"app/tsconfig.json": '{"extends": "../tsconfig.base.json"}', "tsconfig.base.json": base}
        self.assertEqual(self.component({}, "@ui/Button", "lib/Button.tsx", **files), "lib/Button.tsx")


class Measure(OfAScreen):
    PARTS = {  # component -> (its node, how the code states it)
        "Amount": ("20:1", "stated"), "Reason": ("20:2", "stated"), "Notice": ("20:3", "in a comment"), "Total": ("20:4", "wrapped"),
        "Button": ("10:8", "stated"),
    }
    SHOWS = {  # screen -> the components inside it
        "10:1": ("Amount", "Reason", "Button"), "10:2": ("Notice", "Button"), "10:3": ("Amount",), "10:4": ("Amount", "Total"),
        "10:5": ("Reason", "Amount"), "10:6": ("Notice",), "10:7": ("Total", "Button"), "10:9": (), "10:10": ("Button",),
    }

    def test_an_alias_is_followed_in_a_stored_repository(self) -> None:
        self.button()
        (self.web / "lib").mkdir()
        (self.web / "tsconfig.json").write_text('{"compilerOptions": {"paths": {"@ui/*": ["./lib/*"]}}}', encoding="utf-8")
        (self.web / "lib" / "Button.tsx").write_text("export function Button() { return null; }\n", encoding="utf-8")
        self.code(Button_figma=IMPORT + 'import { Button } from "@ui/Button";\n' + connect("Button", "1:2"))
        self.register()
        self.draw()
        self.assertEqual(self.drawn(), {("fn.web/lib/Button.tsx::Button", "component.button"): ("extract", TOOL_CHECKED)})

    def test_from_a_screen_to_the_code_of_its_components_in_one_answer(self) -> None:
        """14 components inside 9 screens: the code of 10 is in the answer, 4 have no stated pair that can be followed.

        Code of other screens is there only with the mark of a weak match: the texts of all of them hold one common word.
        """
        titles = {node: title for title, node, *_ in SET}
        words_of = {node: f"{title} 안내 {number}" for number, (node, title) in enumerate(titles.items(), 101)}
        code = {}
        for name, (node, how) in self.PARTS.items():
            self.sync(f"part-{name.lower()}", {**layer("COMPONENT", node, words(f"부품 {node}")), "name": name})
            code[name] = f"// {url(node)}\n" + (
                f"export const {name} = memo(() => null);\n" if how == "wrapped" else f"export function {name}() {{ return null; }}\n")
            if how != "in a comment":
                code[f"{name}_figma"] = IMPORT + f'import {{ {name} }} from "./{name}";\n' + connect(name, node)
        for node, inside in self.SHOWS.items():
            document = {**layer("FRAME", node, words(words_of[node]), *(instance(self.PARTS[p][0]) for p in inside)), "name": titles[node]}
            self.sync(f"s{node.replace(':', '-')}", document, {self.PARTS[p][0]: named(p) for p in inside})
        self.code(**code)
        self.register()
        self.draw()
        self.ok(build, "--kb", str(self.kb))
        there = {f"screen.s{node.replace(':', '-')}": {f"component.part-{p.lower()}" for p in inside} for node, inside in self.SHOWS.items()}
        self.assertEqual(self.shown(), {(s, p): ("extract", TOOL_CHECKED) for s, parts in there.items() for p in parts})
        right = wrong = absent = 0
        for node, inside in self.SHOWS.items():
            answer = self.ok(query, words_of[node], "--kb", str(self.kb))
            self.assertIn(f"screen.s{node.replace(':', '-')} ", answer)
            for name, (_, how) in self.PARTS.items():
                lines = [line for line in answer.splitlines() if f"fn.web/{name}.tsx::{name} " in line]
                named_there = any("[weak: " not in line for line in lines)
                right += named_there and name in inside
                wrong += named_there and (name not in inside or how != "stated")
                absent += not named_there and name in inside
        self.assertEqual((right, wrong, absent), (10, 0, 4))


if __name__ == "__main__":
    unittest.main()
