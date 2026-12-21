"""Pure term alignment and Korean particle stripping (no vectors)."""

from __future__ import annotations

import re
from collections import defaultdict, deque

from kagkit.domain.model import Rows

# Ordered longest-first so multi-syllable particles strip before single-syllable ones.
KOREAN_PARTICLES: tuple[str, ...] = (
    "에서",
    "으로",
    "까지",
    "부터",
    "처럼",
    "보다",
    "라면",
    "이면",
    "하면",
    "은",
    "는",
    "이",
    "가",
    "을",
    "를",
    "에",
    "로",
    "와",
    "과",
    "의",
    "도",
    "만",
    "서",
    "야",
)

_TOKEN_RE = re.compile(r"[A-Za-z0-9가-힣_]+")


def strip_korean_particle(token: str) -> str:
    """Strip one trailing Korean particle when the stem stays at least 2 chars."""
    low = token.lower()
    for p in KOREAN_PARTICLES:
        if low.endswith(p) and len(low) - len(p) >= 2:
            return low[: -len(p)]
    return low


def tokenize_question(question: str) -> list[str]:
    """Extract normalized lowercase tokens with trailing Korean particles stripped."""
    tokens: list[str] = []
    seen: set[str] = set()
    for m in _TOKEN_RE.finditer(question):
        raw = m.group(0).lower()
        stem = strip_korean_particle(raw)
        for cand in (raw, stem):
            if cand and cand not in seen:
                seen.add(cand)
                tokens.append(cand)
    return tokens


def expand_terms(
    question: str,
    rows: Rows,
    term_rules: list[dict[str, str]] | None = None,
    *,
    use_alignment: bool = True,
) -> tuple[list[str], set[str]]:
    """Expand question tokens using exact term/concept/synonym/isA matches.

    Returns `(search_terms, matched_node_ids)`.
    If `use_alignment` is False or no term matches, returns plain question tokens.
    """
    base_tokens = tokenize_question(question)
    if not use_alignment or not base_tokens:
        return base_tokens, set()

    term_to_concepts: dict[str, set[str]] = defaultdict(set)
    concept_to_terms: dict[str, set[str]] = defaultdict(set)
    for t in rows.table("term"):
        tl = t["term"].lower()
        ck = t["concept"]
        term_to_concepts[tl].add(ck)
        concept_to_terms[ck].add(tl)
    for c in rows.table("concept"):
        phrase = c["phrase"].lower().strip()
        if phrase:
            term_to_concepts[phrase].add(c["key"])
            concept_to_terms[c["key"]].add(phrase)

    synonyms: dict[str, set[str]] = defaultdict(set)
    isa_children: dict[str, set[str]] = defaultdict(set)
    for cr in rows.table("concept_rel"):
        if cr["rel"] == "synonym":
            synonyms[cr["src"]].add(cr["dst"])
            synonyms[cr["dst"]].add(cr["src"])
        elif cr["rel"] == "isA":
            # src isA dst => src is a child of dst
            isa_children[cr["dst"]].add(cr["src"])

    # Exact token match -> concepts.
    seed_concepts: set[str] = set()
    for tok in base_tokens:
        if tok in term_to_concepts:
            seed_concepts.update(term_to_concepts[tok])

    # Expand concepts through synonym and transitive isA children.
    expanded_concepts: set[str] = set(seed_concepts)
    q: deque[str] = deque(seed_concepts)
    while q:
        cur = q.popleft()
        for nxt in synonyms.get(cur, ()):
            if nxt not in expanded_concepts:
                expanded_concepts.add(nxt)
                q.append(nxt)
        for child in isa_children.get(cur, ()):
            if child not in expanded_concepts:
                expanded_concepts.add(child)
                q.append(child)

    expanded_terms: list[str] = list(base_tokens)
    seen_terms: set[str] = set(base_tokens)

    for ck in sorted(expanded_concepts):
        for cand in [ck, *sorted(concept_to_terms.get(ck, ()))]:
            for sub in _TOKEN_RE.findall(cand.lower()):
                if sub and sub not in seen_terms:
                    seen_terms.add(sub)
                    expanded_terms.append(sub)

    matched_nodes: set[str] = set()
    for nc in rows.table("node_concept"):
        if nc["concept"] in expanded_concepts:
            matched_nodes.add(nc["node_id"])

    if term_rules:
        rule_lookup: dict[str, set[str]] = defaultdict(set)
        for tr in term_rules:
            rule_lookup[tr["term"].lower()].add(tr["node_id"])
        for tok in list(expanded_terms):
            if tok in rule_lookup:
                matched_nodes.update(rule_lookup[tok])

    return expanded_terms, matched_nodes
