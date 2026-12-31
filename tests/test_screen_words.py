"""The words of a screen: the text of a button at the request it starts, the titles at the screen."""

from __future__ import annotations

import json
import sys
import unittest
from dataclasses import replace
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import faults_of  # noqa: E402
from gungye_wiki.application.code_rows import CodeRows, _Writer  # noqa: E402
from gungye_wiki.application.gateway import apply_gateway_changes  # noqa: E402
from gungye_wiki.application.sources import resolve_source  # noqa: E402
from gungye_wiki.domain.code_map import CodeMap, MapScreen  # noqa: E402
from gungye_wiki.domain.model import Change  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig, Screen, show_path  # noqa: E402
from gungye_wiki.domain.row_hash import compute_row_sha256  # noqa: E402
from gungye_wiki.domain.screen_titles import buttons_of, titles_of, with_titles  # noqa: E402
from scripts._wiring import make_evidence_adapters  # noqa: E402
from test_map_write import LINK, ONE, ONE_ID, PACK, WEB_FN, MapCase  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402
from tests.living_codec import write_rows  # noqa: E402

FILE = "src/Member.jsx"
API = """export function removeMember(id) { return fetch("/api/members/" + id, { method: "DELETE" }); }
export const loadMembers = () => fetch("/api/members");
"""
SCREEN = """import { useCallback } from "react";
import { removeMember, loadMembers } from "./api";
export function Member({ id, count, onDone }) {
  const save = () => { fetch("/api/save", { method: "POST" }); };
  const leave = useCallback(() => { removeMember(3); }, []);
  const both = () => { fetch("/api/one"); loadMembers(); };
  const later = () => { save(); setTimeout(loadMembers, 100); };
  const open = () => { fetch(address(id)); fetch("/api/known"); };
  const submit = (event) => { event.preventDefault(); fetch("/api/form", { method: "PUT" }); };
  return (<div>
    %s
  </div>);
}
"""


@NEEDS_PARSERS
class TestReadFromScreens(unittest.TestCase):
    def read(self, markup: str):
        files = {FILE: SCREEN % markup, "src/api.js": API}
        return TsCallReader().read("web", files, MapConfig())

    def said(self, markup: str) -> dict[str, list[str]]:
        found = {}
        for call in self.read(markup).calls:
            if call.said:
                self.assertEqual({file for file, _ in call.said}, {FILE})
                found[f"{call.verb} {show_path(call.path)}"] = [words for _, words in call.said]
        return found

    def test_a_button_names_the_one_request_it_starts(self) -> None:
        for markup, expected in (
            ("<button onClick={save}>Save</button>", {"POST /api/save": ["Save"]}),
            ("<button onClick={() => save()}>\n  <i className='x' /> <span>Save  it</span>{' '}{/* note */}\n</button>",
             {"POST /api/save": ["Save it"]}),
            ("<a onClick={(e) => { e.preventDefault(); save(); }}>R&amp;D</a>", {"POST /api/save": ["R&D"]}),
            ("<SaveButton onClick={save}>{'Save'}</SaveButton>", {"POST /api/save": ["Save"]}),
            ("<input type='button' value='Find' onClick={save} />", {"POST /api/save": ["Find"]}),
            ("<button onClick={save} aria-label='Save'><Icon /></button>", {"POST /api/save": ["Save"]}),
            ("<button onClick={leave}>Leave</button>", {"DELETE /api/members/{}": ["Leave"]}),
            ("<button onClick={() => removeMember(id)}>Leave</button>", {"DELETE /api/members/{}": ["Leave"]}),
            ("<button onClick={save}>Save</button><button onClick={save}>Keep</button>", {"POST /api/save": ["Keep", "Save"]}),
        ):
            with self.subTest(markup):
                self.assertEqual(self.said(markup), expected)

    def test_a_button_of_a_form_starts_what_the_form_sends(self) -> None:
        form = "<form onSubmit={submit}><button%s>Send</button></form>"
        self.assertEqual(self.said(form % ""), {"PUT /api/form": ["Send"]})
        self.assertEqual(self.said(form % " type='submit'"), {"PUT /api/form": ["Send"]})
        self.assertEqual(self.said(form % " type='button'"), {})
        self.assertEqual(self.said(form % " type='button' onClick={save}"), {"POST /api/save": ["Send"]})
        self.assertEqual(self.said(form % " onClick={save}"), {}, "it starts its own request and the one of the form")

    def test_nothing_is_said_when_it_is_not_certain(self) -> None:
        for markup in (
            "<button onClick={both}>Both</button>",
            "<button onClick={later}>Later</button>",
            "<button onClick={open}>Open</button>",
            "<button onClick={() => { save(); loadMembers(); }}>Two</button>",
            "<button onClick={onDone}>Done</button>",
            "<button onClick={save}>{count}</button>",
            "<button onClick={save}>Save {count}</button>",
            "<button onClick={save}>{count ? 'Save' : 'Keep'}</button>",
            "<button onClick={save} {...count}>Save</button>",
            "<button onClick={save}></button>",
            "<div onClick={save}>A whole panel</div>",
            f"<button onClick={{save}}>{'long ' * 20}</button>",
        ):
            with self.subTest(markup):
                self.assertEqual(self.said(markup), {})

    def test_titles_are_the_headings_written_as_text(self) -> None:
        def titles(markup: str) -> list[tuple[str, tuple[str, ...]]]:
            return [(s.file, s.titles) for s in self.read(markup).screens]

        self.assertEqual(titles("<h1>My page</h1>{id && <h2>New <b>member</b></h2>}<h2>Change</h2><h3>Part</h3>"),
                         [(FILE, ("My page", "New member", "Change"))])
        self.assertEqual(titles("<h1>Same</h1><h2>Same</h2>"), [(FILE, ("Same",))])
        self.assertEqual(titles("<h1>{id}</h1><h2>For {id}</h2>{/* <h1>Old</h1> */}"), [])

    def test_titles_of_a_vue_template_are_those_written_as_text(self) -> None:
        def titles(template: str, file: str = "src/Orders.vue", script: str = "const t = '<h1>No</h1>'") -> list[tuple[int, tuple[str, ...]]]:
            source = f"<script setup>\n{script}\n</script>\n{template}\n<style>h1 {{ color: red }}</style>\n"
            return [(s.line, s.titles) for s in TsCallReader().read("web", {file: source}, MapConfig()).screens]

        for shown, expected in (
            ("<h1>주문 <b>목록</b> &amp; 환불</h1>\n<h2 v-if='a > 1'>New  order</h2><h3>Part</h3><h1>New order</h1>", ("주문 목록 & 환불", "New order")),
            ("<p>{{ a < b }}</p><h1>Orders</h1>", ("Orders",)),
        ):
            with self.subTest(shown):
                self.assertEqual(titles(f"<template>\n{shown}\n</template>"), [(5, expected)])
        for shown in ("{{ name }}", "For {{ name }}", "{{ a < b }}", "<slot/>", "<my-name/>", "<Name/>", "Orders <b v-if='a'>new</b>", "<!-- Orders -->"):
            with self.subTest(shown):
                self.assertEqual(titles(f"<template><h1>{shown}</h1></template>"), [])
        self.assertEqual(titles("<template><h1 v-text='name'>Orders</h1></template>"), [])
        self.assertEqual(titles("<template lang='pug'>\nh1 Orders\n</template>"), [])
        self.assertEqual(titles("<template><h1>Orders</h1></template>", "tests/Orders.vue"), [])

    def test_a_button_of_a_vue_template_names_the_one_request_it_starts(self) -> None:
        script = """<script setup>
import { removeMember, loadMembers } from "./api";
const props = defineProps(["id"]);
const save = () => { fetch("/api/save", { method: "POST" }); };
function leave(id) { removeMember(id); }
const both = () => { fetch("/api/one"); loadMembers(); };
const submit = () => fetch("/api/form", { method: "PUT" });
</script>
"""

        def said(markup: str, code: str = script) -> dict[str, list[str]]:
            files = {"src/Member.vue": f"<template>\n{markup}\n</template>\n{code}", "src/api.js": API}
            calls = TsCallReader().read("web", files, MapConfig()).calls
            return {f"{c.verb} {show_path(c.path)}": [words for _, words in c.said] for c in calls if c.said}

        saved, left, sent = {"POST /api/save": ["Save"]}, {"DELETE /api/members/{}": ["Leave"]}, {"PUT /api/form": ["Send"]}
        form = '<form @submit.prevent="submit"><button%s>Send</button></form>'
        for markup, expected in (
            ('<button @click="save">Save</button>', saved),
            ('<button v-on:click.prevent="save()">\n  <i class="x"></i> <span>Save</span> <!-- note -->\n</button>', saved),
            ('<button @click="() => save()" aria-label="Save"><Icon /></button>', saved),
            ('<input type="button" value="Save" @click="save">', saved),
            ('<SaveButton @click="save(); open = false">Save</SaveButton>', saved),
            ('<el-button v-if="open" @click="leave(props.id)"><el-icon><Delete /></el-icon> Leave</el-button>', left),
            (form % "", sent),
            (form % ' type="submit"', sent),
            (form % ' type="button"', {}),
            (form % ' @click="save"', {}),
            (form % ' @click="gone"', {}),
            (form % ' :type="kind"', {}),
            ('<button @click="both">Both</button>', {}),
            ('<button @click="save(); leave(1)">Two</button>', {}),
            ('<button @click="gone">Gone</button>', {}),
            ('<button @click="$emit(\'done\')">Done</button>', {}),
            ('<button @click="store.drop(); save()">Drop</button>', {}),
            ('<button @click="save" v-bind="$attrs">Save</button>', {}),
            ('<button @click="save">Save {{ props.id }}</button>', {}),
            ('<button @click="save">{{ $t("save") }}</button>', {}),
            ('<button @click="save" v-text="name">Save</button>', {}),
            ('<button @click="save"><slot/></button>', {}),
            ('<button @keyup="save">Save</button>', {}),
            ('<div @click="save">A whole panel</div>', {}),
        ):
            with self.subTest(markup):
                self.assertEqual(said(markup), expected)
        options = """<script>
import { removeMember, loadMembers } from "./api";
export default defineComponent({ methods: {
  leave() { removeMember(3); },
  reload() { removeMember(4); this.load(); },
  load() { loadMembers(); },
} });
</script>
"""
        self.assertEqual(said('<button @click="leave">Leave</button><button @click="reload">Again</button>', options), left)
        self.assertEqual(said('<button @click="removeMember(1)">Leave</button>', options), {},
                         "a template of this kind sees the methods, not what the script imports")

    def test_the_words_of_every_button_find_its_file(self) -> None:
        """Also of one that starts no request, or one that nobody can tell: the words are on that screen."""
        def shown(files: dict[str, str]) -> list[tuple[str, tuple[str, ...], tuple[str, ...]]]:
            return [(s.file, s.titles, s.buttons) for s in TsCallReader().read("web", files, MapConfig()).screens]

        jsx = "<h1>Orders</h1><button onClick={onDone}>Done</button><a href='/x'>Back</a><button onClick={x}>{id}</button>"
        self.assertEqual(shown({FILE: SCREEN % jsx}), [(FILE, ("Orders",), ("Done", "Back"))])
        vue = '<template><button @click="gone">Done</button><el-button>Back</el-button><button>{{ name }}</button></template>'
        self.assertEqual(shown({"src/A.vue": vue}), [("src/A.vue", (), ("Done", "Back"))])

    def test_a_test_file_is_no_screen(self) -> None:
        source = SCREEN % "<h1>My page</h1><button onClick={save}>Save</button>"
        found = TsCallReader().read("web", {"src/Member.test.jsx": source}, MapConfig())
        self.assertEqual((found.screens, [c for c in found.calls if c.said]), ([], []))


class TestStored(MapCase):
    KEY = f"{WEB_FN}|requests|{ONE_ID}"
    MODULE = "mod.web/src/orders.ts"

    def found(self, *links, titles: tuple[str, ...] = (), buttons: tuple[str, ...] = ()) -> CodeMap:
        screens = (MapScreen("web", "src/orders.ts", 1, 1, titles, buttons),) if titles or buttons else ()
        return CodeMap(self.index("web", "api"), (ONE,), links, screens=screens)

    def write(self, *links, titles: tuple[str, ...] = (), buttons: tuple[str, ...] = ()):
        done = self.write_found(self.found(*links, titles=titles, buttons=buttons))
        self.assertTrue(done.ok, done.errors)
        return done

    def evidence(self) -> dict:
        row = self.rows().get("evidence", (f"edge:{self.KEY}", 1))
        return json.loads(row["locator_json"])

    def module(self) -> dict:
        return self.rows().get("node", (self.MODULE,))

    def test_the_text_stands_in_the_evidence_of_the_request(self) -> None:
        self.write(replace(LINK, said=(("src/A.jsx", "Open"),)), replace(LINK, said=(("src/B.jsx", "Look"),)))
        self.assertEqual(self.evidence()["said"], [{"path": "src/A.jsx", "text": "Open"}, {"path": "src/B.jsx", "text": "Look"}])
        self.write(LINK)
        self.assertNotIn("said", self.evidence())

    def test_a_review_of_the_link_outlives_another_text(self) -> None:
        def sha() -> str:
            rows = self.rows()
            edge = rows.get("edge", (WEB_FN, "requests", ONE_ID))
            return compute_row_sha256("edge", edge, [e for e in rows.table("evidence") if e["row_key"] == f"edge:{self.KEY}"])

        self.write(LINK)
        before = sha()
        self.write(replace(LINK, said=(("src/A.jsx", "Open"),)))
        self.assertEqual(sha(), before)

    def test_a_text_like_a_key_is_refused_and_the_link_stays(self) -> None:
        key = "AKIA" + "QWERTYUIOP123456"
        done = self.write(replace(LINK, said=(("src/A.jsx", key), ("src/A.jsx", "Open"))), titles=("Orders", key))
        self.assertEqual(self.evidence()["said"], [{"path": "src/A.jsx", "text": "Open"}])
        self.assertEqual(json.loads(self.module()["attrs_json"])["titles"], '["Orders"]')
        self.assertEqual(len(done.refused), 2)
        self.assertNotIn(key, " ".join(r.format() for r in done.refused))
        self.assertNotIn(key, "".join(p.read_text(encoding="utf-8") for p in Path(self.dumps).iterdir()))

    def test_titles_stand_in_the_row_of_the_screen(self) -> None:
        self.write(LINK, titles=("Orders", "New order"))
        self.assertEqual(json.loads(self.module()["attrs_json"])["titles"], '["Orders","New order"]')
        self.assertEqual(self.module()["summary"], "Module src/orders.ts: Orders, New order")
        self.write(LINK, titles=("Orders",))
        self.assertEqual(self.module()["summary"], "Module src/orders.ts: Orders")

    def test_button_words_stand_in_the_row_of_the_screen_beside_the_titles(self) -> None:
        self.write(LINK, titles=("Orders",), buttons=("Send", "Orders"))
        row = self.module()
        self.assertEqual(row["summary"], "Module src/orders.ts: Orders, Send")
        self.assertEqual((titles_of(row), buttons_of(row)), (("Orders",), ("Send", "Orders")))
        self.write(LINK, buttons=("Send",))
        self.assertEqual((self.module()["summary"], titles_of(self.module())), ("Module src/orders.ts: Send", ()))

    def test_a_row_that_extraction_wrote_gets_the_titles_and_loses_them(self) -> None:
        row = {"id": self.MODULE, "type": "module", "label": "orders.ts", "summary": "Module src/orders.ts",
               "attrs_json": '{"language":"typescript","path":"src/orders.ts"}', "origin": "extract", "confidence": "heuristic"}
        self.seed(row)
        self.write(LINK, titles=("Orders",))
        self.assertEqual(self.module(), with_titles(row, ("Orders",)))
        self.assertEqual(self.module()["confidence"], "heuristic")
        self.write(LINK)
        self.assertEqual(self.module(), row)

    def test_a_new_extraction_of_the_file_leaves_the_titles(self) -> None:
        plain = {"id": self.MODULE, "type": "module", "label": "orders.ts", "summary": "Module src/orders.ts",
                 "attrs_json": '{"path":"src/orders.ts"}', "origin": "extract", "confidence": "heuristic"}
        self.seed(with_titles(plain, ("Orders",)))
        rows = self.rows()
        web = resolve_source(rows.get("source", ("web",)), str(self.kb), self.fs)
        writer = _Writer(rows, PACK, make_evidence_adapters(self.kb)["code"], CodeRows(), frozenset())
        writer.put(web, "node", plain, None)
        self.assertEqual(rows.get("node", (self.MODULE,)), with_titles(plain, ("Orders",)))

    def seed(self, row: dict) -> None:
        rows, done = apply_gateway_changes(self.rows(), [
            Change("upsert", "node", row),
            Change("upsert", "evidence", {
                "row_key": f"node:{self.MODULE}", "seq": 1, "kind": "code", "source": "web",
                "locator_json": '{"line":1,"line_end":1,"path":"src/orders.ts"}', "anchor_json": "{}"}),
        ], PACK, faults_of, by_tool=True)
        assert done.ok, done.error
        write_rows(self.codec, self.dumps, rows)


if __name__ == "__main__":
    unittest.main()
