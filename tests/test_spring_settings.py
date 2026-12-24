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

from kagkit.adapters.route_map.spring_routes import SpringRouteReader  # noqa: E402
from kagkit.domain.route_map import Call, MapConfig, SourceConfig, Binding, join, show_path  # noqa: E402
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
class TestPathsFromSettings(unittest.TestCase):
    def test_one_value_and_the_line_that_sets_it(self) -> None:
        for name, source, line in (
            ("application.yml", "shop:\n  api: /v1\n", 2),
            ("application.yaml", "shop.api: '/v1' # first\n", 1),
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
class TestSettingsInTheKb(KbCase):
    def setUp(self) -> None:
        super().setUp()
        self.allow(FALLBACK)

    def evidence(self, key: str) -> list[tuple[str, int]]:
        found = [e for e in self.rows().table("evidence") if e["row_key"] == key]
        places = [json.loads(e["locator_json"]) for e in sorted(found, key=lambda e: e["seq"])]
        return [(p["path"], p["line"]) for p in places]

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
