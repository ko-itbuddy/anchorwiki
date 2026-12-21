"""Pure-Python canonical JSONL dump codec (`dumps/<table>.jsonl`)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from kagkit.domain.model import (
    TABLE_ORDER,
    TABLE_SPECS,
    Rows,
    normalize_row,
    row_pk_tuple,
)


class JsonlCodec:
    name = "jsonl"

    def read(self, dump_dir: str) -> Rows:
        base = Path(dump_dir)
        tables: dict[str, list[dict[str, Any]]] = {}
        if not base.is_dir():
            return Rows.empty()
        for table in TABLE_ORDER:
            path = base / f"{table}.jsonl"
            if not path.is_file():
                tables[table] = []
                continue
            items: list[dict[str, Any]] = []
            text = path.read_text(encoding="utf-8")
            for lineno, line in enumerate(text.splitlines(), start=1):
                if not line:
                    raise ValueError(f"{path.name}:{lineno}: blank line not allowed in jsonl dump")
                obj = json.loads(line)
                if not isinstance(obj, dict):
                    raise ValueError(f"{path.name}:{lineno}: row must be a JSON object")
                items.append(obj)
            tables[table] = items
        return Rows(tables)

    def write(self, dump_dir: str, rows: Rows) -> None:
        base = Path(dump_dir)
        base.mkdir(parents=True, exist_ok=True)
        for table in TABLE_ORDER:
            items = sorted(rows.table(table), key=lambda r: row_pk_tuple(table, r))
            lines = [
                json.dumps(normalize_row(table, r), ensure_ascii=False, sort_keys=True, separators=(",", ":"))
                for r in items
            ]
            content = ("\n".join(lines) + "\n") if lines else ""
            (base / f"{table}.jsonl").write_text(content, encoding="utf-8", newline="\n")

    def check_format(self, dump_dir: str) -> list[str]:
        base = Path(dump_dir)
        if not base.is_dir():
            return ["empty input"]
        jsonl_files = sorted(base.glob("*.jsonl"))
        if not jsonl_files:
            return ["empty input"]
        errors: list[str] = []
        total_rows = 0
        for path in jsonl_files:
            table = path.stem
            if table not in TABLE_SPECS:
                errors.append(f"unknown dump table file: {path.name}")
                continue
            text = path.read_text(encoding="utf-8")
            if text and not text.endswith("\n"):
                errors.append(f"{path.name}: missing trailing newline")
            lines = text.split("\n")[:-1] if text.endswith("\n") else (text.split("\n") if text else [])
            prev_pk: tuple[Any, ...] | None = None
            for lineno, line in enumerate(lines, start=1):
                if not line:
                    errors.append(f"{path.name}:{lineno}: blank line not allowed")
                    continue
                try:
                    obj = json.loads(line)
                    if not isinstance(obj, dict):
                        raise ValueError("row must be a JSON object")
                    norm = normalize_row(table, obj)
                except ValueError as exc:
                    errors.append(f"{path.name}:{lineno}: {exc}")
                    continue
                pk = row_pk_tuple(table, norm)
                if prev_pk is not None and pk <= prev_pk:
                    errors.append(
                        f"{path.name}:{lineno}: rows not strictly sorted by PK ({pk!r} <= {prev_pk!r})"
                    )
                prev_pk = pk
                total_rows += 1
        if total_rows == 0:
            return ["empty input"]
        return errors

    def fingerprint(self, dump_dir: str) -> str:
        base = Path(dump_dir)
        h = hashlib.sha256()
        h.update(b"jsonl\n")
        for table in TABLE_ORDER:
            p = base / f"{table}.jsonl"
            h.update(table.encode("utf-8"))
            h.update(b"\0")
            if p.is_file():
                h.update(p.read_bytes())
            h.update(b"\0")
        return h.hexdigest()
