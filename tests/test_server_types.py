"""Parameters and types come from the language server where it writes them as code, and from the text where it does not.

The answers were recorded from the pinned servers (tests/fixtures/server_answers), so no server is needed here.
"""

from __future__ import annotations

import json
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
from gungye_wiki.adapters.call_graph.reader import READERS  # noqa: E402
from gungye_wiki.adapters.call_graph.server_types import laid_over  # noqa: E402
from gungye_wiki.adapters.lsp.catalog import load_catalog  # noqa: E402
from gungye_wiki.adapters.lsp.pool import ServerSession  # noqa: E402
from gungye_wiki.adapters.lsp.workspace import Workspace  # noqa: E402
from gungye_wiki.adapters.route_map.syntax import MissingParsers, require_parsers  # noqa: E402
from gungye_wiki.application.map_kb_uc import MapPlan, translate  # noqa: E402
from gungye_wiki.application.map_uc import RouteMap, _one_each  # noqa: E402
from gungye_wiki.domain import signatures  # noqa: E402
from gungye_wiki.domain.code_facts import FileFacts, SymbolFact  # noqa: E402
from gungye_wiki.domain.model import Rows, Source, canonical_json  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig  # noqa: E402
from gungye_wiki.domain.signatures import encode, param, with_signatures  # noqa: E402
from gungye_wiki.ports.lsp import ServerFailed, ServerUse  # noqa: E402

try:
    require_parsers()
    HAS_PARSERS = True
except MissingParsers:
    HAS_PARSERS = False

SAID = {language: json.loads((ROOT / f"tests/fixtures/server_answers/{language}.json").read_text(encoding="utf-8"))
        for language in ("typescript", "php", "java")}


class Recorded:
    """Answers as the server did; a question that was not recorded has no answer."""

    def __init__(self, space: Workspace, answers: list[list[Any]]) -> None:
        self._answers = {(method, space.uri(file), tuple(at or ())): answer for method, file, at, answer in answers}
        self.fails: dict[int, str] = {}  # number of the hover question -> what happens instead of an answer
        self.hovers = 0

    def notify(self, method: str, params: Any) -> None:
        pass

    def request(self, method: str, params: dict[str, Any]) -> Any:
        if method.endswith("hover"):
            self.hovers += 1
            if self.hovers in self.fails:
                raise ServerFailed(self.fails[self.hovers])
        at = params.get("position", {})
        return self._answers.get((method, params["textDocument"]["uri"], tuple(at[k] for k in ("line", "character") if k in at)))


@unittest.skipUnless(HAS_PARSERS, "no parsers")
class ServerTypes(unittest.TestCase):
    def read(self, language: str, fails: dict[int, str] | None = None, server: bool = True) -> tuple[dict[str, dict[str, Any] | None], ServerSession, list[FileFacts]]:
        folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        files = SAID[language]["files"]
        space = Workspace(folder / "source", language, files)
        client = Recorded(space, SAID[language]["answers"])
        client.fails = fails or {}
        session = ServerSession(client, space, language, {"hoverProvider": True, "documentSymbolProvider": True})  # type: ignore[arg-type]
        servers = mock.Mock(**{"open.return_value": session if server else None})
        reader = next(r for r in READERS if r.server == language and r.asks_types)
        facts = reader(servers).read("s", files)
        found = {s.qualname: json.loads(s.signature) if s.signature else None for f in facts for s in f.symbols}
        return found, session, facts

    def test_the_answers_are_of_the_pinned_servers(self) -> None:
        catalog = load_catalog()
        for language, said in SAID.items():
            with self.subTest(language):
                self.assertEqual(said["server"], f"{catalog[language].name}@{catalog[language].version}")

    def test_typescript_gives_the_types_that_the_text_does_not_write(self) -> None:
        found, session, _ = self.read("typescript")
        back = {name: (found[name] or {}).get("returns") for name in ("Price.of", "Price.load", "Price.size", "Price.go", "Box.get", "twice", "format", "big")}
        self.assertEqual(back, {"Price.of": "Price", "Price.load": "Promise<Order[]>", "Price.size": "number", "Price.go": "number",
                                "Box.get": "T", "twice": "number", "format": "string", "big": "Order"})
        self.assertEqual((found["Price.of"] or {})["params"][1], param("currency", "string", optional=True))
        self.assertEqual(found["pad"], {"params": [param("name", "string"), param("size", "number")], "returns": "string[]"})
        self.assertEqual(session.note, "")

    def test_the_words_of_the_text_stay_where_both_mean_the_same(self) -> None:
        found, _, _ = self.read("typescript")
        self.assertEqual((found["Price.written"] or {})["returns"], "string|undefined")
        self.assertEqual((found["Price.go"] or {})["params"], [param("e", "{ x:number,y?:'q' }")])
        self.assertEqual((found["library"] or {})["returns"], "Promise<AxiosResponse>")

    def test_a_type_the_server_does_not_know_and_a_value_of_the_code_are_no_types(self) -> None:
        found, _, _ = self.read("typescript")
        self.assertEqual(found["unknown"], {"params": [param("x")]})
        self.assertNotIn("returns", found["colour"] or {})
        self.assertNotIn("returns", found["over"] or {})  # it shows another overload there

    def test_where_the_two_differ_the_server_counts_and_it_is_told(self) -> None:
        found, session, _ = self.read("php")
        self.assertEqual(found["Price.like"], {"params": [param("$other", "object")], "returns": "Price"})
        self.assertEqual((found["Price.amount"] or {})["params"], [param("$day", "\\DateTime")])
        self.assertTrue(session.note.endswith("and counts: Price.like in Price.php"), session.note)

    def test_php_gives_the_types_of_a_comment_and_what_it_shows_otherwise_is_left_to_the_text(self) -> None:
        found, _, _ = self.read("php")
        self.assertEqual(found["Price.add"], {"params": [param("$other", "Price")], "returns": "Price"})
        self.assertEqual((found["Price.of"] or {}).get("returns"), None)  # `Price[]` is no type of PHP
        self.assertEqual((found["Price.same"] or {})["params"], [param("$other", "self|null")])
        self.assertEqual((found["Price.make"] or {})["returns"], "static")

    def test_java_is_asked_once_for_each_file_and_says_what_the_text_says(self) -> None:
        found, session, _ = self.read("java")
        alone, _, _ = self.read("java", server=False)
        self.assertEqual((found, session.asked, session.note), (alone, 1, ""))
        self.assertEqual(laid_over(encode([param("a", "Entry<K,V>")], "int"), ([param("", "Map")], "long"), "java"),
                         (encode([param("a", "Map")], "long"), True))

    def test_names_and_lines_are_the_same_without_a_server(self) -> None:
        for language in SAID:
            with self.subTest(language):
                with_one, without = (
                    [(f.path, s.kind, s.qualname, s.line, s.line_end) for f in self.read(language, server=server)[2] for s in f.symbols]
                    for server in (True, False))
                self.assertEqual(with_one, without)

    def test_one_question_refused_leaves_that_one_to_the_text_and_is_told(self) -> None:
        whole, _, _ = self.read("php")
        found, session, _ = self.read("php", {5: "textDocument/hover refused with code -32603"})
        self.assertEqual([name for name in whole if whole[name] != found[name]], ["Price.add"])
        self.assertIn("refused to give some types", session.note)

    def test_of_a_server_that_stops_halfway_no_type_is_kept(self) -> None:
        for language in ("typescript", "php"):
            with self.subTest(language):
                alone = self.read(language, server=False)[2]
                self.assertNotEqual(self.read(language)[2], alone)
                _, session, facts = self.read(language, {3: "stopped by itself"})
                self.assertEqual((facts, session.failure), (alone, "stopped by itself"))

    def test_a_private_value_in_a_type_of_the_server_is_not_kept(self) -> None:
        own = encode([param("a")])
        with mock.patch("gungye_wiki.domain.signatures.find_values", return_value=["x"]):
            self.assertEqual(laid_over(own, ([param("a")], "Key"), "typescript"), (own, False))

    def test_the_account_of_two_servers_for_one_language_keeps_what_both_told(self) -> None:
        uses = [ServerUse("s", "php", "php", "1", "used", why) for why in ("a", "a; b")]
        self.assertEqual([u.reason for u in _one_each(uses)], ["a; b"])


class StoredTypes(unittest.TestCase):
    def test_files_that_did_not_change_keep_what_a_server_said_of_them(self) -> None:
        def rows(**said: str) -> Rows:
            found = Rows()
            found.set_table("node", [{"id": f"fn.s/a.ts::{name}", "type": "function", "label": name, "summary": "", "origin": "tool", "confidence": "verified",
                                      "attrs_json": canonical_json({"path": "a.ts", **({"signature": one} if one else {})})} for name, one in said.items()])
            return found

        by_server, by_text, file = encode([], "number"), encode([]), ("s", "a.ts")
        known = {"fn.s/a.ts::f": by_text, "fn.s/a.ts::g": by_text}
        with mock.patch.object(signatures, "stores", return_value=True):
            def after(*files: list[tuple[str, str]]) -> dict[str, str]:
                found = with_signatures(rows(f="", g=""), rows(f=by_server, g=""), mock.Mock(), known, *files)
                return {str(r["id"])[-1]: json.loads(str(r["attrs_json"])).get("signature", "") for r in found.table("node")}

            self.assertEqual(after([], [file]), {"f": by_server, "g": by_text})
            self.assertEqual(after([file], [file]), {"f": by_text, "g": by_text})


    def test_a_map_that_may_not_count_on_parsing_hands_nothing_on(self) -> None:
        """Without the server the types are missing; the rows it wrote keep them until the source is read whole again."""
        facts = [FileFacts("a.ts", (SymbolFact("function", "f", 1, 1, signature=encode([])),))]
        source = Source(name="s", kind="code", location="", main_branch="main", settings_json="{}")
        plan = MapPlan({"s": (source, "c")}, MapConfig({}), frozenset(), {})
        reader = next(r for r in READERS if r.server == "typescript")()
        for reason, files in (("", []), ("no server in this place", [("s", "a.ts")])):
            for state, expected in (("missing", files), ("used", [("s", "a.ts")])):
                with self.subTest(reason=reason, state=state):
                    found = RouteMap(facts={"s": {reader.name: facts}}, read_by={"s": {reader.name: 1}},
                                     servers=[ServerUse("s", "typescript", "typescript", "1", state, "why")])
                    drawn = translate(found, plan, (), {"s": reason}, {"typescript": "1"}, (reader,))
                    self.assertEqual(list(drawn.map.defined), expected)


if __name__ == "__main__":
    unittest.main()
