"""API paths whose text is in the settings files of a Spring module."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for place in (str(ROOT), str(ROOT / "tests")):
    if place not in sys.path:
        sys.path.insert(0, place)

import tests  # noqa: E402, F401 - settings of its own

from gungye_wiki.adapters.route_map.spring_routes import SpringRouteReader, _operations  # noqa: E402
from gungye_wiki.adapters.route_map.spring_queues import _read_settings, _Settings, _Unsure  # noqa: E402
from gungye_wiki.adapters.route_map.spring_settings import documents, is_private  # noqa: E402
from gungye_wiki.adapters.route_map.yaml_tree import YamlUnread, parse_yaml  # noqa: E402
from gungye_wiki.domain.route_map import Call, MapConfig, SourceConfig, Binding, join, show_path  # noqa: E402
from invented_keys import bot_token, github_token  # noqa: E402
from test_map_kb import FALLBACK, KbCase, run  # noqa: E402
from test_map_write import commit  # noqa: E402
from test_route_map import NEEDS_PARSERS  # noqa: E402
from scripts import answer, build, query  # noqa: E402

KITES = "src/main/java/Kites.java"
RES = "src/main/resources/"


def controller(path: str) -> str:
    return f'@RestController\n@RequestMapping("{path}")\nclass Kites {{\n  @GetMapping("/orders")\n  Object all() {{ return null; }}\n}}\n'


def read(files: dict[str, str], path: str = "${shop.api}"):
    return SpringRouteReader().read("api", {KITES: controller(path), **files}, MapConfig())


def paths(files: dict[str, str], path: str = "${shop.api}") -> dict[str, str]:
    """path -> environment"""
    return {show_path(r.path): r.environment for r in read(files, path).routes}


@NEEDS_PARSERS
class TestPropertiesLines(unittest.TestCase):
    def test_a_line_is_split_as_java_splits_it(self) -> None:
        cases = {
            "a.b=/x": ("a.b", "/x"), "a : /x": ("a", "/x"), "a /x": ("a", "/x"), "a": ("a", ""),
            "a\\=b=c\\:d": ("a=b", "c:d"), "a=x\\ty": ("a", "x\ty"), "=nameless": None,
            "a=x,\\\n   y": ("a", "x,y"),
        }
        for written, expected in cases.items():
            found = [pair[:2] for document in documents("application.properties", written) for pair in document]
            self.assertEqual(found, [expected] if expected else [], written)


class TestPathsFromSettings(unittest.TestCase):
    grouped = """spring:
  profiles:
    group:
      dev: [dev, common]
      prod: [prod, common]
---
spring.config.activate.on-profile: common
shop.api: /api/v1
"""

    def test_shared_group_setting(self) -> None:
        found = read({RES + "application.yml": self.grouped})
        self.assertEqual([show_path(r.path) for r in found.routes], ["/api/v1/orders"])
        self.assertEqual(found.gaps, [])
        self.assertTrue(found.routes[0].settings)

    def test_group_override_and_unrelated_profile(self) -> None:
        extra = "---\nspring.config.activate.on-profile: prod\nshop.api: /api/v2\n"
        files = {RES + "application.yml": self.grouped + extra}
        self.assertEqual(paths(files), {"/api/v1/orders": "dev", "/api/v2/orders": "prod"})
        files[RES + "application-qa.properties"] = "other=1"
        self.assertEqual([g.reason for g in read(files).gaps], ["setting_not_found"])

    def test_include_chain_and_group_cycle(self) -> None:
        source = """spring.profiles.group.dev: [bridge]
spring.profiles.group.bridge: dev
---
spring.config.activate.on-profile: bridge
spring.profiles.include: [common]
---
spring.config.activate.on-profile: common
shop.api: /api/v1
"""
        found = read({RES + "application.yml": source})
        self.assertEqual([show_path(r.path) for r in found.routes], ["/api/v1/orders"])
        self.assertEqual(found.gaps, [])

    def test_one_value_and_the_line_that_sets_it(self) -> None:
        for name, source, line in (
            ("application.yml", "shop:\n  api: /v1\n", 2),
            ("application.yaml", "shop.api: /v1\n", 1),
            ("application.properties", "# paths\nshop.api=/v1\n", 2),
            ("application.properties", "shop.api : \\\n  /v1\n", 1),
            ("config/application.yml", "shop:\n  api: /v1\n", 2),
        ):
            with self.subTest(name=name, source=source):
                found = read({RES + name: source})
                self.assertEqual([(show_path(r.path), r.environment, r.settings) for r in found.routes],
                                 [("/v1/orders", "", ((RES + name, line),))])
                self.assertEqual(found.gaps, [])

    def test_every_environment_with_its_own_value(self) -> None:
        both = {"/v1/orders": "기본", "/dev/orders": "dev"}
        base, dev = "shop:\n  api: /v1\n", "shop:\n  api: /dev\n"
        self.assertEqual(paths({RES + "application.yml": base, RES + "application-dev.yml": dev}), both)
        activate = "---\nspring:\n  config:\n    activate:\n      on-profile: dev\n"
        self.assertEqual(paths({RES + "application.yml": base + activate + dev}), both)
        properties = "shop.api=/v1\n#---\nspring.config.activate.on-profile=dev\nshop.api=/dev\n"
        self.assertEqual(paths({RES + "application.properties": properties}), both)

    def test_same_value_everywhere_is_one_path(self) -> None:
        same = "shop:\n  api: /v1\n"
        self.assertEqual(paths({RES + "application.yml": same, RES + "application-dev.yml": same}), {"/v1/orders": ""})

    def test_an_environment_without_a_value_follows_the_default_file(self) -> None:
        files = {RES + "application.yml": "shop:\n  api: ${shop.root}/v1\n  root: /a\n",
                 RES + "application-dev.yml": "shop:\n  root: /b\n", RES + "application-qa.yml": "other: 1\n"}
        self.assertEqual(paths(files), {"/a/v1/orders": "기본", "/b/v1/orders": "dev"})

    def test_a_value_of_one_environment_only(self) -> None:
        found = read({RES + "application.yml": "other: 1\n", RES + "application-dev.yml": "shop:\n  api: /dev\n"})
        self.assertEqual([(show_path(r.path), r.environment) for r in found.routes], [("/dev/orders", "dev")])
        self.assertEqual(found.gaps, [])
        found = read({RES + "application-dev.yml": "shop:\n  api: /dev\n", RES + "application-live.yml": "other: 1\n"})
        self.assertEqual([show_path(r.path) for r in found.routes], ["/dev/orders"])
        self.assertEqual([(g.reason, "shop.api" in g.detail) for g in found.gaps], [("setting_not_found", True)])

    def test_properties_win_over_yml(self) -> None:
        files = {RES + "application.yml": "shop:\n  api: /yml\n", RES + "application.properties": "shop.api=/v1\n"}
        self.assertEqual(paths(files), {"/v1/orders": ""})

    def test_the_default_in_the_code_comes_last(self) -> None:
        self.assertEqual(paths({}, "${shop.api:/v1}"), {"/v1/orders": ""})
        self.assertEqual(paths({}, "${shop.api:${shop.old:/v0}}"), {"/v0/orders": ""})
        self.assertEqual(paths({RES + "application.yml": "shop:\n  api: /v2\n"}, "${shop.api:/v1}"), {"/v2/orders": ""})

    def test_what_is_not_found_or_not_certain_is_named(self) -> None:
        cases = {
            "setting_not_found": {RES + "application.yml": "shop:\n  other: /v1\n"},
            "setting_not_certain": {RES + "application.yml":
                                    "shop.api: /v1\n---\nspring.config.activate.on-profile: '!live'\nshop.api: /x\n"},
        }
        for reason, files in cases.items():
            with self.subTest(reason=reason):
                found = read(files)
                self.assertEqual(found.routes, [])
                self.assertEqual([(g.reason, g.detail) for g in found.gaps], [(reason, "Kites.all ${shop.api}")])
        two = {RES + "application.yml": "shop.api: /a\n", RES + "application.yaml": "shop.api: /b\n"}
        self.assertEqual([g.reason for g in read(two).gaps], ["setting_not_certain"])
        loop = {RES + "application.yml": "shop.api: ${shop.api}\n"}
        self.assertEqual([g.reason for g in read(loop).gaps], ["setting_not_certain"])
        self.assertEqual([g.reason for g in read({RES + "application.yml": "shop.api: *root\n"}).gaps], ["setting_not_certain"])

    def test_names_are_matched_the_way_spring_does(self) -> None:
        files = {RES + "application.yml": "shop:\n  orderApi: /v1\n"}
        self.assertEqual(paths(files, "${shop.order-api}"), {"/v1/orders": ""})
        files = {RES + "application.yml": "shop:\n  order-api: /v1\n"}
        self.assertEqual(paths(files, "${shop.orderApi}"), {})

    def test_a_module_uses_only_its_own_files(self) -> None:
        files = {}
        for module in ("one", "two"):
            files[f"{module}/{KITES}"] = controller("${shop.api}")
            files[f"{module}/{RES}application.yml"] = f"shop:\n  api: /{module}\n"
        files[f"three/{KITES}"] = controller("${shop.api}")
        found = SpringRouteReader().read("api", files, MapConfig())
        self.assertEqual({(r.file, show_path(r.path)) for r in found.routes},
                         {(f"{m}/{KITES}", f"/{m}/orders") for m in ("one", "two")})
        self.assertEqual([g.file for g in found.gaps], [f"three/{KITES}"])

    def test_a_call_to_one_of_the_paths_reaches_the_api(self) -> None:
        routes = read({RES + "application.yml": "shop.api: /v1\n", RES + "application-dev.yml": "shop.api: /dev\n"}).routes
        config = MapConfig(sources={"web": SourceConfig({"API": Binding("api")})})
        links, gaps, uncalled = join([Call("web", "a.ts", 1, "GET", ("dev", "orders"), "API")], routes, config)
        self.assertEqual(([show_path(x.route.path) for x in links], gaps, uncalled), (["/dev/orders"], [], []))


@NEEDS_PARSERS
class TestYaml(unittest.TestCase):
    def test_what_counts_as_the_value_of_a_setting(self) -> None:
        """None = the setting is there, but its value cannot be told."""
        for source, wanted in (
            ("a:\n  b.c: x\n  '[d.e]': y\n", {"a.b.c": "x", "a[d.e]": "y"}),
            ("a: ~\nb:\nc: ''\n", {"a": "", "b": "", "c": ""}),
            ("a: 010\nb: 0x1\nc: yes\nd: 1.10\n", dict.fromkeys("abcd")),  # Java is given 8, 1, true and 1.1
            ("a: '010'\nb: 8080\nc: true\nd: 1.5\n", {"a": "010", "b": "8080", "c": "true", "d": "1.5"}),
            ("a: [x, {b: y}]\n", {"a": None, "a[0]": "x", "a[1].b": "y"}),
            ("a: {}\nb: !own x\nc: |\n  x\n  y\nd: >-\n  /x\n", {"a": None, "b": None, "c": None, "d": "/x"}),
            ("a: &one {b: x, c: y}\nd:\n  <<: *one\n  c: z\n", {"a.b": "x", "a.c": "y", "d.b": "x", "d.c": "z"}),
            ("a: @project.version@\nb: x@y\n", {"a": "@project.version@", "b": "x@y"}),  # filled in by Maven
            ("spring.profiles: [dev, qa]\n", {"spring.profiles": "dev,qa", "spring.profiles[0]": "dev", "spring.profiles[1]": "qa"}),
        ):
            with self.subTest(source):
                self.assertEqual({k: v for document in documents("a.yml", source) for k, v, _ in document}, wanted)

    def test_a_broken_file_is_refused_as_a_whole_and_not_repeated(self) -> None:
        many = "a0: &a0 [x, x, x, x, x, x, x, x, x]\n" + "".join(
            f"a{i}: &a{i} [{', '.join([f'*a{i - 1}'] * 9)}]\n" for i in range(1, 10))
        for source, why in (
            ("ok: 1\nplum77: [\n", "line 3: no valid YAML"),
            ("plum77: *none\n", "line 1: no valid YAML"),
            ("\ta: 1\n", "line 1: no valid YAML"),
            ("a: " + "[" * 60 + "]" * 60, "line 1: too deep"),
            (many, "aliases unfold to too much"),
            ("a: &a [*a]\n", "aliases unfold to too much"),
            ("<<: plum77\n", "line 1: `<<` needs a mapping"),
            ("a: x\n" * 1_000_000, "too large"),
        ):
            with self.subTest(source[:40]):
                with self.assertRaises(YamlUnread) as raised:
                    parse_yaml(source)
                self.assertEqual(str(raised.exception), why)

    def test_a_broken_file_settles_nothing(self) -> None:
        broken = {RES + "application.yml": "shop:\n  api: /v1\nother: [\n"}
        found = read(broken)
        self.assertEqual((found.routes, [g.reason for g in found.gaps]), ([], ["setting_not_certain"]))
        self.assertEqual([(u.file, u.reason) for u in found.unread], [(RES + "application.yml", "parse_error: line 4: no valid YAML")])
        self.assertEqual([g.reason for g in read(broken, "/v1").gaps], ["setting_not_certain"])  # it may set a context path
        one_environment = {RES + "application.yml": "shop.api: /v1\n", RES + "application-dev.yml": "a: [\n"}
        found = read(one_environment)
        self.assertEqual([(show_path(r.path), r.environment) for r in found.routes], [("/v1/orders", "기본")])
        self.assertEqual([g.reason for g in found.gaps], ["setting_not_certain"])

    def test_a_context_path_is_found_however_its_name_is_split(self) -> None:
        self.assertEqual(paths({RES + "application.yml": "---\nserver.servlet:\n  context-path: /in\n"}, "/v1"), {"/in/v1/orders": ""})

    def test_the_name_of_a_queue_needs_a_certain_value(self) -> None:
        for source in ("queue: [a, b]\n", "queue: |\n  a\n  b\n", "queue: a\nother: [\n"):
            settings = _Settings()
            _read_settings(settings, "application.yml", source)
            with self.subTest(source), self.assertRaisesRegex(_Unsure, "setting_not_certain"):
                settings.text("${queue}")

    def test_an_openapi_file_may_use_every_form_of_yaml(self) -> None:
        source = ("---\npaths:\n  /a: {get: {operationId: one, tags: [x]}}\n  ? /b\n  : post: &p\n      operationId: two\n"
                  "      tags:\n      - y\n  /c:\n    put: *p\n  /d: [1]\n")
        self.assertEqual(_operations("api.yaml", source), [
            ("/a", "GET", 3, "one", "x"), ("/b", "POST", 5, "two", "y"), ("/c", "PUT", 10, "two", "y"), ("/d", "", 11, "", "")])


@NEEDS_PARSERS
class TestPrivateValues(unittest.TestCase):
    def test_one_of_several_keys_is_private(self) -> None:
        self.assertTrue(is_private("app.api-keys[0]"))
        self.assertFalse(is_private("app.paths[0]"))

    YML = ("shop:\n  api: /open\nhook:\n  token: k1te77plumharbor\n  token-path: /k1te77plumharbor\n  deep-token: a/b\n"
           "  via: ${hook.token}\n  note: " + github_token() + "\n")

    def test_the_name_stands_for_the_value(self) -> None:
        files = {RES + "application.yml": self.YML}
        for written, wanted in (
            ("${shop.api}/${hook.token}", "/open/{hook.token}/orders"),
            ("/in/${hook.via}", "/in/{hook.token}/orders"),
            ("/in${hook.token-path}", "/in/{hook.token-path}/orders"),
            ("/in/${hook.note}", "/in/{hook.note}/orders"),
            ("/in/${other.apiKey:k1te77plumharbor}", "/in/{other.apiKey}/orders"),
        ):
            with self.subTest(written):
                found = read(files, written)
                self.assertEqual([show_path(r.path) for r in found.routes], [wanted])
                self.assertNotIn("1te77plum", repr(found))
                self.assertNotIn(4, [line for r in found.routes for _, line in r.settings])

    def test_a_private_value_that_fills_no_whole_part_gives_no_path(self) -> None:
        for written in ("/bot${hook.token}", "/in/${hook.deep-token}"):
            with self.subTest(written):
                found = read({RES + "application.yml": self.YML}, written)
                self.assertEqual((found.routes, len(found.gaps)), ([], 1))
                self.assertNotIn("1te77plum", repr(found))

    def test_which_names_are_private(self) -> None:
        for name in ("telegram.token", "botToken", "BOT_TOKEN", "hook.secret", "db.password", "app.api-key", "app.apikey", "sign.key"):
            self.assertTrue(is_private(name), name)
        for name in ("shop.api", "max-tokens", "monkey.path", "keyboard.path", "app.compass"):
            self.assertFalse(is_private(name, "/v1"), name)

    def test_a_call_still_reaches_the_api(self) -> None:
        routes = read({RES + "application.yml": self.YML}, "/in/${hook.token}").routes
        call = Call("web", "a.ts", 1, "GET", ("in", "{}", "orders"), "/")
        links, gaps, _ = join([call], routes, MapConfig(bindings={"/": Binding("api")}))
        self.assertEqual((len(links), gaps), (1, []))


class TestSettingsInTheKb(KbCase):
    def setUp(self) -> None:
        super().setUp()
        self.allow(FALLBACK)

    def evidence(self, key: str) -> list[tuple[str, int]]:
        found = [e for e in self.rows().table("evidence") if e["row_key"] == key]
        places = [json.loads(e["locator_json"]) for e in sorted(found, key=lambda e: e["seq"])]
        return [(p["path"], p["line"]) for p in places]

    def test_a_private_value_is_in_no_file_and_no_answer(self) -> None:
        values = (bot_token("kiteXw9Qz_plum77"), "k1te77plumharbor", "plum88harborkite")
        yml = f"shop:\n  api: /open77path\ntelegram:\n  token: {values[0]}\nhook:\n  secret: {values[1]}\n"
        for name, shown_as in (("telegram.token", "{telegram.token}"), ("hook.secret", "{hook.secret}"),
                               (f"mail.password:{values[2]}", "{mail.password}")):
            with self.subTest(name):
                commit(self.root / "api", {"src/main/java/Orders.java": controller("${shop.api}/${" + name + "}"),
                                           RES + "application.yml": yml})
                self.map()
                self.assertEqual(run(build.main, "--kb", str(self.kb))[0], 0)
                route = f"/v1/open77path/{shown_as}/orders"
                shown = "".join(run(main, "--kb", str(self.kb), "orders")[1] for main in (query.main, answer.main))
                self.assertIn(route, shown)
                self.assertEqual(self.evidence(f"node:route.api/GET {route}"),
                                 [("src/main/java/Orders.java", 4), (RES + "application.yml", 2)])
                # The sources hold the values themselves; everything else here was written by the program.
                kept = [p for p in self.root.rglob("*") if p.is_file() and self.root / "api" not in p.parents]
                self.assertTrue(any(b"open77path" in p.read_bytes() for p in kept))
                for value in values:
                    self.assertNotIn(value, shown)
                    self.assertEqual([str(p) for p in kept if value.encode() in p.read_bytes()], [])

    def test_both_files_are_cited_and_no_other_value_is_kept(self) -> None:
        java = controller("${shop.api}")
        commit(self.root / "api", {
            "src/main/java/Orders.java": java,
            RES + "application.yml": "spring:\n  datasource:\n    password: kite-pass-77\nshop:\n  api: /in\n",
            RES + "application-dev.yml": "shop:\n  api: /dev\n",
        })
        self.map()
        route = "route.api/GET /v1/in/orders"
        self.assertEqual(self.evidence(f"node:{route}"),
                         [("src/main/java/Orders.java", 4), (RES + "application.yml", 5)])
        summaries = {n["id"]: n["summary"] for n in self.rows().table("node") if n["type"] == "route" and "/api/" not in n["id"]}
        self.assertEqual(summaries[route], "GET /v1/in/orders in src/main/java/Orders.java (기본)")
        self.assertEqual(summaries["route.api/GET /v1/dev/orders"], "GET /v1/dev/orders in src/main/java/Orders.java (dev)")
        self.bind(cited=True)
        self.map()
        self.assertEqual(run(build.main, "--kb", str(self.kb))[0], 0)
        for path in self.kb.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"kite-pass-77", path.read_bytes(), path)
        shown = run(query.main, "--kb", str(self.kb), "/v1/in/orders")[1] + run(answer.main, "--kb", str(self.kb), "/v1/in/orders")[1]
        self.assertIn("application.yml", shown)
        self.assertIn("(기본)", shown)
        self.assertNotIn("kite-pass-77", shown)


if __name__ == "__main__":
    unittest.main()
