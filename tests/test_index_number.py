"""What goes into the derived tables is tied to INDEX_VERSION: a wiki made before a change is only then made anew."""

from __future__ import annotations

import hashlib
import json
import unittest
from pathlib import Path

import tests  # noqa: F401
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.adapters.store.sync import _made
from gungye_wiki.domain.derived import INDEX_VERSION
from gungye_wiki.domain.model import TABLE_SPECS, Rows

# (INDEX_VERSION, the sum of what it makes of the rows below): change both, never the sum alone.
AS_IT_IS = (14, "f07c6ef971b97afb")


class IndexNumberTest(unittest.TestCase):
    def test_other_contents_have_another_number(self) -> None:
        rows = Rows.empty()
        rows.set_table("node", [
            {"id": f"{kind}.lamp-{n}", "type": kind, "label": f"Lamp Report {n}", "summary": "burned for 740ms",
             "attrs_json": json.dumps({"state": "open"}), "confidence": "heuristic", "origin": "agent"}
            for n, kind in enumerate(("document", "article", "obligation", "ext.item"))])
        rows.set_table("chunk", [dict.fromkeys(TABLE_SPECS["chunk"][0], "") | {"chunk_id": "c1", "source": "docs", "text": "# Lamps\n\nThe lamp burned for 740ms.",
             "locator_json": json.dumps({"doc_id": "lamps.md", "section": "Lamps", "para": 1}), "anchor_json": "{}"}])
        made = _made(rows, TomlPackLoader().load(str(Path(__file__).resolve().parents[1] / "packs" / "policy-docs")), ())
        plain = json.dumps([made.nodes, made.chunks, made.found_by, {k: sorted(map(repr, v)) for k, v in made.plain.items()}], sort_keys=True, default=repr)
        self.assertEqual((INDEX_VERSION, hashlib.sha256(plain.encode()).hexdigest()[:16]), AS_IT_IS)


if __name__ == "__main__":
    unittest.main()
