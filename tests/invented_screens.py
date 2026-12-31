"""Rows of an invented shop: screens of a design, and the code that draws some of them."""

from __future__ import annotations

import json

from gungye_wiki.domain.model import TOOL_CHECKED, Rows
from gungye_wiki.domain.node_id import new_id
from gungye_wiki.domain.screen_facts import screen_facts


class Invented:
    """Rows as the readers of code and design write them."""

    def __init__(self) -> None:
        self.tables: dict[str, list[dict]] = {t: [] for t in ("node", "edge", "evidence", "chunk", "chunk_node", "review")}
        self.truth: dict[str, str] = {}  # screen -> the code that draws it

    def _node(self, node_id: str, kind: str, label: str, attrs: dict, source: str, at: dict) -> None:
        self.tables["node"].append({
            "id": node_id, "type": kind, "label": label, "summary": "", "attrs_json": json.dumps(attrs), "origin": "extract",
            "confidence": TOOL_CHECKED})
        self._proof(f"node:{node_id}", source, at)

    def _proof(self, key: str, source: str, at: dict) -> None:
        self.tables["evidence"].append({
            "row_key": key, "seq": 1, "kind": "code" if source == "web" else "design", "source": source, "locator_json": json.dumps(at),
            "anchor_json": "{}"})

    def screen(self, name: str, label: str, *texts: str, drawn_by: str = "") -> None:
        view = f"screen.{name}"
        self._node(view, "screen", label, {}, "designs", {"file": f"{name}.unit.md"})
        self.tables["chunk"].append({"chunk_id": f"chk.{name}", "source": "designs", "text": "\n".join(f"- {t}" for t in texts),
                                     "locator_json": "{}", "anchor_json": "{}", "parent_id": None})
        self.tables["chunk_node"].append({"chunk_id": f"chk.{name}", "node_id": view, "origin": "extract", "confidence": TOOL_CHECKED})
        if drawn_by:
            self.truth[view] = new_id("module", "web", drawn_by)

    def code(
        self, path: str, *titles: str, buttons: tuple[tuple[str, str], ...] = (), words: tuple[str, ...] = (), address: str = "",
        opens: tuple[tuple[str, str], ...] = (),
    ) -> None:
        """`buttons`: (word, API address) of a button that asks; `words`: what other buttons say; `address`: the one the app
        registers the component under; `opens`: (word, address of another screen) of a button that goes there."""
        self._node(new_id("module", "web", path), "module", path, {"path": path, **({"titles": json.dumps(titles)} if titles else {}), **({"buttons": json.dumps(words)} if words else {})},
                   "web", {"path": path, "line": 5, "line_end": 5})
        name = path.rpartition("/")[2].partition(".")[0]
        component = new_id("function", "web", path, name)
        self._node(component, "function", name, {"path": path, "symbol": name}, "web", {"path": path, "line": 2, "line_end": 40})
        if address:
            screen = new_id("route", "web", f"SCREEN {address}")
            self._node(screen, "route", address, {"method": "SCREEN", "path": address}, "web", {"path": "app.tsx", "line": 1, "line_end": 1})
            self.tables["edge"].append({"src": screen, "rel": "routes", "dst": component, "origin": "extract", "confidence": TOOL_CHECKED})
            self._proof(f"edge:{screen}|routes|{component}", "web", {"path": "app.tsx", "line": 3, "line_end": 3})
        asked = [(text, "POST", "api", to) for text, to in buttons] + [(text, "SCREEN", "web", to) for text, to in opens]
        for text, method, source, to in asked:
            route = new_id("route", source, f"{method} {to}")
            if f"node:{route}" not in {e["row_key"] for e in self.tables["evidence"]}:
                self._node(route, "route", to, {"method": method, "path": to}, "web", {"path": "server.js", "line": 1, "line_end": 1})
            self.tables["edge"].append({"src": component, "rel": "requests", "dst": route, "origin": "extract", "confidence": TOOL_CHECKED})
            self._proof(f"edge:{component}|requests|{route}", "web", {
                "path": path, "line": 9, "line_end": 9, "said": [{"path": path, "text": text}]})

    def rows(self) -> Rows:
        return Rows({name: [dict(r) for r in rows] for name, rows in self.tables.items()})

    def measure(self) -> tuple[list[str], list[str], list[str]]:
        """(rightly joined, wrongly joined, not joined), by the name of the screen."""
        found = screen_facts(self.rows(), [])
        right, wrong = [], []
        for view, code in found.joined.items():
            kind, _, rest = code.code.partition(".")
            file = f"mod.{rest.partition('::')[0]}"
            (right if self.truth.get(view) == file else wrong).append(view.removeprefix("screen."))
        return sorted(right), sorted(wrong), sorted(v.removeprefix("screen.") for v in found.open)
