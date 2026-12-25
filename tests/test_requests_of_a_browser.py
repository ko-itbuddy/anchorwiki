"""What a browser sends without a library is a request like any other, or an open place."""

from __future__ import annotations

import importlib.util
import unittest

import tests  # noqa: F401  (settings of the test run)
from kagkit.adapters.route_map.ts_calls import TsCallReader
from kagkit.domain.route_map import MapConfig, show_path


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_typescript"), "needs the tree-sitter parsers")
class RequestsOfABrowser(unittest.TestCase):
    def read(self, code: str) -> tuple[list[tuple[str, str, str]], list[str]]:
        found = TsCallReader().read("web", {"a.tsx": code}, MapConfig())
        return [(c.verb, show_path(c.path), c.function) for c in found.calls], [g.reason for g in found.gaps]

    def test_each_of_them_is_read(self) -> None:
        for code, verb in (
            ("const xhr = new XMLHttpRequest();\n  xhr.open('POST', '/api/orders');", "POST"),
            ("this.request.open('post', '/api/orders', true);", "POST"),
            ("navigator.sendBeacon('/api/orders', data);", "POST"),
            ("window.navigator.sendBeacon('/api/orders');", "POST"),
            ("const live = new EventSource('/api/orders');", "GET"),
            ("return <form action='/api/orders' method='post'><input/></form>;", "POST"),
            ("return <form action='/api/orders'/>;", "GET"),
        ):
            with self.subTest(code):
                self.assertEqual(self.read(f"export function send(data) {{\n  {code}\n}}\n"), ([(verb, "/api/orders", "send")], []))

    def test_an_address_that_is_not_known_is_an_open_place(self) -> None:
        for code in ("const xhr = new XMLHttpRequest();\n  xhr.open(pick(), '/api/orders');", "navigator.sendBeacon(pick());", "new EventSource(pick());"):
            with self.subTest(code):
                calls, gaps = self.read(f"export function send() {{\n  {code}\n}}\n")
                self.assertEqual((calls, len(gaps)), ([], 1))

    def test_a_wrapper_gives_its_address(self) -> None:
        code = "function send(verb, url) {\n  const xhr = new XMLHttpRequest();\n  xhr.open(verb, url);\n}\nexport function save() { send('PUT', '/api/orders'); }\n"
        self.assertEqual(self.read(code), ([("PUT", "/api/orders", "save")], []))

    def test_what_only_looks_like_one_is_none(self) -> None:
        for code in ("window.open('/help', 'GET');", "dialog.open('info', '/api/orders');", "caches.open('v1');", "new Source('/api/orders');", "db.sendBeacon('/api/orders');",
                     "return <form action={save}/>;", "return <form action='#'/>;", "return <form onSubmit={save}/>;", "return <Form action='/api/orders'/>;"):
            with self.subTest(code):
                self.assertEqual(self.read(f"export function send(save) {{\n  {code}\n}}\n"), ([], []))


if __name__ == "__main__":
    unittest.main()
