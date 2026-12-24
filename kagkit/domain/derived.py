"""Pure helpers for derived index tables (term_rule, chunk_node_rule, tokenization)."""

from __future__ import annotations

import hashlib
import json
import re
from collections import Counter
from collections.abc import Mapping
from typing import Any

from kagkit.domain.alignment import OWN_WORDS
from kagkit.domain.model import Rows
from kagkit.domain.node_id import search_text
from kagkit.domain.pack_schema import Pack
from kagkit.domain.themes import parts

_WORD_RE = re.compile(r"[A-Za-z0-9가-힣_]+")
_CAMEL_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")


def split_identifier(name: str) -> list[str]:
    """Split camelCase / snake_case / dotted / hyphenated identifier into lowercase tokens."""
    pieces: list[str] = []
    for chunk in re.split(r"[_\-./:\s]+", name):
        if not chunk:
            continue
        sub = _CAMEL_RE.sub(" ", chunk).split()
        for s in sub:
            low = s.lower()
            if len(low) >= 2:
                pieces.append(low)
    return pieces


def words_for_groups(row: Mapping[str, Any]) -> set[str]:
    """The words by which a wide search finds this row: those that `themes.find_themes` takes out of its name and its text."""
    return parts(f"{search_text(str(row['id']))} {row['label']} {row['summary']}")


def tokenize_text(text: str) -> list[str]:
    """Tokenize free text into lowercase unicode words (preserving Korean syllables)."""
    tokens: list[str] = []
    for m in _WORD_RE.finditer(text):
        word = m.group(0)
        low = word.lower()
        tokens.append(low)
        if "_" in word or _CAMEL_RE.search(word):
            for piece in split_identifier(word):
                if piece != low:
                    tokens.append(piece)
    return tokens


def node_id_tokens(node_id: str) -> str:
    return " ".join(split_identifier(search_text(node_id)))


def row_words(rows: Rows, *, reviewed: bool) -> dict[str, str]:
    """Node -> the everyday words recorded for just this row, either the reviewed ones or the others.

    They are indexed apart: an unreviewed word may help to find a row, and nothing more.
    """
    terms: dict[str, list[str]] = {}
    for term in rows.table("term"):
        if term["concept"].startswith(OWN_WORDS) and (term["confidence"] == "confirmed") == reviewed:
            terms.setdefault(term["concept"], []).append(term["term"])
    return {
        link["node_id"]: " ".join(terms[link["concept"]])
        for link in rows.table("node_concept") if link["concept"] in terms
    }


def is_searchable(node: dict[str, Any], pack: Pack) -> bool:
    """Bookkeeping of the tools (gaps, source indexes) is not a fact, so a search never offers it."""
    spec = pack.node_types.get(node["type"])
    return spec is None or spec.writer != "tool-only"


def derive_term_rules(rows: Rows, pack: Pack) -> list[dict[str, str]]:
    """Derive non-committed `term_rule` rows from pack `terms.toml` rules."""
    out: dict[tuple[str, str, str], dict[str, str]] = {}
    nodes = [n for n in rows.table("node") if is_searchable(n, pack)]
    for rule in pack.term_rules:
        allowed_types = set(rule.node_types)
        for node in nodes:
            if allowed_types and "*" not in allowed_types and node["type"] not in allowed_types:
                continue
            terms: list[str] = []
            if rule.kind == "identifier_split":
                terms.extend(split_identifier(node["label"]))
                terms.extend(split_identifier(search_text(node["id"])))
            elif rule.kind == "title_words":
                for tok in tokenize_text(node["label"]):
                    if len(tok) >= 2:
                        terms.append(tok)
            elif rule.kind == "field_value" and rule.field_name:
                try:
                    attrs = json.loads(node["attrs_json"] or "{}")
                except ValueError:
                    attrs = {}
                val = attrs.get(rule.field_name)
                if isinstance(val, str) and val.strip():
                    terms.append(val.strip().lower())
                    terms.extend(split_identifier(val))
            for t in terms:
                key = (t, node["id"], rule.kind)
                out[key] = {"term": t, "node_id": node["id"], "rule_kind": rule.kind}
    return [out[k] for k in sorted(out)]


def derive_chunk_node_rules(rows: Rows, pack: Pack) -> list[dict[str, str]]:
    """Derive literal-mention links between chunks and nodes."""
    candidates: list[tuple[str, str, str]] = []
    for node in rows.table("node"):
        if not is_searchable(node, pack):
            continue
        label = node["label"].strip()
        if len(label) >= 3:
            candidates.append((label, label.lower(), node["id"]))
        try:
            attrs = json.loads(node["attrs_json"] or "{}")
        except ValueError:
            attrs = {}
        symbol = attrs.get("symbol")
        if isinstance(symbol, str) and len(symbol.strip()) >= 3 and symbol.strip() != label:
            candidates.append((symbol.strip(), symbol.strip().lower(), node["id"]))

    # A name (three letters or more, see above) only stands in a text that holds all its pieces of three. Each waits
    # at the piece that the fewest names have, so a text is compared with few of them.
    pieces = [_pieces(low) for _, low, _ in candidates]
    common = Counter(piece for found in pieces for piece in found)
    waiting: dict[str, list[int]] = {}
    for at, found in enumerate(pieces):
        waiting.setdefault(min(found, key=lambda piece: (common[piece], piece)), []).append(at)

    seen: dict[tuple[str, str], dict[str, str]] = {}
    for chunk in rows.table("chunk"):
        text_low = chunk["text"].lower()
        cid = chunk["chunk_id"]
        for at in sorted(at for piece in waiting.keys() & _pieces(text_low) for at in waiting[piece]):
            literal, literal_low, nid = candidates[at]
            if literal_low in text_low:
                seen.setdefault((cid, nid), {"chunk_id": cid, "node_id": nid, "matched_literal": literal})
    return [seen[k] for k in sorted(seen)]


def _pieces(text: str) -> set[str]:
    return {text[i : i + 3] for i in range(len(text) - 2)}


def chunk_title(chunk: dict[str, Any]) -> str:
    """The heading, symbol, article or unit title a chunk stands under; "" when it has none."""
    locator = json.loads(chunk["locator_json"])
    if locator.get("symbol"):
        symbol = str(locator["symbol"])
        return " ".join([symbol, *split_identifier(symbol)])
    if locator.get("article"):
        return " ".join(str(locator.get(k) or "") for k in ("act", "article", "title")).strip()
    if locator.get("section"):
        return "" if locator["section"] == "root" else str(locator["section"])
    first = chunk["text"].split("\n", 1)[0]
    return first[2:].strip() if first.startswith("# ") else ""


# Raise when the derived tables change: a database built by other code then reads as stale.
INDEX_VERSION = 10


def compute_fingerprint(pack_fingerprint: str, dump_fingerprint: str) -> str:
    h = hashlib.sha256()
    h.update(f"index:{INDEX_VERSION}\n".encode("utf-8"))
    h.update(b"pack:")
    h.update(pack_fingerprint.encode("utf-8"))
    h.update(b"\ndump:")
    h.update(dump_fingerprint.encode("utf-8"))
    h.update(b"\n")
    return h.hexdigest()


def bm25_rank(
    query_terms: list[str],
    docs: list[tuple[str, list[str]]],
    k1: float = 1.2,
    b: float = 0.75,
) -> list[tuple[str, float]]:
    """Pure-Python Okapi BM25 ranking over tokenized `(doc_id, tokens)` pairs.

    Supports prefix matching (`word*`) to mirror SQLite FTS5 prefix queries.
    """
    import math
    from collections import Counter

    if not query_terms or not docs:
        return []
    q_unique: list[str] = []
    seen_q: set[str] = set()
    for t in query_terms:
        low = t.lower().strip()
        if low and low not in seen_q:
            seen_q.add(low)
            q_unique.append(low)
    if not q_unique:
        return []

    doc_counters: list[tuple[str, Counter[str], int]] = []
    total_len = 0
    for doc_id, tokens in docs:
        c = Counter(tok.lower() for tok in tokens)
        dlen = sum(c.values())
        doc_counters.append((doc_id, c, dlen))
        total_len += dlen
    n_docs = len(docs)
    avgdl = (total_len / n_docs) if n_docs > 0 else 1.0

    # Document frequency per query prefix.
    df: dict[str, int] = {}
    match_counts: dict[tuple[str, str], int] = {}
    for q in q_unique:
        count_df = 0
        for doc_id, c, _ in doc_counters:
            tf = sum(v for tok, v in c.items() if tok == q or tok.startswith(q))
            if tf > 0:
                count_df += 1
                match_counts[(doc_id, q)] = tf
        df[q] = count_df

    scores: list[tuple[str, float]] = []
    for doc_id, _, dlen in doc_counters:
        score = 0.0
        for q in q_unique:
            tf = match_counts.get((doc_id, q), 0)
            if tf == 0:
                continue
            nq = df[q]
            idf = math.log((n_docs - nq + 0.5) / (nq + 0.5) + 1.0)
            denom = tf + k1 * (1.0 - b + b * (dlen / max(avgdl, 1e-9)))
            score += idf * ((tf * (k1 + 1.0)) / max(denom, 1e-9))
        if score > 0.0:
            scores.append((doc_id, score))

    scores.sort(key=lambda pair: (-pair[1], pair[0]))
    return scores
