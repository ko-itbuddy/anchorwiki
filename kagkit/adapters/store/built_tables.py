"""The tables that a build fills, as Peewee sees them: the vocabularies of a pack, what a search looks up, and its indexes of words."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

import peewee as pw
from playhouse.sqlite_ext import FTS5Model, SearchField  # type: ignore[import-untyped]  # the stubs hold peewee alone


class _Any(pw.Field):
    field_type = "ANY"  # of a STRICT table: a text stays a text and a number a number


def _text(**options: Any) -> pw.Field:
    return pw.TextField(**options)


def _number(**options: Any) -> pw.Field:
    return pw.IntegerField(**options)


def _json(column: str) -> pw.Field:
    return _text(constraints=[pw.Check(f"json_valid({column})")])


def _built(table: str, by: Sequence[str], indexes: Sequence[tuple[str, tuple[Any, ...], bool]] = (), /, **columns: pw.Field) -> type[pw.Model]:
    """`by`: the columns that find a line; one number is the row id, everything else makes a table WITHOUT ROWID. `indexes`: name, what
    it holds, unique."""
    by_number = len(by) == 1 and isinstance(columns[by[0]], pw.IntegerField)
    meta: dict[str, Any] = {"table_name": table, "legacy_table_names": False, "strict_tables": True, "without_rowid": not by_number}
    if len(by) > 1:
        meta["primary_key"] = pw.CompositeKey(*by)
    model: Any = type(table, (pw.Model,), {**columns, "Meta": type("Meta", (), meta)})
    for name, held, unique in indexes:
        model.add_index(model.index(*(getattr(model, c) if isinstance(c, str) else c for c in held), name=name, unique=unique))
    return model


def _words(table: str, *columns: str) -> type[pw.Model]:
    """A search index holds no text of its own (`content = ''`): `*_fts_key` maps its row numbers to ids."""
    meta = type("Meta", (), {"table_name": table, "legacy_table_names": False, "options": {"content": "", "tokenize": "unicode61"}})
    return type(table, (FTS5Model,), {**{c: SearchField() for c in columns}, "Meta": meta})


def _key(**options: Any) -> pw.Field:
    return _text(primary_key=True, **options)


# What a pack allows. `original`: whether a row of this type follows its original or is kept.
VOCAB_NODE_TYPE = _built("vocab_node_type", ("key",), key=_key(), label_ko=_text(), fields_json=_json("fields_json"),
                         original=_text(constraints=[pw.Check("original IN ('keep', 'follow')")]))
VOCAB_REL = _built("vocab_rel", ("key",), key=_key(), label_ko=_text(), src_types_json=_json("src_types_json"), dst_types_json=_json("dst_types_json"))
VOCAB_EVIDENCE_KIND = _built("vocab_evidence_kind", ("key",), key=_key(), adapter=_text(), locator_schema_json=_json("locator_schema_json"))
VOCABULARIES = {
    "node_type": VOCAB_NODE_TYPE, "rel": VOCAB_REL, "evidence_kind": VOCAB_EVIDENCE_KIND,
    **{name: _built(f"vocab_{name}", ("key",), key=_key()) for name in ("concept_rel", "confidence", "origin", "verdict")},
}
VOCAB_EVIDENCE_TYPE = _built("vocab_evidence_type", ("kind", "node_type"), kind=_text(), node_type=_text())
VOCAB_REL_PAIR = _built("vocab_rel_pair", ("rel", "src", "dst"), rel=_text(), src=_text(), dst=_text())

BUILD_INFO = _built("build_info", ("key",), key=_key(), value=_text())
TERM_RULE = _built("term_rule", ("term", "node_id", "rule_kind"), term=_text(), node_id=_text(), rule_kind=_text())
# What a search filters by: one row for each attribute that has a value. A field has one kind among the types asked for.
NODE_ATTR = _built("node_attr", ("field", "node_id"), [("node_attr_by_val", ("field", "val"), False)], field=_text(), node_id=_text(), val=_Any())
NODE_SOURCE = _built("node_source", ("source", "node_id"), source=_text(), node_id=_text())
# One row for each node: the latest review that counts, `person` for a pass that a person gave, `no` when there is none. By the verdict,
# since that is all it is asked by.
NODE_REVIEW = _built("node_review", ("verdict", "node_id"), node_id=_text(), verdict=_text())
# The rows that can be members of a calculated group, filled when groups are stored. A row that review refuted is in none of them, so
# every number that comes from here is one of rows that may be shown.
GROUP_ROW = _built("group_row", ("no",), no=_number(primary_key=True, null=True), id=_text(constraints=[pw.SQL("UNIQUE")]), words=_number())
GROUP_WORD = _built("group_word", ("word", "no"), word=_text(), no=_number())
GROUP_MEMBER = _built("group_member", ("grp", "no"), [("group_member_by_row", ("no", "grp"), False)], grp=_text(), no=_number())
GROUP_SIZE = _built("group_size", ("grp",), grp=_key(), members=_number())
GROUPS = (GROUP_ROW, GROUP_WORD, GROUP_MEMBER, GROUP_SIZE)
# The primary key serves lookups by passage; the index serves lookups by row.
CHUNK_NODE_RULE = _built("chunk_node_rule", ("chunk_id", "node_id"), [("chunk_node_rule_by_node", ("node_id", "chunk_id"), False)],
                         chunk_id=_text(), node_id=_text(), matched_literal=_text())
# By what a row can be called (`keys_of_row`), in small letters as Python makes them.
NODE_NAME = _built("node_name", ("name", "node_id"), name=_text(), node_id=_text())
# How a concept can be named, written as a question is compared with it: without spaces, signs or capitals.
CONCEPT_NAME = _built("concept_name", ("name", "concept"), [("concept_name_by_length", (pw.SQL("length(name)"),), False)], name=_text(), concept=_text())
# Every word a question could name, and its letter pairs: what looks like a misspelt word is found by the pairs they share.
KNOWN_WORD = _built("known_word", ("no",), [("known_word_by_word", ("word",), True)], no=_number(primary_key=True, null=True), word=_text(), pairs=_number())
WORD_PAIR = _built("word_pair", ("pair", "no"), pair=_text(), no=_number())
NODE_FTS_KEY = _built("node_fts_key", ("docid",), [("node_fts_key_by_id", ("id",), False)], docid=_number(primary_key=True, null=True), id=_text())
CHUNK_FTS_KEY = _built(
    "chunk_fts_key", ("docid",), [("chunk_fts_key_by_id", ("chunk_id",), False), ("chunk_fts_key_by_document", ("document",), False)],
    docid=_number(primary_key=True, null=True), chunk_id=_text(), document=_number())
# The paths of documents, and every letter and pair of letters in them (small): a name is looked for inside a path too.
DOCUMENT = _built("document", ("no",), [("document_by_path", ("path",), True)], no=_number(primary_key=True, null=True), path=_text())
DOCUMENT_LETTERS = _built("document_letters", ("letters", "document"), letters=_text(), document=_number())
NODE_FTS = _words("node_fts", "id_tokens", "label", "summary", "words")
SAID_FTS = _words("said_fts", "words")  # everyday words that nobody has reviewed; its row numbers are those of node_fts
CHUNK_FTS = _words("chunk_fts", "title", "body")
# Holds a line only inside the transaction that brings the database up to the files: the files may take a review back, nobody else.
SYNCING = _built("syncing", ("n",), n=_number(primary_key=True, null=True))
# What checking a view has found, in a file of its own (findings_store.py).
FINDING = _built("finding", ("kind", "key"), kind=_text(), key=_text(), said=_text(constraints=[pw.Check("json_valid(said)", "said_json")]))

BUILT = (
    BUILD_INFO, TERM_RULE, NODE_ATTR, NODE_SOURCE, NODE_REVIEW, *GROUPS, CHUNK_NODE_RULE, NODE_NAME, CONCEPT_NAME, KNOWN_WORD, WORD_PAIR,
    NODE_FTS_KEY, CHUNK_FTS_KEY, DOCUMENT, DOCUMENT_LETTERS, NODE_FTS, SAID_FTS, CHUNK_FTS, SYNCING,
)
