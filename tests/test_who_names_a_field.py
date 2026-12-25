"""Who names a field and what happens there without a value, asked of the real language server. Invented code."""

from __future__ import annotations

import unittest
from typing import Any
from unittest import mock

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.lsp.pool import LocalServers, ServerSession
from kagkit.ports.lsp import FieldUse, ServerFailed
from tests.test_lsp import NEEDS_TS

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


class TestSilence(unittest.TestCase):
    """What the server did not answer is unread. No server is started."""

    def session(self, language: str = "typescript", values: bool = True) -> ServerSession:
        client, space = mock.Mock(), mock.Mock()
        space.files, space.uri = {"a.ts": ORDER}, lambda name: name
        space.to_server.return_value = {"line": 0, "character": 0}
        client.request.side_effect = ServerFailed("no answer in 1 s")
        return ServerSession(client, space, language, values=values)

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
