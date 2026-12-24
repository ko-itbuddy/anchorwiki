"""The words on a button, and where they belong: to the function that sends its request and to the
module of the screen that holds it. A screen is often asked for by what it says."""

from __future__ import annotations

import json

from kagkit.domain.derived import tokenize_text
from kagkit.domain.model import Rows
from kagkit.domain.node_id import new_id
from kagkit.domain.refuted import refuted_rows
from kagkit.domain.row_hash import row_key_for_row


def button_words(rows: Rows) -> list[tuple[str, str]]:
    """(word, node id) of what is said beside each request, from the first evidence of the relation."""
    first = {str(e["row_key"]): e for e in rows.table("evidence") if int(e["seq"]) == 1}
    there = {str(node["id"]) for node in rows.table("node")}
    refuted = refuted_rows(rows)
    found: set[tuple[str, str]] = set()
    for edge in rows.table("edge"):
        key = row_key_for_row("edge", edge)
        if edge["rel"] != "requests" or key in refuted or (proof := first.get(key)) is None:
            continue
        for said in json.loads(proof["locator_json"]).get("said", []):
            screen = new_id("module", str(proof["source"]), str(said["path"]))
            for word in tokenize_text(str(said["text"])):
                if len(word) >= 2:
                    found.update((word, node) for node in (str(edge["src"]), screen) if node in there)
    return sorted(found)
