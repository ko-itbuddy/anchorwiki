"""What a Vue template calls, and which names of it are its own."""

from __future__ import annotations

import importlib.util
import sys
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401 - settings of its own
from kagkit.adapters.call_graph.reader import TsFunctionCallReader  # noqa: E402
from tests.effort import grows_with_the_size_only  # noqa: E402

HAS_PARSERS = all(importlib.util.find_spec(m) for m in ("tree_sitter", "tree_sitter_html", "tree_sitter_typescript"))
SCRIPT = "\n<script setup>\nfunction f() {}\nfunction g() {}\n</script>\n"


def read(template: str, script: str = SCRIPT) -> str:
    """The calls in the order of the text: a name, with `?` where the template alone does not make it certain."""
    (facts,) = TsFunctionCallReader().read("s", {"a.vue": f"<template>{template}</template>{script}"})
    assert not facts.error, facts.error
    first = 1 + template.count("\n")
    return " ".join((r.target[1] if r.target else "?") + (f":{r.line}" if r.line > 1 else "")
                    for r in facts.refs if r.line <= first)


@unittest.skipUnless(HAS_PARSERS, "parsers missing")
class VueNamesTest(unittest.TestCase):
    def table(self, cases: dict[str, str]) -> None:
        for template, expected in cases.items():
            with self.subTest(template):
                self.assertEqual(read(template), expected)

    def test_what_is_a_call_and_whose_name_it_is(self) -> None:
        self.table({
            # a handler may name its function without a call; other bindings may not
            '<b @x="f" :y="f"/>': "f", '<b @x="f;"/>': "f", '<b @x="f(); g()"/>': "f g", '<b @x="a.f"/>': "?",
            '<b @x=f() :y="f?.(1)" .z="g()"/>': "f f g", '<b y="f()">f()</b>': "", '<b @x="f(&quot;g()&quot;)"/>': "f",
            # a filter is no function of the script
            "{{ g() | f(1) }}": "g ?",
            # a loop: its names hold in the tag and below it, not in its own list and not beside it
            '<b v-for="(f, i) in f()" @x="f()"><i @x="f"/></b><b @x="f"/>': "f ? ? f",
            '<b v-for="{ a: f, g = g() } of g()" @x="f()"/>': "? g ?",
            # a slot: below the tag only
            '<x-y v-slot="{ f }" @x="f"><i @x="f"/></x-y>': "f ?", '<x-y><template #a.b="{ f = g() }">{{ f() }}</template></x-y>': "g ?",
            '<b slot-scope="{ f }" @x="f"/><b @x="f"/>': "? f",
            # a function inside an expression
            '<b @x="(f) => f()" @y="f()"/>': "? f", '<b @x="const f = g(); f()"/><b @x="f()"/>': "g ? f",
            # Vue nests as it is written: no rule of HTML closes `<p>`, and `<Link>` is a component
            '<p v-for="f in g()"><div @x="f"/></p>': "g ?", '<Link v-slot="{ f }"><i @x="f"/></Link>': "?",
            '<br v-for="f in g()"><i @x="f"/>': "g f",
            '<b v-pre>{{ f() }}</b>{{ g() }}': "g", "<!-- {{ f() }} -->{{ g() }}": "g",
        })

    def test_text_that_html_does_not_know_or_that_is_broken(self) -> None:
        self.table({
            '{{ a<b && f() }}<i @x="g"/>': "f g", '{{ "<b>" + f() }}<i @x="g"/>': "f g", '<b v-if="a < f()">\n</b>{{ g() }}': "f g:2",
            '<b></i></b><i @x="f"/>': "f", '<b><i @x="f"/>': "f", '{{ f( }}<i @x="g"/>': "? g", '<b @x="f(" @y="g"/>': "g", "{{ f()": "",
        })

    def test_which_block_is_the_template(self) -> None:
        self.assertEqual(read("", f'<docs><template>{{{{ f() }}}}</template></docs>{SCRIPT}'), "")
        self.assertEqual(TsFunctionCallReader().read("s", {
            "a.vue": f'<template lang="pug">\nb(@x="f()")\n</template>{SCRIPT}'})[0].refs, ())
        options = "\n<script>\nexport default { ...base, methods: { f() {} } };\n</script>\n"
        self.assertEqual(read('<b @x="f"/>', options), "methods.f")

    def test_the_steps_grow_with_the_size_only(self) -> None:
        for part in ("<a>", "</b>", "{{ a<b }}", "<!--", "&lt;"):
            with self.subTest(part):
                grows_with_the_size_only(self, lambda size: read((part + "\n") * (size // (len(part) + 1))), 5_000)


if __name__ == "__main__":
    unittest.main()
