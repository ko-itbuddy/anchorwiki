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


# What a pack allows (fully normalized, zero JSON columns). `original`: whether a row of this type follows its original or is kept.
VOCAB_NODE_TYPE = _built("vocab_node_type", ("key",), key=_key(), label_ko=_text(),
                         original=_text(constraints=[pw.Check("original IN ('keep', 'follow')")]),
                         subtype_table=_text())
VOCAB_NODE_FIELD = _built("vocab_node_field", ("node_type", "name"), node_type=_text(), name=_text(),
                          col_name=_text(), field_type=_text(), required=_number(constraints=[pw.Check("required IN (0, 1)")]))
VOCAB_REL = _built("vocab_rel", ("key",), key=_key(), label_ko=_text(), subtype_table=_text())
VOCAB_REL_END = _built("vocab_rel_end", ("rel", "side", "node_type"), rel=_text(),
                       side=_text(constraints=[pw.Check("side IN ('src', 'dst')")]), node_type=_text())
VOCAB_REL_FIELD = _built("vocab_rel_field", ("rel", "name"), rel=_text(), name=_text(),
                         col_name=_text(), field_type=_text(), required=_number(constraints=[pw.Check("required IN (0, 1)")]))
VOCAB_EVIDENCE_KIND = _built("vocab_evidence_kind", ("key",), key=_key(), adapter=_text())
VOCAB_EVIDENCE_FIELD = _built("vocab_evidence_field", ("kind", "name"), kind=_text(), name=_text(),
                              field_type=_text(), required=_number(constraints=[pw.Check("required IN (0, 1)")]))
VOCABULARIES = {
    "node_type": VOCAB_NODE_TYPE, "rel": VOCAB_REL, "evidence_kind": VOCAB_EVIDENCE_KIND,
    **{name: _built(f"vocab_{name}", ("key",), key=_key()) for name in ("concept_rel", "confidence", "origin", "verdict")},
}
VOCAB_CHILDREN: tuple[type[pw.Model], ...] = (VOCAB_NODE_FIELD, VOCAB_REL_END, VOCAB_REL_FIELD, VOCAB_EVIDENCE_FIELD)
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
# What checking a view has found, in a file of its own (findings_store.py): fully normalized, zero JSON columns.
FINDING_FLAG = _built("finding_flag", ("kind", "key"), kind=_text(), key=_text())
FINDING_NOTICED = _built("finding_noticed", ("key",), key=_key(), noticed_at=_text())
FINDING_REFUTED_AT = _built("finding_refuted_at", ("node_id", "edge_key"), node_id=_text(), edge_key=_text())
FINDING_SUPERSEDED = _built("finding_superseded", ("row_key", "seq"), row_key=_text(), seq=_text(), cite=_text())
FINDING_STALE = _built(
    "finding_stale", ("row_key", "idx"),
    row_key=_text(), idx=_number(), item_id=_text(), ev_seq=_text(), source=_text(), locator=_text(),
    status=_text(), detail=_text(), recorded=_text(), current=_text(), current_version=_text(), not_shown=_text(),
    read_again=_number(), place_adapter=_text(),
)
FINDING_STALE_PLACE = _built(
    "finding_stale_place", ("row_key", "idx", "part", "field"),
    row_key=_text(), idx=_number(), part=_text(), field=_text(),
    val_type=_text(), val_text=_text(null=True), val_int=_number(null=True), val_real=pw.FloatField(null=True),
)
FINDING_DECISION = _built(
    "finding_decision", ("node_id",),
    node_id=_key(), state=_text(), question=_text(), owner=_text(), default_val=_text(),
    decided_on=_text(), decided_by=_text(), problem=_text(), replaced_by=_text(),
    newest_problem=_text(), problem_at=_text(), authority=_number(),
)
FINDING_DECISION_WAY = _built("finding_decision_way", ("node_id", "seq"), node_id=_text(), seq=_number(), step_id=_text())
FINDING_DECISION_CONFLICT = _built("finding_decision_conflict", ("node_id", "seq"), node_id=_text(), seq=_number(), other_id=_text())
FINDING_DECISION_AMEND = _built(
    "finding_decision_amend", ("node_id", "seq"),
    node_id=_text(), seq=_number(), amend_id=_text(), changed=_text(), problem=_text(),
)
FINDING_DECISION_AMENDS = _built("finding_decision_amends", ("node_id", "seq"), node_id=_text(), seq=_number(), target_id=_text())
FINDING_DECISION_CHANGED = _built("finding_decision_changed", ("node_id",), node_id=_key(), changed=_text())
FINDING_TABLES: tuple[type[pw.Model], ...] = (
    FINDING_FLAG, FINDING_NOTICED, FINDING_REFUTED_AT, FINDING_SUPERSEDED,
    FINDING_STALE, FINDING_STALE_PLACE,
    FINDING_DECISION, FINDING_DECISION_WAY, FINDING_DECISION_CONFLICT,
    FINDING_DECISION_AMEND, FINDING_DECISION_AMENDS, FINDING_DECISION_CHANGED,
)

BUILT = (
    BUILD_INFO, TERM_RULE, NODE_ATTR, NODE_SOURCE, NODE_REVIEW, *GROUPS, CHUNK_NODE_RULE, NODE_NAME, CONCEPT_NAME, KNOWN_WORD, WORD_PAIR,
    NODE_FTS_KEY, CHUNK_FTS_KEY, DOCUMENT, DOCUMENT_LETTERS, NODE_FTS, SAID_FTS, CHUNK_FTS, SYNCING,
)
