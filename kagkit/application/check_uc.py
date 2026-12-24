"""Verification checks C1-C22. Every check fails on empty input; C15 to C22 may have nothing to check."""

from __future__ import annotations

from collections import Counter, defaultdict
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime
import json
from typing import Any

from kagkit.application.drawn_again_uc import drawn_again, files_now
from kagkit.application.index_uc import INDEX, source_status, unaccounted_calls
from kagkit.application.misread import misread_rows
from kagkit.application.migrate_uc import check_migrations, listed_held, listed_reviews, still_held
from kagkit.application.prefetch import prefetch_cited
from kagkit.application.project_uc import project_agents
from kagkit.application.proof_uc import CitedCode, kept_without_call, rows_without_proof
from kagkit.application.links_uc import all_states
from kagkit.application.sources import own_sources, resolve_source
from kagkit.application.times_check_uc import times_and_deletions, unusable_keys
from kagkit.domain.documents import DOCUMENT, is_mention
from kagkit.domain.derived import compute_fingerprint, derive_term_rules
from kagkit.domain.layer_rules import check_all_layers
from kagkit.domain.decision import stored_problems
from kagkit.domain.grouping import NO_GROUPER, look
from kagkit.domain.links import without_links
from kagkit.domain.model import (
    PERSON,
    REVIEWABLE_TABLES,
    Anchor,
    Drift,
    DriftStatus,
    Locator,
    Rows,
    StoreUnreadableError,
)
from kagkit.domain.pack_schema import Pack, lint_pack
from kagkit.domain.personal_data import Settings, document_of, piece_texts, values_by_kind
from kagkit.domain.qualified_name import named_twice
from kagkit.domain.redaction import find_values, is_code_path, mask_values, stored_values
from kagkit.domain.node_id import pending_old_ids
from kagkit.domain.refuted import without_refuted
from kagkit.domain.row_hash import confirmed_problems, confirmed_without_evidence, parse_row_key
from kagkit.domain.shell_words import quoted
from kagkit.domain.writer_rules import SOURCE_FIRST, stored_without_source
from kagkit.domain.told import one_line
from kagkit.domain.writer_rules import FILLS_NO_GAP, unpaired_hand_rows
from kagkit.ports.protocols import (
    DumpCodec,
    EvidenceAdapter,
    KnowledgeStore,
    PeerGuard,
    PeerKB,
    Projection,
    RowChecker,
    VersionControl,
    WorkspaceFS,
)


C3, C6 = "C3_inputs_present", "C6_referential_integrity"
C7, C8 = "C7_evidence_current", "C8_evidence_servable"
C9, C10 = "C9_confirmed_reviewed", "C10_no_isa_cycles"


@dataclass(frozen=True)
class CheckResult:
    name: str
    ok: bool
    detail: str
    warning: bool = False  # passes, but someone should look
    stale: int = 0  # evidence whose original changed or is gone
    unchecked: int = 0  # evidence whose original cannot be looked at
    empty: bool = False  # fails because there was nothing to check

    def format(self) -> str:
        status = "FAIL" if not self.ok else "WARN" if self.warning else "ok"
        return f"{status} {self.name} {one_line(mask_values(self.detail))}"


def _has_isa_cycle(concept_rels: list[dict[str, Any]]) -> str | None:
    graph: dict[str, list[str]] = defaultdict(list)
    nodes: set[str] = set()
    for r in concept_rels:
        if r["rel"] == "isA":
            graph[r["src"]].append(r["dst"])
            nodes.add(r["src"])
            nodes.add(r["dst"])

    state: dict[str, int] = {}  # 0=unvisited, 1=visiting, 2=done

    def dfs(u: str, path: list[str]) -> str | None:
        state[u] = 1
        for v in graph.get(u, []):
            st = state.get(v, 0)
            if st == 1:
                return " -> ".join(path + [v])
            if st == 0:
                found = dfs(v, path + [v])
                if found:
                    return found
        state[u] = 2
        return None

    for n in sorted(nodes):
        if state.get(n, 0) == 0:
            cyc = dfs(n, [n])
            if cyc:
                return cyc
    return None


def missing_inputs(rows: Rows, pack: Pack | None, term_rules: int, unreached: Collection[str] = ()) -> list[str]:
    """What the registered sources should have given and did not. Only a source of text is expected to give chunks.

    A code source without nodes is named by C15; here it counts when no code source gave any.
    """
    if not own_sources(rows.table("source")):
        return ["sources=0"]
    kinds = pack.evidence_kinds if pack else {}
    adapter = {str(s["name"]): kinds[s["kind"]].adapter if s["kind"] in kinds else str(s["kind"]) for s in own_sources(rows.table("source"))}
    split = {rule.source_kind for rule in pack.chunkers} if pack else set()
    chunked = {str(c["source"]) for c in rows.table("chunk")}
    silent = [
        str(s["name"]) for s in own_sources(rows.table("source"))
        if adapter[s["name"]] != "code" and {s["kind"], adapter[s["name"]]} & split and s["name"] not in chunked and s["name"] not in unreached]
    missing = [f"chunks=0 from {', '.join(silent)}"] if silent else []
    code = [name for name, kind in adapter.items() if kind == "code"]
    if any(node["type"] not in (INDEX, DOCUMENT) for node in rows.table("node")):  # that a source or a document was read is no fact from it
        missing += ["evidence=0"] if not rows.table("evidence") else []
        if not term_rules and pack and derive_term_rules(rows, pack):  # a pack need not have a rule for the types that are used
            missing.append("term_rules=0")
    elif code:
        missing.append(f"nodes=0 from {', '.join(code)}")
    return missing


def stored_personal(pieces: Collection[Mapping[str, object]], settings: Settings) -> list[tuple[str, str, str, int]]:
    """(source, document, kind, number of different values) of the personal data in stored pieces.

    Allowed documents and code are left out.
    """
    found: dict[tuple[str, str], set[tuple[str, str]]] = defaultdict(set)
    for piece in pieces:
        try:
            locator = json.loads(str(piece["locator_json"]))
        except ValueError:  # the checks name such a piece
            continue
        source, document = str(piece["source"]), document_of(locator)
        if (source, document) in settings.allowed or ("url" not in locator and is_code_path(document)):
            continue
        for text in piece_texts(str(piece["text"]), locator):
            found[(source, document)] |= values_by_kind(text, settings.patterns)
    counts = Counter((source, document, kind) for (source, document), values in found.items() for kind, _ in values)
    return sorted((*key, number) for key, number in counts.items())


def _inputs_check(own: Rows, missing: list[str], n_sources: int, n_nodes: int, n_chunks: int, n_ev: int, n_tr: int) -> CheckResult:
    """C3: the sources gave what they should. `own` are the rows without the stand-ins of other knowledge bases."""
    bare = stored_without_source(own)
    # Rows that an older version stored without evidence are only named: they turn no wiki with sources red.
    only_named = bool(bare and n_sources) and missing in ([], ["evidence=0"])
    if (missing or not n_ev) and not only_named:
        if missing and n_sources:
            fix = "run update.py; if it stays, look at the folder and the kind of the source: nothing in it could be read"
        elif n_nodes:
            fix = SOURCE_FIRST
        else:
            fix = ("expected on a new KB — clear with: "
                   "add_source.py for sources, ingest.py for chunks, extract.py or record.py node --evidence + build.py for nodes/evidence/term_rules")
        why = "; ".join(missing) or "no fact with evidence is recorded yet"
        return CheckResult(C3, False, f"empty input ({why}; {fix})", empty=not missing)
    else:
        detail = f"{n_sources}/{n_nodes}/{n_chunks}/{n_ev}/{n_tr}"
        if bare:
            more = f" and {len(bare) - 5} more" if len(bare) > 5 else ""
            detail += (
                f"; {len(bare)} row(s) cite no source and answers show them as unconfirmed: {', '.join(bare[:5])}{more}. "
                "Cite what says it: uv run scripts/record.py <node or edge> --json <the row> --evidence <source>:<document>:<heading>")
        return CheckResult(C3, True, detail, warning=bool(bare))


def run_checks(
    *,
    fs: WorkspaceFS,
    codec: DumpCodec,
    store: KnowledgeStore | None,
    pack: Pack | None,
    check_rows: RowChecker,
    kb_dir: str,
    dump_dir: str,
    evidence_adapters: dict[str, EvidenceAdapter] | None = None,
    projections: list[Projection] | None = None,
    enable_evidence_checks: bool = False,
    enable_review_checks: bool = False,
    enable_projection_check: bool = False,
    enable_index_check: bool = False,
    code_vcs: VersionControl | None = None,
    merge_gate: bool = False,
    fallback_ok: Mapping[str, str] | None = None,
    server_versions: Mapping[str, str] | None = None,  # the pinned language servers
    unreached: Mapping[str, str] | None = None,  # sources that could not be reached: named, never opened
    peers: PeerGuard | None = None,
    now: datetime | None = None,
    grouper: str = NO_GROUPER,  # the name in kb.toml; no check loads the algorithm
    folders: PeerKB | None = None,
) -> list[CheckResult]:
    results: list[CheckResult] = []
    unreached = unreached or {}

    # C1: Pack valid
    if pack is None:
        results.append(
            CheckResult(
                "C1_pack_valid",
                False,
                "empty input (expected before init; run: uv run scripts/init.py --pack packs/<name> --kb <dir>)",
            )
        )
        return results
    pack_errs = lint_pack(pack)
    if pack_errs:
        results.append(CheckResult("C1_pack_valid", False, "; ".join(pack_errs)))
    else:
        results.append(CheckResult("C1_pack_valid", True, f"{len(pack.node_types)}"))

    dumps = codec.load(dump_dir)
    rows = dumps.rows
    if bad := unusable_keys(codec, rows):
        more = f"; +{len(bad) - 5} more" if len(bad) > 5 else ""
        results.append(CheckResult("C5_rows_match_pack", False, f"{'; '.join(bad[:5])}{more}. This program never writes such a row; nothing else was checked"))
        return results
    deletions = codec.settled(dumps)
    in_deletions = list(deletions.held())  # C14 and C18 look at what is deleted as well, it is in the files

    own = without_links(rows)  # a link has a check of its own: C20

    # C2: Migrations
    mig_errs = check_migrations(rows, pack)
    stray, _ = pending_old_ids(rows, pack, listed_held(fs, kb_dir), listed_reviews(fs, kb_dir))
    if stray:
        mig_errs.append(
            f"{len(stray)} pre-0.2.0 id(s) to migrate, e.g. {', '.join(stray[:3])}; "
            "run: uv run scripts/migrate.py --ids --apply --kb <dir>"
        )
    if mig_errs:
        results.append(CheckResult("C2_migrations", False, "; ".join(mig_errs)))
    else:
        held = still_held(fs, kb_dir, rows, pack)
        detail = f"{len(pack.migrations)}" + (f" (held={len(held)}: rows that wait for a choice)" if held else "")
        results.append(CheckResult("C2_migrations", True, detail))

    # C3: Inputs present
    n_sources = len(own.table("source"))
    n_nodes = len(own.table("node"))
    n_chunks = len(rows.table("chunk"))
    n_ev = len(own.table("evidence"))
    unreadable = ""
    try:
        term_rules = store.term_rules() if store is not None else []
    except StoreUnreadableError as exc:
        unreadable, store, term_rules = str(exc), None, []
    n_tr = len(term_rules)
    missing = missing_inputs(own, pack, n_tr or int(bool(unreadable)), unreached)
    results.append(_inputs_check(own, missing, n_sources, n_nodes, n_chunks, n_ev, n_tr))

    # C4: Store fresh
    expected_fp = compute_fingerprint(pack.raw_fingerprint, dumps.fingerprint)
    actual_fp = store.fingerprint() if store is not None else None
    if unreadable:
        fix = "it is only made from the dumps: uv run scripts/build.py --kb <dir> keeps a copy of the file and makes it again"
        results.append(CheckResult("C4_store_fresh", False, f"{unreadable}; {fix}"))
    elif actual_fp is None:
        results.append(
            CheckResult(
                "C4_store_fresh",
                False,
                "empty input (store missing; expected before first build — clear with: uv run scripts/build.py --kb <dir>)",
            )
        )
    elif actual_fp != expected_fp:
        results.append(
            CheckResult(
                "C4_store_fresh",
                False,
                f"stale store (got {actual_fp[:12]}, expected {expected_fp[:12]})",
            )
        )
    else:
        results.append(CheckResult("C4_store_fresh", True, actual_fp[:12]))

    # C5: Rows match pack
    if n_nodes == 0 and n_sources == 0:
        results.append(
            CheckResult(
                "C5_rows_match_pack",
                False,
                "empty input (expected on a new KB — clear with: add_source.py + ingest.py + extract.py or record.py)",
            )
        )
    else:
        row_errs = check_rows(rows, pack)
        if row_errs:
            more = [f"{len(row_errs) - 5} more"] if len(row_errs) > 5 else []
            results.append(CheckResult("C5_rows_match_pack", False, "; ".join([*row_errs[:5], *more])))
        else:
            total = sum(rows.counts().values())
            results.append(CheckResult("C5_rows_match_pack", True, str(total)))

    # C6: the references of the store. A row of the files that refers to nothing is told by C5.
    if n_nodes == 0 and n_sources == 0:
        results.append(
            CheckResult(
                "C6_referential_integrity",
                False,
                "empty input (expected on a new KB — clear with: add_source.py + ingest.py + extract.py or record.py)",
            )
        )
    else:
        fk_errs = store.integrity_check() if store is not None and actual_fp is not None else []
        if fk_errs:
            results.append(
                CheckResult("C6_referential_integrity", False, "; ".join(fk_errs[:5]))
            )
        else:
            looked_at = n_ev + n_chunks + sum(node["type"] != INDEX for node in rows.table("node"))
            results.append(
                CheckResult(C6, True, str(n_ev) if n_ev else f"0 (no evidence yet; chunks={n_chunks}, nodes={n_nodes})")
                if looked_at else CheckResult(C6, False, "empty input (no row refers to another one yet)", empty=True))

    # C7 & C8: Evidence current & servable (enabled from Step 3)
    if enable_evidence_checks:
        ev_rows = own.table("evidence")
        if not ev_rows:
            results.append(
                CheckResult(
                    "C7_evidence_current",
                    False,
                    "; ".join(f"source {name!r} was not checked: {why}" for name, why in unreached.items())
                    or "empty input (expected on a new KB until evidence is added via extract.py or record.py --evidence)",
                    empty=not unreached,
                )
            )
            results.append(
                CheckResult(
                    "C8_evidence_servable",
                    False,
                    "empty input (expected on a new KB until evidence is added via extract.py or record.py --evidence)",
                    empty=True,
                )
            )
        else:
            adapters = evidence_adapters or {}
            src_map = {
                s["name"]: resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source"))
            }
            if code_vcs is not None and pack is not None:
                code_kinds = {k for k, spec in pack.evidence_kinds.items() if spec.adapter == "code"} | {"code"}
                prefetch_cited(code_vcs, {n: s for n, s in src_map.items() if s.kind in code_kinds and n not in unreached}, ev_rows)
            c7_fails: list[str] = []
            c7_warns: int = 0
            stale = unchecked = 0
            c8_fails: list[str] = []
            for name, why in unreached.items():
                count = sum(ev["source"] == name for ev in ev_rows)
                unchecked += count
                c7_fails.append(f"source {name!r} was not checked ({count} piece(s) of evidence): {why}")

            by_key: dict[str, dict[tuple[Any, ...], dict[str, Any]]] = {}
            for ev in ev_rows:
                if ev["source"] in unreached:
                    continue
                kind_spec = pack.evidence_kinds.get(ev["kind"])
                adapter_name = kind_spec.adapter if kind_spec else ev["kind"]
                adapter = adapters.get(adapter_name)
                src = src_map.get(ev["source"])
                if adapter is None:
                    c7_fails.append(f"missing adapter {adapter_name!r}")
                    c8_fails.append(f"missing adapter {adapter_name!r}")
                    continue
                if src is None:
                    c7_fails.append(f"missing source {ev['source']!r}")
                    c8_fails.append(f"missing source {ev['source']!r}")
                    continue
                loc = Locator(kind=adapter_name, data=json.loads(ev["locator_json"]))
                anc = Anchor(kind=adapter_name, data=json.loads(ev["anchor_json"]))
                # Look up target row confidence.
                conf, trow = "heuristic", None
                try:
                    tname, pk_parts = parse_row_key(ev["row_key"])
                    if tname not in by_key:
                        by_key[tname] = rows.by_key(tname)
                    trow = by_key[tname].get(pk_parts)
                    if trow is not None:
                        conf = trow.get("confidence", "heuristic")
                except ValueError:
                    pass
                try:
                    drift = adapter.is_current(src, loc, anc)
                    servable = adapter.is_servable(src, anc, as_of=None)
                except (RuntimeError, OSError, ValueError) as exc:
                    drift, servable = Drift(status=DriftStatus.UNCHECKED, detail=str(exc)), True
                if drift.status in (DriftStatus.CHANGED, DriftStatus.GONE, DriftStatus.UNCHECKED):
                    if drift.status == DriftStatus.UNCHECKED:
                        unchecked += 1
                    else:
                        stale += 1
                    if conf == "confirmed":
                        c7_fails.append(
                            f"{ev['row_key']}#{ev['seq']}: {drift.status.value} ({drift.detail})"
                        )
                    else:
                        c7_warns += 1
                # The program's own row of a document that is not there, or whose folder is empty, waits for the commit or the file that settles it.
                waits = drift.status in (DriftStatus.GONE, DriftStatus.UNCHECKED) and trow is not None and trow.get("origin") == "extract" and conf != "confirmed" and (
                    trow.get("type") == DOCUMENT or is_mention(tname, trow))
                if not servable and not waits:
                    c8_fails.append(f"{ev['row_key']}#{ev['seq']}: not servable")

            if code_vcs is not None and pack is not None:
                wrong = misread_rows(without_refuted(rows), code_vcs, {n: s for n, s in src_map.items() if s.kind in code_kinds and n not in unreached})
                if wrong:
                    c7_fails.insert(
                        0,
                        f"{len(wrong)} row(s) hold the text of another file with a similar path, e.g. {', '.join(wrong[:3])}; "
                        "run ingest.py, map.py (if this KB has a map), extract.py and build.py; "
                        "what is still listed: record it again from the right file (record.py, evidence \"seq\": 1) or refute it (review.py)",
                    )

            if c7_fails:
                results.append(CheckResult("C7_evidence_current", False, "; ".join(c7_fails[:5]), stale=stale, unchecked=unchecked))
            else:
                detail = str(len(ev_rows))
                if c7_warns:
                    detail += f" (warnings={c7_warns})"
                results.append(CheckResult("C7_evidence_current", True, detail, stale=stale, unchecked=unchecked))

            if c8_fails:
                results.append(CheckResult("C8_evidence_servable", False, "; ".join(c8_fails[:5])))
            else:
                results.append(CheckResult("C8_evidence_servable", True, str(len(ev_rows))))

    # C9 & C10: Confirmed reviewed & no isA cycles (enabled from Step 6)
    if enable_review_checks:
        confirmed_items: list[tuple[str, dict[str, Any]]] = []
        for table in REVIEWABLE_TABLES:
            for r in rows.table(table):
                if r.get("confidence") == "confirmed":
                    confirmed_items.append((table, r))
        passed = sorted({str(r["row_key"]) for r in rows.table("review") if r["verdict"] == "pass"})
        if not confirmed_items and passed:
            shown = ", ".join(passed[:3]) + (f" and {len(passed) - 3} more" if len(passed) > 3 else "")
            results.append(CheckResult(C9, False, (
                f"no fact is confirmed now, although a review passed: {shown}. Confirm it: uv run scripts/promote.py {quoted(passed[0])}. When that is refused, "
                "its original or the fact has changed since, or a later review refuted it. Then compare it with the original first: "
                f"uv run scripts/review.py add --row-key {quoted(passed[0])} --verdict pass --reason '<what you saw>'"), empty=True))
        elif not confirmed_items:
            results.append(
                CheckResult(
                    C9,
                    False,
                    "empty input (expected on a new KB until a row is reviewed and promoted via review.py add + promote.py)",
                    empty=True,
                )
            )
        else:
            c9_fails = [f"{key}: {why}" for key, why in confirmed_problems(rows).items()]
            if c9_fails:
                results.append(CheckResult(C9, False, "; ".join(c9_fails[:5])))
            else:
                # In an older KB a model may have confirmed these. Only named: a check changes nothing in a KB.
                bare = [key for key, by in confirmed_without_evidence(rows).items() if by != PERSON]
                detail = str(len(confirmed_items))
                if bare:
                    more = f" and {len(bare) - 20} more" if len(bare) > 20 else ""
                    detail += (
                        f"; {len(bare)} of them confirmed by a model without any evidence, and answers show them as unconfirmed: "
                        f"{', '.join(bare[:20])}{more}. Record the source (record.py --evidence) and review again, "
                        "or a person confirms it (review.py add --by-person)"
                    )
                results.append(CheckResult(C9, True, detail, warning=bool(bare)))

        isa_rels = [r for r in rows.table("concept_rel") if r["rel"] == "isA"]
        if not isa_rels:
            results.append(
                CheckResult(
                    C10,
                    False,
                    "empty input (expected on a new KB until an isA relation is recorded via record.py concept_rel)",
                    empty=True,
                )
            )
        else:
            cyc = _has_isa_cycle(isa_rels)
            if cyc:
                results.append(CheckResult(C10, False, f"cycle: {cyc}"))
            else:
                results.append(CheckResult(C10, True, str(len(isa_rels))))

    # C11: Projection current (uses identical check as scripts/project.py --check)
    if enable_projection_check:
        if not projections:
            results.append(CheckResult("C11_projection_current", False, "empty input"))
        else:
            pres = project_agents(fs, list(projections), check_only=True)
            if not pres.ok:
                results.append(CheckResult("C11_projection_current", False, "; ".join(pres.diffs[:5])))
            else:
                results.append(CheckResult("C11_projection_current", True, str(pres.files)))

    # C12: Dump format
    fmt_errs = dumps.format_errors
    if fmt_errs:
        results.append(CheckResult("C12_dump_format", False, "; ".join(fmt_errs[:5])))
    else:
        total_rows = sum(rows.counts().values())
        results.append(CheckResult("C12_dump_format", True, str(total_rows)))

    # C13: Layers
    layer_sources = fs.load_layer_sources()
    layer_violations = check_all_layers(layer_sources)
    if layer_violations:
        results.append(
            CheckResult(
                "C13_layers",
                False,
                "; ".join(v.format() for v in layer_violations[:5]),
            )
        )
    else:
        mod_count = sum(len(v) for v in layer_sources.values())
        results.append(CheckResult("C13_layers", True, str(mod_count)))

    # C14: no sensitive value is stored in the dumps or the committed web snapshots
    places = stored_values(rows, in_deletions)
    snap_dir = fs.join_path(kb_dir, "snapshots")
    for path in fs.list_files(snap_dir, "*.txt") + fs.list_files(snap_dir, "*.md"):
        name = path.replace("\\", "/").rsplit("/", 1)[-1]
        places += [f"snapshots/{name}:{f.line} ({f.kind})" for f in find_values(fs.read_text(path))]
    total_rows = sum(rows.counts().values())
    if places:
        more = f"; +{len(places) - 20} more" if len(places) > 20 else ""
        results.append(CheckResult("C14_stored_values", False, "; ".join(places[:20]) + more))
    elif not total_rows:
        results.append(CheckResult("C14_stored_values", False, "empty input"))
    else:
        results.append(CheckResult("C14_stored_values", True, str(total_rows)))

    # C15: every code source is indexed. Being behind is a failure only before a merge.
    if enable_index_check:
        if code_vcs is None:
            results.append(CheckResult("C15_sources_indexed", False, "empty input (no version control)"))
        else:
            statuses = source_status(rows, pack, code_vcs, fs, kb_dir, unreached)
            allowed = fallback_ok or {}
            parsed = [s.source for s in statuses if s.parsed]
            missing = [s.problem for s in statuses if s.problem]
            missing += [text for s in statuses for text in s.other_versions(server_versions or {})]
            missing += [
                f"{name}: read by parsing without its language server, and kb.toml [fallback_ok] gives no reason for it"
                for name in parsed
                if not allowed.get(name)
            ]
            behind = [s.lag for s in statuses if not s.problem and s.lag]
            fix = (
                "run: uv run scripts/extract.py --kb <dir>"
                " and, for web, Spring and Laravel code: uv run --extra map scripts/map.py --kb <dir>"
            )
            if INDEX not in pack.node_types:
                fix = f"pack {pack.name!r} has no node type {INDEX!r}; copy it from packs/code-repo/types.toml"
            n_gaps = sum(sum(s.open_gaps.values()) for s in statuses)
            found = missing + behind
            counts = f"open gaps={n_gaps}" + (f", read without a language server={len(parsed)}" if parsed else "")
            detail = "; ".join([*found[:5], fix]) if found else f"{len(statuses)} ({counts})"
            if not found and statuses and not any(rule.source_kind == "code" for rule in pack.extractors):
                detail += f"; pack {pack.name!r} has no extractor for code, so no function is known unless map.py read it"
            red = bool(missing) or (merge_gate and bool(behind))
            results.append(CheckResult("C15_sources_indexed", not red, detail, warning=bool(behind or parsed)))

    # C16: a relation that tools draw was written by hand only to fill a gap, or on a person's word
    unpaired, n_hand = unpaired_hand_rows(own, pack)
    adapter = (evidence_adapters or {}).get("code")
    code = None if adapter is None else CitedCode(fs, own, pack, adapter, kb_dir)
    unproven = [] if code is None else rows_without_proof(own, code, unreached)
    kept = [] if code is None else kept_without_call(own, code, unreached)
    unpaired += kept
    detail = "; ".join(unpaired[:5]) or str(n_hand)
    if kept or any(p.endswith(FILLS_NO_GAP) and p.startswith("edge:") for p in unpaired):
        detail += (
            ". Is a relation right: cite the line of the call (record.py show --row '<this relation>' prints the row;"
            " record.py edge --json '<that row>' --evidence <source>:<path>:<line>),"
            " then review.py add --verdict pass and promote.py; for a relation of a person (origin owner) cite the document that says so"
            " instead (--evidence <source>:<document>:<heading>). Is it wrong: review.py add --verdict refuted")
    if unproven:
        detail += f"; {len(unproven)} row(s) do not cite the line they rest on, write them again with it: " + "; ".join(unproven[:5])
    if lost := unaccounted_calls(own):
        detail = "; ".join([*lost[:5], "a mistake of this program: report it, then draw the map again with a corrected version", detail])
    results.append(CheckResult("C16_hand_relations", not (unpaired or lost), detail, warning=bool(unproven)))

    # C17: decisions say what a reader needs, and replace each other in no circle
    wrong, unclear, n_decisions = stored_problems(own, pack)
    detail = "; ".join([*wrong[:5], *unclear[:5]]) or str(n_decisions)
    results.append(CheckResult("C17_decisions", not wrong, detail, warning=bool(unclear)))

    # C18: nothing here tells of another KB what this one may not say
    if peers is not None:
        broken, looked, cut = peers.check(rows, in_deletions, deletions.purged_keys())
        more = f"; +{len(broken) - 5} more" if len(broken) > 5 else ""
        results.append(CheckResult("C18_other_kbs", not broken, "; ".join(broken[:5]) + more if broken else looked, warning=cut))

    # C19: deletions and times agree with the rows
    sources = {str(s["name"]): resolve_source(s, kb_dir, fs) for s in own_sources(rows.table("source")) if s["name"] not in unreached}
    again = drawn_again(dumps, files_now(sources, code_vcs))
    results.append(CheckResult("C19_times_and_deletions", *times_and_deletions(fs, codec, dumps, dump_dir, now, again)))

    # C20: what the links lead to is still there and says what it said
    links = [] if folders is None else all_states(rows, folders)
    mixed = [f"{x.link.row_key}: {x.why}" for x in links if x.link.mixed_up]
    lost = [f"{x.link.row_key} -> {x.kb}: {x.status} ({x.why})" for x in links if x.status in ("changed", "gone") and not x.link.waits]
    unseen = [f"{x.link.row_key}: not looked at ({x.why})" for x in links if x.status == "unchecked" and not x.link.mixed_up]
    unseen += [f"{x.link.row_key}: found by a scan, not reviewed, and {x.status} there since; link.py scan {quoted(x.link.kb)} --apply brings it up to date"
               for x in links if x.link.waits and x.status in ("changed", "gone")]
    detail = "; ".join([*mixed[:5], *lost[:5], *unseen[:5]]) or (str(len(links)) if links else "no links to other knowledge bases")
    if lost:
        detail += ". Look at the item there, then link it again (link.py add) or take the link away (link.py remove)"
    if mixed:
        detail += (
            ". Two knowledge bases got one name here, often by a merge. For each link: put the right one on your list (peers.py add), "
            "link.py add <node> <its name on your list> <item> --as <a new name here>, then link.py remove <node> <the old name> <item> --reason <why>")
    results.append(CheckResult("C20_links", not (lost or mixed), detail, warning=bool(unseen)))

    # C22: a function has one row, not one with the types of its parameters and one without
    functions = [str(n["id"]) for n in rows.table("node") if n["type"] == "function"]
    twice = [f"{plain} beside {', '.join(typed)}" for plain, typed in named_twice(functions)]
    detail = f"{'; '.join(twice[:5])}. Draw the map again: uv run --extra map --extra ddl scripts/map.py" if twice else str(len(functions))
    results.append(CheckResult("C22_function_names", not twice, detail))

    # C21: the stored groups are the result of one run, from the rows there are now
    results.append(_groups(rows, pack, grouper, merge_gate))
    return results


def _groups(rows: Rows, pack: Pack, named: str, merge_gate: bool) -> CheckResult:
    found = look(rows, pack, named)
    again = "uv run scripts/group.py --clear removes them" + ("" if named == NO_GROUPER else ", and without --clear it calculates them anew")
    if not found.stored:
        waits = named != NO_GROUPER
        return CheckResult("C21_groups", True, f"kb.toml names {named!r}, and it has not run: uv run scripts/group.py" if waits else "no groups", warning=waits)
    if why := [*found.broken, *found.old]:
        return CheckResult("C21_groups", not (found.broken or merge_gate), f"{'; '.join(why)}. {again}", warning=True)
    return CheckResult("C21_groups", True, f"{found.name}@{found.version}: {found.groups} group(s), {found.members} member(s)")
