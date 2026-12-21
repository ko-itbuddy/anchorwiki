"""Standardized DB-first AnswerPacket schema, Markdown renderer, and AI-response validator.

Only imports from `PURE_STDLIB` so it stays valid inside `kagkit/domain/`.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class EvidencePin:
    source: str
    kind: str
    locator: str
    version: str
    excerpt: str = ""

    def to_dict(self) -> dict[str, str]:
        return {
            "source": self.source,
            "kind": self.kind,
            "locator": self.locator,
            "version": self.version,
            "excerpt": self.excerpt,
        }


@dataclass(frozen=True)
class CitedFact:
    id: str
    node_type: str
    label: str
    summary: str
    confidence: str
    evidence: tuple[EvidencePin, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "type": self.node_type,
            "label": self.label,
            "summary": self.summary,
            "confidence": self.confidence,
            "evidence": [e.to_dict() for e in self.evidence],
        }


@dataclass(frozen=True)
class AnswerPacket:
    question: str
    kb: str
    synced_at: str
    store_fingerprint: str
    sync_mode: str
    sync_fetched: tuple[str, ...]
    facts: tuple[CitedFact, ...]
    edges: tuple[dict[str, str], ...]
    warnings: tuple[str, ...] = ()
    unverified_badge: str = "미확인"

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": 1,
            "question": self.question,
            "kb": self.kb,
            "sync": {
                "mode": self.sync_mode,
                "synced_at": self.synced_at,
                "store_fingerprint": self.store_fingerprint,
                "fetched_sources": list(self.sync_fetched),
            },
            "facts": [f.to_dict() for f in self.facts],
            "edges": [dict(e) for e in self.edges],
            "warnings": list(self.warnings),
            "unverified_badge": self.unverified_badge,
        }


def extract_version_and_locator(
    kind: str, locator: dict[str, Any], anchor: dict[str, Any]
) -> tuple[str, str]:
    """Build deterministic human-readable `(locator_str, version_pin)` from raw evidence JSON."""
    if kind == "code":
        path = str(locator.get("path") or "")
        line = locator.get("line")
        line_end = locator.get("line_end")
        if line is not None and line_end is not None:
            loc_str = f"{path}:{line}-{line_end}"
        elif line is not None:
            loc_str = f"{path}:{line}"
        else:
            loc_str = path
        commit = str(anchor.get("commit") or "")[:12]
        blob = str(anchor.get("blob_sha") or "")[:12]
        parts = []
        if commit:
            parts.append(f"git:{commit}")
        if blob:
            parts.append(f"blob:{blob}")
        return loc_str or "code:?", " ".join(parts) if parts else "sha:?"

    if kind == "doc":
        doc_id = str(locator.get("doc_id") or "")
        section = str(locator.get("section") or "root")
        para = locator.get("paragraph", 1)
        loc_str = f"{doc_id}#{section}:{para}"
        rev = str(anchor.get("revision") or "")
        sha = str(anchor.get("sha256") or "")[:12]
        if rev:
            return loc_str, f"rev:{rev} (sha:{sha})" if sha else f"rev:{rev}"
        return loc_str, f"sha:{sha}" if sha else "sha:?"

    if kind == "law":
        act = str(locator.get("act") or "")
        article = str(locator.get("article") or "")
        loc_str = f"{act} {article}".strip()
        eff = str(anchor.get("effective_from") or "")
        ver = str(anchor.get("version") or "v1")
        sha = str(anchor.get("sha256") or "")[:12]
        return loc_str or "law:?", f"effective:{eff}@{ver} (sha:{sha})" if eff else f"@{ver} (sha:{sha})"

    if kind == "design":
        fk = str(locator.get("file_key") or "")
        nid = str(locator.get("node_id") or "")
        pid = str(locator.get("page_id") or "")
        uid = str(locator.get("unit_id") or anchor.get("unit_id") or "unit")
        if fk and nid:
            loc_str = f"figma:{fk}/{nid}"
        elif pid:
            loc_str = f"confluence:{pid}"
        else:
            loc_str = f"unit:{uid}"
        ver = str(anchor.get("version") or "v1")
        img_sha = str(anchor.get("image_sha256") or "")[:12] or "none"
        doc_sha = str(anchor.get("sha256") or "")[:12] or "none"
        return loc_str, f"{ver} (img:{img_sha}, doc:{doc_sha})"

    if kind == "paper":
        doi = str(locator.get("doi") or "")
        page = locator.get("page", "")
        para = locator.get("paragraph", "")
        loc_str = f"{doi} p.{page}:{para}".strip()
        ver = str(anchor.get("version") or "v1")
        sha = str(anchor.get("sha256") or "")[:12]
        return loc_str, f"@{ver} (sha:{sha})" if sha else f"@{ver}"

    if kind == "web":
        url = str(locator.get("url") or "")
        frag = str(locator.get("fragment") or "")[:40]
        loc_str = f"{url}#{frag}" if frag else url
        ret = str(anchor.get("retrieved_at") or "")
        sha = str(anchor.get("sha256") or "")[:12]
        return loc_str, f"retrieved:{ret} (sha:{sha})" if ret else f"sha:{sha}"

    return json.dumps(locator, ensure_ascii=False, sort_keys=True), json.dumps(
        anchor, ensure_ascii=False, sort_keys=True
    )


def build_answer_packet(
    *,
    question: str,
    kb: str,
    bundle: dict[str, Any],
    ev_by_key: dict[str, list[dict[str, Any]]],
    adapter_by_kind: dict[str, str],
    excerpt_by_id: dict[str, str] | None = None,
    synced_at: str = "",
    store_fingerprint: str = "",
    sync_mode: str = "manual",
    sync_fetched: list[str] | None = None,
    warnings: list[str] | None = None,
    unverified_badge: str = "미확인",
) -> AnswerPacket:
    excerpts = excerpt_by_id or {}
    seen_ids: set[str] = set()
    facts: list[CitedFact] = []
    edges: list[dict[str, str]] = []
    seen_edges: set[tuple[str, str, str]] = set()

    for vdata in bundle.values():
        vkind = vdata.get("kind")
        if vkind in ("nodes", "graph"):
            for n in vdata.get("items", []):
                nid = str(n.get("id") or "")
                if not nid or nid in seen_ids:
                    continue
                seen_ids.add(nid)
                rk = f"node:{nid}"
                pins: list[EvidencePin] = []
                for ev in ev_by_key.get(rk, []):
                    ad_kind = adapter_by_kind.get(str(ev["kind"]), str(ev["kind"]))
                    loc_obj = json.loads(str(ev["locator_json"]))
                    anc_obj = json.loads(str(ev["anchor_json"]))
                    loc_s, ver_s = extract_version_and_locator(ad_kind, loc_obj, anc_obj)
                    pins.append(
                        EvidencePin(
                            source=str(ev["source"]),
                            kind=ad_kind,
                            locator=loc_s,
                            version=ver_s,
                            excerpt=excerpts.get(nid, ""),
                        )
                    )
                facts.append(
                    CitedFact(
                        id=nid,
                        node_type=str(n.get("type") or ""),
                        label=str(n.get("label") or ""),
                        summary=str(n.get("summary") or ""),
                        confidence=str(n.get("confidence") or "heuristic"),
                        evidence=tuple(pins),
                    )
                )
            for e in vdata.get("edges", []):
                key = (str(e.get("src")), str(e.get("rel")), str(e.get("dst")))
                if key not in seen_edges:
                    seen_edges.add(key)
                    edges.append({"src": key[0], "rel": key[1], "dst": key[2]})
        elif vkind == "edges":
            for e in vdata.get("items", []):
                key = (str(e.get("src")), str(e.get("rel")), str(e.get("dst")))
                if key not in seen_edges:
                    seen_edges.add(key)
                    edges.append({"src": key[0], "rel": key[1], "dst": key[2]})
        elif vkind == "chunks" and not facts:
            for ch in vdata.get("items", []):
                cid = str(ch.get("chunk_id") or "")
                if not cid or cid in seen_ids:
                    continue
                seen_ids.add(cid)
                loc_obj = json.loads(str(ch.get("locator_json") or "{}"))
                anc_obj = json.loads(str(ch.get("anchor_json") or "{}"))
                ad_kind = "design" if "unit_id" in loc_obj else ("code" if "path" in loc_obj else "doc")
                loc_s, ver_s = extract_version_and_locator(ad_kind, loc_obj, anc_obj)
                txt = str(ch.get("text") or "")
                facts.append(
                    CitedFact(
                        id=cid,
                        node_type="chunk",
                        label=str(ch.get("source") or ""),
                        summary=txt.splitlines()[0][:120] if txt else "",
                        confidence="heuristic",
                        evidence=(
                            EvidencePin(
                                source=str(ch.get("source") or ""),
                                kind=ad_kind,
                                locator=loc_s,
                                version=ver_s,
                                excerpt=txt[:400],
                            ),
                        ),
                    )
                )

    return AnswerPacket(
        question=question,
        kb=kb,
        synced_at=synced_at,
        store_fingerprint=store_fingerprint,
        sync_mode=sync_mode,
        sync_fetched=tuple(sync_fetched or []),
        facts=tuple(facts),
        edges=tuple(edges),
        warnings=tuple(warnings or []),
        unverified_badge=unverified_badge,
    )


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ").strip()


def render_answer_markdown(packet: AnswerPacket) -> str:
    lines: list[str] = [
        f"# KAG Wiki 응답: {packet.question}",
        "",
        "## 1. 핵심 결과 (DB Query Summary)",
        f"- KB: `{packet.kb}` | 지문: `{packet.store_fingerprint or 'unknown'}`",
        f"- 동기화: `mode={packet.sync_mode}` | 시각: `{packet.synced_at or 'n/a'}` | 갱신 소스: `{', '.join(packet.sync_fetched) or 'none(fresh)'}`",
        f"- 조회 건수: 근거 사실 **{len(packet.facts)}건**, 관계 경로 **{len(packet.edges)}건**",
        "",
        "## 2. 근거 명세표 (Provenance Table)",
        "| 신뢰도 | ID (타입) | 출처 (Repo/Space) | 위치 (파일:라인/조항/노드) | 버전·커밋 해시 | 요약 |",
        "|---|---|---|---|---|---|",
    ]
    if not packet.facts:
        lines.append(
            f"| `{packet.unverified_badge}` | - | - | - | - | 일치하는 근거를 찾지 못했습니다 ({packet.unverified_badge}). |"
        )
    else:
        for f in packet.facts:
            badge = "[confirmed]" if f.confidence == "confirmed" else f"[heuristic:{packet.unverified_badge}]"
            if f.evidence:
                for ev in f.evidence:
                    lines.append(
                        f"| `{badge}` | `{_cell(f.id)}` ({_cell(f.node_type)}) | `{_cell(ev.source)}` | "
                        f"`{_cell(ev.locator)}` | `{_cell(ev.version)}` | {_cell(f.summary or f.label)} |"
                    )
            else:
                lines.append(
                    f"| `{packet.unverified_badge}` | `{_cell(f.id)}` ({_cell(f.node_type)}) | - | - | - | "
                    f"{_cell(f.summary or f.label)} |"
                )

    lines.extend(["", "## 3. 관계 경로 (Cross-Repo / Graph Edges)"])
    if not packet.edges:
        lines.append("- 연결된 관계 경로 없음")
    else:
        for e in packet.edges[:20]:
            lines.append(f"- `{e['src']}` --`{e['rel']}`--> `{e['dst']}`")

    lines.extend(["", "## 4. 원문 발췌 (Verified Excerpts)"])
    shown_excerpts = 0
    for f in packet.facts:
        for ev in f.evidence[:1]:
            if ev.excerpt:
                shown_excerpts += 1
                lines.append(f"- **`{ev.locator}`** (`{ev.version}`):")
                for eln in ev.excerpt.splitlines()[:6]:
                    lines.append(f"  > {eln}")
    if shown_excerpts == 0:
        lines.append("- 발췌 본문 없음 (`query.py --plan` 또는 원문 파일 직접 확인)")

    lines.extend(["", "## 5. 미확인 · 주의사항 (Unverified / Drift Notes)"])
    if packet.warnings:
        for w in packet.warnings:
            lines.append(f"- {w}")
    elif not packet.facts:
        lines.append(f"- 검색 결과가 없어 본 질문의 답은 **{packet.unverified_badge}** 상태입니다.")
    else:
        has_heu = any(f.confidence != "confirmed" for f in packet.facts)
        if has_heu:
            lines.append(
                f"- `[heuristic:{packet.unverified_badge}]` 행은 아직 `kb-reviewer`의 독립 검토·승격 전이므로 확정 근거로 단정하지 마세요."
            )
        else:
            lines.append("- 조회된 모든 근거 행이 `confirmed` 상태이며 최신 커밋/버전 해시와 연결되어 있습니다.")
    return "\n".join(lines) + "\n"


_BADGE_RE = re.compile(r"(\[confirmed\]|\[heuristic:[^\]]+\]|미확인)")
_VERSION_PIN_RE = re.compile(r"(git:[0-9a-f]{7,}|rev:[^\s`|)]+|effective:\d{4}-\d{2}-\d{2}|@v[A-Za-z0-9._-]+|sha:[0-9a-f]{7,}|img:[0-9a-f]{7,})")


def validate_ai_response_markdown(md_text: str) -> tuple[bool, list[str]]:
    """Verify an AI-generated reply complies with the standardized provenance format."""
    errors: list[str] = []
    if not md_text.strip():
        return False, ["empty response"]
    if not _BADGE_RE.search(md_text):
        errors.append("missing confidence badge ([confirmed] / [heuristic:미확인] / 미확인)")
    if not _VERSION_PIN_RE.search(md_text) and "일치하는 근거를 찾지 못했습니다" not in md_text:
        errors.append("missing commit/version pin (git:/rev:/effective:/@v/sha:)")
    return len(errors) == 0, errors
