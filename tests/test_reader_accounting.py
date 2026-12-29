"""Every registered reader must account for each recognized site in the sample."""

from __future__ import annotations

import importlib.util
import unittest

import tests  # noqa: F401
from kagkit.adapters.call_graph.reader import JavaCallReader
from kagkit.domain.route_map import MapConfig
from scripts import ddl, map as draw


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_typescript"), "needs map parsers")
class ReaderAccounting(unittest.TestCase):
    def test_routes_and_requests(self) -> None:
        examples = {
            "ts-calls": ("A.tsx", "const x = <form action={url}/>;"),
            "html-forms": ("a.html", "<form action='/save'></form>"),
            "spring-routes": ("A.java", '@RestController class A { @GetMapping("/a") void a() {} }'),
            "laravel-routes": ("routes/web.php", "<?php Route::get('/a', function () {});"),
            "fastapi-routes": ("a.py", "from fastapi import FastAPI\napp = FastAPI()\n@app.get('/a')\ndef a(): pass"),
            "nest-routes": ("a.ts", "import {Controller, Get} from '@nestjs/common'; @Controller() class A { @Get('/a') a(){} }"),
            "express-routes": ("a.ts", "import express from 'express'; const app=express(); app.get('/a', (q,r)=>r.end());"),
            "native-screens": ("A.tsx", "import {createStackNavigator} from '@react-navigation/stack'; const Stack=createStackNavigator(); "
                                       "function A(){} const app=<Stack.Screen name='A' component={A}/>;"),
            "spring-clients": ("A.java", 'class A { RestTemplate rest; void a(){rest.getForObject("/a", String.class);} }'),
            "php-clients": ("a.php", "<?php use Illuminate\\Support\\Facades\\Http; Http::get('/a');"),
            "python-clients": ("a.py", "import requests\nrequests.get('/a')"),
        }
        for reader in draw.make_readers():
            with self.subTest(reader.name):
                name, code = examples[reader.name]
                files = {name: code}
                result = reader.read("web", files, MapConfig())
                self.assertFalse(result.unread)
                self.assertEqual(reader.count_sites(files), 1)
                self.assertEqual(len(result.calls) + len(result.routes) + sum(g.side == reader.side for g in result.gaps), 1)

    def test_tables(self) -> None:
        examples = {
            "java-tables": ("A.java", 'class A { JdbcTemplate jdbc; void a(){jdbc.update("DELETE FROM orders");} }'),
            "php-tables": ("a.php", "<?php DB::table('orders')->get();"),
            "python-tables": ("a.py", "cursor.execute('SELECT * FROM orders')"),
            "ts-tables": ("a.ts", "db.query('SELECT * FROM orders');"),
            "mongoose": ("a.ts", "import mongoose from 'mongoose'; const Order=mongoose.model('Order', schema); Order.find({});"),
        }
        for reader in ddl._make_readers()[1]:
            with self.subTest(reader.name):
                name, code = examples[reader.name]
                files = {name: code}
                use = reader.read(files)
                self.assertFalse(use.unread)
                self.assertEqual(reader.count_sites(files), 1)
                self.assertEqual(len(use.accesses) + len(use.unsure), 1)

    def test_exclusions_are_auditable(self) -> None:
        html = next(r for r in draw.make_readers() if r.name == "html-forms")
        files = {"page.html": "<form method='dialog'></form>\n<form action='javascript:void(0)'></form>"}
        result = html.read("web", files, MapConfig())
        self.assertEqual(html.count_sites(files), 0)
        self.assertEqual(getattr(result, "excluded", []), [("form", "page.html", 1), ("form", "page.html", 2)])

    def test_library_receiver(self) -> None:
        files = {"A.java": "import java.util.List;\nclass A { void get(){} void f(List<String> xs) {\n xs.get(0);\n xs.get(1); } }"}
        facts = JavaCallReader().read("web", files)[0]
        self.assertEqual(facts.outside_by_receiver, 2)
        self.assertEqual(getattr(facts, "receiver_lines", ()), (3, 4))

    def test_same_line_and_excluded_sites(self) -> None:
        reader = next(r for r in draw.make_readers() if r.name == "ts-calls")
        files = {"page.tsx": "import './style.css';\nconst p = <><form/><form/><form onSubmit={save}/></>;\nfetch();"}
        result = reader.read("web", files, MapConfig())
        self.assertFalse(result.unread)
        self.assertEqual(reader.count_sites(files), 3)
        self.assertCountEqual([(g.line, g.detail) for g in result.gaps], [(2, "form action"), (2, "form action"), (3, "fetch")])
        self.assertCountEqual(getattr(result, "excluded", []), [("form", "page.tsx", 2), ("asset", "page.tsx", 1)])

    def test_identical_forms_are_distinct_sites(self) -> None:
        reader = next(r for r in draw.make_readers() if r.name == "ts-calls")
        files = {"page.tsx": "const p = <><form action='/a'/><form action='/a'/><form action={() => save()}/></>;"}
        result = reader.read("web", files, MapConfig())
        self.assertFalse(result.unread)
        self.assertEqual(reader.count_sites(files), 2)
        self.assertEqual((len(result.calls), len(result.gaps), len(result.excluded)), (2, 0, 1))
