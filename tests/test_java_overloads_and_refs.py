"""Java references and unreliable overload choices from the language server."""

import importlib.util
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402, F401
from gungye_wiki.adapters.call_graph.reader import JavaCallReader, NO_ANSWER, SEVERAL
from gungye_wiki.ports.lsp import Place


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_java"), "parsers missing")
class TestJavaOverloadsAndRefs(unittest.TestCase):
    def test_method_references(self) -> None:
        files = {
            "Mask.java": "class Mask { static void one(String s) {} }",
            "Order.java": "class Order { void pay() {} }",
            "Use.java": """class Use {
  void one() {}
  void run(Order order) {
    Consumer<String> mask = Mask::one;
    Runnable own = this::one;
    Runnable pay = order::pay;
    Supplier<Order> make = Order::new;
  }
}""",
        }
        use, = [f for f in JavaCallReader().read("s", files) if f.path == "Use.java"]
        self.assertEqual(use.calls_read, 4)
        self.assertEqual([r.target for r in use.refs], [
            ("Mask.java", "Mask.one(String)"), ("Use.java", "Use.one()"),
            ("Order.java", "Order.pay()"), ("Order.java", "Order"),
        ])

    def test_uncertain_references_leave_gaps(self) -> None:
        source = """class A {
  void one(int a) {}
  void one(String a) {}
  void run() { Object a = this::one; Object b = Missing::other; }
}"""
        facts, = JavaCallReader().read("s", {"A.java": source})
        self.assertEqual(facts.calls_read, 2)
        first, second = facts.refs
        self.assertIsNone(first.target)
        self.assertEqual(first.among, (("A.java", "A.one(String)"), ("A.java", "A.one(int)")))
        self.assertIsNone(second.target)
        self.assertEqual(second.reason, NO_ANSWER)

    def test_overloaded_constructor_reference(self) -> None:
        source = "class A { A() {} A(int n) {} Supplier<A> make = A::new; }"
        facts, = JavaCallReader().read("s", {"A.java": source})
        ref, = facts.refs
        self.assertIsNone(ref.target)
        self.assertEqual(ref.among, (("A.java", "A.A()"), ("A.java", "A.A(int)")))

    def test_server_choice_requires_known_arguments(self) -> None:
        service = """class Service {
  void load(int id) {}
  void load(String id) {}
  void load(String id, int count) {}
}"""
        caller = """class Query { int id; }
class Written { int getId() { return 1; } }
class Use {
  int field;
  void run(Service s, Token t, Query q, Written w, int param) {
    s.load(t.number());
    s.load(q.getId());
    s.load(w.getId());
    s.load(42);
    int local = 1;
    s.load(local);
    s.load(param);
    s.load(field);
    s.load("ok");
  }
}"""
        servers = Mock()
        server = servers.open.return_value
        server.symbols.return_value = []
        server.implementations.return_value = []

        def definition(file: str, row: int, column: int) -> list[Place]:
            line = caller.splitlines()[row]
            if file != "Use.java" or not line[column:].startswith("load"):
                return []
            # A server guesses the int overload even when the type is missing.
            return [Place("Service.java", 2 if '"ok"' in line else 1, 7, 11)]

        server.definition.side_effect = definition
        files = {"Service.java": service, "Use.java": caller}
        use, = [f for f in JavaCallReader(servers).read("s", files) if f.path == "Use.java"]
        calls = [r for r in use.refs if r.name == "load"]
        self.assertEqual(len(calls), 8)
        integer = ("Service.java", "Service.load(int)")
        string = ("Service.java", "Service.load(String)")
        for call in calls[:2]:
            self.assertEqual((call.target, call.reason, call.among), (None, SEVERAL, (string, integer)))
        self.assertEqual([c.target for c in calls[2:]], [integer] * 5 + [string])


if __name__ == "__main__":
    unittest.main()
