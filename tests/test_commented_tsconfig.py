"""A tsconfig.json with commented options, as `tsc --init` writes it, is read at once and read right.

A search for a comma before a closing bracket that tries every way to divide the comments behind it does not end.
The long ones run in a process of their own, which can be ended from outside.
"""

from __future__ import annotations

import json
import random
import subprocess
import sys
import unittest
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401 - settings of its own
from kagkit.adapters.lsp.workspace import read_jsonc  # noqa: E402

LONG = """
import sys
from kagkit.adapters.lsp.workspace import read_jsonc
from kagkit.domain.redaction import find_values
option = ' // "option": true,   /* What it does. */' + chr(10)
for many in (12, 100, 10_000):
    for newline in (chr(10), chr(13) + chr(10)):
        text = '{"compilerOptions": {' + chr(10) + ' "target": "es2016",   /* Set it. */' + chr(10) + option * many + ' "module": "commonjs"}}'
        assert read_jsonc(text.replace(chr(10), newline)) == {"compilerOptions": {"target": "es2016", "module": "commonjs"}}
    assert read_jsonc('{"a": [1, ' + "/* x */" * many + '],' + "/**//**/" * many + "}") == {"a": [1]}
print("json ended", flush=True)
for piece in ("-11", "11", "_1", "-key"):
    find_values("password = dummy" + piece * 5_000 + "!")
print("all ended")
"""


def by_hand(text: str) -> str:
    """Sign by sign: strings stay, comments become a space, and so does a comma with only those before a closing bracket."""
    out: list[str] = []
    at = 0
    while at < len(text):
        end = at + 1
        if text[at] == '"':
            while end < len(text) and text[end] != '"':
                end += 2 if text[end] == "\\" else 1
            end += 1
            out.append(text[at:end])
        elif text.startswith("//", at):
            end = min((place for sign in "\r\n" if (place := text.find(sign, at)) >= 0), default=len(text))
            out.append(" ")
        elif text.startswith("/*", at) and "*/" in text[at + 2 :]:
            end = text.index("*/", at + 2) + 2
            out.append(" ")
        else:
            out.append(text[at])
        at = end
    for i, piece in enumerate(out):
        if piece == "," and next((p for p in out[i + 1 :] if p.strip()), "") in ("}", "]"):
            out[i] = " "
    return "".join(out)


def meaning(read: Any, text: str) -> Any:
    try:
        return read(text)
    except ValueError:
        return "no JSON"


class CommentedTsconfigTest(unittest.TestCase):
    def test_many_commented_options_end(self) -> None:
        try:
            done = subprocess.run([sys.executable, "-c", LONG], cwd=ROOT, capture_output=True, text=True, check=False, timeout=120)
        except subprocess.TimeoutExpired as late:
            self.fail(f"did not end within 30 s, after: {(late.stdout or b'').decode() or 'nothing'}")
        self.assertEqual((done.returncode, done.stdout.split("\n")[-2:]), (0, ["all ended", ""]), done.stderr[-500:])

    def test_what_is_in_a_string_is_no_comment(self) -> None:
        for text, said in (
            ('{"a": "http://x.invalid/*", "b": "*/ , }",}', {"a": "http://x.invalid/*", "b": "*/ , }"}),
            ('{"a": ["src/**/*", "lib//x"], // end, }\r\n /* , ] */\r\n}', {"a": ["src/**/*", "lib//x"]}),
            ('{"a": "\\"//", /* b */ "c": 1, /* d */ // e\n}', {"a": '"//', "c": 1}),
            ('{"a": 1, /* one */ "b": 2 /* two */ }', {"a": 1, "b": 2}),
            ('{"a": 1, /* never ends }', "no JSON"),
        ):
            with self.subTest(text):
                self.assertEqual(meaning(read_jsonc, text), said)

    def test_the_same_as_reading_sign_by_sign(self) -> None:
        chance = random.Random(86)
        comments = ["/* a */", "/**/", "/* , } */", "// b\n", "// c, ]\r\n", "//\n", " ", "\n", "\r\n", "/* \n */", '/* " */', '// "\n']
        inside = ['"k": 1', '"u": "a//b"', '"g": "x/**/*"', '"s": "\\"/*"', '"l": [1, /* x */ 2,]', '"o": {"p": 1, // y\n}']
        odd = ["/*", "*/", "/", '"', ",", "}", "]", "1"]
        right = 0
        for _ in range(20_000):
            gap = lambda: "".join(chance.choices(comments, k=chance.randint(0, 3)))  # noqa: E731
            parts = [gap() + chance.choice(inside) + gap() for _ in range(chance.randint(1, 4))]
            text = "{" + ",".join(parts) + chance.choice(["", ","]) + gap() + "}"
            if chance.random() < 0.3:
                place = chance.randrange(len(text))
                text = text[:place] + chance.choice(odd) + text[place:]
            told = meaning(lambda t: json.loads(by_hand(t)), text)
            right += told != "no JSON"
            self.assertEqual(meaning(read_jsonc, text), told, text)
        self.assertGreater(right, 10_000)


if __name__ == "__main__":
    unittest.main()
