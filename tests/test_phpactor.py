"""Phpactor writes only into the folder of one run, runs nothing of the source, and its answers are led to the names. No server is started."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
import tests  # noqa: E402, F401 - settings of its own
from gungye_wiki.adapters.lsp import launch  # noqa: E402
from gungye_wiki.adapters.lsp.catalog import Ready, load_catalog  # noqa: E402
from gungye_wiki.adapters.lsp.phpactor import WHICH_TYPE  # noqa: E402
from gungye_wiki.adapters.lsp.pool import ServerSession  # noqa: E402
from gungye_wiki.adapters.lsp.workspace import Workspace  # noqa: E402

CODE = "<?php\nabstract class A {\n  public function go() {}\n}\nclass B { public function go() {} }\nfunction f(A|B $x) { $x->go(); }\n"


def span(row: int, start: int, end_row: int, end: int) -> dict[str, Any]:
    return {"start": {"line": row, "character": start}, "end": {"line": end_row, "character": end}}


class Asks:
    """A server that asks back which type is meant."""

    def __init__(self, uri: str) -> None:
        self.uri, self.choose = uri, None

    def notify(self, method: str, params: Any) -> None:
        pass

    def request(self, method: str, params: Any) -> Any:
        if method.endswith("documentSymbol"):
            return [{"range": span(1, 0, 3, 1), "selectionRange": span(1, 15, 1, 16), "children": [
                        {"range": span(2, 2, 2, 25), "selectionRange": span(2, 18, 2, 20)}]},
                    {"range": span(4, 0, 4, 36), "selectionRange": span(4, 6, 4, 7), "children": [
                        {"range": span(4, 10, 4, 33), "selectionRange": span(4, 26, 4, 28)}]}]
        assert self.choose is not None
        if self.choose({"message": "Enable the extension?", "actions": [{"title": "yes"}]}) is not None:
            raise AssertionError("only the question for the type may be answered")
        picked = self.choose({"message": WHICH_TYPE, "actions": [{"title": "A"}, {"title": "B"}]})
        return {"uri": self.uri, "range": span(2, 2, 2, 25) if picked["title"] == "A" else span(4, 10, 4, 33)}


class PhpactorTest(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_everything_it_writes_is_below_the_folder_of_the_run(self) -> None:
        with mock.patch.object(launch, "LspClient") as client:
            client.return_value.request.return_value = {}
            launch.start(Ready(load_catalog()["php"], ("php",), "1", ""), self.folder / "project", self.folder / "data")
        env = client.call_args.kwargs["env"]
        given = client.return_value.request.call_args.args[1]["initializationOptions"]
        paths = [env[f"XDG_{name}"] for name in ("CACHE_HOME", "CONFIG_HOME", "CONFIG_DIRS", "DATA_HOME")]
        for path in [*paths, given["indexer.index_path"], given["worse_reflection.cache_dir"]]:
            self.assertIn(self.folder / "data", Path(path).parents)
        for name in ("composer.enable", "language_server_configuration.auto_config"):  # the one runs code of the source, the other writes into it
            self.assertIs(given[name], False)

    def test_each_type_is_asked_and_the_place_is_that_of_the_name(self) -> None:
        space = Workspace(self.folder / "source", "php", {"a.php": CODE})
        session = ServerSession(Asks(space.uri("a.php")), space, "php")  # type: ignore[arg-type]
        self.assertEqual([(p.file, p.row, p.column) for p in session.definition("a.php", 5, 25)], [("a.php", 2, 18), ("a.php", 4, 26)])


if __name__ == "__main__":
    unittest.main()
