"""Custom Laravel facades follow declared bindings and keep ambiguity open."""

import importlib.util
import unittest

import tests  # noqa: F401

from gungye_wiki.adapters.call_graph.reader import PhpCallReader
from gungye_wiki.domain.code_facts import FileFacts

FACADE = r"""<?php
namespace App;
use Illuminate\Support\Facades\Facade as Base;
{doc}
class Orders extends Base {{
    protected static function getFacadeAccessor() {{ return {accessor}; }}
}}
"""
SERVICES = """<?php namespace App;
class Service { public function submit() {} public function fake() {} }
class Backup { public function submit() {} }
"""
PROVIDER = r"""<?php namespace App;
use Illuminate\Support\ServiceProvider as Provider;
class Bindings extends Provider {{
    public function register() {{ {bindings} }}
}}
"""


def read(accessor: str, calls: str, *, doc: str = "", bindings: str = "") -> FileFacts:
    files = {
        "Facade.php": FACADE.format(doc=doc, accessor=accessor), "Services.php": SERVICES,
        "Bindings.php": PROVIDER.format(bindings=bindings),
        "Use.php": r"<?php namespace Web; use App\Orders as Supplier; " + calls,
        "config/app.php": r"<?php return ['aliases' => ['OrdersAlias' => \App\Orders::class]];",
    }
    return next(f for f in PhpCallReader().read("app", files) if f.path == "Use.php")


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_php"), "PHP parser missing")
class PhpFacades(unittest.TestCase):
    def test_class_accessor_and_both_aliases(self) -> None:
        facts = read("Service::class", r"Supplier::submit(); \OrdersAlias::submit();")
        self.assertEqual([r.target for r in facts.refs], [("Services.php", "Service.submit")] * 2)

    def test_container_bindings(self) -> None:
        for binding in (
            "$this->app->bind('orders', fn() => new Service());",
            "$this->app->singleton('orders', function () { return new Service(); });",
            "$this->app->scoped('orders', Service::class);",
            "$this->app->instance('orders', new Service());",
        ):
            with self.subTest(binding=binding):
                ref, = read("'orders'", "Supplier::submit();", bindings=binding).refs
                self.assertEqual(ref.target, ("Services.php", "Service.submit"))

    def test_docblock_hints_are_candidates(self) -> None:
        for tag in ("@see Service::submit", "@mixin Service"):
            with self.subTest(tag=tag):
                ref, = read("'unknown'", "Supplier::submit();", doc=f"/** {tag} */").refs
                self.assertIsNone(ref.target)
                self.assertEqual(ref.among, (("Services.php", "Service.submit"),))
        annotated, = read("'unknown'", "Supplier::submit();", doc="/** @method static void submit() */").refs
        self.assertIsNone(annotated.target)
        self.assertEqual(set(annotated.among), {("Services.php", "Service.submit"), ("Services.php", "Backup.submit")})

    def test_distinct_bindings_are_ambiguous(self) -> None:
        ref, = read("'orders'", "Supplier::submit();",
                    bindings="$this->app->bind('orders', Service::class); "
                             "$this->app->singleton('orders', fn() => new Backup());").refs
        self.assertIsNone(ref.target)
        self.assertEqual(set(ref.among), {("Services.php", "Service.submit"), ("Services.php", "Backup.submit")})

    def test_framework_methods_do_not_forward(self) -> None:
        facts = read("Service::class", "Supplier::fake(); Supplier::swap(null); Supplier::spy(); "
                     "Supplier::shouldReceive('x'); Supplier::clearResolvedInstances();")
        self.assertEqual(facts.refs, ())
        self.assertEqual((facts.calls_read, facts.outside_by_receiver), (5, 5))
