"""Tests for reading `<form action>` HTTP requests in HTML, Vue templates, and Blade files."""

from __future__ import annotations

import importlib.util
import unittest

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.route_map.html_forms import HtmlFormReader
from kagkit.domain.route_map import SAME_ORIGIN, Binding, MapConfig, Route, join, show_path, split_path


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_html"), "needs the tree-sitter html parser")
class HtmlFormReaderTest(unittest.TestCase):
    def read(self, files: dict[str, str]) -> tuple[list[tuple[str, str, str]], list[tuple[str, str]]]:
        found = HtmlFormReader().read("web", files, MapConfig())
        calls = [(c.verb, c.base, show_path(c.path)) for c in found.calls]
        gaps = [(g.reason, g.detail) for g in found.gaps]
        return calls, gaps

    def test_static_forms_in_html_vue_and_blade(self) -> None:
        files = {
            "page.html": '<form action="/api/orders" method="post"><button>Save</button></form>\n',
            "Order.vue": '<template>\n  <form action="/api/items">\n    <input name="q">\n  </form>\n</template>\n<script>const x = "<form action=\'/ignored\'>";</script>\n',
            "edit.blade.php": '<form action="https://api.example/v1/orders?tab=1#top" method="POST">\n  @method(\'DELETE\')\n</form>\n',
            "patch.blade.php": '<form action="/orders/1" method="POST"><input type="hidden" name="_method" value="PATCH"></form>\n',
        }
        calls, gaps = self.read(files)
        self.assertEqual(gaps, [])
        self.assertEqual(
            calls,
            [
                ("GET", SAME_ORIGIN, "/api/items"),
                ("DELETE", "https://api.example", "/v1/orders"),
                ("POST", SAME_ORIGIN, "/api/orders"),
                ("PATCH", SAME_ORIGIN, "/orders/1"),
            ],
        )

    def test_dynamic_and_relative_forms_become_gaps(self) -> None:
        cases = (
            ("Order.vue", '<template><form :action="url" method="post"></form></template>', "dynamic_url"),
            ("a.blade.php", '<form action="{{ route(\'orders.store\') }}" method="post"></form>', "dynamic_url"),
            ("b.blade.php", '<form action="<?php echo $u; ?>" method="post"></form>', "dynamic_url"),
            ("c.html", '<form action="save" method="post"></form>', "relative_url"),
            ("d.vue", '<template><form action="/api/orders" :method="m"></form></template>', "dynamic_method"),
        )
        for path, code, reason in cases:
            with self.subTest(path=path):
                calls, gaps = self.read({path: code})
                self.assertEqual(calls, [])
                self.assertEqual([r for r, _ in gaps], [reason])

    def test_non_request_forms_are_ignored(self) -> None:
        files = {
            "a.vue": '<template><form @submit.prevent="save"></form></template>',
            "b.html": '<form action=""></form><form action="#top"></form><form action="javascript:void(0)"></form>',
        }
        self.assertEqual(self.read(files), ([], []))

    def test_links_with_server_route(self) -> None:
        found = HtmlFormReader().read("web", {"edit.blade.php": '<form action="/api/orders" method="post"></form>'}, MapConfig())
        route = Route(repo="shop", file="routes/web.php", line=5, verb="POST", path=split_path("/api/orders"), handler="OrderController@store")
        config = MapConfig(bindings={SAME_ORIGIN: Binding(server="shop")})
        links, gaps, _ = join(found.calls, [route], config)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].route.handler, "OrderController@store")
        self.assertEqual(gaps, [])


if __name__ == "__main__":
    unittest.main()
