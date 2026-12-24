"""Functions of Python and of Java are grouped alike when a knowledge base is made in the order of the guide."""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from kagkit.adapters.codec.sqldump import SqlDumpCodec
from scripts import add_source, answer, build, fetch, group, init, map as map_cli, update
from tests.test_peers import run

ROOT = Path(__file__).resolve().parents[1]
PARTS = ("mail", "stock")


def python(part: str, first: str = "") -> str:
    return "\n\n".join(
        f"def {part}_{n}(x):\n    {first if n == 1 else ''}return " + " or ".join(f"{part}_{m}(x)" for m in range(5) if m != n) + "\n" for n in range(5))


def java(part: str) -> str:
    body = "\n".join(
        f"    int {part}_{n}(int x) {{\n        return " + " + ".join(f"{part}_{m}(x)" for m in range(5) if m != n) + ";\n    }" for n in range(5))
    return f"package shop;\n\npublic class {part.title()} {{\n{body}\n}}\n"


class GuideOrderTest(unittest.TestCase):
    def setUp(self) -> None:
        self.top = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(mock.patch.dict(os.environ, {"KAG_CONFIG_DIR": str(self.top / "config"), "KAG_CACHE_DIR": str(self.top / "cache")}))
        self.kb, self.app = self.top / "kb", self.top / "app"
        self.app.mkdir()

    def commit(self) -> None:
        for step in (("init", "-q"), ("add", "-A"), ("commit", "-qm", "x")):
            subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false", *step], cwd=self.app, check=True)

    def do(self, command, *args: str, codes: tuple[int, ...] = (0,)) -> str:
        code, out = run(command, *args, "--kb", str(self.kb))[:2]
        self.assertIn(code, codes, out)
        return out

    def draw(self) -> None:
        self.do(update, "--no-map", codes=(0, 1))  # 1: the checks ask for the map of code in Java
        self.do(map_cli, "--servers", "off")
        self.do(build)

    def make(self, files: dict[str, str]) -> None:
        for name, text in files.items():
            (self.app / name).write_text(text, encoding="utf-8")
        self.commit()
        self.do(init, "--pack", str(ROOT / "packs" / "code-repo"), "--name", "t", "--visibility", "private")
        self.do(add_source, "app", str(self.app), "--kind", "code")
        toml = self.kb / "kb.toml"
        toml.write_text('grouper = "by-calls"\n' + toml.read_text(encoding="utf-8") + '\n[fallback_ok]\napp = "invented code"\n', encoding="utf-8")
        self.draw()

    def groups(self) -> list[set[str]]:
        self.do(group)
        self.do(build)
        rows, found = SqlDumpCodec("sqldump-4").read(str(self.kb / "dumps")), {}
        for edge in rows.table("edge"):
            if edge["rel"] == "groups":
                found.setdefault(edge["src"], set()).add(edge["dst"].rpartition("::")[2].partition("(")[0].rpartition(".")[2])
        return sorted(found.values(), key=min)

    def test_python_gives_the_groups_that_java_gives(self) -> None:
        self.make({f"{part}.py": python(part) for part in PARTS})
        self.assertEqual(self.groups(), [{f"{part}_{n}" for n in range(5)} for part in PARTS])
        grades = {n["confidence"] for n in SqlDumpCodec("sqldump-4").read(str(self.kb / "dumps")).table("node") if n["type"] == "function"}
        self.assertEqual(grades, {"heuristic"})  # to be in a group confirms nothing

    def test_java(self) -> None:
        self.make({f"{part.title()}.java": java(part) for part in PARTS})
        self.assertEqual(self.groups(), [{f"{part}_{n}" for n in range(5)} for part in PARTS])

    def test_a_function_that_changed_since_is_not_named_beside_an_answer(self) -> None:
        self.make({f"{part}.py": python(part) for part in PARTS})
        self.groups()

        def named() -> set[str]:
            packet = json.loads(self.do(answer, "mail_3", "--format", "json"))
            return {str(i).rpartition("::")[2] for one in packet["groups"] for i in one["members"]} | {
                str(i).rpartition("::")[2] for one in packet["groups"] for i in one["of"]}

        self.assertIn("mail_1", named())
        (self.app / "mail.py").write_text(python("mail", "x = x + 1; "), encoding="utf-8")
        self.commit()
        self.do(fetch)
        self.assertNotIn("mail_1", named())

    def test_a_function_that_is_gone_leaves_with_the_next_map(self) -> None:
        self.make({f"{part}.py": python(part) for part in PARTS})
        self.groups()
        (self.app / "stock.py").unlink()
        self.commit()
        self.draw()
        self.assertEqual(self.groups(), [{f"mail_{n}" for n in range(5)}])


if __name__ == "__main__":
    unittest.main()
