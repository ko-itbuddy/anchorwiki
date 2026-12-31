"""Tests for reading `<form action>` HTTP requests in HTML, Vue templates, and Blade files."""

from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import subprocess
import unittest

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.route_map.html_forms import HtmlFormReader
from gungye_wiki.domain.route_map import SAME_ORIGIN, Binding, MapConfig, Route, join, show_path, split_path
from scripts import add_source, check, fetch, init
from scripts import map as map_script
from tests.test_peers import PeersCase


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
            ("th.html", '<form th:action="@{/save}" method="post"><button>Save</button></form>', "dynamic_url"),
            ("th-data.html", '<form data-th-action="@{/save}" method="post"></form>', "dynamic_url"),
            ("ng.html", '<form [action]="saveUrl" method="post"></form>', "dynamic_url"),
            ("proto.html", '<form action="//api.example/orders" method="post"></form>', "dynamic_url"),
            ("override.html", '<form method="dialog"><button formaction="/save" formmethod="post">Save</button></form>', "dynamic_url"),
            ("ext_override.html", '<form id="f1" method="dialog"></form><button form="f1" formaction="/save" formmethod="post">Save</button>', "dynamic_url"),
            ("dialog_dyn.vue", '<template><form method="dialog" :method="m"></form></template>', "relative_url"),
            ("dialog_dyn_act.vue", '<template><form action="/api/orders" method="dialog" :method="m"></form></template>', "dynamic_method"),
            ("a.blade.php", '<form action="{{ route(\'orders.store\') }}" method="post"></form>', "dynamic_url"),
            ("b.blade.php", '<form action="<?php echo $u; ?>" method="post"></form>', "dynamic_url"),
            ("c.html", '<form action="save" method="post"></form>', "relative_url"),
            ("plain.html", '<form method="post"><input name="q"></form>', "relative_url"),
            ("empty.html", '<form action="" method="post"><input name="q"></form>', "relative_url"),
            ("frag.html", '<form action="#result" method="post"><input name="q"></form>', "relative_url"),
            ("onsub_true.html", '<form method="post" onsubmit="return true"><input name="q"></form>', "relative_url"),
            ("onsub_comment.html", '<form method="post" onsubmit="/* event.preventDefault(); */ return true"><input name="q"></form>', "relative_url"),
            ("onsub_false.html", '<form method="post" onsubmit="send(); return false;"><input name="q"></form>', "relative_url"),
            ("onsub_fn.html", '<form method="post" onsubmit="return validate()"><input name="q"></form>', "relative_url"),
            ("vue_sub.vue", '<template><form method="post" @submit="logAttempt"><input name="q"></form></template>', "relative_url"),
            ("d.vue", '<template><form action="/api/orders" :method="m"></form></template>', "dynamic_method"),
            ("th-method.html", '<form action="/api/orders" th:method="${m}"></form>', "dynamic_method"),
        )
        reader = HtmlFormReader()
        for path, code, reason in cases:
            with self.subTest(path=path):
                found = reader.read("web", {path: code}, MapConfig())
                self.assertEqual(found.calls, [])
                self.assertEqual([(g.reason, g.file, g.line) for g in found.gaps], [(reason, path, 1)])
                self.assertEqual(reader.count_sites({path: code}), 1)

    def test_non_request_forms_are_ignored(self) -> None:
        files = {
            "a.vue": '<template><form @submit.prevent="save"></form><form action="/api/orders" @submit.prevent="save"></form><form v-on:submit.stop.prevent="save"></form></template>',
            "b.html": '<form action="javascript:void(0)"></form><form method="dialog"></form><form-group></form-group><!-- <form action="/x"> -->',
        }
        self.assertEqual(self.read(files), ([], []))
        self.assertEqual(HtmlFormReader().count_sites(files), 0)

    def test_deeply_nested_forms_scale_linearly(self) -> None:
        reader = HtmlFormReader()
        files = {"nested.html": '<form action="/x">' * 1600 + "</form>" * 1600}
        self.assertEqual(reader.count_sites(files), 1600)
        found = reader.read("web", files, MapConfig())
        self.assertEqual((len(found.calls), len(found.gaps)), (1600, 0))

    def test_links_with_server_route(self) -> None:
        found = HtmlFormReader().read("web", {"edit.blade.php": '<form action="/api/orders" method="post"></form>'}, MapConfig())
        route = Route(repo="shop", file="routes/web.php", line=5, verb="POST", path=split_path("/api/orders"), handler="OrderController@store")
        config = MapConfig(bindings={SAME_ORIGIN: Binding(server="shop")})
        links, gaps, _ = join(found.calls, [route], config)
        self.assertEqual(len(links), 1)
        self.assertEqual(links[0].route.handler, "OrderController@store")
        self.assertEqual(gaps, [])


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_html"), "needs the tree-sitter html parser")
class HtmlFormMapIntegrationTest(PeersCase):
    def _make_source(self, name: str, rel_file: str, body: str) -> object:
        folder = self.tmp / name
        folder.mkdir(parents=True)
        (folder / rel_file).write_text(body, encoding="utf-8")
        subprocess.run(["git", "-C", str(folder), "init", "-q", "-b", "main"], check=True)
        subprocess.run(["git", "-C", str(folder), "config", "user.name", "Test"], check=True)
        subprocess.run(["git", "-C", str(folder), "config", "user.email", "test@example.org"], check=True)
        subprocess.run(["git", "-C", str(folder), "add", "."], check=True)
        subprocess.run(["git", "-C", str(folder), "commit", "-q", "-m", "init"], check=True)
        return folder

    def test_single_unreadable_or_non_http_form_never_fails_source_and_records_gap(self) -> None:
        kb = self.tmp / "kb"
        self.ok(init, "--pack", "packs/code-repo", "--kb", str(kb), "--name", "forms", "--visibility", "private")
        sources = (
            ("thsrc", "th.html", '<form th:action="@{/save}" method="post"><button>Save</button></form>\n'),
            ("dynsrc", "dyn.html", '<form [action]="saveUrl" method="post"><button>Save</button></form>\n'),
            ("samesrc", "same.html", '<form method="post"><input name="a"></form>\n'),
            ("noopsrc", "noop.html", '<form action="javascript:void(0)"></form><form method="dialog"></form>\n'),
        )
        for name, rel_file, body in sources:
            folder = self._make_source(name, rel_file, body)
            self.ok(add_source, name, str(folder), "--kind", "code", "--kb", str(kb))
        self.ok(fetch, "--kb", str(kb))
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            rc = map_script.main(["--kb", str(kb)])
        self.assertEqual(rc, 0, out.getvalue() + err.getvalue())
        self.assertNotIn("none was read", out.getvalue() + err.getvalue())
        checked = self.ok(check, "--kb", str(kb))
        self.assertIn("dynsrc: url-dynamic=1", checked)
        self.assertIn("thsrc: base-unbound=1", checked)
        self.assertIn("noopsrc excluded: form=2", checked)

        text_out, text_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(text_out), contextlib.redirect_stderr(text_err):
            rc = map_script.main(["--kb", str(kb), "--gaps"])
        self.assertEqual(rc, 0, text_out.getvalue() + text_err.getvalue())
        self.assertIn("dynsrc:dyn.html:1", text_out.getvalue())
        self.assertIn("url-dynamic", text_out.getvalue())

        gaps_out, gaps_err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(gaps_out), contextlib.redirect_stderr(gaps_err):
            rc = map_script.main(["--kb", str(kb), "--gaps", "--json"])
        self.assertEqual(rc, 0, gaps_out.getvalue() + gaps_err.getvalue())
        gaps = json.loads(gaps_out.getvalue())
        self.assertEqual(
            sorted((g["reason"], g["at"]) for g in gaps),
            [("base-unbound", "thsrc:th.html:1"), ("url-dynamic", "dynsrc:dyn.html:1"),
             ("url-dynamic", "samesrc:same.html:1")],
        )


if __name__ == "__main__":
    unittest.main()
