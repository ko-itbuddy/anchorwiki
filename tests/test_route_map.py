"""The route map on three tiny invented repositories: exact links and reason codes."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.route_map.laravel_routes import LaravelRouteReader  # noqa: E402
from kagkit.adapters.route_map.lexer import LexError, tokenize  # noqa: E402
from kagkit.adapters.route_map.spring_routes import SpringRouteReader  # noqa: E402
from kagkit.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from kagkit.domain.route_map import BaseUrl, MapConfig, show_path  # noqa: E402

FIXTURES = ROOT / "tests" / "fixtures" / "route_map"


def run_map(*extra: str) -> subprocess.CompletedProcess[str]:
    sources = [f"--source={name}={FIXTURES / name}" for name in ("web", "orders", "catalog")]
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "map.py"), *sources, *extra],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=False,
    )


class TestFixtureMap(unittest.TestCase):
    data: dict

    @classmethod
    def setUpClass(cls) -> None:
        done = run_map(f"--config={FIXTURES / 'map.toml'}", "--json")
        assert done.returncode == 0, done.stderr
        cls.data = json.loads(done.stdout)

    def test_links_are_exactly_these(self) -> None:
        links = {
            (
                f"{c['file']}:{c['line']}",
                c["verb"],
                c["path"],
                f"{r['repo']}:{r['file'].rsplit('/', 1)[-1]}:{r['line']}",
                r["handler"],
            )
            for c, r in ((x["call"], x["route"]) for x in self.data["links"])
        }
        o, a = "orders:OrderController.java", "catalog:api.php"
        self.assertEqual(
            links,
            {
                ("src/orders.ts:8", "GET", "/shop/orders", f"{o}:13", "OrderController.list"),
                ("src/orders.ts:9", "GET", "/shop/orders/{}", f"{o}:16", "OrderController.show"),
                ("src/orders.ts:10", "POST", "/shop/orders", f"{o}:19", "OrderController.create"),
                ("src/orders.ts:11", "DELETE", "/shop/orders/{}", f"{o}:22", "OrderController.cancel"),
                ("src/orders.ts:16", "POST", "/shop/orders/search", f"{o}:25", "OrderController.search"),
                ("src/pages/Catalog.tsx:4", "GET", "/api/items", f"{a}:11", "ItemController.index"),
                ("src/pages/Catalog.tsx:8", "PATCH", "/api/items/{}", f"{a}:13", "ItemController.update"),
                ("src/pages/Catalog.tsx:9", "POST", "/api/items/{}/tags", f"{a}:14", "TagController.store"),
                ("src/pages/Catalog.tsx:12", "GET", "/api/reviews/{}", f"{a}:17", "ReviewController.show"),
            },
        )

    def test_gaps_carry_reason_codes(self) -> None:
        gaps = {(g["side"], g["file"].rsplit("/", 1)[-1], g["line"], g["reason"]) for g in self.data["gaps"]}
        self.assertEqual(
            gaps,
            {
                ("call", "orders.ts", 12, "partial_segment"),
                ("call", "orders.ts", 13, "constant_reference"),
                ("call", "orders.ts", 14, "non_literal_path"),
                ("call", "orders.ts", 15, "unmapped_base_url"),
                ("call", "orders.ts", 17, "dynamic_verb"),
                ("call", "orders.ts", 18, "ambiguous_route"),
                ("call", "orders.ts", 19, "no_route"),
                ("call", "orders.ts", 20, "verb_mismatch"),
                ("route", "OrderController.java", 28, "constant_reference"),
                ("route", "api.php", 21, "dynamic_registration"),
                ("route", "api.php", 24, "non_literal_path"),
            },
        )

    def test_uncalled_routes_and_coverage(self) -> None:
        uncalled = {(r["verb"], r["path"]) for r in self.data["uncalled_routes"]}
        self.assertEqual(uncalled, {("PUT", "/api/items/{}"), ("DELETE", "/api/reviews/{}")})
        self.assertEqual(
            self.data["coverage"]["scanned"],
            {"web": {"typescript": 3}, "orders": {"java": 2}, "catalog": {"php": 2}},
        )
        self.assertIn(
            {"repo": "catalog", "file": "app/helpers.php", "reason": "no_reader"},
            self.data["coverage"]["not_read"],
        )

    def test_without_config_nothing_is_assumed(self) -> None:
        done = run_map("--json")
        self.assertEqual(done.returncode, 0, done.stderr)
        data = json.loads(done.stdout)
        self.assertFalse([x for x in data["links"] if "api.php" in x["route"]["file"]])
        reasons = {g["reason"] for g in data["gaps"]}
        self.assertLessEqual({"unmapped_route_prefix", "unmapped_base_url"}, reasons)

    def test_text_output_and_bad_arguments(self) -> None:
        done = run_map()
        self.assertIn("uncalled routes", done.stdout)
        self.assertNotIn("orders.get(", done.stdout)
        self.assertEqual(run_map("--source=web=/nonexistent-dir").returncode, 2)


class TestReaders(unittest.TestCase):
    def calls(self, text: str, config: MapConfig | None = None) -> tuple[list[str], list[str]]:
        read = TsCallReader().read("r", {"a.ts": text}, config or MapConfig())
        return [f"{c.verb} {show_path(c.path)}" for c in read.calls], [g.reason for g in read.gaps]

    def test_client_forms(self) -> None:
        text = (
            'axios({ method: "put", url: "/a" }); axios("/b"); axios.request({ url: "/c" });\n'
            'window.fetch("/d/" + id); this.fetch("/no"); http.get("/e"); cache.get("key");\n'
            "fetch(`/f/${API_VERSION}`); fetch('g'); const re = /fetch('x')/;\n"
        )
        calls, gaps = self.calls(text)
        self.assertEqual(calls, ["PUT /a", "GET /b", "GET /c", "GET /d/{}"])
        self.assertEqual(gaps, ["unknown_client", "constant_reference", "relative_path"])

    def test_origin_needs_a_mapping(self) -> None:
        text = 'fetch("https://api.example.test/v1/a");'
        self.assertEqual(self.calls(text), ([], ["unmapped_base_url"]))
        config = MapConfig(base_urls={"https://api.example.test": BaseUrl()})
        self.assertEqual(self.calls(text, config), (["GET /v1/a"], []))

    def test_default_base_url(self) -> None:
        text = 'axios.defaults.baseURL = settings.API; axios.get("/a");'
        self.assertEqual(self.calls(text), ([], ["unmapped_base_url"]))

    def test_spring_skips_non_controllers(self) -> None:
        text = '@FeignClient("x") interface A { @GetMapping("/a") String a(); }'
        read = SpringRouteReader().read("r", {"A.java": text}, MapConfig())
        self.assertEqual((read.routes, [g.reason for g in read.gaps]), ([], ["client_interface_not_read"]))

    def test_laravel_resource_and_optional_parameter(self) -> None:
        text = "<?php Route::resource('a.b', C::class)->except(['create','edit','update']); Route::get('x/{y?}', C::class);"
        read = LaravelRouteReader().read("r", {"routes/web.php": text}, MapConfig())
        self.assertEqual(
            [f"{r.verb} {show_path(r.path)}" for r in read.routes],
            ["GET /a/{}/b", "POST /a/{}/b", "GET /a/{}/b/{}", "DELETE /a/{}/b/{}", "GET /x", "GET /x/{}"],
        )

    def test_unreadable_source_is_reported_not_guessed(self) -> None:
        with self.assertRaises(LexError):
            tokenize("/* open", "js")
        read = TsCallReader().read("r", {"a.ts": "const a = 'open\nfetch('/x')"}, MapConfig())
        self.assertEqual(([u.file for u in read.unread], read.calls), (["a.ts"], []))

    def test_nothing_is_written(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            (Path(folder) / "a.ts").write_text("fetch('/a');", encoding="utf-8")
            done = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "map.py"), f"--source=a={folder}"],
                capture_output=True,
                check=False,
            )
            self.assertEqual(done.returncode, 0)
            self.assertEqual([p.name for p in Path(folder).iterdir()], ["a.ts"])


if __name__ == "__main__":
    unittest.main()
