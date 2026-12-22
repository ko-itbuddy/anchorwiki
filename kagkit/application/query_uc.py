"""Deterministic logical-form query executor."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from typing import Any

from kagkit.application.fetch_uc import load_fetch_stamp
from kagkit.domain.alignment import (
    OWN_WORDS,
    Expansion,
    Named,
    content_words,
    expand,
    expand_terms,
    fitting,
    letter_pairs,
    nearest,
    rank,
    tokenize_question,
)
from kagkit.application.record_dates_uc import date_records
from kagkit.application.source_dates_uc import Cited, chunk_as_cited, date_citations
from kagkit.domain.decision import Standing, arranged, is_open, not_in_force, refuted_directly, standing
from kagkit.domain.decision import describe as describe_decision, stands_beside
from kagkit.domain.derived import compute_fingerprint
from kagkit.domain.freshness import require_fresh_fetch
from kagkit.domain.logical_form import QueryPlan, default_plan
from kagkit.domain.addresses import Address, address_note, rests_on
from kagkit.domain.answer_schema import grade_badge
from kagkit.domain.model import MODEL, PERSON, REFUTED, Anchor, DriftStatus, Locator, Rows, Source
from kagkit.domain.pack_schema import Pack
from kagkit.domain.redaction import mask_tree
from kagkit.domain.row_hash import format_row_key, row_key_for_row
from kagkit.domain.record_date import RecordDate, describe_record
from kagkit.domain.source_date import CHANGED, SourceDate, describe
from kagkit.ports.protocols import (
    Clock,
    DumpCodec,
    EvidenceAdapter,
    KnowledgeStore,
    SourceCache,
    WorkspaceFS,
)
from kagkit.ports.record_history import RecordHistory
from kagkit.ports.route_map import Readings


FOUND, NOTHING, UNDECIDED = "found", "nothing", "undecided"


@dataclass
class QueryOutcome:
    ok: bool
    exit_code: int
    question: str
    citations: list[str] = field(default_factory=list)
    bundle: dict[str, Any] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    rendered_text: str = ""
    result: str = FOUND  # or NOTHING, or UNDECIDED; a plan without a search step has always "found"
    widened: list[str] = field(default_factory=list)  # which words were searched as which others
    near: list[str] = field(default_factory=list)  # known words to ask with, when nothing matched


def _resolve_source(raw: dict[str, Any], kb_dir: str, fs: WorkspaceFS) -> Source:
    loc = str(raw["location"])
    resolved = loc if loc.startswith(("http://", "https://")) else fs.resolve_path(kb_dir, loc)
    return Source(
        name=str(raw["name"]),
        kind=str(raw["kind"]),
        location=resolved,
        main_branch=str(raw["main_branch"]) if raw["main_branch"] is not None else None,
        settings_json=str(raw["settings_json"]),
    )


def _node_attr_value(row: dict[str, Any], field_name: str) -> Any:
    if field_name in row:
        return row[field_name]
    if "attrs_json" in row:
        try:
            attrs = json.loads(row["attrs_json"] or "{}")
            return attrs.get(field_name)
        except ValueError:
            return None
    if "locator_json" in row:
        try:
            loc = json.loads(row["locator_json"] or "{}")
            if field_name in loc:
                return loc.get(field_name)
        except ValueError:
            pass
    if "anchor_json" in row:
        try:
            anc = json.loads(row["anchor_json"] or "{}")
            if field_name in anc:
                return anc.get(field_name)
        except ValueError:
            pass
    return None


def _compare(left: Any, op: str, right: Any) -> bool:
    if op in ("==", "="):
        return left == right
    if op == "!=":
        return left != right
    if left is None or right is None:
        return False
    if op == "<":
        return left < right
    if op == "<=":
        return left <= right
    if op == ">":
        return left > right
    if op == ">=":
        return left >= right
    if op == "contains":
        return str(right).lower() in str(left).lower()
    raise ValueError(f"unsupported filter op: {op!r}")


def _shortest_path(
    all_edges: list[dict[str, Any]], a_ids: list[str], b_ids: set[str], max_hops: int
) -> list[dict[str, Any]]:
    adj: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for e in all_edges:
        adj[e["src"]].append(e)
        adj[e["dst"]].append(e)
    q: deque[tuple[str, list[dict[str, Any]]]] = deque((s, []) for s in a_ids)
    visited: set[str] = set(a_ids)
    while q:
        cur, path = q.popleft()
        if cur in b_ids:
            return path
        if len(path) >= max_hops:
            continue
        for e in adj.get(cur, []):
            nxt = e["dst"] if e["src"] == cur else e["src"]
            if nxt not in visited:
                visited.add(nxt)
                q.append((nxt, path + [e]))
    return []


def _format_evidence_entry(
    ev: dict[str, Any],
    pack: Pack,
    src_map: dict[str, Source],
    adapters: dict[str, EvidenceAdapter],
    superseded: Mapping[tuple[str, int], str] | None = None,
) -> tuple[str, str]:
    """(adapter name, citation). `superseded` holds what a check of all evidence already found."""
    kind_spec = pack.evidence_kinds.get(ev["kind"])
    adapter_name = kind_spec.adapter if kind_spec else ev["kind"]
    adapter = adapters.get(adapter_name)
    loc = Locator(kind=adapter_name, data=json.loads(ev["locator_json"]))
    anc = Anchor(kind=adapter_name, data=json.loads(ev["anchor_json"]))
    if adapter is None:
        return ev["kind"], f"{ev['source']}:{ev['locator_json']}"
    cite = adapter.format(loc, anc)
    src = src_map.get(ev["source"])
    if superseded is not None:
        if new_cite := superseded.get((str(ev["row_key"]), int(ev["seq"]))):
            cite = f"{cite} [superseded -> {new_cite}]"
    elif src is not None:
        drift = adapter.is_current(src, loc, anc)
        if drift.status == DriftStatus.SUPERSEDED and drift.new_anchor is not None:
            new_cite = adapter.format(loc, drift.new_anchor)
            cite = f"{cite} [superseded -> {new_cite}]"
    return adapter_name, cite



def _graded(
    bundle: dict[str, Any], refuted: Collection[str], by_person: Collection[str], addresses: Collection[Address]
) -> dict[str, Any]:
    """The same results with `refuted` as the grade of what review refuted, and who confirmed the rest."""

    def grade(key: str, item: dict[str, Any]) -> dict[str, Any]:
        if key in refuted:
            return dict(item, confidence=REFUTED)
        return dict(item, confirmed_by=PERSON if key in by_person else MODEL) if item.get("confidence") == "confirmed" else item

    def mark(table: str, item: dict[str, Any]) -> dict[str, Any]:
        item = grade(row_key_for_row(table, item), item)
        rests = rests_on(item, addresses) if table == "edge" else []
        return dict(item, rests_on=rests) if rests else item

    marked = {}
    for name, data in bundle.items():
        data, kind = dict(data), data.get("kind")
        if kind in ("nodes", "graph"):
            data["items"] = [mark("node", n) for n in data.get("items", [])]
            if "edges" in data:
                data["edges"] = [mark("edge", e) for e in data["edges"]]
        elif kind == "edges":
            data["items"] = [mark("edge", e) for e in data.get("items", [])]
        elif kind == "sources":
            data["items"] = [
                grade(str(s.get("row_key") or ""), s) for s in data.get("items", [])
            ]
        marked[name] = data
    return marked


def _known_words(rows: Rows) -> set[str]:
    """Every word a question could name: terms, concepts and the names of rows."""
    return (
        {str(t["term"]) for t in rows.table("term")}
        | {str(c["phrase"]) for c in rows.table("concept") if c["phrase"]}
        | {str(n["label"]) for n in rows.table("node") if n["label"]}
    )


def _widened(named: list[Named], rows: Rows) -> list[str]:
    """`"typed words" as other words of the same concept`, for each concept a question named."""
    others: dict[str, list[str]] = defaultdict(list)
    for concept in rows.table("concept"):
        if not concept["key"].startswith(OWN_WORDS):
            others[concept["key"]].append(str(concept["phrase"]).lower())
    for term in rows.table("term"):
        if term["concept"] in others:
            others[term["concept"]].append(str(term["term"]))
    out = []
    for name in named:
        words = dict.fromkeys(w for c in sorted(name.concepts) for w in others.get(c, ()) if w and w != name.words.lower())
        if words:
            out.append(f'"{name.words}" as {", ".join(words)}')
    return list(dict.fromkeys(out))


class CitedEvidence(dict[str, list[dict[str, Any]]]):
    """Evidence rows by row key, read from the store when a row is cited."""

    def __init__(self, store: KnowledgeStore) -> None:
        super().__init__()
        self._store = store

    def get(self, key: str, default: Any = None) -> Any:
        if key not in self:
            self[key] = self._store.evidence(key)
        return self[key]


def execute_query(
    *,
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore,
    clock: Clock,
    pack: Pack,
    evidence_adapters: dict[str, EvidenceAdapter],
    kb_dir: str,
    dump_dir: str,
    question: str | None = None,
    plan: QueryPlan | None = None,
    use_alignment: bool = True,
    cache: SourceCache | None = None,
    check_store_fresh: bool = True,
    item_labels: dict[str, str] | None = None,
    superseded: Mapping[tuple[str, int], str] | None = None,
    with_dates: bool = False,
    records: RecordHistory | None = None,
    kept_records: Readings | None = None,
    refuted: Collection[str] = (),
    by_person: Collection[str] = (),
    addresses: Collection[Address] = (),
    decisions: Mapping[str, Standing] | None = None,
) -> QueryOutcome:
    """`refuted` rows that the store still holds are marked, come last and join no path."""
    if check_store_fresh:
        expected_fp = compute_fingerprint(pack.raw_fingerprint, codec.fingerprint(dump_dir))
        actual_fp = store.fingerprint()
        if actual_fp is None or actual_fp != expected_fp:
            return QueryOutcome(
                ok=False,
                exit_code=1,
                question=question or (plan.question if plan else ""),
                errors=["store is missing or stale; run build.py first"],
            )

    active_plan = plan or default_plan(question or "")
    rows = store.load_all(without=("evidence",))
    node_by_id = {n["id"]: n for n in rows.table("node")}
    chunk_by_id = {c["chunk_id"]: c for c in rows.table("chunk")}
    ev_by_key = CitedEvidence(store)
    src_map = {s["name"]: _resolve_source(s, kb_dir, fs) for s in rows.table("source")}
    term_rules = store.term_rules()
    # A link that review refuted does not come back because the text names the node.
    cn_rules = [r for r in store.chunk_node_rules() if row_key_for_row("chunk_node", r) not in refuted]
    cn_links = rows.table("chunk_node")

    chunk_to_nodes: dict[str, set[str]] = defaultdict(set)
    node_to_chunks: dict[str, set[str]] = defaultdict(set)
    for link in cn_links:
        chunk_to_nodes[link["chunk_id"]].add(link["node_id"])
        node_to_chunks[link["node_id"]].add(link["chunk_id"])
    for link in cn_rules:
        chunk_to_nodes[link["chunk_id"]].add(link["node_id"])
        node_to_chunks[link["node_id"]].add(link["chunk_id"])

    # Auto-prune cache if fetch stamp is newer than last prune.
    if cache is not None:
        stamp = load_fetch_stamp(fs, kb_dir)
        if stamp:
            newest = max(stamp.values())
            last_p = cache.last_pruned()
            if last_p is None or newest > last_p:
                def _is_servable(src_name: str, kind: str, anchor_json: str) -> bool:
                    src = src_map.get(src_name)
                    ad = evidence_adapters.get(kind)
                    if src is None or ad is None:
                        return False
                    try:
                        anc = Anchor(kind=kind, data=json.loads(anchor_json))
                    except ValueError:
                        return False
                    return ad.is_servable(src, anc, as_of=None)

                cache.prune(_is_servable)
                cache.mark_pruned(newest)

    env: dict[str, Any] = {}
    searched: list[str] = []
    named_words: list[Named] = []
    known = mask_tree(standing(rows, pack, refuted=refuted_directly(rows))) if decisions is None else decisions
    best: list[str] = []  # the best row in force of each search

    def value(row: dict[str, Any], name: str) -> Any:
        """A field as it stands now: a plan that asks for valid decisions must not get replaced ones."""
        item = known.get(str(row.get("id")))
        return (not_in_force(item) or item["state"]) if item and name == "state" else _node_attr_value(row, name)

    def in_order(items: list[dict[str, Any]], types: list[str] | None = None) -> list[dict[str, Any]]:
        """What holds first, then what is open, then what was replaced; with the successors the store has."""
        if not any(n["id"] in known for n in items):
            return items
        given = {n["id"]: n for n in items}
        there = {i for i in known if i in node_by_id and format_row_key("node", (i,)) not in refuted
                 and (not types or node_by_id[i]["type"] in types)}
        return [given.get(i) or dict(node_by_id[i], score=0.0) for i in arranged(given, known, there)]

    row_budget = pack.max_rows
    citations: list[str] = []
    seen_cites: set[str] = set()

    def add_cite(c: str) -> None:
        if c and c not in seen_cites:
            seen_cites.add(c)
            citations.append(c)

    def _check_fresh(src_names: list[str]) -> str | None:
        if not src_names:
            return None
        stamp = load_fetch_stamp(fs, kb_dir)
        fresh = require_fresh_fetch(sorted(set(src_names)), stamp, clock.now())
        return None if fresh.ok else fresh.message

    # Pre-check freshness if any step is Source or Drift.
    if any(s.op in ("Source", "Drift") for s in active_plan.steps):
        all_src_names = [s["name"] for s in rows.table("source")]
        if all_src_names:
            err = _check_fresh(all_src_names)
            if err:
                return QueryOutcome(
                    ok=False,
                    exit_code=4,
                    question=active_plan.question,
                    errors=[err],
                )

    for step in active_plan.steps:
        op = step.op
        args = step.args

        if op == "Seed":
            text = str(args.get("text", active_plan.question))
            types = [str(t) for t in args["types"]] if args.get("types") else None
            limit = min(int(args.get("limit", 10)), row_budget)
            words = expand(text, rows, term_rules) if use_alignment else Expansion(tokenize_question(text))
            chunk_hits = store.search_chunks([*words.typed, *words.added], limit=limit)
            named_words += words.named
            searched.append(text)

            def fit(ids: Collection[str]) -> set[str]:
                """Rows and chunks that hold enough of the question itself."""
                if not hasattr(store, "holders"):
                    return set(ids)
                subject = content_words(text)
                linked = {c for i in ids for c in node_to_chunks.get(i, ())}
                total, held = store.holders(subject, sorted({*ids, *linked}))
                through = {
                    word: (count, holding | {n for c in holding for n in chunk_to_nodes.get(c, ())})
                    for word, (count, holding) in held.items()
                }
                return fitting(subject, total, through, ids)

            def word_scores(terms: list[str]) -> dict[str, float]:
                """Rows found by their own words, or by a chunk that is linked to them."""
                found = {str(n["id"]): float(n["score"]) for n in store.search_nodes(terms, types=types, limit=row_budget)}
                for hit in store.search_chunks(terms, limit=limit):
                    for nid in chunk_to_nodes.get(hit["chunk_id"], ()):
                        if nid in node_by_id and (not types or node_by_id[nid]["type"] in types):
                            found[nid] = max(found.get(nid, 0.0), float(hit["score"]) * 0.8)
                return found

            named = {
                nid: weight for nid, weight in words.nodes.items()
                if nid in node_by_id and (not types or node_by_id[nid]["type"] in types)
            }
            confirmed = {nid for nid, node in node_by_id.items() if node["confidence"] == "confirmed"}
            typed, added = word_scores(words.typed), word_scores(words.added) if words.added else {}
            by_added = {c["chunk_id"] for c in store.search_chunks(words.added, limit=limit)} if words.added else set()
            pairs = letter_pairs(words.typed) if use_alignment else []
            alike = {str(n["id"]): float(n["score"]) for n in store.search_nodes(pairs, types=types, limit=row_budget)} if pairs else {}
            keep = fit({*typed, *(c["chunk_id"] for c in chunk_hits)}) | set(added) | set(named) | by_added
            chunk_hits = [c for c in chunk_hits if c["chunk_id"] in keep]
            scored = {nid: score for nid, score in rank(typed, added, named, confirmed, alike).items() if nid in keep}
            ranked = [
                dict(node_by_id[nid], score=round(score, 6))
                for nid, score in sorted(scored.items(), key=lambda item: (-item[1], item[0]))
                if nid in node_by_id
            ][:limit]
            # What is in force comes before what is superseded or refuted.
            in_force: list[dict[str, Any]] = []
            superseded_rows: list[dict[str, Any]] = []
            for n in ranked:
                rk = format_row_key("node", (n["id"],))
                is_sup = False
                for ev in ev_by_key.get(rk, []):
                    ks = pack.evidence_kinds.get(ev["kind"])
                    an = ks.adapter if ks else ev["kind"]
                    ad = evidence_adapters.get(an)
                    sr = src_map.get(ev["source"])
                    if superseded is not None:
                        if (rk, int(ev["seq"])) in superseded:
                            is_sup = True
                            break
                    elif ad is not None and sr is not None:
                        lc = Locator(kind=an, data=json.loads(ev["locator_json"]))
                        ac = Anchor(kind=an, data=json.loads(ev["anchor_json"]))
                        if ad.is_current(sr, lc, ac).status == DriftStatus.SUPERSEDED:
                            is_sup = True
                            break
                (superseded_rows if is_sup or rk in refuted else in_force).append(n)
            best += [str(n["id"]) for n in in_force[:1]]
            in_force = in_order(in_force, types)
            taken = {n["id"] for n in in_force}
            ranked = in_force + [n for n in superseded_rows if n["id"] not in taken]
            env[step.out] = {"kind": "nodes", "items": ranked, "chunk_hits": chunk_hits}

        elif op == "Expand":
            var_data = env[str(args["var"])]
            seed_ids = [r["id"] for r in var_data.get("items", []) if "id" in r]
            rel = str(args["rel"]) if args.get("rel") else None
            direction = str(args.get("dir", "both"))
            depth = min(int(args.get("depth", 1)), 2)
            nodes, edges = store.neighbours(seed_ids, rel=rel, direction=direction, depth=depth)
            out_graph: dict[str, Any] = {
                "kind": "graph",
                "items": in_order(nodes[:row_budget]),
                "edges": edges[:row_budget],
            }
            if not seed_ids and var_data.get("chunk_hits"):
                out_graph["chunk_hits"] = list(var_data.get("chunk_hits", []))
            env[step.out] = out_graph

        elif op == "Path":
            a_ref = str(args["a"])
            b_ref = str(args["b"])
            if a_ref in env:
                a_ids = [r["id"] for r in env[a_ref].get("items", []) if "id" in r]
            else:
                a_ids = [a_ref] if a_ref in node_by_id else []
            if b_ref in env:
                b_ids = {r["id"] for r in env[b_ref].get("items", []) if "id" in r}
            else:
                b_ids = {b_ref} if b_ref in node_by_id else set()
            max_hops = min(int(args.get("max", 4)), 4)
            sound_edges = [e for e in rows.table("edge") if row_key_for_row("edge", e) not in refuted]
            path_edges = _shortest_path(sound_edges, a_ids, b_ids, max_hops)
            env[step.out] = {"kind": "edges", "items": path_edges[:row_budget]}

        elif op == "Chunks":
            var_data = env[str(args["var"])]
            collected: dict[str, dict[str, Any]] = {}
            for item in var_data.get("items", []):
                nid = item.get("id")
                if not nid:
                    continue
                for cid in node_to_chunks.get(nid, ()):
                    ch = chunk_by_id.get(cid)
                    if ch is not None:
                        collected.setdefault(cid, ch)
            if not collected:
                labels = [str(r.get("label", "")) for r in var_data.get("items", []) if r.get("label")]
                if labels:
                    for ch in store.search_chunks(labels, limit=10):
                        collected.setdefault(ch["chunk_id"], ch)
            # Also include direct chunk hits from Seed when present.
            for ch in var_data.get("chunk_hits", []):
                collected.setdefault(ch["chunk_id"], ch)
            # Docs-only fallback: when there are no node seeds or linked chunks,
            # search chunks directly using the plan question.
            if not collected and active_plan.question.strip() and active_plan.question not in searched:
                q_terms, _ = expand_terms(
                    active_plan.question, rows, term_rules, use_alignment=use_alignment
                )
                q_limit = min(int(args.get("limit", 10)), row_budget)
                for ch in store.search_chunks(q_terms, limit=q_limit):
                    collected.setdefault(ch["chunk_id"], ch)
            env[step.out] = {
                "kind": "chunks",
                "items": list(collected.values())[:row_budget],
            }

        elif op == "Filter":
            var_data = env[str(args["var"])]
            field_name = str(args["field"])
            cmp_op = str(args["op"])
            target = args["value"]
            filtered = [
                r
                for r in var_data.get("items", [])
                if _compare(value(r, field_name), cmp_op, target)
            ]
            env[step.out] = {"kind": var_data.get("kind", "items"), "items": filtered[:row_budget]}

        elif op == "Sort":
            var_data = env[str(args["var"])]
            field_name = str(args["field"])
            reverse = bool(args.get("desc", False))
            items = sorted(
                var_data.get("items", []),
                key=lambda r: (
                    value(r, field_name) is None,
                    str(value(r, field_name) or ""),
                ),
                reverse=reverse,
            )
            env[step.out] = {"kind": var_data.get("kind", "items"), "items": items[:row_budget]}

        elif op == "Count":
            var_data = env[str(args["var"])]
            by = args.get("by")
            items = var_data.get("items", [])
            if by:
                counts: dict[str, int] = defaultdict(int)
                for r in items:
                    counts[str(value(r, str(by)))] += 1
                env[step.out] = {"kind": "counts", "items": [{"group": k, "count": v} for k, v in sorted(counts.items())]}
            else:
                env[step.out] = {"kind": "counts", "items": [{"count": len(items)}]}

        elif op == "Source":
            var_data = env[str(args["var"])]
            limit = min(int(args.get("context", 5)), row_budget)
            snippets: list[dict[str, Any]] = []
            for item in var_data.get("items", [])[:limit]:
                if "id" in item:
                    rk = format_row_key("node", (item["id"],))
                    evs = ev_by_key.get(rk, [])
                    for ev in evs[:limit]:
                        kind_spec = pack.evidence_kinds.get(ev["kind"])
                        ad_name = kind_spec.adapter if kind_spec else ev["kind"]
                        ad = evidence_adapters.get(ad_name)
                        src = src_map.get(ev["source"])
                        if ad is None or src is None:
                            continue
                        loc = Locator(kind=ad_name, data=json.loads(ev["locator_json"]))
                        anc = Anchor(kind=ad_name, data=json.loads(ev["anchor_json"]))
                        cite_text = ""
                        read_error = ""
                        cache_key = f"{src.name}|{ad_name}|{anc.anchor_id()}|{anc.data.get('blob_sha', '')}|{loc.key()}"
                        pol = ad.cache_policy(src, loc)
                        loc_path = str(
                            loc.data.get("path")
                            or loc.data.get("doc_id")
                            or loc.data.get("file")
                            or loc.data.get("url")
                            or ""
                        )
                        if cache is not None and pol.allowed:
                            cached = cache.get(cache_key, loc_path)
                            if cached is not None:
                                cite_text = cached
                        if not cite_text:
                            try:
                                full_text, cite_text = ad.read_full(src, loc, anc)
                                if cache is not None and pol.allowed:
                                    cache.put(
                                        cache_key,
                                        loc_path,
                                        cite_text,
                                        {
                                            "source": src.name,
                                            "kind": ad_name,
                                            "anchor_json": anc.to_json(),
                                            "locator_path": loc_path,
                                        },
                                        full_text=full_text,
                                    )
                            except Exception as exc:  # noqa: BLE001
                                read_error = str(exc)
                                cite_text = ""
                        _, cite = _format_evidence_entry(ev, pack, src_map, evidence_adapters, superseded)
                        add_cite(cite)
                        snippets.append(
                            {
                                "id": item["id"],
                                "row_key": rk,
                                "seq": int(ev["seq"]),
                                "label": item.get("label", ""),
                                "confidence": item.get("confidence", "heuristic"),
                                "citation": cite,
                                "text": cite_text,
                                "read_error": read_error,
                            }
                        )
            # Docs-only fallback: if no node snippets were gathered, surface chunk hits.
            if not snippets:
                fallback_chunks = [
                    it for it in var_data.get("items", []) if "chunk_id" in it
                ] or list(var_data.get("chunk_hits", []))
                for ch in fallback_chunks[:limit]:
                    src_name = str(ch.get("source", ""))
                    src = src_map.get(src_name)
                    cite = str(ch["chunk_id"])
                    if src is not None:
                        kind_spec = pack.evidence_kinds.get(src.kind)
                        ad_name = kind_spec.adapter if kind_spec else src.kind
                        ad = evidence_adapters.get(ad_name)
                        if ad is not None:
                            loc = Locator(kind=ad_name, data=json.loads(ch["locator_json"]))
                            anc = Anchor(kind=ad_name, data=json.loads(ch["anchor_json"]))
                            cite = ad.format(loc, anc)
                    add_cite(cite)
                    snippets.append(
                        {
                            "id": ch["chunk_id"],
                            "label": src_name,
                            "confidence": "heuristic",
                            "citation": cite,
                            "text": str(ch.get("text", "")),
                        }
                    )
            env[step.out] = {"kind": "sources", "items": snippets}

        elif op == "Drift":
            var_data = env[str(args["var"])]
            drifts: list[dict[str, Any]] = []
            for item in var_data.get("items", []):
                if "id" not in item:
                    continue
                rk = format_row_key("node", (item["id"],))
                for ev in ev_by_key.get(rk, []):
                    kind_spec = pack.evidence_kinds.get(ev["kind"])
                    ad_name = kind_spec.adapter if kind_spec else ev["kind"]
                    ad = evidence_adapters.get(ad_name)
                    src = src_map.get(ev["source"])
                    if ad is None or src is None:
                        continue
                    loc = Locator(kind=ad_name, data=json.loads(ev["locator_json"]))
                    anc = Anchor(kind=ad_name, data=json.loads(ev["anchor_json"]))
                    d = ad.is_current(src, loc, anc)
                    cite = ad.format(loc, anc)
                    new_cite = (
                        ad.format(d.new_locator or loc, d.new_anchor)
                        if d.new_anchor is not None
                        else ""
                    )
                    drifts.append(
                        {
                            "row_key": rk,
                            "citation": cite,
                            "status": d.status.value,
                            "detail": d.detail,
                            "new_anchor": new_cite,
                        }
                    )
            env[step.out] = {"kind": "drifts", "items": drifts}

        elif op == "Output":
            out_vars = [str(v) for v in args.get("vars", [])]
            bundle = {v: env[v] for v in out_vars if v in env}
            env[step.out] = {"kind": "bundle", "bundle": bundle}

    # Collect citations from primary node/chunk results as well.
    for vdata in env.values():
        if vdata.get("kind") in ("nodes", "graph"):
            for item in vdata.get("items", []):
                if "id" in item:
                    rk = format_row_key("node", (item["id"],))
                    for ev in ev_by_key.get(rk, []):
                        _, cite = _format_evidence_entry(ev, pack, src_map, evidence_adapters, superseded)
                        add_cite(cite)
        elif vdata.get("kind") == "chunks":
            for ch in vdata.get("items", []):
                src_name = ch["source"]
                src = src_map.get(src_name)
                if src is None:
                    continue
                kind_spec = pack.evidence_kinds.get(src.kind)
                ad_name = kind_spec.adapter if kind_spec else src.kind
                ad = evidence_adapters.get(ad_name)
                if ad is None:
                    continue
                loc = Locator(kind=ad_name, data=json.loads(ch["locator_json"]))
                anc = Anchor(kind=ad_name, data=json.loads(ch["anchor_json"]))
                cite = ad.format(loc, anc)
                if superseded is not None:
                    if new_cite := superseded.get((str(ch["chunk_id"]), 0)):
                        cite = f"{cite} [superseded -> {new_cite}]"
                else:
                    drift = ad.is_current(src, loc, anc)
                    if drift.status == DriftStatus.SUPERSEDED and drift.new_anchor is not None:
                        cite = f"{cite} [superseded -> {ad.format(loc, drift.new_anchor)}]"
                add_cite(cite)

    # Render human-readable evidence output.
    lines: list[str] = [f"Q: {active_plan.question}"]
    seeds = [env[s.out] for s in active_plan.steps if s.op == "Seed"]
    result, near = FOUND, []
    if seeds and not any(d["items"] or d["chunk_hits"] for d in seeds):
        result, near = NOTHING, nearest(" ".join(searched), _known_words(rows))
        lines.append("RESULT nothing: no recorded row or passage fits this question")
        lines.append(f"  known words that look alike: {', '.join(near)}; ask again with one of them" if near
                     else "  no known word looks alike")
    elif any(is_open(known.get(one)) for one in best):
        result = UNDECIDED
        lines.append("RESULT undecided: this is recorded, and what it asks is not decided yet")
    widened = _widened(named_words, rows)
    lines.extend(f"searched {w}" for w in widened)
    marks = dict(item_labels or {})
    for one, item in known.items():
        key = format_row_key("node", (one,))
        marks[key] = f"{' [undecided]' if is_open(item) else ''}{describe_decision(item)}{marks.get(key, '')}"
    last_var = active_plan.steps[-1].out
    last_data = env.get(last_var, {})
    bundle = last_data.get("bundle", {last_var: last_data})
    bundle = _graded(mask_tree(bundle), refuted, by_person, addresses)
    dates: dict[Cited, SourceDate] = {}
    written: dict[str, RecordDate] = {}
    if with_dates:
        shown: list[Mapping[str, Any]] = []
        for vdata in bundle.values():
            items = vdata.get("items", [])
            if vdata.get("kind") in ("nodes", "graph"):
                shown += [ev for n in items[:20] for ev in ev_by_key.get(format_row_key("node", (n["id"],)), [])]
            elif vdata.get("kind") == "sources":
                shown += [ev for s in items if s.get("row_key") for ev in ev_by_key.get(s["row_key"], []) if ev["seq"] == s["seq"]]
                shown += [chunk_as_cited(chunk_by_id[s["id"]], src_map) for s in items if s["id"] in chunk_by_id]
            elif vdata.get("kind") == "chunks":
                shown += [chunk_as_cited(ch, src_map) for ch in items[:10]]
        dates = date_citations(shown, pack, src_map, evidence_adapters)
        listed = [n["id"] for v in bundle.values() if v.get("kind") in ("nodes", "graph") for n in v.get("items", [])[:20]]
        written = date_records(
            [("node", node_by_id[i], ev_by_key.get(format_row_key("node", (i,)), [])) for i in listed if i in node_by_id],
            codec, records, kept_records,
        )

    def written_at(key: str) -> str:
        return f"; {describe_record(written[key])}" if key in written else ""

    def when(key: str, seq: int) -> str:
        return f" · {describe(dates[key, seq], clock.now())}" if (key, seq) in dates else ""

    for vname, vdata in bundle.items():
        kind = vdata.get("kind")
        items = vdata.get("items", [])
        if kind in ("nodes", "graph"):
            lines.append(f"[{vname}] {len(items)} node(s)")
            shown_nodes = items[:20]
            waiting = [n for n in shown_nodes if is_open(known.get(n["id"]))]
            for n in [n for n in shown_nodes if n not in waiting] + waiting:
                if waiting and n is waiting[0]:
                    lines.append(f"  not decided yet: {len(waiting)}, no basis for a statement of fact")
                rk = format_row_key("node", (n["id"],))
                ev_cites = [
                    _format_evidence_entry(ev, pack, src_map, evidence_adapters, superseded)[1] + when(rk, int(ev["seq"]))
                    for ev in ev_by_key.get(rk, [])
                ]
                cite_str = ", ".join(ev_cites) if ev_cites else "미확인"
                lines.append(f"  - {grade_badge(n)} {n['id']} ({n['type']}): {n['label']} — {cite_str}{written_at(rk)}{marks.get(rk, '')}")
        elif kind == "sources":
            lines.append(f"[{vname}] {len(items)} source excerpt(s)")
            for s in items:
                lines.append(f"  - {grade_badge(s)} {s['citation']}{when(s.get('row_key') or s['id'], s.get('seq', 0))} ({s['label']}){marks.get(s.get('row_key') or s['id'], '')}")
                if s.get("read_error"):
                    lines.append(f"      <read error: {s['read_error']}>")
                else:
                    for ln in str(s["text"]).splitlines()[:4]:
                        lines.append(f"      {ln}")
        elif kind == "chunks":
            lines.append(f"[{vname}] {len(items)} chunk(s)")
            for ch in items[:10]:
                src = src_map.get(ch["source"])
                cite = ch["chunk_id"]
                if src is not None:
                    kind_spec = pack.evidence_kinds.get(src.kind)
                    ad_name = kind_spec.adapter if kind_spec else src.kind
                    ad = evidence_adapters.get(ad_name)
                    if ad is not None:
                        loc = Locator(kind=ad_name, data=json.loads(ch["locator_json"]))
                        anc = Anchor(kind=ad_name, data=json.loads(ch["anchor_json"]))
                        cite = ad.format(loc, anc)
                first_line = str(ch["text"]).splitlines()[0] if ch["text"] else ""
                lines.append(f"  - {cite}{when(ch['chunk_id'], 0)}{marks.get(ch['chunk_id'], '')}: {first_line[:100]}")
        elif kind == "drifts":
            lines.append(f"[{vname}] {len(items)} drift check(s)")
            for d in items:
                extra = f" -> {d['new_anchor']}" if d["new_anchor"] else ""
                lines.append(f"  - {d['status']} {d['citation']}{extra} ({d['detail']})")
        elif kind == "edges":
            lines.append(f"[{vname}] {len(items)} path edge(s)")
            for e in items:
                mark = marks.get(f"edge:{e['src']}|{e['rel']}|{e['dst']}", "")
                lines.append(f"  - {e['src']} --{e['rel']}--> {e['dst']} {grade_badge(e)}{address_note(e)}{stands_beside(e, known)}{mark}")
        elif kind == "counts":
            lines.append(f"[{vname}] counts: {items}")

    if any(d.meaning == CHANGED and d.at for d in dates.values()):
        lines.append("dates: when the cited lines last changed in this repository; copied code may be older")

    return QueryOutcome(
        ok=True,
        exit_code=0,
        question=active_plan.question,
        citations=citations,
        bundle=bundle,
        errors=[],
        rendered_text="\n".join(lines),
        result=result,
        widened=widened,
        near=near,
    )
