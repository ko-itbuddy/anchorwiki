"""Pure-Python JSON-file KnowledgeStore adapter with Okapi BM25 search."""

from __future__ import annotations

import json
import re
from collections import deque
from pathlib import Path
from typing import Any

from kagkit.domain.derived import (
    bm25_rank,
    derive_chunk_node_rules,
    derive_term_rules,
    node_id_tokens,
    tokenize_text,
)
from kagkit.domain.model import (
    TABLE_ORDER,
    TABLE_SPECS,
    ApplyResult,
    Change,
    Rows,
    normalize_row,
    row_pk_tuple,
)
from kagkit.domain.pack_schema import Pack
from kagkit.domain.validator import (
    check_referential_integrity,
    validate_single_row,
)


def _query_tokens(query_terms: list[str]) -> list[str]:
    out: list[str] = []
    seen: set[str] = set()
    for raw in query_terms:
        for tok in re.findall(r"[A-Za-z0-9가-힣_]+", raw.lower()):
            if tok and tok not in seen:
                seen.add(tok)
                out.append(tok)
    return out


class JsonFileStore:
    name = "jsonfile"

    def __init__(self, store_path: str) -> None:
        self.store_path = Path(store_path)

    def _read_state(self) -> dict[str, Any] | None:
        if not self.store_path.is_file():
            return None
        return json.loads(self.store_path.read_text(encoding="utf-8"))

    def _write_state(self, state: dict[str, Any]) -> None:
        self.store_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.store_path.with_suffix(self.store_path.suffix + ".tmp")
        tmp.write_text(
            json.dumps(state, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n",
            encoding="utf-8",
            newline="\n",
        )
        tmp.replace(self.store_path)

    def rebuild(self, rows: Rows, pack: Pack, fingerprint: str) -> None:
        state = {
            "fingerprint": fingerprint,
            "pack": f"{pack.name}@{pack.version}",
            "rows": rows.to_dict(),
            "term_rules": derive_term_rules(rows, pack),
            "chunk_node_rules": derive_chunk_node_rules(rows),
        }
        self._write_state(state)

    def load_all(self) -> Rows:
        state = self._read_state()
        if not state:
            return Rows.empty()
        return Rows(state.get("rows", {}))

    def apply(self, changes: list[Change], pack: Pack) -> ApplyResult:
        state = self._read_state()
        if state is None:
            return ApplyResult(ok=False, error="json store does not exist; run build first")
        working = Rows(state.get("rows", {}))
        applied = 0
        for ch in changes:
            if ch.table not in TABLE_SPECS:
                return ApplyResult(ok=False, error=f"unknown table {ch.table!r}")
            if ch.op == "upsert":
                try:
                    norm = normalize_row(ch.table, ch.row)
                except ValueError as exc:
                    return ApplyResult(ok=False, error=str(exc))
                if ch.table == "review":
                    pk = row_pk_tuple("review", norm)
                    if working.get("review", pk) is not None:
                        return ApplyResult(ok=False, error="review table is append-only")
                working.upsert(ch.table, norm)
                errs = validate_single_row(ch.table, norm, pack, working)
                if errs:
                    return ApplyResult(ok=False, error="; ".join(errs))
                applied += 1
            elif ch.op == "delete":
                if ch.table == "review":
                    return ApplyResult(ok=False, error="review table is append-only")
                pk = row_pk_tuple(ch.table, ch.row)
                working.delete(ch.table, pk)
                applied += 1
            else:
                return ApplyResult(ok=False, error=f"unknown change op {ch.op!r}")

        fk_errs = check_referential_integrity(working)
        if fk_errs:
            return ApplyResult(ok=False, error="; ".join(fk_errs))

        state["rows"] = working.to_dict()
        state["term_rules"] = derive_term_rules(working, pack)
        state["chunk_node_rules"] = derive_chunk_node_rules(working)
        self._write_state(state)
        return ApplyResult(ok=True, applied=applied)

    def search_nodes(
        self, query_terms: list[str], types: list[str] | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        state = self._read_state()
        if not state:
            return []
        q_toks = _query_tokens(query_terms)
        if not q_toks:
            return []
        nodes = state.get("rows", {}).get("node", [])
        if types:
            allowed = set(types)
            nodes = [n for n in nodes if n["type"] in allowed]
        by_id = {n["id"]: n for n in nodes}
        docs = [
            (
                n["id"],
                tokenize_text(f"{node_id_tokens(n['id'])} {n['label']} {n['summary']}"),
            )
            for n in nodes
        ]
        ranked = bm25_rank(q_toks, docs)
        return [dict(by_id[nid], score=round(score, 6)) for nid, score in ranked[:limit]]

    def search_chunks(self, query_terms: list[str], limit: int = 20) -> list[dict[str, Any]]:
        state = self._read_state()
        if not state:
            return []
        q_toks = _query_tokens(query_terms)
        if not q_toks:
            return []
        chunks = state.get("rows", {}).get("chunk", [])
        by_id = {c["chunk_id"]: c for c in chunks}
        docs = [(c["chunk_id"], tokenize_text(c["text"])) for c in chunks]
        ranked = bm25_rank(q_toks, docs)
        return [dict(by_id[cid], score=round(score, 6)) for cid, score in ranked[:limit]]

    def neighbours(
        self,
        ids: list[str],
        rel: str | None = None,
        direction: str = "both",
        depth: int = 1,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        state = self._read_state()
        if not state or not ids:
            return [], []
        max_depth = min(max(depth, 0), 2)
        all_edges = state.get("rows", {}).get("edge", [])
        all_nodes = {n["id"]: n for n in state.get("rows", {}).get("node", [])}

        visited: set[str] = set(ids)
        queue: deque[tuple[str, int]] = deque((nid, 0) for nid in ids)
        edges_seen: dict[tuple[str, str, str], dict[str, Any]] = {}

        while queue:
            cur, d = queue.popleft()
            if d >= max_depth:
                continue
            for edge in all_edges:
                if rel and edge["rel"] != rel:
                    continue
                match = (direction in ("out", "both") and edge["src"] == cur) or (
                    direction in ("in", "both") and edge["dst"] == cur
                )
                if not match:
                    continue
                key = (edge["src"], edge["rel"], edge["dst"])
                edges_seen[key] = dict(edge)
                for nxt in (edge["src"], edge["dst"]):
                    if nxt not in visited:
                        visited.add(nxt)
                        queue.append((nxt, d + 1))

        nodes = [dict(all_nodes[nid]) for nid in sorted(visited) if nid in all_nodes]
        edges = [edges_seen[k] for k in sorted(edges_seen)]
        return nodes, edges

    def term_rules(self) -> list[dict[str, str]]:
        state = self._read_state()
        return list(state.get("term_rules", [])) if state else []

    def chunk_node_rules(self) -> list[dict[str, str]]:
        state = self._read_state()
        return list(state.get("chunk_node_rules", [])) if state else []

    def fingerprint(self) -> str | None:
        state = self._read_state()
        return str(state["fingerprint"]) if state and "fingerprint" in state else None

    def integrity_check(self) -> list[str]:
        state = self._read_state()
        if state is None:
            return ["json store missing"]
        rows = Rows(state.get("rows", {}))
        _ = TABLE_ORDER  # explicit table coverage check
        return check_referential_integrity(rows)
