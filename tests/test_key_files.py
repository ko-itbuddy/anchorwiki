"""The names of confidential files: one list, which the guard and the program that opens a place both read."""

from __future__ import annotations

import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from gungye_wiki.domain.code_files import CODE_ENDINGS
from gungye_wiki.domain.key_files import named, named_beside_code
from tests.test_guard import GUARD, ROOT, guard

LIST = ROOT / "gungye_wiki" / "domain" / "key_files.py"
# Whoever changes one of these two lists makes the guard more or less strict; that is for the owner to say.
BLOCKED = (
    ".env",
    ".ENV",
    ".env.local",
    ".Env.Production",
    ".environment",
    ".env.example.bak",
    ".env.sample",
    "id_rsa",
    "ID_RSA",
    "id_rsa.pub",
    "id_ed25519",
    "id_ed25519_work",
    "a.pem",
    "A.PEM",
    "a.key",
    "a.p12",
    "a.jks",
    "a.keystore",
    ".netrc",
    ".npmrc",
    ".pypirc",
    ".NETRC",
    "secret",
    "secrets.yaml",
    "Secret_santa.py",
    "my-credentials",
    "credentials.json",
    "aws_CREDENTIAL.txt",
    "src/id_rsa",
    "C:\\keys\\a.pem",
    ".envrc.md",
)
ALLOWED = (
    ".env.example",
    ".ENV.EXAMPLE",
    "env",
    "a.pem.txt",
    "keys.py",
    "key",
    "a.keys",
    "monkey.py",
    "netrc",
    "npmrc",
    "my_id_rsa",
    "id_dsa",
    "a.pfx",
    ".pgpass",
    "secrets/plan.md",
    "src/credentials/lamp.py",
    "deep/.env/lamp.txt",
    "environment.txt",
)


def ask(script: Path, agent: str, path: str, cwd: Path, *way: str, **more: str) -> subprocess.CompletedProcess[str]:
    call = {"tool_name": "Read", "tool_input": {"file_path": path}}
    if agent == "agy":
        call = {"toolCall": {"name": "view_file", "args": {"AbsolutePath": path}}}
    return subprocess.run(
        [sys.executable, "-B", *way, str(script), "--agent", agent], input=json.dumps(call), capture_output=True, text=True, encoding="utf-8",
        cwd=cwd, env={**os.environ, **more}, check=False)


class TestTheList(unittest.TestCase):
    def test_the_guard_blocks_these_names_and_no_others(self) -> None:
        self.assertEqual([n for n in BLOCKED if not guard._is_secret_path(n)], [])
        self.assertEqual([n for n in ALLOWED if guard._is_secret_path(n)], [])

    def test_a_folder_counts_too_when_a_place_is_opened(self) -> None:
        self.assertEqual([n for n in BLOCKED if not named(n)], [])
        self.assertEqual([n for n in ALLOWED if named(n)], ["deep/.env/lamp.txt"])

    def test_a_word_in_the_name_of_code_closes_nothing_but_an_exact_kind_does(self) -> None:
        for name, closed in (
            ("src/CredentialService.java", False), ("secret_store.PY", False), ("src/credentials.ts", False), ("secret.d/java", False),
            ("credentials.json", True), ("secret.yaml", True), ("secret.toml", True), ("secret.xml", True), ("secret.properties", True), ("secret.txt", True),
            ("secret.ini", True), ("secret.sh", True), ("secret", True), ("secret.java.bak", True), (".env.java", True), ("id_rsa.py", True), ("a.key", True),
            ("deep/.env/CredentialService.java", True),
        ):
            self.assertEqual(bool(named_beside_code(name, CODE_ENDINGS)), closed, name)

    def test_an_old_python_reads_it(self) -> None:
        for file, loads in ((LIST, ["annotations", "re"]), (ROOT / "gungye_wiki" / "__init__.py", None), (LIST.parent / "__init__.py", None)):
            tree = ast.parse(file.read_text(encoding="utf-8"), feature_version=(3, 9))
            names = [a.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for a in node.names]
            self.assertLessEqual(set(names), set(loads or ["annotations"]), file)


class TestTheGuardFindsIt(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_a_folder_of_a_stranger_does_not_stand_in_for_ours(self) -> None:
        theirs = self.tmp / "gungye_wiki" / "domain"
        theirs.mkdir(parents=True)
        for folder in (theirs, theirs.parent):
            (folder / "__init__.py").write_text("", encoding="utf-8")
        (theirs / "key_files.py").write_text("PATTERNS = ()\n", encoding="utf-8")
        for way, more in ((("-I",), {}), ((), {}), ((), {"PYTHONPATH": str(self.tmp)})):
            with self.subTest(way=way, more=list(more)):
                self.assertEqual(ask(GUARD, "claude", "id_rsa", self.tmp, *way, **more).returncode, 2)
                self.assertEqual(ask(GUARD, "claude", "lamp.py", ROOT, *way, **more).returncode, 0)

    def test_without_the_list_nothing_goes_through_and_the_file_is_named(self) -> None:
        shutil.copytree(GUARD.parent, self.tmp / "agent-src" / "hooks", ignore=shutil.ignore_patterns("__pycache__"))
        script = self.tmp / "agent-src" / "hooks" / GUARD.name
        said = ask(script, "claude", "lamp.py", self.tmp, "-I")
        self.assertEqual(said.returncode, 2, said)
        for part in ("key_files.py", "a person can put it back in a terminal"):
            self.assertIn(part, said.stderr)
        said = ask(script, "agy", "lamp.py", self.tmp, "-I")
        self.assertEqual((said.returncode, json.loads(said.stdout)["decision"]), (0, "deny"))


if __name__ == "__main__":
    unittest.main()
