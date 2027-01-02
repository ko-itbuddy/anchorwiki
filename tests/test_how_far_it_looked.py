"""What may break over the rows of a wiki, and that it is never said to be all when something was not read or left open."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from typing import Any

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.application.breaks_uc import breaks_of
from gungye_wiki.domain.index_type import INDEX
from gungye_wiki.domain.model import SourceUnreachableError
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.reach import (
    BEHIND, LIMIT_HIT, NEVER_READ, NO_READER, NOT_ASKED, OPEN_PLACE, READ_FAILED, UNRESOLVED, UNTIED, Reach,
)
from tests.test_look_before_a_change import PACK, Known, Store

READ = "requests=full routes=full calls=full tables=full"
METHODS = "requests=parse routes=parse calls=parse"
SHOP, WEB = "function.shop/a.py::", "function.web/a.ts::"
NODES = {"table.main/orders": "table", "column.main/orders.day": "column", f"{SHOP}save": "function", f"{SHOP}close": "function", "route.shop/POST close": "route",
         f"{WEB}client": "function", f"{WEB}Page": "function", "ticket.jira/shop-7": "ticket"}
LINKS = [("table.main/orders", "has", "column.main/orders.day"), (f"{SHOP}save", "updates", "table.main/orders"), (f"{SHOP}close", "calls", f"{SHOP}save"),
         ("route.shop/POST close", "routes", f"{SHOP}close"), (f"{WEB}client", "requests", "route.shop/POST close"), (f"{WEB}Page", "uses_component", f"{WEB}client"),
         ("ticket.jira/shop-7", "changes", "table.main/orders")]


class Wiki(Store):
    """With the index of each code source and with open gaps."""

    def __init__(self, read: dict[str, dict[str, str]], gaps: list[dict[str, Any]]) -> None:
        super().__init__(NODES, LINKS)
        for name, more in read.items():
            attrs = {"source": name, "commit": "c1", "tree": "t1", "analyzers": "", "coverage": READ, "methods": METHODS, **more}
            one = new_id(INDEX, name, "")
            self.nodes[one] = {"id": one, "type": "source_index", "label": name, "attrs_json": json.dumps(attrs)}
        for n, gap in enumerate(gaps):
            one = f"gap.{gap.pop('source', 'web')}/{n}"
            self.nodes[one] = {"id": one, "type": "gap", "label": "", "attrs_json": json.dumps({"state": "open", "waits": 1, "kind": "call", **gap})}

    confirmed: dict[str, bool] = {}  # a relation that review confirmed -> whether it cites something

    def neighbours(self, ids: Any, rel: Any = None, direction: str = "both", depth: int = 1) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        nodes, edges = super().neighbours(ids, rel, direction, depth)
        return nodes, [{**e, "confidence": "confirmed"} if "|".join((e["src"], e["rel"], e["dst"])) in self.confirmed else e for e in edges]

    def evidence(self, key: str) -> list[dict[str, Any]]:
        return super().evidence(key) if self.confirmed.get(key.removeprefix("edge:"), True) else []

    def matching(self, where: Any) -> set[str]:
        def holds(node: dict[str, Any]) -> bool:
            attrs = json.loads(node["attrs_json"])
            return node["type"] in where.types and all(attrs.get(c.field) in c.values for c in where.conditions)
        return {one for one, node in self.nodes.items() if holds(node)}


class Git:
    def __init__(self, tree: str = "t1", files: tuple[str, ...] = ("a.ts",), away: str = "", fault: BaseException = OSError("no such folder")) -> None:
        self.tree, self.files, self.away, self.fault = tree, files, away, fault

    def head(self, src: Any) -> str:
        if src.name == self.away:
            raise self.fault
        return "c2"

    def blob_sha(self, src: Any, sha: str, path: str) -> str:
        return self.tree

    def has_nested(self, src: Any, sha: str) -> bool:
        return False

    def cited_commit_state(self, src: object, sha: str) -> str:
        return ""

    def closed_folders(self, src: object) -> tuple[str, ...]:
        return ()

    def list_files(self, src: Any, sha: str) -> list[str]:
        return list(self.files)


def look(start: str = "table.main/orders", *, read: dict[str, dict[str, str]] | None = None, gaps: list[dict[str, Any]] | None = None, git: Git | None = None,
         stale: dict[str, Any] | None = None, refuted: tuple[str, ...] = (), links: tuple[str, ...] = (), by_person: tuple[str, ...] = (), confirmed: dict[str, bool] | None = None, names: tuple[str, ...] = ("shop", "web"), **more: int) -> Reach | None:
    store = Wiki({"shop": {}, "web": {}} if read is None else read, gaps or [])
    store.confirmed = confirmed or {}
    current = Wiki({}, [])
    current.edges = [e for e in LINKS if "edge:" + "|".join(e) not in (stale or {})]
    view = SimpleNamespace(full=store, current=current, stale=Known(stale or {}), refuted=Known(dict.fromkeys(refuted, True)), links=[SimpleNamespace(kb=kb) for kb in links],
                           by_person=Known(dict.fromkeys(by_person, True)), addresses=[])
    sources = [{"name": name, "kind": "code", "location": name, "main_branch": "main", "settings_json": "{}"} for name in names]
    fs = SimpleNamespace(resolve_path=lambda base, path: f"{base}/{path}", join_path=lambda *parts: "/".join(parts), exists=lambda path: False)
    return breaks_of(view, PACK, {"id": start, "type": NODES[start]}, sources, git or Git(), fs, "kb", **more)


class HowFar(unittest.TestCase):
    def reasons(self, **how: Any) -> dict[str, tuple[int, tuple[str, ...]]]:
        found = look(**how)
        assert found is not None
        self.assertEqual(found.looked_everywhere, not found.short)
        return {short.reason: (short.total, short.names) for short in found.short}

    def test_all_is_said_only_when_nothing_was_missed(self) -> None:
        found = look()
        assert found is not None
        self.assertEqual((found.short, found.sources, found.looked_everywhere), ((), 2, True))
        self.assertEqual([(end.id, end.steps) for end in found.ends], [("route.shop/POST close", 3), (f"{WEB}Page", 5)])
        self.assertEqual(found.places[f"node:{WEB}Page"], "shop:a.py:3-4")
        self.assertLessEqual({link.row for end in found.ends for link in end.chain}, found.places.keys())

    def test_without_a_code_source_nobody_looked(self) -> None:
        found = look(names=())
        assert found is not None
        self.assertFalse(found.looked_everywhere)

    def test_a_source_that_was_not_read(self) -> None:
        self.assertEqual(self.reasons(read={"shop": {}}), {NEVER_READ: (1, ("web",))})
        self.assertEqual(self.reasons(read={"shop": {}, "web": {"methods": "", "coverage": "ddl=full"}}), {NEVER_READ: (1, ("web",))})  # by ddl.py alone

    def test_who_uses_a_table_is_read_by_a_command_of_its_own(self) -> None:
        without = {"shop": {"coverage": "requests=full routes=full calls=full"}, "web": {}}
        self.assertEqual(self.reasons(read=without), {NEVER_READ: (1, ("shop",))})
        self.assertEqual(self.reasons(read=without, start=f"{SHOP}save"), {})

    def test_a_source_that_failed_or_is_behind(self) -> None:
        for fault in (OSError("no such folder"), SourceUnreachableError("web")):
            self.assertEqual(self.reasons(git=Git(away="web", fault=fault)), {READ_FAILED: (1, ("web",))})
        self.assertEqual(self.reasons(git=Git(tree="t2")), {BEHIND: (2, ("shop", "web"))})
        self.assertEqual(self.reasons(read={"shop": {"coverage": READ.replace("calls=full", "calls=stale")}, "web": {}}), {BEHIND: (1, ("shop",))})

    def test_files_without_a_reader(self) -> None:
        self.assertEqual(self.reasons(git=Git(files=("a.ts", "job.rb"))), {NO_READER: (2, ("shop:job.rb", "web:job.rb"))})

    def test_other_wikis(self) -> None:
        self.assertEqual(self.reasons(links=("payments", "payments")), {NOT_ASKED: (1, ("payments",))})

    def test_an_open_place_that_may_mean_one_of_the_things(self) -> None:
        place = ("shop:a.py:3",)
        for gap in ({"rel": "reads or writes", "reason": "table-dynamic", "from": f"{WEB}other"},
                    {"rel": "calls", "reason": "call-ambiguous", "candidates": json.dumps([f"{SHOP}close"]), "from": f"{SHOP}x"},
                    {"rel": "requests", "reason": "url-dynamic", "from": f"{WEB}other"},
                    {"rel": "requests", "reason": "route-ambiguous", "candidates": '["shop:a.py:3"]', "from": f"{WEB}other"},
                    {"rel": "routes", "reason": "handler-unresolved", "from": "route.shop/GET other"},
                    {"rel": "route", "reason": "path-not-literal"}):
            with self.subTest(gap["reason"]):
                self.assertEqual(self.reasons(gaps=[dict(gap)]), {OPEN_PLACE: (1, place)})

    def test_an_open_place_that_means_something_else_is_not_told(self) -> None:
        for gap in ({"rel": "calls", "reason": "call-ambiguous", "candidates": json.dumps([f"{SHOP}other"]), "from": f"{SHOP}x"},
                    {"rel": "publishes", "reason": "queue-dynamic", "from": f"{SHOP}other"},
                    {"rel": "requests", "reason": "no-route", "from": f"{WEB}other"},
                    {"rel": "requests", "reason": "url-dynamic", "from": f"{WEB}Page"},  # it is reached already
                    {"rel": "reads", "reason": "table-dynamic", "from": f"{WEB}other", "state": "filled"}):
            with self.subTest(gap):
                self.assertEqual(self.reasons(gaps=[dict(gap)]), {})
        self.assertEqual(self.reasons(gaps=[{"rel": "reads", "reason": "table-dynamic", "from": f"{WEB}other"}], start=f"{SHOP}save"), {})

    def test_a_queue_whose_name_is_made_while_it_runs(self) -> None:
        self.assertEqual(self.reasons(gaps=[{"rel": "publishes", "reason": "queue-dynamic", "from": f"{SHOP}close"}]).keys(), {OPEN_PLACE})

    def test_a_connection_that_nobody_tied(self) -> None:
        for base, start, told in (("db:main", "table.main/orders", True), ("db:main", f"{SHOP}save", False), ("API_URL", "table.main/orders", True)):
            with self.subTest(base=base, start=start):
                gap = {"rel": "binding", "reason": "base-unbound", "base": base}
                self.assertEqual(self.reasons(gaps=[gap], start=start).keys(), {UNTIED} if told else set())
        other = {"rel": "binding", "reason": "base-unbound", "base": "db:main", "candidates": '["schema.logs"]'}
        self.assertEqual(self.reasons(gaps=[other]), {})

    def test_calls_that_no_tool_could_resolve(self) -> None:
        self.assertEqual(self.reasons(gaps=[{"source": "shop", "rel": "calls", "reason": "call-unresolved", "waits": 7, "from": "module.shop/a.py"}]), {UNRESOLVED: (7, ("shop",))})
        self.assertEqual(self.reasons(gaps=[{"source": "blog", "rel": "calls", "reason": "call-unresolved", "waits": 7}]), {})  # nothing of it is reached

    def test_the_limit(self) -> None:
        self.assertEqual(self.reasons(limit=2), {LIMIT_HIT: (2, ())})

    def test_what_has_no_relation_that_breaks_is_not_walked(self) -> None:
        self.assertIsNone(look("ticket.jira/shop-7"))

    def test_a_column_starts_at_its_table_too(self) -> None:
        found = look("column.main/orders.day")
        assert found is not None
        self.assertEqual((found.starts, found.farthest), (("column.main/orders.day", "table.main/orders"), 5))

    def test_who_confirmed_a_chain_and_whether_it_cites_something(self) -> None:
        start, rows = f"{WEB}client", (f"{WEB}Page|uses_component|{WEB}client",)
        for cites, person, told in ((True, False, ("confirmed", "model")), (True, True, ("confirmed", "person")), (False, True, ("confirmed", "person")),
                                    (False, False, ("heuristic", ""))):
            with self.subTest(cites=cites, person=person):
                found = look(start, confirmed=dict.fromkeys(rows, cites), by_person=tuple(f"edge:{row}" for row in rows if person))
                assert found is not None
                self.assertEqual([(end.grade, end.by) for end in found.ends], [told])

    def test_a_refuted_link_stops_the_walk_and_a_changed_one_is_marked(self) -> None:
        close = f"edge:{SHOP}close|calls|{SHOP}save"
        found = look(refuted=(close,))
        assert found is not None
        self.assertEqual([end.id for end in found.ends], [f"{SHOP}save"])
        found = look(refuted=(f"node:{SHOP}close",))
        assert found is not None
        self.assertEqual([end.id for end in found.ends], [f"{SHOP}save"])
        found = look(stale={close: [{"status": "changed"}]})
        assert found is not None
        self.assertEqual([link.why for link in found.ends[0].chain], ["", "changed", ""])


if __name__ == "__main__":
    unittest.main()
