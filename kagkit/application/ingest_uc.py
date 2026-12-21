"""Ingest use case: chunk registered sources according to pack `extract.toml`."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass

from kagkit.domain.chunking import (
    chunk_code_symbols,
    chunk_design_units,
    chunk_law_articles,
    chunk_markdown_sections,
    chunk_paper_paragraphs,
    chunk_web_sections,
    glob_matches,
)
from kagkit.domain.model import Anchor, Locator, Source, canonical_json
from kagkit.domain.pack_schema import Pack
from kagkit.ports.protocols import DumpCodec, EvidenceAdapter, VersionControl, WorkspaceFS


@dataclass(frozen=True)
class IngestOutcome:
    ok: bool
    chunks_written: int
    errors: list[str]


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.strip().encode("utf-8")).hexdigest()


def _resolve_source(raw: dict[str, object], kb_dir: str, fs: WorkspaceFS) -> Source:
    loc = str(raw["location"])
    resolved = loc if loc.startswith(("http://", "https://")) else fs.resolve_path(kb_dir, loc)
    return Source(
        name=str(raw["name"]),
        kind=str(raw["kind"]),
        location=resolved,
        main_branch=str(raw["main_branch"]) if raw["main_branch"] is not None else None,
        settings_json=str(raw["settings_json"]),
    )


def ingest_sources(
    fs: WorkspaceFS,
    codec: DumpCodec,
    pack: Pack,
    vcs_by_kind: dict[str, VersionControl],
    evidence_adapters: dict[str, EvidenceAdapter],
    *,
    kb_dir: str,
    dump_dir: str,
    source_filter: str | None = None,
) -> IngestOutcome:
    rows = codec.read(dump_dir)
    sources = rows.table("source")
    if source_filter:
        sources = [s for s in sources if s["name"] == source_filter]
    if not sources:
        return IngestOutcome(ok=False, chunks_written=0, errors=["empty input: zero sources to ingest"])

    new_chunks: list[dict[str, object]] = []
    errors: list[str] = []

    for raw in sources:
        src = _resolve_source(raw, kb_dir, fs)
        kind_spec = pack.evidence_kinds.get(src.kind)
        adapter_name = kind_spec.adapter if kind_spec else src.kind
        adapter = evidence_adapters.get(adapter_name)
        vcs = vcs_by_kind.get(adapter_name) or vcs_by_kind.get("none")
        if vcs is None:
            errors.append(f"source {src.name!r}: missing VCS adapter")
            continue

        rules = [c for c in pack.chunkers if c.source_kind == src.kind or c.source_kind == adapter_name]
        if not rules:
            continue

        # Handle web snapshots under <kb_dir>/snapshots.
        if adapter_name == "web":
            snap_dir = fs.join_path(kb_dir, "snapshots")
            files = fs.list_files(snap_dir, "*.txt") + fs.list_files(snap_dir, "*.md")
            for fpath in files:
                text = fs.read_text(fpath)
                meta_path = fpath + ".meta.json"
                retrieved_at = ""
                url = src.location
                if fs.exists(meta_path):
                    meta = fs.read_json(meta_path)
                    retrieved_at = str(meta.get("retrieved_at", ""))
                    url = str(meta.get("url", url))
                sha = _sha256_text(text)
                for rc in chunk_web_sections(src.name, url, text):
                    anc = Anchor(kind="web", data={"retrieved_at": retrieved_at, "sha256": sha})
                    new_chunks.append(
                        {
                            "chunk_id": rc.chunk_id,
                            "source": src.name,
                            "locator_json": canonical_json(rc.locator),
                            "anchor_json": anc.to_json(),
                            "parent_id": rc.parent_id,
                            "text": rc.text,
                        }
                    )
            continue

        sha = vcs.head(src)
        rel_files = vcs.list_files(src, sha)
        for rel in rel_files:
            matched_rule = next(
                (r for r in rules if any(glob_matches(rel, g) for g in r.globs)),
                None,
            )
            if matched_rule is None:
                continue
            text = vcs.show(src, sha, rel)
            raw_chunks = []
            if matched_rule.strategy == "markdown_sections":
                raw_chunks = chunk_markdown_sections(src.name, rel, text)
            elif matched_rule.strategy == "code_symbols":
                raw_chunks = chunk_code_symbols(src.name, rel, text)
            elif matched_rule.strategy == "law_articles":
                raw_chunks = chunk_law_articles(src.name, rel, text)
            elif matched_rule.strategy == "paper_paragraphs":
                raw_chunks = chunk_paper_paragraphs(src.name, rel, text)
            elif matched_rule.strategy == "web_sections":
                raw_chunks = chunk_web_sections(src.name, src.location, text)
            elif matched_rule.strategy == "design_units":
                raw_chunks = chunk_design_units(src.name, rel, text)
            else:
                errors.append(f"unknown chunker strategy: {matched_rule.strategy!r}")
                continue

            for rc in raw_chunks:
                loc = Locator(kind=adapter_name, data=dict(rc.locator))
                if adapter_name == "code":
                    anc_data = {
                        "commit": sha,
                        "blob_sha": vcs.blob_sha(src, sha, rel),
                        "sha256": _sha256_text(rc.text),
                    }
                    anc = Anchor(kind="code", data=anc_data)
                elif adapter_name == "law":
                    anc_data = {
                        "effective_from": str(rc.locator.get("effective_from", "")),
                        "version": str(rc.locator.get("version", "v1")),
                        "sha256": _sha256_text(rc.text),
                    }
                    anc = Anchor(kind="law", data=anc_data)
                elif adapter_name == "paper":
                    ver = str(src.settings.get("version", "v1"))
                    anc = Anchor(
                        kind="paper",
                        data={"version": ver, "sha256": _sha256_text(text)},
                    )
                else:
                    if adapter is not None:
                        try:
                            anc = adapter.anchor(src, loc)
                        except Exception:  # noqa: BLE001
                            anc = Anchor(kind=adapter_name, data={"sha256": _sha256_text(rc.text)})
                    else:
                        anc = Anchor(kind=adapter_name, data={"sha256": _sha256_text(rc.text)})

                new_chunks.append(
                    {
                        "chunk_id": rc.chunk_id,
                        "source": src.name,
                        "locator_json": loc.to_json(),
                        "anchor_json": anc.to_json(),
                        "parent_id": rc.parent_id,
                        "text": rc.text,
                    }
                )

    if errors:
        return IngestOutcome(ok=False, chunks_written=0, errors=errors)
    if not new_chunks:
        return IngestOutcome(ok=False, chunks_written=0, errors=["empty input: zero chunks produced"])

    # Replace chunks for ingested sources cleanly (preserving other sources).
    affected_sources = {str(c["source"]) for c in new_chunks}
    kept_chunks = [c for c in rows.table("chunk") if c["source"] not in affected_sources]
    rows.set_table("chunk", kept_chunks + new_chunks)
    # Keep only valid chunk_node references.
    valid_cids = {c["chunk_id"] for c in rows.table("chunk")}
    kept_cn = [cn for cn in rows.table("chunk_node") if cn["chunk_id"] in valid_cids]
    rows.set_table("chunk_node", kept_cn)
    # Keep JSON canonical for locator/anchor checks.
    for c in new_chunks:
        json.loads(str(c["locator_json"]))
        json.loads(str(c["anchor_json"]))

    codec.write(dump_dir, rows)
    return IngestOutcome(ok=True, chunks_written=len(new_chunks), errors=[])
