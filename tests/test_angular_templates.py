"""What an Angular template calls, and which names of it are its own."""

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
from kagkit.adapters.call_graph.templates import template_sites  # noqa: E402
from tests.effort import grows_with_the_size_only  # noqa: E402

HAS_PARSERS = all(importlib.util.find_spec(m) for m in ("tree_sitter", "tree_sitter_html", "tree_sitter_typescript"))


def read(template: str) -> str:
    """The calls in the order of the text: `f`, `this.f`, and `?f` for one that is not surely of the component."""
    before = "한글 `"
    whole = f"{before}{template}`"
    lines = whole.encode("utf-8").split(b"\n")
    found = template_sites(template, whole, len(before), "")
    for site in found:  # the place is what the language server is asked about
        assert lines[site.row][site.column:].startswith(site.name.encode("utf-8")), site
    return " ".join({"bare": "", "self": "this.", "other": "?"}[s.form] + s.name for s in found)


@unittest.skipUnless(HAS_PARSERS, "parsers missing")
class AngularTemplateTest(unittest.TestCase):
    def table(self, cases: dict[str, str]) -> None:
        for template, expected in cases.items():
            with self.subTest(template):
                self.assertEqual(read(template), expected)

    def test_what_is_a_call_and_whose_name_it_is(self) -> None:
        self.table({
            '<b (x)="f(); this.g()" [y]="a.h()" [(z)]="k()" w="{{ l() }} f()" v="m()">n()</b>': "f this.g ?h k l",
            '<b (x)="a = f($event)" [class.w-1/2]="g()" on-y="h()"/>': "f g h", "{{ $any(f()).g?.() }}{{ h!() }}": "f ?g h",
            # pipes, with arguments
            "{{ f() | date:'short':g() }} {{ (h() | p: a ? 1 : 2) || k({ l: m() | q:1 }) }}": "f g h k m",
            # `*`: its names hold in the tag and below it
            '<b *ngFor="let f of f(); trackBy: g(); let i = index" (x)="f()"><i (x)="i()"/></b><b (x)="f()"/>': "f g ?f ?i f",
            '<b *ngIf="f() as g; else h">{{ g() }}</b>{{ g() }}': "f ?g g", '<b *ngIf="f() else g">{{ g() }}</b>': "f g",
            '<ng-template let-f="g" (x)="f()">{{ f() }}</ng-template>': "f ?f",
            # a reference holds in its whole view, before its place too, and not outside
            '{{ f() }}<b #f/>': "?f", '<b *ngIf="a"><i #f/>{{ f() }}</b>{{ f() }}': "?f f",
            # blocks
            "@if (f(); as g) { {{ g() }} } @else if (h()) { {{ g() }} } @else { {{ k() }} }": "f ?g h g k",
            "@for (f of f(); track g(f); let i = $index, h = $odd) { {{ f() + h() }} } @empty { {{ f() }} }": "f g ?f ?h f",
            "@switch (f()) { @case (g()) { {{ h() }} } @default { {{ k() }} } }": "f g h k",
            "@defer (on viewport(b); prefetch when f()) { {{ g() }} } @placeholder (minimum 5ms) { {{ h() }} }": "f g h",
            '@if (a) { @let f = g(";"); {{ f() }} } {{ f() }}': "g ?f f",
            "{n, plural, =1 {one} other {{{f()}} more}} @if (a) { {{ g() }} }": "f g",
            "<b ngNonBindable>{{ f() }}</b>{{ g() }}": "g", "<!-- {{ f() }} -->me@if.org (f()) @media (g()) {}": "",
        })

    def test_text_that_html_does_not_know_or_that_is_broken(self) -> None:
        self.table({
            "@if (a<b && f(')')) { <i (x)=\"g()\"/> }": "f g", "@let a = b<c || f();<i (x)=\"g()\"/>": "f g",
            '{{ f() <i (x)="g()"/>': "g", '@if (f() <i (x)="g()"/>': "g", '} </b> {{ f() }}': "f", '{{ f( }}{{ g() }}': "?f g",
            '@for (f of g(); track f) { <b> } </b> {{ f() }}': "g ?f", '<b (x)="f(&quot;)&quot;) &amp;&amp; g()"/>': "f g",
        })

    def test_the_steps_grow_with_the_size_only(self) -> None:
        for part in ("<b>", "{{", "@if (", "@if (a) {", "}", "@let a = ", "{{ a", "@if (a<b) {"):
            with self.subTest(part):
                grows_with_the_size_only(self, lambda size: template_sites((part + "\n") * (size // (len(part) + 1)), "", 0, ""), 5_000)


if __name__ == "__main__":
    unittest.main()
