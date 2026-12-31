"""Server-template requests and fragments retain their source lines."""

from unittest import TestCase

import tests  # noqa: F401 - settings of its own

from gungye_wiki.adapters.route_map.server_templates import (
    ServerTemplateCallReader, ServerTemplateReader, _prototype_markup, _route_names, _scan_xhtml, template_unread_counts,
)
from gungye_wiki.adapters.route_map.syntax import parse_loosely, walk
from gungye_wiki.application.map_uc import RouteMap
from gungye_wiki.domain.route_map import MapConfig, show_path
from scripts.map import as_data, as_text


class ServerTemplateMapTest(TestCase):
    def test_attributes_consume_quoted_values_before_reading_links(self):
        files = {"views/cart.html": """<a title="Try th:href='@{/fake}'"
          data-example='th:href="@{/also-fake}"' th:href="@{/real}">cart</a>"""}
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual([show_path(call.path) for call in read.calls], ["/real"])
        self.assertEqual(read.gaps, [])

    def test_tag_like_markup_inside_quoted_attribute_stays_text(self):
        for attribute in ("title", "data-example"):
            with self.subTest(attribute=attribute):
                files = {"views/cart.html": f"""<a {attribute}="x <em th:href='@{{/fake}}' y"
                         th:href="@{{/real}}"></a>"""}
                read = ServerTemplateReader().read("shop", files, MapConfig())
                self.assertEqual([show_path(call.path) for call in read.calls], ["/real"])
                self.assertEqual(read.gaps, [])

    def test_closed_script_keeps_tag_like_javascript_in_body(self):
        for javascript in ('if (a<b && enabled) { const url = [[@{/api/script}]]; }',
                           'const markup = "<p>"; const url = [[@{/api/script}]];'):
            with self.subTest(javascript=javascript):
                files = {"views/cart.html": f'<script>{javascript}</ScRiPt >\n<a th:href="@{{/after}}"></a>'}
                read = ServerTemplateReader().read("shop", files, MapConfig())
                self.assertEqual([(show_path(call.path), call.line) for call in read.calls],
                                 [("/api/script", 1), ("/after", 2)])
                self.assertEqual(read.gaps, [])

    def test_unclosed_attribute_recovers_at_following_tag(self):
        files = {"views/cart.html": '<div title="장바구니\n<a th:href="@{/after}"></a>'}
        self.assertTrue(any(node.type == "start_tag" and node.has_error
                            for node in walk(parse_loosely("html", files["views/cart.html"].encode()))))
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual([(show_path(call.path), call.line) for call in read.calls], [("/after", 2)])
        self.assertEqual(read.gaps, [])

    def test_unclosed_attribute_in_error_node_keeps_surrounding_links(self):
        cases = (
            ("""<a th:href="@{/before}" title="broken\n<a th:href='@{/after}'></a>""", [
                ("/before", 1), ("/after", 2),
            ]),
            ("""<div title="broken <a th:href='@{/after}'></a>""", [("/after", 1)]),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                root = parse_loosely("html", source.encode())
                self.assertTrue(any(node.is_error and node.start_byte == 0 for node in walk(root)))
                read = ServerTemplateReader().read("shop", {"views/cart.html": source}, MapConfig())
                self.assertEqual([(show_path(call.path), call.line) for call in read.calls], expected)
                self.assertEqual(read.gaps, [])

    def test_thymeleaf_prototype_only_comments_expose_links(self):
        cases = (
            ('<!--/*/ <a th:href="@{/real}"></a> /*/-->', [("/real", 1)]),
            ('<!--/*/\n<a th:href="@{/real}"></a>\n<!-- <a th:href="@{/ignored}"></a> -->\n/*/-->',
             [("/real", 2)]),
            ('<!-- <a th:href="@{/ignored}"></a> -->', []),
            ('<!--/* <a th:href="@{/ignored}"></a> */-->', []),
            ('<!--/*/ <a th:href="@{/ignored}"></a> -->', []),
            ('<!--/*/ <a href="/ignored"></a> /*/-->', []),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                read = ServerTemplateReader().read("shop", {"views/cart.html": source}, MapConfig())
                self.assertEqual([(show_path(call.path), call.line) for call in read.calls], expected)
                self.assertEqual(read.gaps, [])

    def test_consecutive_unclosed_attributes_recover_at_following_tag(self):
        cases = (
            ("""<div title="broken\n<div title="still broken\n<a th:href='@{/after}'></a>""", 3),
            ('<div title="broken\n<div title="still broken\n<a th:href="@{/after}"></a>', 3),
            ('<div title="broken <div title="still broken <a th:href="@{/after}"></a>', 1),
        )
        for source, line in cases:
            with self.subTest(source=source):
                read = ServerTemplateReader().read("shop", {"views/cart.html": source}, MapConfig())
                self.assertEqual([(show_path(call.path), call.line) for call in read.calls], [("/after", line)])
                self.assertEqual(read.gaps, [])

    def test_thymeleaf_prototype_continues_after_an_inner_comment(self):
        prefix = '<!--/*/\n<a th:href="@{/real}"></a>\n<!-- ordinary -->\n'
        cases = (
            ('/*/-->', []),
            ('<a th:href="@{/after}"></a>\n/*/-->', [("/after", 4)]),
            ('<span>literal text</span>\n/*/-->', []),
            ('<!-- ordinary two -->\n/*/-->', []),
            ('<a title="/*/-->" th:href="@{/after}"></a>\n/*/-->', [("/after", 4)]),
        )
        for extension in ("html", "xhtml"):
            for suffix, after in cases:
                with self.subTest(extension=extension, suffix=suffix):
                    file = f"views/cart.{extension}"
                    read = ServerTemplateReader().read("shop", {file: prefix + suffix}, MapConfig())
                    self.assertEqual([(show_path(call.path), call.line) for call in read.calls],
                                     [("/real", 2), *after])
                    self.assertEqual(read.gaps, [])

    def test_thymeleaf_prototype_ignores_literal_delimiters_after_an_inner_comment(self):
        opening, closing = b"<!--/*/", b"/*/-->"
        prefix = b'\n<a th:href="@{/real}"></a>\n<!-- ordinary -->\n'
        cases = (
            (b'<a title="<!--/*/ literal /*/-->" th:href="@{/after}"></a>', [("/after", 4)]),
            (b'<textarea><!--/*/ literal /*/--></textarea>', []),
            (b'<script><!--/*/ literal /*/--></script>', []),
        )
        for extension in ("html", "xhtml"):
            for body, after in cases:
                with self.subTest(extension=extension, body=body):
                    file = f"views/cart.{extension}"
                    data = opening + prefix + body + b"\n" + closing
                    expected = b" " * len(opening) + prefix + body + b"\n" + b" " * len(closing)
                    root = parse_loosely("html", data)
                    self.assertEqual(_prototype_markup(file, data, root), expected)
                    read = ServerTemplateReader().read("shop", {file: data.decode()}, MapConfig())
                    self.assertEqual([(show_path(call.path), call.line) for call in read.calls],
                                     [("/real", 2), *after])
                    self.assertEqual(read.gaps, [])

    def test_thymeleaf_prototype_leaves_outer_block_masked_at_a_nested_opening(self):
        outer = b'<!--/*/\n<a th:href="@{/outer}"></a>\n<!-- ordinary -->\n'
        inner = b'\n<a th:href="@{/inner}"></a>\n'
        data = outer + b"<!--/*/" + inner + b"/*/-->"
        root = parse_loosely("html", data)
        for extension in ("html", "xhtml"):
            with self.subTest(extension=extension):
                file = f"views/cart.{extension}"
                self.assertEqual(_prototype_markup(file, data, root), outer + b"       " + inner + b"      ")
                read = ServerTemplateReader().read("shop", {file: data.decode()}, MapConfig())
                self.assertEqual([(show_path(call.path), call.line) for call in read.calls], [("/inner", 5)])
                self.assertEqual(read.gaps, [])

    def test_thymeleaf_prototype_delimiters_inside_attributes_stay_literal(self):
        double_quoted = '<div title="<!--/*/ <a href=/fake> th:example </a> /*/-->"></div>'
        single_quoted = """<div title='<!--/*/ <a href="/fake"> th:example </a> /*/-->'></div>"""
        cases = (
            double_quoted,
            single_quoted,
            f'<html th:lang="ko">{double_quoted}</html>',
            f'<html th:lang="ko">{single_quoted}</html>',
            '<!--/*/ plain -->\n<div title="/*/-->"></div>',
            '<!--/*/ <a th:href="@{/hidden}"></a> <!-- ordinary -->\n<div title="/*/-->"></div>',
        )
        for extension in ("html", "xhtml"):
            for source in cases:
                with self.subTest(extension=extension, source=source):
                    data = source.encode()
                    root = parse_loosely("html", data)
                    self.assertEqual(_prototype_markup(f"views/cart.{extension}", data, root), data)

    def test_thymeleaf_prototype_comments_are_limited_to_html_templates(self):
        files = {
            "views/cart.jsp": '<!--/*/ <a href="${pageContext.request.contextPath}/hidden"></a> /*/-->',
            "views/cart.html": '<!--/*/\n<a th:href="@{/real}"></a>\n/*/-->',
            "views/cart.xhtml": '<!-- Thymeleaf is only mentioned here. -->\n'
                                '<!--/*/ <a href="/hidden"></a> /*/-->',
        }
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual([(call.file, show_path(call.path), call.line) for call in read.calls],
                         [("views/cart.html", "/real", 2)])
        self.assertEqual(read.gaps, [])

    def test_thymeleaf_prototype_uses_block_markers_or_real_tag_attributes(self):
        hidden = '<!--/*/ <a href="/hidden"></a> /*/-->'
        cases = (
            ('<!-- <html xmlns:th="http://www.thymeleaf.org"> -->\n' + hidden, []),
            ('<div title="th:text"></div>\n' + hidden, []),
            ('<!--/*/ <a th:href="@{/real}"></a> /*/-->\n' + hidden, [("/real", 1)]),
            ('<html xmlns:th="http://www.thymeleaf.org">\n' + hidden + '</html>', [("/hidden", 2)]),
            ('<div th:text></div>\n' + hidden, [("/hidden", 2)]),
            ('<div data-th-text></div>\n' + hidden, [("/hidden", 2)]),
        )
        for source, expected in cases:
            with self.subTest(source=source):
                read = ServerTemplateReader().read("shop", {"views/cart.xhtml": source}, MapConfig())
                self.assertEqual([(show_path(call.path), call.line) for call in read.calls], expected)
                self.assertEqual(read.gaps, [])

    def test_xhtml_empty_elements_enable_thymeleaf_prototypes(self):
        for element in ('<style data-th-media="screen" />', '<script th:nonce="token" />'):
            with self.subTest(element=element):
                source = f'<html>\n{element}\n<!--/*/ <a href="/cart"></a> /*/-->\n</html>'
                self.assertEqual(_scan_xhtml(source.encode()), (True, []))
                read = ServerTemplateReader().read("shop", {"views/cart.xhtml": source}, MapConfig())
                self.assertEqual([(show_path(call.path), call.line) for call in read.calls], [("/cart", 3)])
                self.assertEqual(read.gaps, [])

    def test_html_fallback_recognizes_empty_style_and_script_attributes(self):
        for element in ('<style th:media="screen" />', '<script th:nonce="token" />'):
            source = f'<html>\n{element}\n<!--/*/ <a href="/cart"></a> /*/-->'
            data = source.encode()
            root = parse_loosely("html", data)
            expected = data.replace(b"<!--/*/", b" " * 7).replace(b"/*/-->", b" " * 6)
            for suffix in ("html", "htm", "xhtml"):
                with self.subTest(suffix=suffix, element=element):
                    self.assertEqual(_prototype_markup(f"views/cart.{suffix}", data, root), expected)
            self.assertEqual(_scan_xhtml(data), (None, []))
            read = ServerTemplateReader().read("shop", {"views/cart.xhtml": source}, MapConfig())
            self.assertEqual([(show_path(call.path), call.line) for call in read.calls], [("/cart", 3)])
            self.assertEqual(read.gaps, [])

    def test_xhtml_cdata_cannot_enable_or_supply_prototypes(self):
        hidden = '<!--/*/ <a href="/hidden"></a> /*/-->'
        cases = (
            f'<html><p><![CDATA[<em th:text="example"></em>]]></p>\n{hidden}</html>',
            f'<html><p><![CDATA[{hidden}]]></p><div th:text="x"></div></html>',
            f'<![CDATA[<div th:text="1"></div>]]>\n{hidden}',
            f'<p><![CDATA[<em th:text="example"></em>]]>\n{hidden}',
        )
        for source in cases:
            with self.subTest(source=source):
                read = ServerTemplateReader().read("shop", {"views/cart.xhtml": source}, MapConfig())
                self.assertEqual(read.calls, [])
                self.assertEqual(read.gaps, [])

    def test_xhtml_cdata_keeps_line_offsets_in_the_fallback(self):
        source = ('<p title="<![CDATA[">장바구니\n<!-- <![CDATA[ -->\n'
                  '<![CDATA[<a href="/fake"></a>\n]]>\n'
                  '<div th:text="x"></div>\n<!--/*/ <a href="/cart"></a> /*/-->')
        read = ServerTemplateReader().read("shop", {"views/cart.xhtml": source}, MapConfig())
        self.assertEqual([(show_path(call.path), call.line) for call in read.calls], [("/cart", 6)])
        self.assertEqual(read.gaps, [])

    def test_xhtml_doctype_allows_undeclared_html_entities(self):
        source = ('<!DOCTYPE html SYSTEM "example.dtd">\n'
                  '<html>&nbsp;<style data-th-media="screen" />\n'
                  '<!--/*/ <a href="/cart"></a> /*/--></html>')
        self.assertEqual(_scan_xhtml(source.encode()), (True, []))
        read = ServerTemplateReader().read("shop", {"views/cart.xhtml": source}, MapConfig())
        self.assertEqual([(show_path(call.path), call.line) for call in read.calls], [("/cart", 3)])
        self.assertEqual(read.gaps, [])

    def test_xhtml_scan_refuses_entity_declarations(self):
        source = b'<!DOCTYPE html [<!ENTITY label "cart">]><html th:text="&label;"/>'
        self.assertEqual(_scan_xhtml(source), (None, []))

    def test_xhtml_scan_uses_the_encoding_of_the_reader_bytes(self):
        source = ('<?xml version="1.0" encoding="unknown-encoding"?>'
                  '<html th:text="장바구니"/>').encode()
        self.assertEqual(_scan_xhtml(source), (True, []))

    def test_thymeleaf_prototypes_ignore_attribute_values_and_textarea_bodies(self):
        hidden = '<!--/*/ <a href="/hidden"></a> /*/-->'
        fake = "<!--/*/ <a href='/fake'> th:example </a> /*/-->"
        cases = (
            f'<div title="{fake}"></div>',
            f'<textarea><div th:text="1"></div>{fake}</textarea>',
        )
        for suffix in ("html", "xhtml"):
            for body in cases:
                with self.subTest(suffix=suffix, body=body):
                    source = f'<html>{body}\n{hidden}</html>'
                    read = ServerTemplateReader().read("shop", {f"views/cart.{suffix}": source}, MapConfig())
                    self.assertEqual(read.calls, [])
                    self.assertEqual(read.gaps, [])

    def test_thymeleaf_entities_keep_original_line_offsets(self):
        files = {"views/cart.html": '<button th:onclick="장바구니 &amp;&amp;&amp;&amp;\n'
                                    '[[&#64;{/cart}]]&#10; [[@{/after}]]">cart</button>'}
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual([(show_path(call.path), call.line) for call in read.calls],
                         [("/cart", 2), ("/after", 2)])
        self.assertEqual(read.gaps, [])

    def test_incomplete_script_end_tag_recovers_at_following_tag(self):
        files = {"views/cart.html": '<script>const p = [[@{/api/script}]];</script \n<a th:href="@{/after}"></a>'}
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual([(show_path(call.path), call.line) for call in read.calls],
                         [("/api/script", 1), ("/after", 2)])
        self.assertEqual(read.gaps, [])

    def test_blade_route_after_apostrophe_in_php_comment(self):
        files = {
            "routes/web.php": "<?php\n// don't remove this route\n"
                              "Route::get('/items', ItemController::class)->name('items');",
            "views/cart.blade.php": """<a href="{{ route('items') }}"></a>""",
        }
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual([show_path(call.path) for call in read.calls], ["/items"])
        self.assertEqual(read.gaps, [])

    def test_blade_route_from_fully_qualified_facade_or_alias(self):
        facade = r"Illuminate\Support\Facades\Route"
        for import_, scope in (("", "\\" + facade), (f"use {facade} as Routes;\n", "Routes")):
            with self.subTest(scope=scope):
                files = {
                    "routes/web.php": f"{import_}{scope}::get('/items', fn () => 'items')->name('items');",
                    "views/cart.blade.php": """<a href="{{ route('items') }}"></a>""",
                }
                read = ServerTemplateReader().read("shop", files, MapConfig())
                self.assertEqual([(call.verb, show_path(call.path), call.line) for call in read.calls],
                                 [("GET", "/items", 1)])
                self.assertEqual(read.gaps, [])

    def test_unclosed_php_literal_with_escaped_quotes_keeps_complete_route(self):
        prefix = "Route::get('/items;view=grid', ItemController::class)->name('items;list');\n"
        for pairs in (1000, 2000, 4000):
            with self.subTest(length=1 + 2 * pairs):
                source = prefix + "'" + r"\'" * pairs
                self.assertEqual(list(_route_names(source)), [("items;list", "/items;view=grid")])

    def test_blade_route_aliases_are_scoped_to_each_php_namespace(self):
        select = r"""use Illuminate\Support\Facades\Route as Routes;
Route::get('/items', fn () => 'items')->name('items');
Routes::get('/selected', fn () => 'selected')->name('selected');"""
        shadow = r"""use App\Menu as Routes;
use App\Route;
Routes::get('/other', fn () => 'other')->name('items');
Route::get('/shadowed', fn () => 'shadowed')->name('items');
\Route::get('/global', fn () => 'global')->name('global');
App\Route::get('/relative', fn () => 'relative')->name('items');"""
        for namespaces in (
            f"namespace A;\n{select}\nnamespace B;\n{shadow}",
            f"namespace A {{\n{select}\n}}\nnamespace B {{\n{shadow}\n}}",
        ):
            with self.subTest(namespaces=namespaces):
                files = {
                    "routes/web.php": namespaces,
                    "views/cart.blade.php": """<a href="{{ route('items') }}"></a>
<a href="{{ route('selected') }}"></a>
<a href="{{ route('global') }}"></a>""",
                }
                read = ServerTemplateReader().read("shop", files, MapConfig())
                self.assertEqual([(call.verb, show_path(call.path), call.line) for call in read.calls],
                                 [("GET", "/items", 1), ("GET", "/selected", 2), ("GET", "/global", 3)])
                self.assertEqual(read.gaps, [])

    def test_blade_route_class_is_not_shadowed_by_function_or_constant_imports(self):
        cases = (
            (r"use function App\helper as Route;", "Route"),
            (r"use const App\HELPER as Route;", "Route"),
            (r"use function App\{helper as Route};", "Route"),
            (r"use const App\{HELPER as Route};", "Route"),
            (r"use Foo\{function bar as Route, const BAZ as Route, Route as Routes};", "Route"),
            (r"use Illuminate\Support\Facades\{function bar as Routes, const BAZ as Routes, Route as Routes};",
             "Routes"),
        )
        for imports, scope in cases:
            with self.subTest(imports=imports):
                files = {
                    "routes/web.php": f"namespace A; {imports} {scope}::get('/items', C::class)->name('items');",
                    "views/cart.blade.php": """<a href="{{ route('items') }}"></a>""",
                }
                read = ServerTemplateReader().read("shop", files, MapConfig())
                self.assertEqual([(call.verb, show_path(call.path), call.line) for call in read.calls],
                                 [("GET", "/items", 1)])
                self.assertEqual(read.gaps, [])

    def test_unclosed_thymeleaf_outer_expression_keeps_closed_inner_expression(self):
        files = {"views/cart.html": '<a th:href="@{/broken @{/valid}"></a>\n<a th:href="@{/after}"></a>'}
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual([(show_path(call.path), call.line) for call in read.calls],
                         [("/valid", 1), ("/after", 2)])
        self.assertEqual(template_unread_counts(read.gaps), {"shop": 1})
        self.assertEqual([gap.line for gap in read.gaps], [1])

    def test_blade_route_names_resolve_with_quoted_semicolons(self):
        files = {
            "routes/web.php": r"""Route::get('/items;view=grid', ItemController::class)->name('items');
Route::get("/catalog", CatalogController::class)->name("items;list");
Route::get('/after', ItemController::class, "escaped \"quote; Route::")->name('after');""",
            "views/cart.blade.php": """<a href="{{ route('items') }}"></a>
<a href="{{ route('items;list') }}"></a>
<a href="{{ route('after') }}"></a>""",
        }
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual([show_path(call.path) for call in read.calls], ["/items;view=grid", "/catalog", "/after"])
        self.assertEqual(read.gaps, [])

    def test_jsp_context_path_in_url_attributes(self):
        files = {"views/cart.jsp": """<c:url value="${pageContext.request.contextPath}/basket" />
<a href="${pageContext.request.contextPath}/basket">basket</a>
<form method="post" action="${request.contextPath}/checkout"></form>
<img src="${request.contextPath}/api/thumbnail">
<a href="${unknown}/basket">unknown</a>"""}
        read = ServerTemplateReader().read("shop", files, MapConfig())
        self.assertEqual([(call.verb, show_path(call.path), call.line) for call in read.calls],
                         [("GET", "/basket", 1), ("GET", "/basket", 2), ("POST", "/checkout", 3),
                          ("GET", "/api/thumbnail", 4)])
        self.assertEqual([gap.line for gap in read.gaps], [5])

    def test_unread_counts_match_for_same_line_and_separate_lines(self):
        reader = ServerTemplateReader()
        read = RouteMap()
        broken = '<a th:href="@{/broken"></a>'
        for repo, separator in (("same", ""), ("separate", "\n")):
            files = {"views/cart.html": separator.join((broken, broken, '<a th:href="@{/after}"></a>'))}
            found = reader.read(repo, files, MapConfig())
            self.assertEqual([show_path(call.path) for call in found.calls], ["/after"])
            read.gaps.extend(found.gaps)
        for repo in ("same", "separate"):
            self.assertIn(f"{repo}: server template links not read: 2", as_text(read, {}))
        self.assertEqual(as_data(read, {})["coverage"]["server_template_links_not_read"],  # type: ignore[index]
                         {"same": 2, "separate": 2})

    def test_unclosed_input_recovers_at_the_next_tag_or_route(self):
        for size in (1000, 4000):
            with self.subTest(size=size):
                files = {
                    "views/cart.html": ('<a th:href="' + "@{" * size + '"></a>\n'
                                       + '<script>@{/broken\n' * size
                                       + '<a title="unclosed\n' * size
                                       + '<a th:href="@{/after}"></a>'),
                    "routes/web.php": "Route::get('/bad', Handler::class)\n" * size
                                      + "Route::get('/named', Handler::class)->name('cart');",
                    "views/cart.blade.php": '<a href="{{ route(\'cart\') }}"></a>',
                }
                read = ServerTemplateReader().read("shop", files, MapConfig())
                self.assertEqual([show_path(call.path) for call in read.calls], ["/named", "/after"])
                self.assertEqual(template_unread_counts(read.gaps), {"shop": size * 2})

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
