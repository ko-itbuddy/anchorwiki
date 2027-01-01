"""The KB side of the code map: exact rows, refused hand writes, gap states, C15 and C16."""

from __future__ import annotations

import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path
from typing import TypedDict, Unpack

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402, F401 - settings of its own
from tests.built_once import copy_of  # noqa: E402
from gungye_wiki.adapters.clock import FixedClock  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.pack_toml import TomlPackLoader  # noqa: E402
from gungye_wiki.adapters.vcs.git_facts import command_scope  # noqa: E402
from gungye_wiki.adapters.store.sqlite_store import SqliteStore, faults_of  # noqa: E402
from gungye_wiki.application.build_uc import build_kb  # noqa: E402
from gungye_wiki.application.check_uc import run_checks  # noqa: E402
from gungye_wiki.application.gateway import apply_gateway_changes, init_kb, record_row  # noqa: E402
from gungye_wiki.application.index_uc import source_status  # noqa: E402
from gungye_wiki.application.map_write_uc import write_map  # noqa: E402
from gungye_wiki.application.review_uc import add_review_verdict, next_review_item, promote_row  # noqa: E402
from gungye_wiki.domain.answer_schema import (  # noqa: E402
    build_answer_packet,
    render_answer_markdown,
    validate_ai_response_against_packet,
)
from gungye_wiki.domain.code_map import CallKey, CodeMap, CodePlace, MapCall, MapGap, MapLink, MapRoute, MapUse, SourceIndex  # noqa: E402
from gungye_wiki.domain.model import Change  # noqa: E402
from gungye_wiki.domain.row_hash import row_key_for_row  # noqa: E402
from gungye_wiki.domain.pack_schema import lint_pack  # noqa: E402
from scripts import record as record_cli  # noqa: E402
from scripts._wiring import make_evidence_adapters, make_vcs_by_kind  # noqa: E402
from tests.hashes import sha_of  # noqa: E402

PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
CLOCK = FixedClock(datetime(2026, 12, 1, tzinfo=timezone.utc))
WEB = (
    "export function loadOrder(id) {\n  return api.get(`/orders/${id}`);\n}\n"
    "export function loadAny(kind) {\n  return api.get(pathFor(kind));\n}\n"
)
API = (
    "class OrderController {\n  @GetMapping(\"/orders/{id}\")\n  Order one(Long id) { return find(id); }\n"
    "  @GetMapping(\"/carts\")\n  Cart cart() { return cart; }\n}\n"
)
LOAD_ORDER = CodePlace("web", "src/orders.ts", "loadOrder", 1, 3)
LOAD_ANY = CodePlace("web", "src/orders.ts", "loadAny", 4, 6)
ONE = MapRoute("api", "GET", "/orders/{}", "Orders.java", 2, 3, CodePlace("api", "Orders.java", "OrderController.one", 2, 3))
CART = MapRoute("api", "GET", "/carts", "Orders.java", 4, 5, CodePlace("api", "Orders.java", "OrderController.cart", 4, 5))
LINK = MapLink(LOAD_ORDER, 2, 2, "api", "GET", "/orders/{}")
DYNAMIC = MapGap(LOAD_ANY, 5, 5, "http", "url-dynamic", "requests", CallKey("GET", "", "API_URL"), raw="pathFor", tool="ts@1")
UNBOUND = MapGap(
    CodePlace("web", "src/orders.ts", "", 1, 6), 2, 2, "http", "base-unbound", "binding", CallKey(base="API_URL"), waits=2, tool="ts@1"
)
WEB_FN, ANY_FN = "fn.web/src/orders.ts::loadOrder", "fn.web/src/orders.ts::loadAny"
ONE_ID, CART_ID = "route.api/GET /orders/{}", "route.api/GET /carts"
CART_FN = "fn.api/Orders.java::OrderController.cart"


def git(repo: Path, *args: str) -> str:
    done = subprocess.run(
        ["git", "-c", "user.name=Test", "-c", "user.email=test@example.invalid", *args],
        cwd=repo, check=True, capture_output=True, text=True,
    )
    return done.stdout.strip()


def commit(repo: Path, files: dict[str, str]) -> str:
    for name, text in files.items():
        (repo / name).parent.mkdir(parents=True, exist_ok=True)
        (repo / name).write_text(text, encoding="utf-8", newline="\n")
    git(repo, "add", ".")
    git(repo, "commit", "-m", "change")
    return git(repo, "rev-parse", "HEAD")


def _sources_and_kb(template: Path) -> None:
    """The repositories of the two programs, a folder of notes, and a KB that names the three."""
    for name, files in (("web", {"src/orders.ts": WEB}), ("api", {"Orders.java": API})):
        (template / name).mkdir()
        git(template / name, "init", "-b", "main")
        commit(template / name, files)
    (template / "notes").mkdir()
    (template / "notes" / "said.md").write_text("# Said\n\nloadAny opens the cart.\n", encoding="utf-8")
    kb = template / "kb"
    codec = WikiCodec()
    init_kb(
        LocalFS(ROOT), TomlPackLoader(), codec, CLOCK, kb_dir=str(kb),
        pack_rel="packs/code-repo", pack_abs=str(ROOT / "packs" / "code-repo"),
    )
    for name, kind, branch in (("web", "code", "main"), ("api", "code", "main"), ("notes", "doc", None)):
        row = {"name": name, "kind": kind, "location": f"../{name}", "main_branch": branch, "settings_json": "{}"}
        done = record_row(codec, str(kb / "dumps"), PACK, faults_of, "source", row)
        assert done.ok, done.error


class MapParts(TypedDict, total=False):
    routes: tuple[MapRoute, ...]
    links: tuple[MapLink, ...]
    gaps: tuple[MapGap, ...]
    uses: tuple[MapUse, ...]
    defined: dict[tuple[str, str], tuple[CodePlace, ...]]


class MapCase(unittest.TestCase):
    template: Path

    @classmethod
    def setUpClass(cls) -> None:
        cls.template = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        copy_of(_sources_and_kb, cls.template)

    def setUp(self) -> None:
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        shutil.copytree(self.template, self.root, dirs_exist_ok=True)
        self.kb, self.dumps = self.root / "kb", str(self.root / "kb" / "dumps")
        self.fs, self.codec = LocalFS(ROOT), WikiCodec()
        self.vcs = make_vcs_by_kind()["code"]

    def rows(self):
        return self.codec.read(self.dumps)

    def confidence(self, *edge: str) -> str:
        return self.rows().get("edge", edge)["confidence"]

    def index(self, *names: str) -> tuple[SourceIndex, ...]:
        return tuple(
            SourceIndex(n, git(self.root / n, "rev-parse", "HEAD"), {"tree": "1"}, {"requests": "full"}) for n in names
        )

    @command_scope()  # as scripts/map.py runs
    def write_found(self, found: CodeMap):
        adapter = make_evidence_adapters(self.kb)["code"]
        return write_map(self.fs, self.codec, PACK, faults_of, self.vcs, adapter, found, kb_dir=str(self.kb), dump_dir=self.dumps)

    def write(self, indexed: tuple[str, ...] = ("web", "api"), **parts: Unpack[MapParts]):
        return self.write_found(CodeMap(self.index(*indexed), **parts))

    def draw(self, **parts: Unpack[MapParts]):
        parts.setdefault("routes", (ONE, CART))
        parts.setdefault("links", (LINK,))
        parts.setdefault("gaps", (DYNAMIC,))
        done = self.write(**parts)
        self.assertTrue(done.ok, done.errors)
        return done

    def gap(self) -> dict:
        found = [n for n in self.rows().table("node") if n["type"] == "gap"]
        self.assertEqual(len(found), 1)
        return {"id": found[0]["id"], **json.loads(found[0]["attrs_json"])}

    def edge(self, dst: str = CART_ID, src: str = ANY_FN, rel: str = "requests", origin: str = "agent") -> dict:
        return {"src": src, "rel": rel, "dst": dst, "origin": origin, "confidence": "heuristic"}

    def record(self, row: dict, table: str = "edge", evidence: list | None = None, gap: str = ""):
        return record_row(self.codec, self.dumps, PACK, faults_of, table, row, evidence, gap_id=gap)

    def fill(self) -> str:
        done = self.record(self.edge(), gap=self.gap()["id"])
        self.assertTrue(done.ok, done.error)
        return f"edge:{ANY_FN}|requests|{CART_ID}"

    def approve(self, row_key: str) -> None:
        done = add_review_verdict(self.codec, CLOCK, self.dumps, PACK, faults_of, row_key=row_key, expected_sha256=sha_of(self.dumps, row_key), verdict="pass", reason="read both")
        self.assertTrue(done.ok, done.error)
        done = promote_row(self.codec, self.dumps, PACK, faults_of, row_key)
        self.assertTrue(done.ok, done.error)

    @command_scope()  # as scripts/check.py runs
    def check(self, name: str, merge_gate: bool = False):
        results = run_checks(
            fs=self.fs, codec=self.codec, store=None, pack=PACK, check_rows=faults_of, kb_dir=str(self.kb), dump_dir=self.dumps,
            enable_review_checks=True, enable_index_check=True, code_vcs=self.vcs, merge_gate=merge_gate,
        )
        return next(r for r in results if r.name.startswith(name + "_"))

    def assert_refused(self, done, text: str) -> None:
        self.assertFalse(done.ok)
        self.assertIn(text, done.error)


class TestWrittenRows(MapCase):
    def test_exact_rows(self) -> None:
        done = self.draw()
        self.assertEqual((done.routes, done.links, done.gaps, done.deleted), (2, 1, 1, ()))
        rows = self.rows()
        gap = self.gap()["id"]
        self.assertRegex(gap, r"^gap\.web/src/orders\.ts::loadAny#http:[0-9a-f]{8}$")
        self.assertEqual(
            {(n["id"], n["type"], n["origin"], n["confidence"]) for n in rows.table("node")},
            {
                (node, kind, "extract", "tool-checked")
                for node, kind in (
                    (WEB_FN, "function"), (ANY_FN, "function"), (ONE_ID, "route"), (CART_ID, "route"),
                    ("fn.api/Orders.java::OrderController.one", "function"), (CART_FN, "function"),
                    (gap, "gap"), ("idx.web/", "source_index"), ("idx.api/", "source_index"),
                )
            },
        )
        self.assertEqual(
            {(e["src"], e["rel"], e["dst"], e["origin"], e["confidence"]) for e in rows.table("edge")},
            {
                (WEB_FN, "requests", ONE_ID, "extract", "tool-checked"),
                (CART_ID, "routes", CART_FN, "extract", "tool-checked"),
                (ONE_ID, "routes", "fn.api/Orders.java::OrderController.one", "extract", "tool-checked"),
            },
        )
        proof = [e for e in rows.table("evidence") if e["row_key"] == f"edge:{WEB_FN}|requests|{ONE_ID}"]
        self.assertEqual(
            [(e["seq"], e["source"], json.loads(e["locator_json"])) for e in proof],
            [
                (1, "web", {"path": "src/orders.ts", "line": 2, "line_end": 2, "symbol": "loadOrder"}),
                (2, "api", {"path": "Orders.java", "line": 2, "line_end": 3}),
            ],
        )
        self.assertEqual(
            self.gap(),
            {
                "id": gap, "kind": "http", "reason": "url-dynamic", "rel": "requests", "from": ANY_FN, "method": "GET",
                "base": "API_URL", "raw": "pathFor", "waits": 1, "tool": "ts@1", "state": "open",
            },
        )
        self.assertTrue(self.check("C5").ok)
        self.assertTrue(self.check("C6").ok)

    def test_a_relation_that_the_pack_does_not_take_is_left_out_and_named(self) -> None:
        cart_file = CodePlace("api", "Orders.java", "", 1, 6)
        done = self.write_found(CodeMap(self.index("web", "api"), calls=(
            MapCall("imports", LOAD_ORDER, cart_file, 2, 2), MapCall("calls", LOAD_ORDER, LOAD_ANY, 2, 2),
        )))
        self.assertTrue(done.ok, done.errors)
        self.assertEqual([(e["src"], e["rel"]) for e in self.rows().table("edge")], [(WEB_FN, "calls")])
        self.assertEqual(len(done.relations_left_out), 1)
        self.assertIn(f"{WEB_FN} -> imports -> mod.api/Orders.java", done.relations_left_out[0])

    def test_a_second_run_changes_no_byte(self) -> None:
        self.draw(gaps=(DYNAMIC, UNBOUND))
        before = {p.name: p.read_bytes() for p in Path(self.dumps).iterdir()}
        self.draw(gaps=(DYNAMIC, UNBOUND))
        self.assertEqual({p.name: p.read_bytes() for p in Path(self.dumps).iterdir()}, before)

    def test_the_same_call_twice_is_one_gap_that_waits_twice(self) -> None:
        self.assertEqual(self.draw(gaps=(DYNAMIC, DYNAMIC)).gaps, 1)
        self.assertEqual(self.gap()["waits"], 2)

    def test_gap_id_survives_moved_lines(self) -> None:
        self.draw()
        before = self.gap()["id"]
        commit(self.root / "web", {"src/orders.ts": "// moved\n" + WEB})
        self.draw(
            links=(replace(LINK, caller=replace(LOAD_ORDER, line=2, line_end=4), line=3, line_end=3),),
            gaps=(replace(DYNAMIC, at=replace(LOAD_ANY, line=5, line_end=7), line=6, line_end=6),),
        )
        self.assertEqual(self.gap()["id"], before)

    def test_rows_not_found_again_are_deleted(self) -> None:
        self.draw()
        gap = self.gap()["id"]
        done = self.draw(routes=(ONE,), gaps=())
        self.assertEqual(
            set(done.deleted),
            {f"node:{CART_ID}", f"node:{CART_FN}", f"edge:{CART_ID}|routes|{CART_FN}", f"node:{ANY_FN}", f"node:{gap}"},
        )
        self.assertTrue(self.check("C6").ok)

    def test_a_source_that_failed_keeps_its_rows_and_its_old_index(self) -> None:
        self.draw()
        before = self.rows()
        done = self.write(indexed=("web",))
        self.assertTrue(done.ok, done.errors)
        after = self.rows()
        for table, pk in (("node", (ONE_ID,)), ("edge", (WEB_FN, "requests", ONE_ID)), ("node", ("idx.api/",))):
            self.assertEqual(after.get(table, pk), before.get(table, pk))

    def test_reviewed_rows_are_lowered_not_deleted(self) -> None:
        self.draw()
        key = f"edge:{WEB_FN}|requests|{ONE_ID}"
        self.approve(key)
        self.draw()
        self.assertEqual(self.confidence(WEB_FN, "requests", ONE_ID), "confirmed")
        self.assertTrue(self.check("C9").ok)
        gone = self.draw(links=())
        self.assertIn(key, gone.lowered)
        self.assertNotIn(key, gone.deleted)
        self.assertEqual(self.confidence(WEB_FN, "requests", ONE_ID), "heuristic")
        self.assertTrue(self.check("C6").ok)

    def test_an_uncertain_analyzer_writes_heuristic(self) -> None:
        self.draw(links=(replace(LINK, exact=False),))
        self.assertEqual(self.confidence(WEB_FN, "requests", ONE_ID), "heuristic")

    def test_a_wrong_map_writes_nothing(self) -> None:
        before = self.rows().to_dict()
        for text, parts in (
            ("not among the routes", {"links": (LINK,)}),
            ("drawn twice", {"routes": (ONE, ONE)}),
            ("unknown gap reason", {"gaps": (replace(DYNAMIC, reason="maybe"),)}),
            ("was not indexed", {"indexed": ("web",), "routes": (ONE,)}),
            ("empty input", {"indexed": ()}),
        ):
            with self.subTest(text):
                done = self.write(**parts)
                self.assertFalse(done.ok)
                self.assertIn(text, done.errors[0])
        self.assertEqual(self.rows().to_dict(), before)


class TestQueues(MapCase):
    def use(self, rel: str, at: CodePlace, line: int, owner: str) -> MapUse:
        return MapUse(rel, at, line, line, "queue", owner, "orders.made", {"broker": "rabbit"})

    def test_two_sources_meet_only_at_the_same_owner(self) -> None:
        cart = CART.handler
        assert cart is not None
        sends, takes = self.use("publishes", LOAD_ANY, 5, "api"), self.use("consumes", cart, 5, "api")
        self.draw(uses=(sends, takes))
        queue = "queue.api/orders.made"
        self.assertEqual(self.confidence(ANY_FN, "publishes", queue), "tool-checked")
        self.assertEqual(self.confidence(CART_FN, "consumes", queue), "tool-checked")
        before = self.rows().to_dict()
        self.draw(uses=(sends, takes))
        self.assertEqual(self.rows().to_dict(), before)
        self.draw(uses=(replace(sends, owner="web"), takes))
        self.assertIsNone(self.rows().get("edge", (ANY_FN, "publishes", queue)))
        done = self.draw()
        self.assertIn(f"node:{queue}", done.deleted)
        self.assertTrue(self.check("C6").ok)


class TestRowsOfAnotherTool(MapCase):
    """A command of its own stores tables, what reads them, and its gaps; the map leaves them alone."""

    def test_they_survive_a_run_that_does_not_draw_them(self) -> None:
        self.draw()
        proof = next(e for e in self.rows().table("evidence") if e["row_key"] == f"node:{ANY_FN}")
        by_tool = {"origin": "extract", "confidence": "tool-checked", "summary": ""}
        attrs = {"kind": "table", "reason": "table-dynamic", "rel": "reads", "from": ANY_FN, "waits": 1, "tool": "t@1", "state": "open"}
        table = {"id": "table.api/d.s.carts", "type": "table", "label": "carts", "attrs_json": '{"database":"d","schema":"s"}'}
        gap = {"id": "gap.web/src/orders.ts::loadAny#table:00000000", "type": "gap", "label": "table", "attrs_json": json.dumps(attrs)}
        edge = {"src": ANY_FN, "rel": "reads", "dst": table["id"], "origin": "extract", "confidence": "tool-checked"}
        wanted = [("node", {**table, **by_tool}), ("node", {**gap, **by_tool}), ("edge", edge)]
        changes = [Change("upsert", t, r) for t, r in wanted]
        changes += [Change("upsert", "evidence", {**proof, "row_key": row_key_for_row(t, r)}) for t, r in wanted]
        rows, done = apply_gateway_changes(self.rows(), changes, PACK, faults_of, by_tool=True)
        self.assertTrue(done.ok, done.error)
        self.codec.write(self.dumps, rows)

        again = self.draw(gaps=())  # the map itself has no more use for loadAny
        self.assertEqual(again.lowered, ())
        after = self.rows()
        self.assertEqual(after.get("node", (ANY_FN,))["confidence"], "tool-checked")
        self.assertEqual((self.gap()["id"], self.confidence(ANY_FN, "reads", table["id"])), (gap["id"], "tool-checked"))


class TestHandWrites(MapCase):
    def setUp(self) -> None:
        super().setUp()
        self.draw()

    def test_a_model_relation_needs_an_existing_open_matching_gap(self) -> None:
        gap = self.gap()["id"]
        before = self.rows().to_dict()
        self.assert_refused(self.record(self.edge()), "--gap")
        self.assert_refused(self.record(self.edge(), gap="gap.web/none#http:00000000"), "does not exist")
        self.assert_refused(self.record(self.edge(), gap=CART_ID), "does not exist")
        self.assert_refused(self.record(self.edge(src=WEB_FN), gap=gap), "starts at")
        self.assert_refused(self.record(self.edge(WEB_FN, rel="calls"), gap=gap), "asks for 'requests'")
        self.assert_refused(self.record(self.edge(origin="extract"), gap=gap), "is for tools")
        self.assert_refused(self.record({**self.edge(), "confidence": "tool-checked"}, gap=gap), "only a tool")
        self.assert_refused(self.record(self.edge(ONE_ID, src=WEB_FN), gap=gap), "already written by a tool")
        self.assertEqual(self.rows().to_dict(), before)

    def test_filling_closes_the_gap_in_the_same_write(self) -> None:
        filled = self.fill()
        self.assertEqual((self.gap()["state"], self.gap()["filled_by"]), ("filled", filled))
        self.assertEqual(self.confidence(ANY_FN, "requests", CART_ID), "heuristic")
        self.assert_refused(self.record(self.edge(ONE_ID), gap=self.gap()["id"]), "is filled, not open")
        self.assertTrue(self.record(self.edge(), gap=self.gap()["id"]).ok)  # the same row again, e.g. more evidence
        self.assertTrue(self.check("C16").ok)

    def test_a_model_cannot_make_or_edit_the_tools_rows(self) -> None:
        gap = self.rows().get("node", (self.gap()["id"],))
        index = self.rows().get("node", ("idx.web/",))
        for row in ({**gap, "id": "gap.web/mine#http:1"}, {**gap, "origin": "agent"}, {**index, "confidence": "heuristic"}):
            self.assert_refused(self.record(row, "node"), "written by tools only")
        route = {**self.rows().get("node", (ONE_ID,)), "id": "route.api/GET /x", "origin": "agent", "confidence": "heuristic"}
        self.assert_refused(self.record(route, "node"), "--gap")
        self.assert_refused(self.record(route, "node", gap=self.gap()["id"]), "asks for 'requests'")

    def test_a_reason_for_people_is_not_open_to_a_model(self) -> None:
        self.draw(gaps=(replace(DYNAMIC, reason="no-route"),))
        self.assert_refused(self.record(self.edge(), gap=self.gap()["id"]), "not for a model")

    def test_a_person_needs_a_quoted_document(self) -> None:
        code = {"kind": "code", "source": "web", "locator_json": {"path": "src/orders.ts", "line": 5}, "anchor_json": {}}
        said = {
            "kind": "doc", "source": "notes",
            "locator_json": {"doc_id": "said.md", "section": "Said", "paragraph": 1}, "anchor_json": {},
        }
        owner = self.edge(origin="owner")
        self.assert_refused(self.record(owner, evidence=[code]), "registered document")
        done = self.record(owner, evidence=[said])
        self.assertTrue(done.ok, done.error)
        self.assertTrue(self.check("C16").ok)

    def test_documents_and_decisions_need_no_gap(self) -> None:
        rule = {
            "id": "rule.cart", "type": "policy_rule", "label": "cart rule", "summary": "", "attrs_json": '{"doc_id":"said.md"}',
            "origin": "agent", "confidence": "heuristic",
        }
        implements = self.edge("rule.cart", rel="implements")
        said = [{"kind": "doc", "source": "notes", "locator_json": {"doc_id": "said.md", "section": "Said", "paragraph": 1}, "anchor_json": {}}]
        for table, row in (
            ("node", rule), ("edge", implements), ("concept", {"key": "cart", "phrase": "cart", "confidence": "heuristic"})
        ):
            done = self.record(row, table, None if table == "concept" else said)
            self.assertTrue(done.ok, done.error)
        self.assert_refused(self.record(implements, gap=self.gap()["id"]), "--gap is only for")

    def test_a_binding_fills_the_gap_of_its_client_and_base(self) -> None:
        self.draw(gaps=(UNBOUND,))
        gap = self.gap()["id"]

        def binding(base: str = "API_URL", server: str = "api", node_id: str = "") -> dict:
            attrs = {"client": "web", "base": base, "server": server, "prefix": ""}
            return {
                "id": node_id or f"bind.web/{base}", "type": "binding", "label": base, "summary": "",
                "attrs_json": json.dumps(attrs), "origin": "agent", "confidence": "heuristic",
            }

        self.assert_refused(self.record(binding(), "node"), "--gap")
        self.assert_refused(self.record(binding("OTHER"), "node", gap=gap), "another client or base")
        self.assert_refused(self.record(binding(server="nowhere"), "node", gap=gap), "unregistered source")
        self.assert_refused(self.record(binding(node_id="bind.x"), "node", gap=gap), "must have the id")
        code = {"kind": "code", "source": "web", "locator_json": {"path": "src/orders.ts", "line": 5}, "anchor_json": {}}
        done = self.record(binding(), "node", [code], gap=gap)
        self.assertTrue(done.ok, done.error)
        self.draw(gaps=())  # the calls are joined now, so the gap is not reported again
        self.assertEqual((self.gap()["state"], self.gap()["filled_by"]), ("filled", "node:bind.web/API_URL"))
        self.assertTrue(self.check("C16").ok)

    def test_record_command(self) -> None:
        def run(*extra: str) -> tuple[int, str]:
            err = io.StringIO()
            with redirect_stderr(err), redirect_stdout(io.StringIO()):
                code = record_cli.main(["edge", "--kb", str(self.kb), "--json", json.dumps(self.edge()), *extra])
            return code, err.getvalue()

        code, text = run()
        self.assertEqual(code, 1)
        self.assertIn("--gap", text)
        self.assertEqual(run("--gap", self.gap()["id"]), (0, ""))
        self.assertEqual(self.gap()["state"], "filled")


class TestRerunAfterAFill(MapCase):
    def setUp(self) -> None:
        super().setUp()
        self.draw()
        self.filler = self.fill()

    def joined(self, route: str):
        return self.draw(links=(LINK, MapLink(LOAD_ANY, 5, 5, "api", "GET", route)), gaps=())

    def test_still_a_gap_stays_filled(self) -> None:
        self.draw()
        self.assertEqual((self.gap()["state"], self.gap()["filled_by"]), ("filled", self.filler))

    def test_the_tool_agrees_and_takes_over(self) -> None:
        self.joined("/carts")
        row = self.rows().get("edge", (ANY_FN, "requests", CART_ID))
        self.assertEqual((row["origin"], row["confidence"]), ("extract", "tool-checked"))
        self.assertEqual([n for n in self.rows().table("node") if n["type"] == "gap"], [])

    def test_the_tool_agrees_with_a_reviewed_row_and_leaves_it(self) -> None:
        self.approve(self.filler)
        self.joined("/carts")
        row = self.rows().get("edge", (ANY_FN, "requests", CART_ID))
        self.assertEqual((row["origin"], row["confidence"], self.gap()["state"]), ("agent", "confirmed", "filled"))

    def test_the_tool_disagrees(self) -> None:
        self.approve(self.filler)
        done = self.joined("/orders/{}")
        self.assertEqual(done.contradicted, (self.filler,))
        self.assertEqual(self.gap()["state"], "contradicted")
        self.assertEqual(self.confidence(ANY_FN, "requests", CART_ID), "heuristic")
        self.assertEqual(self.confidence(ANY_FN, "requests", ONE_ID), "tool-checked")

    def test_finding_nothing_is_not_a_contradiction(self) -> None:
        done = self.draw(gaps=())
        self.assertEqual(done.contradicted, ())
        self.assertEqual(self.gap()["state"], "void")
        self.assertEqual(self.confidence(ANY_FN, "requests", CART_ID), "heuristic")
        self.assertTrue(self.check("C16").ok)


class TestChecks(MapCase):
    def test_c15_red_without_an_index_green_with_one_yellow_when_behind(self) -> None:
        red = self.check("C15")
        self.assertFalse(red.ok)
        self.assertIn("web: not indexed", red.detail)
        self.draw()
        green = self.check("C15")
        self.assertEqual((green.ok, green.detail), (True, "2 (open gaps=1); web: url-dynamic=1"))
        commit(self.root / "web", {"src/more.ts": "export const x = 1;\n"})
        behind = self.check("C15")
        self.assertTrue(behind.ok)
        self.assertTrue(behind.format().startswith("WARN C15_sources_indexed web: indexed at"))
        self.assertFalse(self.check("C15", merge_gate=True).ok)
        self.assertNotIn("api:", behind.detail)
        self.draw()
        self.assertTrue(self.check("C15").ok)

    def test_c15_ignores_a_commit_that_changed_no_file(self) -> None:
        self.draw()
        git(self.root / "web", "commit", "--allow-empty", "-m", "nothing")
        self.assertTrue(self.check("C15").ok)

    def test_c15_red_when_the_tip_cannot_be_read(self) -> None:
        self.draw()
        row = {"name": "api", "kind": "code", "location": "../api", "main_branch": "no-such-branch", "settings_json": "{}"}
        self.assertTrue(self.record(row, "source").ok)
        red = self.check("C15")
        self.assertFalse(red.ok)
        self.assertIn("api: cannot read its latest commit", red.detail)

    def test_c16_red_for_a_relation_written_around_the_gateway(self) -> None:
        self.draw()
        rows = self.rows()
        rows.upsert("edge", self.edge())
        self.codec.write(self.dumps, rows)
        red = self.check("C16")
        self.assertFalse(red.ok)
        self.assertIn(f"edge:{ANY_FN}|requests|{CART_ID}: no gap was filled by it", red.detail)

    def test_status(self) -> None:
        self.draw(gaps=(DYNAMIC, UNBOUND))
        first = git(self.root / "web", "rev-parse", "HEAD")
        tip = commit(self.root / "web", {"src/more.ts": "export const x = 1;\n"})
        api, web = source_status(self.rows(), PACK, self.vcs, self.fs, str(self.kb))
        self.assertEqual((web.source, web.branch, web.tip, web.indexed, web.behind), ("web", "main", tip, first, True))
        self.assertEqual((web.analyzers, web.coverage, web.links), ({"tree": "1"}, {"requests": "full"}, 1))
        self.assertEqual(web.open_gaps, {"base-unbound": 1, "url-dynamic": 1})
        self.assertEqual((api.source, api.behind, api.links, api.open_gaps), ("api", False, 0, {}))

    def test_a_second_analyzer_joins_the_index_and_makes_the_other_stale_when_content_changed(self) -> None:
        self.assertTrue(self.write(indexed=("web",)).ok)

        def rules() -> tuple[str, str]:
            head = git(self.root / "web", "rev-parse", "HEAD")
            self.assertTrue(self.write_found(CodeMap((SourceIndex("web", head, {"rules": "2"}, {"calls": "none"}),))).ok)
            attrs = json.loads(self.rows().get("node", ("idx.web/",))["attrs_json"])
            return attrs["analyzers"], attrs["coverage"]

        self.assertEqual(rules(), ("rules@2 tree@1", "calls=none requests=full"))
        commit(self.root / "web", {"src/more.ts": "export const x = 1;\n"})
        self.assertEqual(rules(), ("rules@2", "calls=none requests=stale"))


class TestGradeAndSearch(MapCase):
    def test_tool_rows_are_neither_reviewed_nor_counted_as_confirmed(self) -> None:
        self.draw()
        while (item := next_review_item(self.rows())) is not None and item.table not in ("node", "edge"):
            add_review_verdict(self.codec, CLOCK, self.dumps, PACK, faults_of, row_key=item.row_key, expected_sha256=sha_of(self.dumps, item.row_key), verdict="pass", reason="ok")
        self.assertIsNone(item)
        c9 = self.check("C9")
        self.assertFalse(c9.ok)
        self.assertIn("no fact is confirmed now", c9.detail)

    def test_search_finds_routes_but_no_bookkeeping(self) -> None:
        self.draw(gaps=(DYNAMIC, UNBOUND))
        store = SqliteStore(str(self.kb / "kb.db"))
        self.assertTrue(build_kb(self.codec, store, CLOCK, self.dumps, PACK).ok)
        self.assertEqual([n["type"] for n in store.search_nodes(["carts"])], ["route"])
        for word in ("unbound", "dynamic", "web", "api"):
            self.assertEqual({n["type"] for n in store.search_nodes([word])} & {"gap", "source_index"}, set())

    def test_answers_show_the_grade(self) -> None:
        def answer(confidence: str) -> str:
            node = {"id": "route.api/GET /carts", "type": "route", "label": "GET /carts", "summary": "", "confidence": confidence}
            packet = build_answer_packet(
                question="q", kb="kb", bundle={"n": {"kind": "nodes", "items": [node]}}, adapter_by_kind={"code": "code"},
                ev_by_key={
                    "node:route.api/GET /carts": [
                        {
                            "seq": 1, "kind": "code", "source": "api",
                            "locator_json": '{"path":"Orders.java","line":4,"line_end":5}', "anchor_json": '{"commit":"abcdef1234"}',
                        }
                    ]
                },
            )
            self.packet = packet.to_dict()
            return render_answer_markdown(packet)

        text = answer("tool-checked")
        self.assertIn("`[tool-checked]` | `route.api/GET /carts`", text)
        self.assertNotIn("heuristic", text)
        self.assertNotIn("모든 근거 행이 `confirmed`", text)
        self.assertEqual(validate_ai_response_against_packet(text, self.packet), (True, []))
        answer("heuristic")
        self.assertFalse(validate_ai_response_against_packet(text, self.packet)[0])

    def test_pack_lint_knows_the_new_keys(self) -> None:
        self.assertEqual(lint_pack(PACK), [])
        broken = replace(
            PACK,
            rels={**PACK.rels, "calls": replace(PACK.rels["calls"], writer="robot")},
            gap_reasons={"no-route": "nobody"},
        )
        self.assertEqual(len(lint_pack(broken)), 2)


if __name__ == "__main__":
    unittest.main()
