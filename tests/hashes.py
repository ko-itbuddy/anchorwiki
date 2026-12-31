"""The hash that a reviewer has read with a row: for tests that review a row as it stands."""

from __future__ import annotations

from pathlib import Path

from tests.living_codec import WikiCodec
from gungye_wiki.domain.row_hash import compute_row_sha256, parse_row_key


def sha_of(dump_dir: str | Path, row_key: str, dump_format: str | None = None) -> str:
    """Empty for a row that is not there."""
    rows = WikiCodec(dump_format=dump_format).read(str(dump_dir))
    table, pk = parse_row_key(row_key)
    row = rows.get(table, pk)
    return "" if row is None else compute_row_sha256(table, row, [e for e in rows.table("evidence") if e["row_key"] == row_key])


def read_of(kb: str | Path, row_key: str) -> tuple[str, str]:
    """The option of `review.py add` that names what was read."""
    return "--sha256", sha_of(Path(kb) / "dumps", row_key)
