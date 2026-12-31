"""Who names a field and what happens there without a value, asked of the real language server. Invented code."""

from __future__ import annotations

import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from typing import Any
from unittest import mock

import tests  # noqa: F401 - settings of its own
from gungye_wiki.adapters.lsp.pool import LocalServers, ServerSession, _ask_the_known
from gungye_wiki.ports.lsp import FieldUse, Place, ServerFailed
from tests.test_lsp import NEEDS_JAVA, NEEDS_TS, _ready

ORDER = "export interface Order { id: number; receiverName: string; weight: number }\n"
USES = """import { Order } from "./order";
export function label(o: Order) { return o.receiverName.toUpperCase(); }
export function shown(o: Order): string { return o.receiverName ?? "-"; }
export function pass(o: Order) { return { id: o.id, receiverName: o.receiverName }; }
export function renamed({ receiverName: who }: Order) { return { who }; }
export function spread(o: Order) { return { ...o, seen: true }; }
export function body(o: Order) { return JSON.stringify(o); }
export function scores(all: Order[]) { return all.filter(o => o.receiverName).map(o => o.weight * 2); }
export function guard(o: Order) { if (!o.receiverName) { throw new Error("no name"); } return o.receiverName.length; }
export function loose(o: any) { return o.receiverName.trim(); }
export function forced(o: Order) { return o.receiverName!.trim(); }
export function same(a: Order, b: Order) { return a.receiverName === b.receiverName; }
export function typed(o: Order): { to: string } { return { to: o.receiverName }; }
export function made(row: { name: string }): Order { return { id: 1, receiverName: row.name, weight: 2 }; }
export function glued(o: Order) { return `to ${o.receiverName}`; }
export function noisy(names: Map<string, string>): number { const none: string = null; return names.get("a").length; }
"""
EXPECTED = {
    "label": ["uses fails null-error"],
    "shown": ["uses replaced default"],
    "pass": ["uses passed-on handed-out"],
    "renamed": ["uses unconfirmed taken-apart"],
    "spread": ["open whole-object"],
    "body": ["open whole-object"],
    "scores": ["uses row-left-out test"],
    "guard": ["uses refused test", "uses refused behind-a-test"],
    "loose": ["open same-name"],
    "forced": ["open claimed-not-null", "uses unconfirmed claimed-not-null"],
    "same": ["uses unconfirmed not-decided", "uses unconfirmed looked-at-before"],
    "typed": ["uses passed-on type-error"],
    "made": ["sets unconfirmed sets-the-field"],
    "glued": ["uses unconfirmed not-decided"],
}


def by_function(use: FieldUse, file: str, code: str, name_of: Any) -> dict[str, list[str]]:
    lines, found = code.splitlines(), {}
    for spot in use.open:
        if spot.file == file:
            found.setdefault(name_of(lines, spot.row), []).append(f"open {spot.why}")
    for place in use.places:
        if place.file == file:
            found.setdefault(name_of(lines, place.row), []).append(f"{place.does} {place.if_empty} {place.because}")
    return found


def ts_name(lines: list[str], row: int) -> str:
    return lines[row].split("function ")[1].split("(")[0]


@NEEDS_TS
class TestTypeScript(unittest.TestCase):
    strict = "false"

    def test_each_function_gets_its_word_and_the_text_is_put_back(self) -> None:
        servers = LocalServers()
        self.addCleanup(servers.close)
        files = {"src/order.ts": ORDER, "src/uses.ts": USES, "tsconfig.json": '{"compilerOptions": {"strict": %s}}' % self.strict}
        server = servers.open("s", "typescript", files, routes=False, values=True)
        assert server is not None, servers.uses()
        on_disk = {n: (server.space.root / n).read_bytes() for n in ("src/order.ts", "src/uses.ts")}
        first = server.if_empty("src/order.ts", 0, ORDER.index("receiverName"))
        self.assertEqual(first.unread, ())
        self.assertEqual(by_function(first, "src/uses.ts", USES, ts_name), EXPECTED)  # `noisy` has only errors of the setting
        guard = [p for p in first.places if p.if_empty == "refused"]
        self.assertEqual({(p.seen_row, p.function) for p in guard}, {(8, (8, 8))})
        self.assertEqual(server.if_empty("src/order.ts", 0, ORDER.index("receiverName")), first)
        self.assertEqual({n: (server.space.root / n).read_bytes() for n in on_disk}, on_disk)


class TestStrictTypeScript(TestTypeScript):
    strict = "true"


PY_ORDER = "from dataclasses import dataclass\n\n\n@dataclass\nclass Order:\n    id: int\n    receiver_name: str\n    weight: int\n"
PY_USES = """from dataclasses import asdict
from typing import Any
from order import Order
def label(o: Order): return o.receiver_name.upper()
def shown(o: Order) -> str: return o.receiver_name or "-"
def passed(o: Order): return {"id": o.id, "receiver_name": o.receiver_name}
def whole(o: Order): return asdict(o)
def scores(every: list[Order]): return [o.weight * 2 for o in every if o.receiver_name]
def guard(o: Order):
    if not o.receiver_name:
        raise ValueError("no name")
    return len(o.receiver_name)
def loose(o: Any): return o.receiver_name.strip()
def by_key(row: dict[str, Any]): return row["receiver_name"].strip()
def typed(o: Order) -> str: return o.receiver_name
def made(name: str): return [Order(1, name, 2)]
def by_text(o: Order): return getattr(o, "receiver_name").strip()
"""
PY_EXPECTED = {
    "label": ["uses fails null-error"],
    "shown": ["uses replaced default"],
    "passed": ["uses passed-on handed-out"],
    "whole": ["open whole-object"],
    "scores": ["uses row-left-out test"],
    "guard": ["uses refused test", "uses refused behind-a-test"],
    "loose": ["open same-name"],
    "by_key": ["open same-name"],
    "typed": ["uses passed-on type-error"],
    "made": ["open built-by-position", "open whole-object"],
    "by_text": ["open whole-object", "open same-name"],
}
JAVA_ORDER = """package demo;
public class Order {
    private String receiverName;
    public String getReceiverName() { return receiverName; }
    public void setReceiverName(String receiverName) { this.receiverName = receiverName; }
}
"""
JAVA_USES = """package demo;
import java.util.*;
class Uses {
    String label(Order o) { return o.getReceiverName().toUpperCase(); }
    String shown(Order o) { return o.getReceiverName() == null ? "-" : o.getReceiverName(); }
    Object scores(List<Order> all) { return all.stream().filter(o -> o.getReceiverName() != null); }
    String guard(Order o) { if (o.getReceiverName() == null) { throw new RuntimeException(); } return o.getReceiverName().trim(); }
    void copy(Order from, Order to) { to.setReceiverName(from.getReceiverName()); }
    String local(Order o) { String n = o.getReceiverName(); if (n == null) { return "-"; } return n.trim(); }
    String part(Order o) { String n = o.getReceiverName(); return n.trim(); }
    Object whole(Order o) { Object x = o; return x; }
}
"""
JAVA_EXPECTED = {
    "label": ["uses fails null-error"],
    "shown": ["uses replaced test", "uses replaced behind-a-test"],
    "scores": ["uses row-left-out test"],
    "guard": ["uses refused test", "uses unconfirmed error-behind-a-test"],
    "copy": ["sets unconfirmed sets-the-field", "uses unconfirmed looked-at-before"],
    "local": ["uses replaced test"],
    "part": ["uses fails null-error"],
    "whole": ["open whole-object"],
}


def py_name(lines: list[str], row: int) -> str:
    return next(line for line in reversed(lines[:row + 1]) if line.startswith("def "))[4:].split("(")[0]


def java_name(lines: list[str], row: int) -> str:
    return lines[row].split("(")[0].split()[-1]


class OneServer(unittest.TestCase):
    def ask(self, language: str, files: dict[str, str], declared: str, name: str) -> FieldUse:
        servers = LocalServers()
        self.addCleanup(servers.close)
        server = servers.open("s", language, files, routes=False, values=True)
        assert server is not None, servers.uses()
        row, line = next((n, one) for n, one in enumerate(files[declared].splitlines()) if name in one)
        first = server.if_empty(declared, row, line.index(name))
        self.assertEqual(first.unread, ())
        self.assertEqual(server.if_empty(declared, row, line.index(name)), first)  # the text was put back
        return first


@unittest.skipUnless(_ready("python"), "Python language server or parsers missing")
class TestPython(OneServer):
    def test_each_function_gets_its_word(self) -> None:
        use = self.ask("python", {"order.py": PY_ORDER, "uses.py": PY_USES}, "order.py", "receiver_name")
        self.assertEqual(by_function(use, "uses.py", PY_USES, py_name), PY_EXPECTED)


@NEEDS_JAVA
class TestJava(OneServer):
    def test_each_method_gets_its_word(self) -> None:
        files = {"src/demo/Order.java": JAVA_ORDER, "src/demo/Uses.java": JAVA_USES}
        use = self.ask("java", files, "src/demo/Order.java", "receiverName")
        self.assertEqual(by_function(use, "src/demo/Uses.java", JAVA_USES, java_name), JAVA_EXPECTED)


class TestSilence(unittest.TestCase):
    """What the server did not answer is unread. No server is started."""

    def session(self, language: str = "typescript", values: bool = True) -> ServerSession:
        client, space = mock.Mock(), mock.Mock()
        space.files, space.uri = {"a.ts": ORDER}, lambda name: name
        space.to_server.return_value = {"line": 0, "character": 0}
        client.request.side_effect = ServerFailed("no answer in 1 s")
        return ServerSession(client, space, language, values=values)

    def test_it_waits_until_the_server_names_a_use_in_a_file_that_is_not_open(self) -> None:
        """Before that the Python server leaves out uses and does not say so."""
        session, use = self.session("python"), Place("gungye-wiki-canary/b.py", 1, 0, 6)
        unopened = replace(use, file="gungye-wiki-canary/c.py")
        answers = [[use], [use], [use, unopened]]
        with mock.patch.object(ServerSession, "definition", return_value=[Place("gungye-wiki-canary/gungye_wiki_canary_a.py", 0, 4, 10)]), \
                mock.patch.object(ServerSession, "references", side_effect=answers) as asked:
            session.client.watch.return_value = mock.MagicMock(**{"pause.return_value": 0})
            _ask_the_known(session)
        self.assertEqual(asked.call_count, 3)

    def test_a_server_that_failed_at_values_is_still_asked_for_the_rest(self) -> None:
        servers = LocalServers()
        self.addCleanup(servers.close)
        found = [mock.Mock(), {}]
        with mock.patch.multiple("gungye_wiki.adapters.lsp.pool", find=mock.DEFAULT, _ask_the_known=mock.DEFAULT) as tools, \
                mock.patch.object(servers, "_start", return_value=found) as begun, \
                mock.patch.object(servers, "_remember", return_value=False), mock.patch.object(servers, "_leave_out", return_value=False):
            tools["find"].return_value.version = "1"
            tools["_ask_the_known"].side_effect = [ServerFailed("it names nothing"), None]
            self.assertIsNone(servers.open("s", "python", {"a.py": "x = 1\n"}, values=True))
            self.assertIsNone(servers.open("s", "python", {"a.py": "x = 1\n"}, values=True))
            self.assertEqual(begun.call_count, 1)
            self.assertIsNotNone(servers.open("s", "python", {"a.py": "x = 1\n"}))

    def test_a_user_who_stops_the_wait_leaves_no_copy_of_the_source(self) -> None:
        servers, client = LocalServers(), mock.Mock()
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        with mock.patch.multiple("gungye_wiki.adapters.lsp.pool", find=mock.DEFAULT, _ask_the_known=mock.Mock(side_effect=KeyboardInterrupt)), \
                mock.patch.object(servers, "_start", return_value=[client, {}]), mock.patch.object(servers, "_remember", return_value=False), \
                mock.patch.object(tempfile, "tempdir", str(folder)), self.assertRaises(KeyboardInterrupt):
            servers.open("s", "python", {"a.py": "x = 1\n"}, values=True)
        self.assertEqual(list(folder.iterdir()), [])
        client.close.assert_called_once()

    def test_no_answer_is_unread_and_not_nothing_found(self) -> None:
        self.assertEqual(self.session().if_empty("a.ts", 0, 37), FieldUse(unread=("the server did not answer: no answer in 1 s",)))

    def test_a_server_opened_without_values_is_not_believed(self) -> None:
        for session in (self.session(values=False), self.session("php")):
            use = session.if_empty("a.ts", 0, 37)
            self.assertEqual((use.places, len(use.unread)), ((), 1))

    def test_an_unknown_field_is_unread(self) -> None:
        session = self.session()
        session.client.request = mock.Mock(return_value=[])
        self.assertEqual(session.if_empty("a.ts", 0, 37), FieldUse(unread=("the server does not know the field at this place",)))


if __name__ == "__main__":
    unittest.main()
