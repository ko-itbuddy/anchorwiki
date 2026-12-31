"""Check table access through interface-less MyBatis XML mappers."""

import unittest

import tests  # noqa: F401

from gungye_wiki.adapters.table_access.java import JavaTableReader
from gungye_wiki.domain.table_access import READ, WRITE, TableUse, join, own_tables


def read(methods: str) -> TableUse:
    return JavaTableReader().read({
        "Service.java": (
            "import org.apache.ibatis.session.SqlSession;\n"
            "import org.mybatis.spring.SqlSessionTemplate;\n"
            "class Service {\n"
            '  static final String PREFIX = "stock";\n'
            "  SqlSession session; SqlSessionTemplate template;\n"
            f"{methods}\n"
            "}\n"
        ),
        "Stock.xml": (
            '<mapper namespace="stock">\n'
            '  <select id="find">SELECT * FROM stock_item</select>\n'
            '  <update id="save">UPDATE stock_item SET qty = 2</update>\n'
            "</mapper>"
        ),
        "Other.xml": '<mapper namespace="other"><select id="other">SELECT * FROM other_item</select></mapper>',
    })


class TestSqlSession(unittest.TestCase):
    def test_exact_call_uses_local_table_and_cites_both_lines(self) -> None:
        use = read('  void a() { session.selectOne("stock.find"); }')
        links, _ = join(use, {}, [], own_tables("app", use.named, []))
        self.assertEqual(len(links), 1)
        access = links[0].access
        self.assertEqual((access.spot.file, access.spot.line, access.rel), ("Service.java", 6, READ))
        self.assertEqual(links[0].table[2], "stock_item")
        assert access.named is not None
        self.assertEqual((access.named.file, access.named.line), ("Stock.xml", 2))

    def test_constant_concatenation_and_multiple_callers(self) -> None:
        use = read(
            '  void a() { template.update(PREFIX + ".save"); }\n'
            '  void b() { session.update(Service.PREFIX + ".save"); }'
        )
        self.assertEqual({(a.spot.qualname, a.rel) for a in use.accesses}, {("Service.a()", WRITE), ("Service.b()", WRITE)})

    def test_uncalled_statement_names_the_table_and_operation(self) -> None:
        use = read("")
        gap = next(g for g in use.unsure if "stock.save" in g.raw)
        self.assertEqual(gap.rel, WRITE)
        self.assertIn("writes stock_item", gap.raw)

    def test_partial_argument_lists_matching_statement_candidates(self) -> None:
        use = read('  void a(String prefix) { session.selectList(prefix + ".find"); }')
        self.assertEqual(use.accesses, [])
        gap = next(g for g in use.unsure if g.spot.file == "Service.java")
        self.assertIn("matching statements: stock.find", gap.raw)
        self.assertNotIn("other.other", gap.raw)
