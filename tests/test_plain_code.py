"""Comments and strings are no code; the parts of a string that are code are, and so is the path of an import."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from gungye_wiki.adapters.call_graph.plain_code import without_comments  # noqa: E402
from tests.test_lsp import HAS_PARSERS  # noqa: E402

FILES = {
    "a.ts": """import {Mail} from './KEEP'; // Drop x
/* Drop */ const m: KEEP = f('Drop', `a Drop ${KEEP.go} Drop`);
const r = require('./KEEP'); const s = "it\\"s Drop";
export * from './KEEP';
""",
    "a.jsx": """const a = <b onClick={this.KEEP} title="Drop">Drop {KEEP.y}</b>;
""",
    "A.java": """class A { // Drop
 /** Drop */ KEEP m; String s = "Drop"; char c = 'D';
 String t = \"\"\"
  Drop
  \"\"\"; }
""",
    "a.php": """<?php
# Drop
$m = new KEEP('Drop', "x {$KEEP->go} Drop"); // Drop
$t = <<<EOT
Drop {$KEEP->x} Drop
EOT;
""",
    "a.vue": """<template><b @click="KEEP"/></template>
<script>
// Drop
const m = new KEEP('Drop');
</script>
""",
}
PLAIN = {
    "a.py": """# Drop
m = KEEP('Drop')  # 한글 Drop
x = '한 Drop'; KEEP = 1
\"\"\"Drop
Drop\"\"\"
""",
    "a.yml": "# Drop\nmail: KEEP\n",
    "a.c": "#include \"KEEP.h\"\n/* Drop\n * Drop\n */\n*KEEP = 1;\n",
    "a.rs": "#[KEEP]\n# Drop\n",
    "a.go": "// Drop\nmail := KEEP\n",
}


class PlainCodeTest(unittest.TestCase):
    def judge(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            with self.subTest(name):
                code = without_comments(name, text)
                self.assertNotIn("Drop", code)
                self.assertEqual([line.count("KEEP") for line in code.split("\n")], [line.count("KEEP") for line in text.split("\n")])

    def test_without_a_parser_of_its_own(self) -> None:
        self.judge(PLAIN)
        self.assertIn("'Drop'", without_comments("a.py", PLAIN["a.py"], strings=True))
        self.assertNotIn("#", without_comments("a.py", PLAIN["a.py"], strings=True))

    @unittest.skipUnless(HAS_PARSERS, "parsers missing")
    def test_with_the_parser_of_the_language(self) -> None:
        self.judge(FILES)

    def test_the_code_in_a_python_f_string_stays(self) -> None:
        for text in ('x = f"Drop {KEEP(x)} Drop"', "x = rf'한 {{Drop}} {KEEP:>{KEEP}} Drop'", """x = f"{KEEP['Drop']}Drop" """, "x = f'Drop'"):
            with self.subTest(text):
                code = without_comments("a.py", text)
                self.assertEqual(("Drop" in code, code.count("KEEP")), (False, text.count("KEEP")), code)

    @unittest.skipUnless(HAS_PARSERS, "parsers missing")
    def test_text_of_any_length_outside_the_script_moves_nothing(self) -> None:
        for n in (0, 1, 3, 8, 17, 20, 33):
            with self.subTest(n):
                text = f"<template><b>{'한' * n}</b></template>\n<script>\n// Drop 한\nKEEP.send('Drop 글'); KEEP.go();\n</script>\n"
                code = without_comments("a.vue", text)
                self.assertRegex(code, r"\n *\nKEEP\.send\( +\); KEEP\.go\(\);\n</script>\n$")

    @unittest.skipUnless(HAS_PARSERS, "parsers missing")
    def test_markup_says_text_and_calls_code(self) -> None:
        text = """<template>
  <!--
  Drop.send()
  -->
  <List title="Drop.send()" :to="KEEP" @click="KEEP()" v-if="KEEP" label="{{ KEEP }}"
    #item="{ KEEP }"
  />
</template>
<script setup>
class A {
  #KEEP = '<!-- Drop -->'; x = a<!KEEP;
}
</script>
"""
        self.judge({"a.vue": text, "a.component.ts": """@Component({
  template: `
    <button (click)="KEEP()">x</button>
  `, selector: 'Drop'
})
class C {}
"""})
        self.judge({"a.html": "<!-- Drop\nDrop --><b (click)='KEEP()' title='Drop'>{{ KEEP() }}</b>\n"})

    @unittest.skipUnless(HAS_PARSERS, "parsers missing")
    def test_the_path_of_an_included_file_stays(self) -> None:
        for line in ("require_once 'KEEP.php';", "include('KEEP.php');", "require __DIR__ . '/KEEP.php';"):
            with self.subTest(line):
                self.assertIn("KEEP.php", without_comments("a.php", f"<?php\n{line}\n"))

    @unittest.skipUnless(HAS_PARSERS, "parsers missing")
    def test_a_file_with_an_error_loses_only_what_is_plainly_a_comment(self) -> None:
        self.assertEqual(without_comments("a.ts", "const = ;\n  // Drop\nconst m = 'KEEP';"), "const = ;\n\nconst m = 'KEEP';")


if __name__ == "__main__":
    unittest.main()
