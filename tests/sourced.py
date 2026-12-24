"""Evidence for the rows that a test writes by hand: no row is written without a source."""

from __future__ import annotations

import json
from pathlib import Path

from kagkit.adapters.codec.sqldump import SqlDumpCodec


def of_gap(kb: object, gap_id: str) -> tuple[str, str]:
    """`--evidence` for a row that fills this gap: the line that the statement of the gap stands on."""
    rows = SqlDumpCodec("sqldump-4").read(f"{kb}/dumps")
    said = next(e for e in rows.table("evidence") if e["row_key"] == f"node:{gap_id}" and int(e["seq"]) == 1)
    return "--evidence", json.dumps({k: said[k] for k in ("kind", "source", "locator_json", "anchor_json")})


def a_line(kb: object) -> tuple[str, str]:
    """`--evidence` of one paragraph in a git folder beside the KB, registered as the source `said` on first use."""
    from scripts import add_source
    from tests.test_map_kb import commit, git, run

    folder = Path(f"{kb}-said")
    if not folder.exists():
        folder.mkdir()
        git(folder, "init", "-b", "main")
        commit(folder, {"said.md": "# Said\n\nWhat the test writes down.\n"})
        done = run(add_source.main, "said", str(folder), "--kind", "doc", "--move", "--kb", str(kb))  # a copied wiki names the folder of the first
        assert done[0] == 0, done
    return "--evidence", "said:said.md:Said"
