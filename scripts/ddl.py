"""CLI: uv run --with sqlglot==30.41.0 scripts/ddl.py --source <name>=<dir>[,group=<g>][,schema=<s>] [--json]

Previews the databases, schemas, tables, columns and foreign keys found in MySQL definition
files (`.sql`), and lists every statement that could not be read. Reads files only: it opens no
database connection and writes nothing into any knowledge base.

  group   database server the files belong to; sources with the same group share tables
          (default: the source name)
  schema  schema of the statements that name none and follow no USE

Exit codes: 0 = printed (gaps included), 1 = the parser is missing or has another version,
2 = bad arguments.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.ddl.files import load_sql_files  # noqa: E402
from kagkit.application.db_schema_uc import DbSchema, DdlSource, read_db_schema  # noqa: E402
from kagkit.domain.db_schema import Gap, database_id, schema_id  # noqa: E402

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")


def as_data(found: DbSchema) -> dict[str, object]:
    catalog = found.catalog
    schemas = catalog.all_schemas()
    return {
        "reader": found.reader,
        "databases": [{"id": database_id(g), "group": g} for g in sorted({g for g, _ in schemas})],
        "schemas": [
            {"id": schema_id(g, s), "group": g, "name": s, "place": asdict(schemas[g, s])}
            for g, s in sorted(schemas)
        ],
        "tables": [
            {"id": t.id, **asdict(t), "columns": [{"id": t.column_id(c.name), **asdict(c)} for c in t.columns]}
            for _, t in sorted(catalog.tables.items())
        ],
        "references": [asdict(r) for r in found.references],
        "gaps": [asdict(g) for g in found.gaps],
        "coverage": {
            "files": found.files_read,
            "undo_files": found.undo_files,
            "create_tables_in_text": found.create_tables_in_text,
            "create_tables_read": found.create_tables_read,
            "skipped_statements": catalog.skipped,
        },
    }


def _gap_line(gap: Gap) -> str:
    place = f"{gap.place.source}:{gap.place.file}:{gap.place.line}"
    return f"  [{gap.reason}] {place}" + "".join(f" {p}" for p in (gap.kind, gap.detail) if p)


def as_text(found: DbSchema) -> str:
    tables = found.catalog.tables
    lines = [f"tables ({len(tables)})"]
    for _, table in sorted(tables.items()):
        mark = " INCOMPLETE" if table.incomplete else ""
        place = f"{table.place.source}:{table.place.file}:{table.place.line}"
        lines.append(f"  {table.id} columns={len(table.columns)} keys={len(table.keys)} {place}{mark}")
    lines.append(f"references ({len(found.references)})")
    lines += [f"  {r.src} -> {r.dst}" for r in found.references]
    lines.append(f"gaps ({len(found.gaps)})")
    lines += [_gap_line(g) for g in found.gaps]
    skipped = ", ".join(f"{k} {v}" for k, v in sorted(Counter(found.catalog.skipped).items())) or "none"
    lines += [
        "coverage",
        f"  files {found.files_read}, undo files left out {len(found.undo_files)}",
        f"  CREATE TABLE read {found.create_tables_read}, in the text {found.create_tables_in_text}",
        f"  statements that define no table: {skipped}",
    ]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Preview the tables in MySQL definition files.")
    parser.add_argument("--source", action="append", required=True, metavar="NAME=DIR[,group=G][,schema=S]")
    parser.add_argument("--json", action="store_true", help="print JSON")
    args = parser.parse_args(argv)

    wanted: list[tuple[str, str, dict[str, str]]] = []
    for item in args.source:
        head, *settings = item.split(",")
        name, _, folder = head.partition("=")
        pairs = dict(s.partition("=")[::2] for s in settings)
        if not name or not folder or not Path(folder).is_dir():
            parser.error(f"--source needs NAME=DIR with an existing directory: {item}")
        if set(pairs) - {"group", "schema"} or not all(pairs.values()):
            parser.error(f"--source takes only group=<name> and schema=<name>: {item}")
        if any(name == n for n, _, _ in wanted):
            parser.error(f"duplicate source name: {name}")
        wanted.append((name, folder, pairs))
    try:
        from kagkit.adapters.ddl.mysql_sqlglot import MySqlDdlReader

        reader = MySqlDdlReader()
    except (ImportError, RuntimeError) as error:
        print(f"error: {error}. Run: uv run --with sqlglot==30.41.0 scripts/ddl.py ...", file=sys.stderr)
        return 1
    sources, unread = [], []
    for name, folder, pairs in wanted:
        files, gaps = load_sql_files(name, folder)
        unread += gaps
        sources.append(DdlSource(name, files, pairs.get("group", ""), pairs.get("schema", "")))
    found = read_db_schema(sources, reader)
    found.gaps = unread + found.gaps
    print(json.dumps(as_data(found), ensure_ascii=False, indent=2) if args.json else as_text(found))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
