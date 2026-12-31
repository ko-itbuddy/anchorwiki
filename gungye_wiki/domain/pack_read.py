"""The content of a pack from the tables of its files, as a TOML reader gives them."""

from __future__ import annotations

from typing import Any

from gungye_wiki.domain.pack_schema import (
    KEEP,
    MIGRATION_NAME_RE,
    ChunkerRule,
    EvidenceKindSpec,
    ExtractorRule,
    FieldSpec,
    MigrationSpec,
    MigrationStep,
    NodeTypeSpec,
    RelSpec,
    TermRuleSpec,
    TermSeed,
)
from gungye_wiki.domain.relation_catalogue import MAY_SAY

Table = dict[str, Any]


def _words(raw: Table, key: str, table: str) -> tuple[str, ...]:
    found = raw.get(key, [])
    if not isinstance(found, list):  # a single text would be read letter by letter, a table by its keys
        written = f'["{found}"]' if isinstance(found, str) else '["name", "other"]'
        raise ValueError(f"{table}: `{key}` is no list; write it in square brackets: {key} = {written}")
    return tuple(str(x) for x in found)


def texts(table: Table) -> dict[str, str]:
    return {str(k): str(v) for k, v in table.items()}


def pack_head(pack_toml: Table) -> Table:
    """What `pack.toml` says, as fields of a `Pack`."""
    budget = pack_toml.get("budget", {})
    return {
        "name": str(pack_toml.get("name", "")),
        "version": str(pack_toml.get("version", "")),
        "description_ko": str(pack_toml.get("description_ko", "")),
        "checklist_version": str(pack_toml.get("checklist_version", "1")),
        "max_steps": int(budget.get("max_steps", 12)),
        "max_rows": int(budget.get("max_rows", 200)),
        "only_a_person_refutes": pack_toml.get("only_a_person_refutes") is True,
    }


def _node_type(key: str, raw: Table) -> NodeTypeSpec:
    fields = {name: FieldSpec.parse(name, str(spec)) for name, spec in raw.get("fields", {}).items()}
    return NodeTypeSpec(
        key=key,
        label_ko=str(raw.get("label_ko", "")),
        fields=fields,
        writer=str(raw.get("writer", "")),
        role=str(raw.get("role", "")),
        original=str(raw.get("original", KEEP)),
        readable=_words(raw, "readable", f"types.toml [types.{key}]"),
        looked_up_by_fields=raw.get("looked_up_by_fields", False),  # what is not true or false, the lint of the pack names
        category=str(raw.get("category", "")),
    )


def _rel(key: str, raw: Table) -> RelSpec:
    return RelSpec(
        key=key,
        label_ko=str(raw.get("label_ko", key)),
        src=_words(raw, "src", f"types.toml [rels.{key}]"),
        dst=_words(raw, "dst", f"types.toml [rels.{key}]"),
        writer=str(raw.get("writer", "")),
        role=str(raw.get("role", "")),
        fields={name: FieldSpec.parse(name, str(spec)) for name, spec in raw.get("fields", {}).items()},
        said={k: v for k, v in raw.items() if k in MAY_SAY},
    )


def _evidence_kind(key: str, raw: Table) -> EvidenceKindSpec:
    return EvidenceKindSpec(
        key=key,
        adapter=str(raw.get("adapter", key)),
        node_types=_words(raw, "node_types", f"evidence.toml [kinds.{key}]"),
        locator_schema=texts(raw.get("locator_schema", {})),
        settings=dict(raw.get("settings", {})),
        authority=int(raw.get("authority", 0)),
    )


def _chunker(number: int, raw: Table) -> ChunkerRule:
    return ChunkerRule(
        name=str(raw.get("name", f"chunker_{number}")),
        source_kind=str(raw.get("source_kind", "")),
        globs=_words(raw, "globs", f"extract.toml chunker {number + 1}"),
        strategy=str(raw.get("strategy", "")),
    )


def _extractor(number: int, raw: Table) -> ExtractorRule:
    return ExtractorRule(
        name=str(raw.get("name", f"extractor_{number}")),
        source_kind=str(raw.get("source_kind", "")),
        globs=_words(raw, "globs", f"extract.toml extractor {number + 1}"),
        node_type=str(raw.get("node_type", "")),
        pattern=str(raw.get("pattern", "")),
        kind=str(raw.get("kind", "symbol")),
        rel=str(raw.get("rel", "")),
        attrs=texts(raw.get("attrs", {})),
    )


def _term_seeds(section: Any) -> tuple[TermSeed, ...]:
    seeds: list[TermSeed] = []
    for term, val in section.items() if isinstance(section, dict) else ():
        if isinstance(val, str):
            seeds.append(TermSeed(term=term.lower(), concept=val, phrase=term))
        elif isinstance(val, dict):
            seeds.append(TermSeed(term=term.lower(), concept=str(val["concept"]), phrase=str(val.get("phrase", term))))
    return tuple(seeds)


def pack_content(types: Table, evidence: Table, extract: Table, terms: Table) -> Table:
    """What `types.toml`, `evidence.toml`, `extract.toml` and `terms.toml` say, as fields of a `Pack`; read in this order."""
    return {
        "node_types": {key: _node_type(key, raw) for key, raw in types.get("types", {}).items()},
        "rels": {key: _rel(key, raw) for key, raw in types.get("rels", {}).items()},
        "concept_rels": _words(types, "concept_rels", "types.toml"),
        "evidence_kinds": {key: _evidence_kind(key, raw) for key, raw in evidence.get("kinds", {}).items()},
        "chunkers": tuple(_chunker(i, raw) for i, raw in enumerate(extract.get("chunkers", []))),
        "extractors": tuple(_extractor(i, raw) for i, raw in enumerate(extract.get("extractors", []))),
        "term_rules": tuple(
            TermRuleSpec(
                kind=str(raw.get("kind", "")),
                node_types=_words(raw, "node_types", f"terms.toml rule {number}"),
                field_name=str(raw.get("field_name", "")),
            )
            for number, raw in enumerate(terms.get("rules", []), 1)
        ),
        "term_seeds": _term_seeds(terms.get("seed", {})),
    }


def migration_of(stem: str, sha256: str, data: Table) -> MigrationSpec:
    named = MIGRATION_NAME_RE.match(stem)
    version, slug = (named.group(1), named.group(2)) if named else (stem, stem)
    steps = tuple(
        MigrationStep(op=str(step.get("op", "")), params={k: v for k, v in step.items() if k != "op"})
        for step in data.get("steps", [])
    )
    return MigrationSpec(version=version, slug=slug, sha256=sha256, steps=steps)
