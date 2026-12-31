"""`query.py --source side` shows no passage of another source, also when that one names a function of `side`."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT)]

import tests  # noqa: E402, F401 - settings of its own
from scripts import add_source, answer, build, extract, fetch, ingest, init, query  # noqa: E402

CODE = {
    "app": 'def start_payment(cart):\n    """Start the payment of a cart."""\n    return send_receipt(cart)\n',
    "side": 'def send_receipt(cart):\n    """Send the receipt of a cart."""\n    return cart\n',
}


def run(command, *args: str) -> tuple[int, str]:
    out = io.StringIO()
    with mock.patch.object(sys, "argv", [command.__name__, *args]), redirect_stdout(out), redirect_stderr(out):
        try:
            code = command.main()
        except SystemExit as stop:
            code = stop.code
    return int(code or 0), out.getvalue()


class OneSourceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        super().setUpClass()
        top = Path(cls.enterClassContext(tempfile.TemporaryDirectory())).resolve()
        cls.enterClassContext(mock.patch.dict(os.environ, GUNGYE_WIKI_CONFIG_DIR=str(top / "c"), GUNGYE_WIKI_CACHE_DIR=str(top / "k")))
        cls.kb = str(top / "kb")
        steps = [(init, "--pack", str(ROOT / "packs/code-repo"))]
        for name, text in CODE.items():
            (top / name).mkdir()
            (top / name / f"{name}_code.py").write_text(text, encoding="utf-8")
            for git in (["init", "-q", "-b", "main"], ["add", "."], ["-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-qm", "x"]):
                subprocess.run(["git", *git], cwd=top / name, check=True, capture_output=True)
            steps.append((add_source, name, str(top / name), "--kind", "code"))
        for command, *args in (*steps, (fetch,), (ingest,), (extract,), (build,)):
            code, said = run(command, *args, "--kb", cls.kb)
            assert code == 0, (command.__name__, said[-600:])

    def ask(self, command, question: str, *args: str) -> str:
        code, said = run(command, question, "--kb", self.kb, *args)
        self.assertEqual(code, 0, said[-600:])
        return said

    def test_only_files_of_the_source_asked_for(self) -> None:
        for command in (query, answer):
            for question in ("send_receipt", "receipt cart", "send_receipt cart payment"):
                with self.subTest(command=command.__name__, question=question):
                    said = self.ask(command, question, "--source", "side")
                    self.assertIn("side_code.py", said)
                    self.assertNotIn("app_code.py", said)

    def test_two_sources_and_none_leave_nothing_out(self) -> None:
        for args in ((), ("--source", "side,app")):
            with self.subTest(args=args):
                said = self.ask(query, "send_receipt", *args)
                self.assertIn("side_code.py", said)
                self.assertIn("app_code.py", said)


if __name__ == "__main__":
    unittest.main()
