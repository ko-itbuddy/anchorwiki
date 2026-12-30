"""Server-template requests and fragments retain their source lines."""

from unittest import TestCase

from kagkit.adapters.route_map.server_templates import ServerTemplateCallReader, ServerTemplateReader, template_unread_counts
from kagkit.domain.route_map import MapConfig, show_path


class ServerTemplateMapTest(TestCase):
    def test_thymeleaf_requests_ignore_static_files_and_recover_per_tag(self):
        files = {
            "views/cart.html": """<form method="post" th:action="@{/orders/{id}(id=${o.id},confirm=${flag})}"></form>
<a th:href="@{${next}}">next</a>
<a th:href="@{/broken">broken</a>
<a th:href="@{/after}">after</a>
<link th:href="@{/css/app.css(v=${version})}" />
<img th:src="@{/images/logo.png}" />
<img th:src="@{/api/camera.png}" />
<button th:onclick="|location.href='@{/checkout}'|">go</button>
<script th:inline="javascript">const url = [[@{/api/options(q=${filter})}]];</script>
<div th:replace="~{parts/head :: header}"></div>
<a th:href="@{'/items/' + ${item.id}}">item</a>
<div th:insert="~{::local}"></div>""",
            "views/parts/head.html": "<header>heading</header>",
        }
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual({(call.verb, show_path(call.path), call.line) for call in read.calls}, {
            ("POST", "/orders/{}", 1), ("GET", "/after", 4), ("GET", "/api/camera.png", 7),
            ("GET", "/checkout", 8), ("GET", "/api/options", 9), ("GET", "/items/{}", 11),
        })
        self.assertEqual([(gap.file, gap.line) for gap in read.gaps], [("views/cart.html", 2), ("views/cart.html", 3)])
        self.assertEqual(template_unread_counts(read.gaps), {"shop": 2})
        facts = ServerTemplateCallReader().read("shop", files)
        self.assertEqual(facts[0].refs[0].target, ("views/parts/head.html", ""))

    def test_other_engines_read_source_links_and_fragments(self):
        files = {
            "routes/web.php": "Route::post('/orders', OrderController::class)->name('orders.add');",
            "views/cart.blade.php": '<form method="post" action="{{ route(\'orders.add\') }}"></form>\n@include("partials.cart")',
            "views/partials/cart.blade.php": "<div>Cart</div>",
            "views/order.vm": '<a href="/orders/$id">order</a> #parse("common.vm")',
            "views/common.vm": "",
            "views/receipt.ftl": '<a href="/receipts/${id}">receipt</a> <#include "base.ftlh">',
            "views/base.ftlh": "",
            "views/cart.jsp": '<c:url value="/basket" />',
            "views/cart.twig": '<a href="{{ url(\'/cart\') }}">cart</a> {% include "base.twig" %}',
            "views/base.twig": "",
            "views/cart.mustache": '<a href="/cart/{{id}}">cart</a> {{> totals}}',
            "views/totals.mustache": "",
            "views/cart.hbs": '<a href="/items/{{id}}">user</a> {{> total}}',
            "views/total.hbs": "",
        }
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual({(call.verb, show_path(call.path)) for call in read.calls}, {
            ("POST", "/orders"), ("GET", "/orders/{}"), ("GET", "/receipts/{}"),
            ("GET", "/basket"), ("GET", "/cart"), ("GET", "/cart/{}"), ("GET", "/items/{}"),
        })
        self.assertEqual(read.gaps, [])
        reader = ServerTemplateCallReader()
        facts = reader.read("shop", {path: content for path, content in files.items() if reader.language(path)})
        self.assertEqual(sum(len(item.refs) for item in facts), 6)
