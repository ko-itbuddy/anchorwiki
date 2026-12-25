"""CLI: uv run python tests/draw_tables.py [--check]

Draws the pictures of the tables in docs/reference.md and the small one in the READMEs, as Mermaid, which GitHub shows.
Tables, columns, types and keys come from the program itself; only the words for a person stand here. A new column
without words stops this, and `test_draw_tables` fails until the pages are written anew. For the maintainers of
AnchorWiki, so it lies beside verify.py. `--check` writes nothing. Exit codes: 0 all is current, 1 a page differs.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from collections.abc import Collection, Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from kagkit.adapters.pack_toml import TomlPackLoader  # noqa: E402
from kagkit.domain.stored_tables import REFERENCES  # noqa: E402
from kagkit.domain.model import INT_COLUMNS, OPTIONAL_COLUMNS, REVIEWABLE_TABLES, SIDE_SPECS, TABLE_SPECS  # noqa: E402
from kagkit.domain.row_time import TIMED_TABLES  # noqa: E402
from tests.made_tables import statements  # noqa: E402

SPECS = {table: ((*columns, *OPTIONAL_COLUMNS.get(table, ())), key) for table, (columns, key) in {**TABLE_SPECS, **SIDE_SPECS}.items()}
ANY_ROW = "any_row"  # no table: what a `row_key` points at

# Table -> column -> what it holds, for a person. The same column means the same thing nearly everywhere.
_SURE = "얼마나 확인됐나"
_WHO = "누가 적었나: 도구, AI, 사람"
_NOTED = "출처를 짧게 적은 글, 비어 있기도 함"
_ROW = "어느 행인지"
WORDS: dict[str, dict[str, str]] = {
    "source": {
        "name": "소스 이름", "kind": "종류: 코드, 문서 등", "location": "폴더나 주소", "main_branch": "읽을 브랜치",
        "settings_json": "그 밖의 설정"},
    "chunk": {
        "chunk_id": "조각마다 하나뿐인 번호", "source": "어느 소스에서", "locator_json": "파일과 줄, 또는 문단", "anchor_json": "커밋이나 버전, 원문 해시",
        "parent_id": "더 큰 조각", "text": "원문 그대로"},
    "node": {
        "id": "항목마다 하나뿐인 이름", "type": "종류: 함수, 규칙 등", "label": "사람이 읽는 이름", "summary": "한 줄 설명", "attrs_json": "종류마다 다른 값",
        "origin": _WHO, "confidence": _SURE},
    "former_name": {"name": "이름이 바뀌기 전의 이름", "node": "지금은 어느 항목인가"},
    "edge": {
        "src": "어느 항목에서", "rel": "무슨 관계로", "dst": "어느 항목으로", "origin": _WHO, "confidence": _SURE, "attrs_json": "까닭, 상태처럼 관계가 말하는 값. 없으면 빈칸"},
    "evidence": {
        "row_key": _ROW, "seq": "그 행의 몇 번째 근거", "kind": "근거의 종류", "source": "어느 소스에서",
        "locator_json": "파일과 줄, 또는 문단", "anchor_json": "커밋이나 버전, 원문 해시"},
    "chunk_node": {"chunk_id": "글 조각", "node_id": "그 조각이 말하는 항목", "origin": _WHO, "confidence": _SURE},
    "concept": {"key": "낱말 묶음의 이름", "phrase": "대표하는 말", "confidence": _SURE},
    "concept_rel": {
        "src": "어느 묶음이", "rel": "같은 말, 한 종류, 일부, 원인", "dst": "어느 묶음과", "evidence": _NOTED, "confidence": _SURE},
    "term": {
        "term": "사람들이 쓰는 말", "concept": "어느 묶음의 말인가", "origin": _WHO, "evidence": _NOTED, "confidence": _SURE},
    "node_concept": {"node_id": "항목", "concept": "그 항목을 찾는 낱말 묶음", "evidence": _NOTED, "confidence": _SURE},
    "review": {
        "row_key": _ROW, "round": "몇 번째 검토", "verdict": "통과, 반박, 보류", "row_sha256": "검토할 때의 내용 해시", "reason": "그렇게 본 까닭",
        "reviewer_checklist_version": "쓴 점검표, 사람이면 person", "reviewed_at": "검토한 때"},
    "schema_migration": {
        "version": "변경 번호", "pack": "어느 팩의 변경인가", "applied_at": "적용한 때", "sha256": "변경 파일의 해시"},
    "row_time": {
        "row_key": _ROW, "created_at": "처음 적은 때", "updated_at": "마지막으로 바뀐 때", "said": "그때 내용의 해시"},
    "note": {
        "kind": "stale 하나뿐", "subject": "근거로 쓴 원문: 소스와 해시", "reason": "원본이 바뀌었다는 말", "noticed_at": "처음 알아챈 때"},
    "deleted_row": {
        "row_key": _ROW, "n": "몇 번째인가: 홀수는 지움, 짝수는 되살림", "deleted_at": "지운 때", "restored_at": "되살린 때", "moved_at": "합치기나 도구로 다시 빠진 때",
        "reason": "지운 까닭", "purged_at": "내용까지 없앤 때", "created_at": "지우기 전의 만든 때", "updated_at": "지우기 전의 바뀐 때",
        "moves": "이미 반영한 이름 변경과 완전 삭제", "content": "되살릴 내용"},
}

# Each table stands with its columns in one picture; one that is only pointed at from there has its key alone.
# "LR" keeps a picture narrow when one table has many around it, "TB" when they stand in a row.
THEMES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("사실과 근거", "LR", ("node", "edge", "evidence")),
    ("원본과 글 조각", "TB", ("source", "chunk", "chunk_node")),
    ("찾는 말", "LR", ("concept", "concept_rel", "term", "node_concept")),
    ("검토와 시간", "LR", ("review", "row_time", "deleted_row", "former_name")),
    ("그 밖의 기록", "LR", ("note", "schema_migration")),
)
# What a row_key may name; `deleted_row` keeps the key of a row that is not there any more.
POINTS_AT: dict[str, tuple[Collection[str], str]] = {
    "evidence": (REVIEWABLE_TABLES, "근거를 댄다"),
    "review": (REVIEWABLE_TABLES, "확인한다"),
    "row_time": (TIMED_TABLES, "때를 적는다"),
    "deleted_row": (("node", "edge"), "지운 것을 적는다"),
}

SMALL: dict[str, tuple[str, ...]] = {
    "source": ("name", "location"), "chunk": ("source", "text"), "node": ("id", "label", "summary", "confidence"), "edge": ("src", "rel", "dst"),
    "evidence": ("row_key", "source", "locator_json", "anchor_json"), "review": ("row_key", "verdict", "reviewed_at"), "row_time": ("row_key", "created_at", "updated_at"),
}
SMALL_WORDS = {
    "ko": {
        "source.name": "소스 이름", "source.location": "폴더나 주소", "chunk.source": "어느 소스에서", "chunk.text": "원문 조각",
        "node.id": "하나뿐인 이름", "node.label": "사람이 읽는 이름", "node.summary": "한 줄 설명", "node.confidence": "확인됐는지", "edge.src": "어느 사실에서", "edge.rel": "무슨 관계로",
        "edge.dst": "어느 사실로", "evidence.row_key": "무엇의 근거인지", "evidence.source": "어느 소스에서", "evidence.locator_json": "파일과 줄",
        "evidence.anchor_json": "커밋이나 버전, 원문 해시", "review.row_key": "무엇을 봤는지", "review.verdict": "통과, 반박, 보류", "review.reviewed_at": "검토한 때",
        "row_time.row_key": "무엇의 때인지", "row_time.created_at": "처음 적은 때", "row_time.updated_at": "바뀐 때",
        "lines": "글을 나눈다|근거가 나온 곳|잇는다|근거|검토|때"},
    "en": {
        "source.name": "name of the source", "source.location": "folder or address", "chunk.source": "from which source", "chunk.text": "piece of the original",
        "node.id": "unique name", "node.label": "name for people", "node.summary": "one line about it", "node.confidence": "is it confirmed", "edge.src": "from this fact", "edge.rel": "how they relate",
        "edge.dst": "to that fact", "evidence.row_key": "what it backs up", "evidence.source": "from which source", "evidence.locator_json": "file and line",
        "evidence.anchor_json": "commit or version, text hash", "review.row_key": "what was checked", "review.verdict": "pass, refuted or open", "review.reviewed_at": "when it was checked",
        "row_time.row_key": "whose times these are", "row_time.created_at": "first written", "row_time.updated_at": "last changed",
        "lines": "is cut into|is where it stands|connects|backs it up|checks it|says when"},
}

FULL_PAGE = "docs/reference.md"
SMALL_PAGES = {"README.md": "ko", "docs/i18n/README.en.md": "en"}
BEGIN, END = "<!-- tables: written by tests/draw_tables.py -->", "<!-- /tables -->"


def _read_schema() -> dict[str, tuple[dict[str, str], dict[str, str], set[str]]]:
    """Table -> (column -> type, column -> the stored table it is a foreign key to, columns that may be empty), as SQLite reads our own text."""
    db = sqlite3.connect(":memory:")
    try:
        for statement in statements(TomlPackLoader().load(str(ROOT / "packs" / "code-repo"))):
            db.execute(statement)
        found = {}
        for table, (columns, _) in SPECS.items():
            types = {str(row[1]): str(row[2]).lower() for row in db.execute(f'PRAGMA table_info("{table}")') if row[1] != "uid"}
            named = {held: column for column, (_, held) in REFERENCES.get(table, {}).items()}  # what is stored as a number, by its name
            stored = f"{table}_row" if named else table
            info = [(named.get(row[1], row[1]), row[3], row[5]) for row in db.execute(f'PRAGMA table_info("{stored}")')]
            if table in SIDE_SPECS:  # these stand in the text files only
                types = {column: "integer" if column in INT_COLUMNS else "text" for column in columns}
            if tuple(types) != columns:
                raise ValueError(f"{table} has other columns in the database than in model.py")
            keys = {named.get(row[3], row[3]): row[2].removesuffix("_row") for row in db.execute(f'PRAGMA foreign_key_list("{stored}")')}
            found[table] = (types, {c: t for c, t in keys.items() if t in SPECS}, {name for name, filled, key in info if not filled and not key and name in columns})
        return found
    finally:
        db.close()


SCHEMA = _read_schema()


def _box(table: str, columns: Collection[str], words: Mapping[str, str]) -> list[str]:
    types, foreign, _ = SCHEMA[table]
    lines = [f"  {table} {{"]
    for column in columns:
        marks = [mark for mark, there in (("PK", column in SPECS[table][1]), ("FK", column in foreign)) if there]
        lines.append(f'    {types[column]} {column}{" " + ", ".join(marks) if marks else ""} "{words[column]}"')
    return [*lines, "  }"]


def _picture(lines: list[str], direction: str = "LR") -> str:
    return "\n".join(["```mermaid", "erDiagram", f"  direction {direction}", *lines, "```"])


def _missing_words() -> list[str]:
    shown = [table for _, _, tables in THEMES for table in tables]
    return [
        *(f"{table}.{column}" for table, (columns, _) in SPECS.items() for column in columns if column not in WORDS.get(table, {})),
        *(f"{table}.{column}" for table in WORDS for column in WORDS[table] if column not in SPECS.get(table, ((),))[0]),
        *(table for table in SPECS if shown.count(table) != 1),
        *(table for table in SPECS if ("row_key" in SPECS[table][0]) != (table in POINTS_AT)),
    ]


def draw_full() -> str:
    if missing := _missing_words():
        raise ValueError(f"tests/draw_tables.py has to be brought up to the tables: {', '.join(missing)}")
    parts = []
    for title, direction, tables in THEMES:
        lines, near = [], []
        for table in tables:
            for column, target in SCHEMA[table][1].items():
                near += [target] if target not in (*tables, *near) else []
                lines.append(f"  {target} {'|o' if column in SCHEMA[table][2] else '||'}--o{{ {table} : {column}")
        for table in tables:
            if table in POINTS_AT:
                lines.append(f'  {ANY_ROW} ||..o{{ {table} : "{POINTS_AT[table][1]}"')
        for table in (*tables, *near):
            lines += _box(table, SPECS[table][1] if table in near else SPECS[table][0], WORDS[table])
        if any(table in POINTS_AT for table in tables):
            lines += [f'  {ANY_ROW}["아무 행 하나"] {{', f'    text row_key "테이블 이름과 기본 키"', "  }"]
        parts.append(f"**{title}**\n\n{_picture(lines, direction)}")
    rows = [f"| `{table}` | {', '.join(f'`{name}`' for name in SPECS if name in points)} |" for table, (points, _) in POINTS_AT.items()]
    return "\n\n".join([*parts, "\n".join(["| `row_key`가 있는 테이블 | 가리킬 수 있는 행 |", "|---|---|", *rows])])


def draw_small(language: str) -> str:
    words = SMALL_WORDS[language]
    said = words["lines"].split("|")
    ends = (("source", "--", "chunk"), ("source", "--", "evidence"), ("node", "--", "edge"), ("node", "..", "evidence"), ("node", "..", "review"),
            ("node", "..", "row_time"))
    lines = [f'  {one} ||{line}o{{ {other} : "{word}"' for (one, line, other), word in zip(ends, said, strict=True)]
    for table, columns in SMALL.items():
        lines += _box(table, columns, {column: words[f"{table}.{column}"] for column in columns})
    return _picture(lines)


def pages() -> dict[str, str]:
    return {FULL_PAGE: draw_full(), **{page: draw_small(language) for page, language in SMALL_PAGES.items()}}


def written_anew(text: str, drawn: str) -> str:
    before, begin, rest = text.partition(BEGIN)
    _, end, after = rest.partition(END)
    if not (begin and end) or BEGIN in after:
        raise ValueError(f"a page needs one pair of the lines {BEGIN} and {END}")
    return f"{before}{BEGIN}\n\n{drawn}\n\n{END}{after}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Draw the tables into the pages of the documentation.")
    parser.add_argument("--check", action="store_true", help="only say which page differs")
    args = parser.parse_args(argv)
    differs = []
    for name, drawn in pages().items():
        page = ROOT / name
        text = page.read_text(encoding="utf-8")
        if (new := written_anew(text, drawn)) != text:
            differs.append(name)
            if not args.check:
                page.write_text(new, encoding="utf-8", newline="\n")
    for name in differs:
        print(f"{'FAIL not current:' if args.check else 'wrote'} {name}")
    if args.check and differs:
        print("run: uv run python tests/draw_tables.py", file=sys.stderr)
        return 1
    print(f"ok {len(SPECS)} tables")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
