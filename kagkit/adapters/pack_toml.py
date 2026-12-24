"""TOML domain pack loader and scaffolder."""

from __future__ import annotations

import hashlib
import tomllib
from pathlib import Path
from typing import Any

from kagkit.adapters.vcs.trust import spelled
from kagkit.domain.index_type import with_index
from kagkit.domain.links import with_links
from kagkit.domain.model import says_person
from kagkit.domain.pack_schema import (
    KEEP,
    CHECKLIST_OF_A_PERSON,
    ChunkerRule,
    EvidenceKindSpec,
    ExtractorRule,
    FieldSpec,
    MIGRATION_NAME_RE,
    MigrationSpec,
    MigrationStep,
    NodeTypeSpec,
    Pack,
    RelSpec,
    TermRuleSpec,
    TermSeed,
    reserved_names,
)
from kagkit.domain.relation_catalogue import MAY_SAY, Catalogue, read_catalogue, with_meanings


SHIPPED_RELATIONS = Path(__file__).resolve().parents[2] / "packs" / "relations.toml"


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _parse_toml(path: Path) -> dict[str, Any]:
    return tomllib.loads(path.read_text(encoding="utf-8"))


def _compute_pack_fingerprint(pack_dir: Path, relations: Path) -> str:
    h = hashlib.sha256()
    h.update(relations.read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8") + b"\0")  # shown with the rows
    for p in sorted(pack_dir.rglob("*")):
        if not p.is_file() or "__pycache__" in p.parts:
            continue
        rel = p.relative_to(pack_dir).as_posix()
        if rel.startswith("examples/"):
            continue
        h.update(rel.encode("utf-8"))
        h.update(b"\0")
        try:
            data = p.read_text(encoding="utf-8").replace("\r\n", "\n").encode("utf-8")
        except UnicodeDecodeError:
            data = p.read_bytes()
        h.update(data)
        h.update(b"\0")
    return h.hexdigest()


class TomlPackLoader:
    def __init__(self, relations: Path = SHIPPED_RELATIONS) -> None:
        self._relations = relations
        self._catalogue: Catalogue | None = None

    def catalogue(self) -> Catalogue:
        """The relations all packs share; it comes with the program, also for a pack that lies elsewhere."""
        try:
            self._catalogue = self._catalogue or read_catalogue(_parse_toml(self._relations))
            return self._catalogue
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{self._relations.name}: {exc}") from exc

    def load(self, path: str, *, beside: bool = False) -> Pack:
        """`beside`: the KB has other packs too, so this one may bring types and relations alone."""
        pack_dir = Path(path)

        def others(name: str) -> dict[str, Any]:
            return {} if beside and not (pack_dir / name).exists() else _parse_toml(pack_dir / name)

        if not pack_dir.is_dir():
            raise FileNotFoundError(f"pack directory not found: {spelled(pack_dir)}")

        pack_toml = _parse_toml(pack_dir / "pack.toml")
        types_toml = _parse_toml(pack_dir / "types.toml")
        evidence_toml = others("evidence.toml")
        extract_toml = others("extract.toml")
        terms_toml = others("terms.toml")

        budget = pack_toml.get("budget", {})
        node_types: dict[str, NodeTypeSpec] = {}
        for tkey, raw in types_toml.get("types", {}).items():
            raw_fields = raw.get("fields", {})
            fields = {
                fname: FieldSpec.parse(fname, str(fspec))
                for fname, fspec in raw_fields.items()
            }
            node_types[tkey] = NodeTypeSpec(
                key=tkey,
                label_ko=str(raw.get("label_ko", "")),
                fields=fields,
                writer=str(raw.get("writer", "")),
                role=str(raw.get("role", "")),
                original=str(raw.get("original", KEEP)),
            )

        rels: dict[str, RelSpec] = {}
        for rkey, raw in types_toml.get("rels", {}).items():
            rels[rkey] = RelSpec(
                key=rkey,
                label_ko=str(raw.get("label_ko", rkey)),
                src=tuple(str(x) for x in raw.get("src", [])),
                dst=tuple(str(x) for x in raw.get("dst", [])),
                writer=str(raw.get("writer", "")),
                role=str(raw.get("role", "")),
                said={k: v for k, v in raw.items() if k in MAY_SAY},
            )

        concept_rels = tuple(str(x) for x in types_toml.get("concept_rels", []))

        evidence_kinds: dict[str, EvidenceKindSpec] = {}
        for ekey, raw in evidence_toml.get("kinds", {}).items():
            evidence_kinds[ekey] = EvidenceKindSpec(
                key=ekey,
                adapter=str(raw.get("adapter", ekey)),
                node_types=tuple(str(x) for x in raw.get("node_types", [])),
                locator_schema={
                    str(k): str(v) for k, v in raw.get("locator_schema", {}).items()
                },
                settings=dict(raw.get("settings", {})),
                authority=int(raw.get("authority", 0)),
            )

        chunkers = tuple(
            ChunkerRule(
                name=str(raw.get("name", f"chunker_{i}")),
                source_kind=str(raw.get("source_kind", "")),
                globs=tuple(str(g) for g in raw.get("globs", [])),
                strategy=str(raw.get("strategy", "")),
            )
            for i, raw in enumerate(extract_toml.get("chunkers", []))
        )

        extractors = tuple(
            ExtractorRule(
                name=str(raw.get("name", f"extractor_{i}")),
                source_kind=str(raw.get("source_kind", "")),
                globs=tuple(str(g) for g in raw.get("globs", [])),
                node_type=str(raw.get("node_type", "")),
                pattern=str(raw.get("pattern", "")),
                kind=str(raw.get("kind", "symbol")),
                rel=str(raw.get("rel", "")),
                attrs={str(k): str(v) for k, v in raw.get("attrs", {}).items()},
            )
            for i, raw in enumerate(extract_toml.get("extractors", []))
        )

        term_rules = tuple(
            TermRuleSpec(
                kind=str(raw.get("kind", "")),
                node_types=tuple(str(x) for x in raw.get("node_types", [])),
                field_name=str(raw.get("field_name", "")),
            )
            for raw in terms_toml.get("rules", [])
        )

        term_seeds: list[TermSeed] = []
        seed_section = terms_toml.get("seed", {})
        if isinstance(seed_section, dict):
            for term_str, val in seed_section.items():
                if isinstance(val, str):
                    term_seeds.append(TermSeed(term=term_str.lower(), concept=val, phrase=term_str))
                elif isinstance(val, dict):
                    term_seeds.append(
                        TermSeed(
                            term=term_str.lower(),
                            concept=str(val["concept"]),
                            phrase=str(val.get("phrase", term_str)),
                        )
                    )

        reviewer_path = pack_dir / "reviewer.md"
        reviewer_md = reviewer_path.read_text(encoding="utf-8") if reviewer_path.is_file() else ""

        migrations_dir = pack_dir / "migrations"
        migrations: list[MigrationSpec] = []
        if migrations_dir.is_dir():
            for mf in sorted(migrations_dir.glob("*.toml")):
                norm_text = mf.read_text(encoding="utf-8").replace("\r\n", "\n")
                sha = _sha256_bytes(norm_text.encode("utf-8"))
                m = MIGRATION_NAME_RE.match(mf.stem)
                if m:
                    ver, slug = m.group(1), m.group(2)
                else:
                    ver, slug = mf.stem, mf.stem
                mdata = tomllib.loads(norm_text)
                steps = tuple(
                    MigrationStep(
                        op=str(s.get("op", "")),
                        params={k: v for k, v in s.items() if k != "op"},
                    )
                    for s in mdata.get("steps", [])
                )
                migrations.append(
                    MigrationSpec(version=ver, slug=slug, sha256=sha, steps=steps)
                )

        examples_dir = pack_dir / "examples"
        has_examples = examples_dir.is_dir() and any(
            p.is_file() for p in examples_dir.iterdir()
        )
        has_eval = (examples_dir / "eval.json").is_file()

        pack = Pack(
            name=str(pack_toml.get("name", "")),
            version=str(pack_toml.get("version", "")),
            description_ko=str(pack_toml.get("description_ko", "")),
            checklist_version=str(pack_toml.get("checklist_version", "1")),
            max_steps=int(budget.get("max_steps", 12)),
            max_rows=int(budget.get("max_rows", 200)),
            only_a_person_refutes=pack_toml.get("only_a_person_refutes") is True,
            node_types=node_types,
            rels=rels,
            concept_rels=concept_rels,
            evidence_kinds=evidence_kinds,
            chunkers=chunkers,
            extractors=extractors,
            term_rules=term_rules,
            term_seeds=tuple(term_seeds),
            reviewer_md=reviewer_md,
            migrations=tuple(migrations),
            has_examples=has_examples,
            has_eval=has_eval,
            raw_fingerprint=_compute_pack_fingerprint(pack_dir, self._relations),
            gap_reasons={str(k): str(v) for k, v in types_toml.get("gap_reasons", {}).items()},
        )
        if taken := reserved_names(pack):  # here, so that no command goes on with rows that would be taken for links
            raise ValueError("; ".join(taken))
        if says_person(pack.checklist_version):
            raise ValueError(CHECKLIST_OF_A_PERSON)
        return with_links(with_index(with_meanings(pack, self.catalogue())))

    def scaffold(self, name: str, dest: str) -> None:
        base = Path(dest)
        if base.exists():
            raise FileExistsError(f"pack destination already exists: {base}")
        (base / "migrations").mkdir(parents=True)
        (base / "examples").mkdir(parents=True)

        files = {
            "pack.toml": (
                f'name = "{name}"\n'
                'version = "0.1.0"\n'
                f'description_ko = "{name} 도메인 팩"\n'
                'checklist_version = "1"\n\n'
                "[budget]\n"
                "max_steps = 12\n"
                "max_rows = 200\n"
            ),
            "types.toml": (
                "[types.item]\n"
                'label_ko = "항목"\n'
                'fields = { tag = "text?" }\n\n'
                "[rels.related_to]\n"
                'label_ko = "관련"\n'
                'src = ["item"]\n'
                'dst = ["item"]\n'
            ),
            "evidence.toml": (
                "[kinds.doc]\n"
                'adapter = "doc"\n'
                'node_types = ["*"]\n'
                'locator_schema = { doc_id = "text", section = "text", paragraph = "int" }\n'
            ),
            "extract.toml": (
                "[[chunkers]]\n"
                'name = "docs"\n'
                'source_kind = "doc"\n'
                'globs = ["*.md", "*.txt"]\n'
                'strategy = "markdown_sections"\n'
            ),
            "terms.toml": (
                "[[rules]]\n"
                'kind = "title_words"\n'
                'node_types = ["*"]\n\n'
                "[seed]\n"
                '"예시" = { concept = "example", phrase = "예시" }\n'
            ),
            "reviewer.md": (
                f"# {name} 검토자 체크리스트 (v1)\n\n"
                "- 근거가 실제로 해당 주장과 일치하는지 원문을 직접 읽어 확인한다.\n"
                "- 원문과 다르거나 근거가 비어 있으면 `refuted` 로 판정한다.\n"
                "- 판단하기 어렵다면 `unresolved` 로 남긴다.\n"
            ),
            "migrations/0001_init.toml": (
                f'description = "Initial schema for {name}"\n'
            ),
            "examples/sample.md": "# 예시 문서\n\n예시 본문입니다.\n",
            "examples/eval.json": (
                "[\n"
                '  {"question": "예시 문서는 어디에 있어?", "expected_citations": ["sample.md"]}\n'
                "]\n"
            ),
        }
        for rel, content in files.items():
            (base / rel).write_text(content, encoding="utf-8", newline="\n")
