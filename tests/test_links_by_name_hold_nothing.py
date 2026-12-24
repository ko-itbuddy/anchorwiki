"""A link that the program made from a name never holds the row of a function that is gone or renamed.
A link that somebody gave, or that was reviewed, holds it."""

from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for folder in (ROOT, ROOT / "tests"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import tests  # noqa: E402,F401
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.application.code_rows import _stranded  # noqa: E402
from kagkit.domain.model import Rows  # noqa: E402
from kagkit.domain.rekey import move_path  # noqa: E402
from kagkit.domain.row_hash import compute_row_sha256, row_key_for_row  # noqa: E402
from scripts import words  # noqa: E402
from scripts._wiring import load_kb_context  # noqa: E402
from test_map_kb import KbCase, commit, run  # noqa: E402

HANDLERS = ("settleChargeback", "openChargeback", "auditChargeback", "noteParcel", "stayOne", "stayTwo", "stayTen", "stayOdd")


def _web(*names: str) -> dict[str, str]:
    """A server whose handlers have these names: the map draws each one with its route."""
    handlers = "".join(f'@app.get("/{name}")\ndef {name}():\n    return 1\n\n\n' for name in names)
    return {"main.py": "from fastapi import FastAPI\n\napp = FastAPI()\n\n\n" + handlers}


class LinksByNameHoldNothingTest(KbCase):
    def functions(self) -> set[str]:
        return {n["id"].partition("::")[2] for n in self.rows().table("node") if n["id"].startswith("fn.web/main.py::")}

    def linked(self) -> set[str]:
        return {l["node_id"].partition("::")[2] for l in self.rows().table("node_concept") if l["node_id"].startswith("fn.")}

    def routes(self) -> set[str]:
        return {n["id"].partition("/GET /")[2] for n in self.rows().table("node") if n["id"].startswith("route.web/")}

    def test_a_mapped_function_that_is_gone_or_renamed_goes_with_its_link_by_name(self) -> None:
        commit(self.root / "web", _web(*HANDLERS))
        self.map()
        answers = self.root / "answers.json"
        answers.write_text(json.dumps({"new": [
            {"key": "dispute", "words": ["이의", "dispute"], "from": ["chargeback"], "reason": ""}]}), encoding="utf-8")
        done = run(words.main, "--answers", str(answers), "--kb", str(self.kb))
        self.assertEqual(done[0], 0, done)
        self.assertEqual(self.linked(), {"settleChargeback", "openChargeback", "auditChargeback"})

        ctx = load_kb_context(str(self.kb), sources="skip")
        rows = ctx.codec.read(str(ctx.dump_dir))
        links = {l["node_id"].partition("::")[2]: l for l in rows.table("node_concept")}
        parcel = next(n["id"] for n in rows.table("node") if n["id"].endswith("::noteParcel"))
        rows.upsert("node_concept", {"node_id": parcel, "concept": "dispute", "evidence": "a person", "confidence": "heuristic"})
        reviewed = links["auditChargeback"]
        rows.upsert("review", {
            "row_key": row_key_for_row("node_concept", reviewed), "round": 1, "verdict": "unresolved", "reason": "not sure",
            "row_sha256": compute_row_sha256("node_concept", reviewed, []),
            "reviewer_checklist_version": "1", "reviewed_at": "2000-01-01",
        })
        self.assertFalse(ctx.codec.write(str(ctx.dump_dir), rows))

        # One function is deleted, one has a new name, and so are the two that somebody's word stands on.
        commit(self.root / "web", _web("openClaim", "stayOne", "stayTwo", "stayTen", "stayOdd"))
        self.map()
        self.assertEqual(
            self.functions(), {"openClaim", "stayOne", "stayTwo", "stayTen", "stayOdd", "auditChargeback", "noteParcel"})
        self.assertEqual(self.linked(), {"auditChargeback", "noteParcel"})
        self.assertEqual(self.routes(), {"openClaim", "stayOne", "stayTwo", "stayTen", "stayOdd"})
        named = {l["node_id"] for l in self.rows().table("node_concept")}
        self.assertLessEqual(named, {n["id"] for n in self.rows().table("node")})


PACK = TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))
OLD, NEW = "fn.app/app/old.py::settle", "fn.app/app/new.py::settle"


def _rows(*nodes: str, evidence: str = "name:settle", review: bool = False) -> Rows:
    """Functions as the extraction writes them, the first one linked to a keyword."""
    link = {"node_id": nodes[0], "concept": "dispute", "evidence": evidence, "confidence": "heuristic"}
    given = {
        "node": [{"id": n, "type": "function", "label": "settle", "summary": "", "attrs_json": "{}",
                  "origin": "extract", "confidence": "heuristic"} for n in nodes],
        "evidence": [{"row_key": f"node:{n}", "seq": 1, "kind": "code", "source": "app", "anchor_json": {},
                      "locator_json": {"path": n.partition("/")[2].partition("::")[0], "symbol": "settle", "line": 1}}
                     for n in nodes],
        "concept": [{"key": "dispute", "phrase": "dispute", "confidence": "heuristic"}],
        "node_concept": [link],
    }
    if review:
        given["review"] = [{
            "row_key": row_key_for_row("node_concept", link), "round": 1, "verdict": "unresolved", "reason": "",
            "row_sha256": compute_row_sha256("node_concept", link, []),
            "reviewer_checklist_version": "1", "reviewed_at": "2000-01-01",
        }]
    return Rows(given)


class GoneFileAndMovedFileTest(unittest.TestCase):
    def test_a_vanished_file_is_not_held_by_a_link_by_name(self) -> None:
        self.assertEqual(_stranded(_rows(OLD), PACK, {"app": set()}), [])
        self.assertEqual(_stranded(_rows(OLD, evidence="a person"), PACK, {"app": set()}), [OLD])
        self.assertEqual(_stranded(_rows(OLD, review=True), PACK, {"app": set()}), [OLD])

    def test_a_moved_file_leaves_a_link_by_name_behind_and_takes_the_others_along(self) -> None:
        def moved(**given) -> list[str]:
            after = move_path(_rows(OLD, NEW, **given), PACK, "app", "app/old.py", "app/new.py").rows
            self.assertEqual([n["id"] for n in after.table("node")], [NEW])
            return [link["node_id"] for link in after.table("node_concept")]

        self.assertEqual(moved(), [])
        self.assertEqual(moved(evidence="a person"), [NEW])
        self.assertEqual(moved(review=True), [NEW])


if __name__ == "__main__":
    unittest.main()
