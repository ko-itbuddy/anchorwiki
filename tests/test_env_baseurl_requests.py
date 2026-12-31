"""Axios environment base expressions keep request paths and require a binding."""

import importlib.util
import tomllib
import unittest
from pathlib import Path

import tests  # noqa: F401

from gungye_wiki.adapters.route_map.ts_calls import TsCallReader
from gungye_wiki.adapters.store.kb_toml import kb_config
from gungye_wiki.domain.route_map import MapConfig, Route, SourceConfig, join


ENV = "process\x2eenv"
EXPRESSION = "${" + ENV + ".API_URL}:${" + ENV + ".API_PORT}${" + ENV + ".API_VER}"
CLIENT = (
    "import axios from 'axios';\n"
    f"const baseURL = `{EXPRESSION}`;\n"
    "const client = axios.create({ baseURL });\n"
    "client.get('/orders/list');\n"
    "client.post('/orders/list');\n"
)


def orders(repo: str, verb: str = "GET", prefix: str = "v1") -> Route:
    return Route(repo, "routes.ts", 12, verb, (prefix, "orders", "list"), "orders")


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_typescript"), "parsers missing")
class EnvBaseRequests(unittest.TestCase):
    def setUp(self) -> None:
        self.calls = TsCallReader().read("web", {"client.ts": CLIENT}, MapConfig()).calls

    def test_one_suffix_match_is_only_a_candidate(self) -> None:
        links, gaps, uncalled = join(self.calls, [orders("api")], MapConfig())
        self.assertFalse(links)
        self.assertEqual(uncalled, [orders("api")])
        self.assertEqual([(g.line, g.reason, g.verb, g.path, g.base, g.detail, g.candidates) for g in gaps], [
            (4, "url_dynamic", "GET", "/orders/list", EXPRESSION, EXPRESSION, ("api:routes.ts:12",)),
            (5, "url_dynamic", "POST", "/orders/list", EXPRESSION, EXPRESSION, ()),
        ])

    def test_two_servers_remain_candidates(self) -> None:
        links, gaps, _ = join(self.calls, [orders("api"), orders("other", prefix="internal")], MapConfig())
        self.assertFalse(links)
        self.assertEqual(gaps[0].candidates, ("api:routes.ts:12", "other:routes.ts:12"))
        self.assertEqual(gaps[1].candidates, ())

    def test_binding_from_kb_toml_resolves_the_clients_requests(self) -> None:
        text = (
            'pack = "packs/code-repo"\n[sources.web.bindings]\n'
            f'"{EXPRESSION}" = {{ server = "api", prefix = "/v1" }}\n'
        )
        settings = kb_config(tomllib.loads(text), Path("kb.toml"))
        self.assertFalse(settings.unread)
        config = MapConfig(sources={"web": SourceConfig(settings.source_bindings["web"])})
        links, gaps, _ = join(self.calls, [orders("api"), orders("api", "POST"), orders("other")], config)
        self.assertFalse(gaps)
        self.assertEqual([(link.call.verb, link.route.repo, link.route.path) for link in links], [
            ("GET", "api", ("v1", "orders", "list")), ("POST", "api", ("v1", "orders", "list")),
        ])
