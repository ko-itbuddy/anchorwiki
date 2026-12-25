"""What refers to a hidden row is hidden with it: SQLite takes no row that refers to one that is not there."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import tests  # noqa: E402,F401
from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.adapters.store.sqlite_store import SqliteStore  # noqa: E402
from kagkit.application.view_uc import without_stale  # noqa: E402
from kagkit.domain.row_hash import format_row_key  # noqa: E402
from kagkit.domain.stored_tables import REFERENCES  # noqa: E402
from tests.living_codec import WikiCodec  # noqa: E402
from tests.test_sync_of_rows import SHOP  # noqa: E402


class HiddenRows(unittest.TestCase):
    def test_whatever_refers_to_a_hidden_item_or_passage(self) -> None:
        rows = WikiCodec().read(str(SHOP))
        node, passages = rows.table("node")[0]["id"], rows.table("chunk")
        rows.upsert("former_name", {"name": "fn.before", "node": node})
        rows.upsert("chunk", {**passages[1], "parent_id": passages[0]["chunk_id"]})
        pack = TomlPackLoader().load(ROOT / "packs" / "code-repo")
        for table, columns in REFERENCES.items():
            for column, (named, _) in columns.items():
                if named not in ("node", "chunk"):
                    continue
                name = next(r[column] for r in rows.table(table) if r[column])
                with self.subTest(table=table, column=column), tempfile.TemporaryDirectory() as folder:
                    stale = [format_row_key("node", (name,)) if named == "node" else name]
                    shown = without_stale(SimpleNamespace(rows=rows, stale=stale))
                    SqliteStore(Path(folder) / "shown.db").rebuild(shown, pack, "x")


if __name__ == "__main__":
    unittest.main()
