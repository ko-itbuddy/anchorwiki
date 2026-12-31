"""A call of the outer repository leads to the function in the source of its submodule."""

from __future__ import annotations

import sys
import unittest
from collections.abc import Mapping
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from test_route_map import NEEDS_PARSERS  # noqa: E402

from gungye_wiki.adapters.call_graph.reader import READERS  # noqa: E402
from gungye_wiki.adapters.route_map.source_tree import skip_reason  # noqa: E402
from gungye_wiki.adapters.route_map.ts_calls import TsCallReader  # noqa: E402
from gungye_wiki.application.map_kb_uc import MapPlan, Translated, _inputs, _submodules, stored_targets, translate  # noqa: E402
from gungye_wiki.application.map_uc import RouteMap, Submodules, build_route_map  # noqa: E402
from gungye_wiki.domain.model import Rows, Source  # noqa: E402
from gungye_wiki.domain.route_map import MapConfig  # noqa: E402
from gungye_wiki.ports.lsp import Place, ServerUse  # noqa: E402
from gungye_wiki.ports.route_map import SourceFiles, Wants  # noqa: E402

PART = {
    "fees.py": "def fee(amount):\n    return rounded(amount)\n\n\ndef rounded(amount):\n    return amount\n",
    "fees.ts": "export function fee(amount: number) {\n  return rounded(amount);\n}\nfunction rounded(amount: number) { return amount; }\n",
}
PYTHON = {"pay.py": "from libs.part.fees import fee\n\n\ndef pay(amount):\n    return fee(amount)\n"}
TYPESCRIPT = {"src/pay.ts": "import { fee } from '../libs/part/fees';\nexport function pay(amount: number) {\n  return fee(amount);\n}\n"}
READER = (TsCallReader(),)  # of the requests; it asks no server here
READ = Submodules({"libs/part": "part"})
UNREAD = Submodules(unread=("libs/part",))


class Files:
    """The texts of the sources, handed out as the tree of a commit does."""

    def __init__(self, sources: Mapping[str, Mapping[str, str]]) -> None:
        self.sources = sources

    def load(self, repo: str, root: str, readers: tuple[Wants, ...]) -> SourceFiles:
        loaded = SourceFiles()
        for name, text in self.sources[repo].items():
            language, reason = skip_reason(name, readers)
            if not reason:
                loaded.files[name], loaded.languages[name] = text, language
        return loaded


class Server:
    """Answers where a name is declared as `known` says; keeps what it was given and asked."""

    templates = False

    def __init__(self, known: Mapping[tuple[str, int, int], Place]) -> None:
        self.known = known
        self.given: dict[str, set[str]] = {}
        self.asked: list[tuple[str, int, int]] = []
        self.uses_: list[ServerUse] = []

    def open(self, source: str, language: str, files: dict[str, str], *, routes: bool = True) -> Server:
        self.given[source] = set(files)
        self.uses_ = [*getattr(self, "uses_", []), ServerUse(source, language, language, "1", "used")]
        return self

    def definition(self, file: str, row: int, column: int) -> list[Place]:
        self.asked.append((file, row, column))
        return [self.known[file, row, column]] if (file, row, column) in self.known else []

    def implementations(self, file: str, row: int, column: int) -> list[Place]:
        return []

    def symbols(self, file: str) -> tuple:
        return ()

    def declaration(self, file: str, row: int, column: int) -> str:
        return ""

    def tell(self, what: str) -> None: ...

    def done(self, server: object) -> None: ...

    def left_out(self, source: str) -> dict[str, str]:
        return {}

    def uses(self) -> list[ServerUse]:
        return self.uses_


def drawn(app: Mapping[str, str], parts: Submodules, server: Server | None = None, part: Mapping[str, str] = PART,
          failed: Mapping[str, str] | None = None) -> tuple[RouteMap, Translated]:
    sources = {"app": app, **({"part": part} if parts.read else {})}
    plan = MapPlan({n: (Source(n, "code", n), "c" * 40) for n in sources}, MapConfig(), frozenset(), dict(failed or {}), {"app": parts})
    callers = tuple(reader(server) for reader in READERS)
    found = build_route_map([(n, "") for n in sources], Files(sources), READER, MapConfig(), server, callers, set(sources),
                            submodules=plan.submodules)
    return found, translate(found, plan, READER, dict.fromkeys(sources, "test"), callers=callers)


def calls(done: Translated) -> set[tuple[str, str]]:
    return {(c.src.node_id, c.dst.node_id) for c in done.map.calls}


@NEEDS_PARSERS
class TestCallsIntoSubmodules(unittest.TestCase):
    def test_a_call_leads_to_the_function_in_the_source_of_the_submodule(self) -> None:
        for app, ends in (
            (PYTHON, ("fn.app/pay.py::pay", "fn.part/fees.py::fee")),
            (TYPESCRIPT, ("fn.app/src/pay.ts::pay", "fn.part/fees.ts::fee")),
        ):
            with self.subTest(ends[0]):
                found, done = drawn(app, READ)
                self.assertIn(ends, calls(done))
                self.assertEqual({s for s, _ in calls(done) if s.startswith("fn.app/")}, {ends[0]}, "only calls written in the source are its own")
                self.assertEqual([f.path for f in found.facts["app"]["python-calls"] + found.facts["app"]["ts-function-calls"]], list(app))
                self.assertEqual((done.inside["app"].certain, done.inside["app"].outside), (1, 0))

    def test_the_server_gets_both_and_is_asked_only_about_the_calls_of_the_source(self) -> None:
        server = Server({("src/pay.ts", 2, 9): Place("libs/part/fees.ts", 0, 16, 19)})
        done = drawn(TYPESCRIPT, READ, server)[1]

        self.assertIn(("fn.app/src/pay.ts::pay", "fn.part/fees.ts::fee"), calls(done))
        self.assertEqual(server.given["app"], {"src/pay.ts", "libs/part/fees.ts"})
        self.assertEqual([at for at in server.asked if at[0].startswith("libs/")], [])

    def test_a_submodule_that_no_source_reads_is_one_gap(self) -> None:
        for app, file in ((PYTHON, "pay.py"), (TYPESCRIPT, "src/pay.ts")):
            with self.subTest(file):
                done = drawn(app, UNREAD)[1]
                gaps = [(g.kind, g.reason, g.rel, g.raw, g.at.path, g.line, g.waits) for g in done.map.gaps]
                self.assertIn(("submodule", "target-not-indexed", "calls", "libs/part", file, 1, 1), gaps)
                self.assertEqual(calls(done), set())

    def test_a_submodule_that_nothing_imports_is_no_gap(self) -> None:
        for app in ({"pay.py": "import libs.partner\nfrom .libs import other\n"}, {"pay.ts": "import x from './libs/partner';\n"}):
            self.assertEqual([g for g in drawn(app, UNREAD)[1].map.gaps if g.kind == "submodule"], [])

    def test_calls_into_a_source_that_failed_wait_in_a_gap(self) -> None:
        done = drawn(PYTHON, READ, failed={"part": "its server failed"})[1]
        self.assertEqual(calls(done), set())
        self.assertIn(("submodule", "libs/part", 1), [(g.kind, g.raw, g.waits) for g in done.map.gaps])

    def test_an_uncertain_call_offers_nothing_of_another_source(self) -> None:
        done = drawn({"pay.py": "def pay(tool):\n    return tool.fee(1)\n\n\ndef fee(tool):\n    return tool\n"}, READ)[1]
        self.assertEqual((calls(done) & {("fn.app/pay.py::pay", "fn.part/fees.py::fee")}, done.map.open_calls), (set(), ()))
        self.assertIn("call-unresolved", [g.reason for g in done.map.gaps])


class TestWhichSourceIsTheSubmodule(unittest.TestCase):
    PINNED = {"libs/part": "a" * 40, "libs/other": "b" * 40}

    def found(self, commit: str, below: str = "") -> Submodules:
        sources = {"app": (Source("app", "code", "app"), "c" * 40), "part": (Source("part", "code", "part"), commit)}
        return _submodules(self.PINNED, sources, mock.Mock(prefix=lambda src: below))

    def test_only_a_source_read_at_the_pinned_commit(self) -> None:
        self.assertEqual(self.found("a" * 40), Submodules({"libs/part": "part"}, ("libs/other",)))
        self.assertEqual(self.found("d" * 40), Submodules({}, ("libs/other", "libs/part")))

    def test_a_source_that_is_a_folder_of_the_submodule(self) -> None:
        self.assertEqual(self.found("a" * 40, "src").read, {"libs/part/src": "part"})

    def test_calls_are_read_again_only_where_a_submodule_changed(self) -> None:
        def inputs(tree: str, parts: dict[str, Submodules]) -> dict[str, str]:
            sources = {n: (Source(n, "code", n), "c" * 40) for n in ("app", "part")}
            plan = MapPlan(sources, MapConfig(), frozenset(), {}, parts)
            pack = mock.Mock(evidence_kinds={}, node_types={}, rels={}, gap_reasons={})
            found = _inputs(plan, {"app": "1", "part": tree}, (), tuple(reader() for reader in READERS), {}, pack)
            return {name: of["calls"] for name, of in found.items()}

        old, new, without = inputs("2", {"app": READ}), inputs("3", {"app": READ}), inputs("2", {})
        self.assertNotEqual(old["app"], new["app"])
        self.assertEqual(old["part"], new["part"])
        self.assertEqual(without["app"], without["part"], "a source without a submodule depends on its tools alone")
        self.assertNotIn(inputs("2", {"app": UNREAD})["app"], (old["app"], without["app"]))

    def test_a_stored_call_leads_to_the_source_of_the_submodule(self) -> None:
        ends = {"src": "fn.app/pay.py::pay", "dst": "fn.part/fees.py::fee"}
        key = f"edge:{ends['src']}|calls|{ends['dst']}"
        rows = mock.Mock(spec=Rows, table=lambda name: [{**ends, "rel": "calls"}] if name == "edge" else [
            {"row_key": key, "source": "app", "seq": 1}, {"row_key": f"node:{ends['dst']}", "source": "part", "seq": 1}])
        self.assertEqual(stored_targets(rows), {"app": {"part"}})


if __name__ == "__main__":
    unittest.main()
