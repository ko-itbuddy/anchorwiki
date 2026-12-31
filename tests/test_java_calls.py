"""Java overloads reported by a language server without Lombok."""

import importlib.util
import unittest
from unittest.mock import Mock

import tests  # noqa: F401
from gungye_wiki.adapters.call_graph.reader import JavaCallReader, SEVERAL
from gungye_wiki.ports.lsp import Place


@unittest.skipUnless(importlib.util.find_spec("tree_sitter_java"), "Java parser missing")
class JavaCallsTest(unittest.TestCase):
    def test_overloads_with_a_generated_getter(self) -> None:
        files = {
            "Mask.java": """class Mask {
  static void over(String text) {}
  static void over(Long id) {}
}""",
            "Use.java": """import lombok.Data;
@Data class Query { Long id; }
class Written { Long getId() { return null; } }
class Use {
  void run(Query q, Written w) {
    Mask.over(q.getId());
    var id = q.getId();
    Mask.over(id);
    Mask.over(w.getId());
  }
}""",
        }
        servers = Mock()
        server = servers.open.return_value
        server.symbols.return_value = []
        server.implementations.return_value = []

        def definition(file: str, row: int, column: int) -> list[Place]:
            if file != "Use.java" or not files[file].splitlines()[row][column:].startswith("over"):
                return []
            return [Place("Mask.java", 2 if "w.getId()" in files[file].splitlines()[row] else 1, 14, 18)]

        server.definition.side_effect = definition
        use, = [f for f in JavaCallReader(servers).read("s", files) if f.path == "Use.java"]
        direct, local, written = [r for r in use.refs if r.name == "over"]
        choices = (("Mask.java", "Mask.over(Long)"), ("Mask.java", "Mask.over(String)"))
        for call in (direct, local):
            self.assertEqual((call.target, call.reason, call.among), (None, SEVERAL, choices))
        self.assertEqual(written.target, choices[0])
        self.assertTrue(written.exact)


if __name__ == "__main__":
    unittest.main()
