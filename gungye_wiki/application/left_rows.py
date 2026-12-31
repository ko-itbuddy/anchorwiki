"""What Noir found in an earlier run and nobody looked for this time: its rows stay as they are.

The same holds for a source whose language server is missing. There all rows of the source stay; here only those of
Noir, because our readers did read the source. Such a row goes when Noir ran whole without finding it, or its file is gone.
"""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping
from typing import Any

from gungye_wiki.domain.definition_text import program_behind
from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.node_id import evidence_by_key
from gungye_wiki.domain.route_map import Route, split_path
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.writer_rules import GAP, attrs_of
from gungye_wiki.ports.route_map import NOIR_TITLE

Left = dict[str, tuple[str, dict[str, Any], list[dict[str, Any]]]]  # row key -> (table, row, evidence)
_EVIDENCE = ("kind", "source", "locator_json", "anchor_json")


def of_program(row: Mapping[str, Any]) -> bool:
    """A route that Noir read, or the gap of one."""
    return bool(program_behind(row)) or (row.get("type") == GAP and str(attrs_of(row).get("tool", "")).startswith(f"{NOIR_TITLE} "))


def rows_of_program(rows: Rows, files: Mapping[str, Collection[str]]) -> Left:
    """The rows by Noir that rest only on `files` (source -> paths): routes, their gaps and the relations to their handlers."""
    evidence = evidence_by_key(rows)

    def there(key: str) -> bool:
        cited = evidence.get(key, [])
        return bool(cited) and all(json.loads(e["locator_json"]).get("path") in files.get(str(e["source"]), ()) for e in cited)

    found = [("node", row) for row in rows.table("node") if of_program(row) and there(f"node:{row['id']}")]
    routes = {row["id"] for _, row in found if row["type"] != GAP}
    found += [("edge", row) for row in rows.table("edge")
              if row["rel"] == "routes" and row["src"] in routes and row["origin"] == "extract"
              and there(row_key_for_row("edge", row)) and there(f"node:{row['dst']}")]
    keyed = ((row_key_for_row(table, row), table, row) for table, row in found)
    return {key: (table, row, [{name: e[name] for name in _EVIDENCE} for e in evidence[key]]) for key, table, row in keyed}


def routes_before(left: Left) -> dict[str, list[Route]]:
    """source -> the routes among these rows, so that a request still finds them. A source with only gaps has an empty list."""
    found: dict[str, list[Route]] = {}
    for _, row, evidence in left.values():
        routes = found.setdefault(str(evidence[0]["source"]), [])
        if row.get("type") != "route":
            continue
        attrs, at = attrs_of(row), json.loads(evidence[0]["locator_json"])
        routes.append(Route(str(evidence[0]["source"]), at["path"], int(at["line"]), attrs["method"], split_path(attrs["path"]), "",
                            read_by=program_behind(row), left=True))
    return found
