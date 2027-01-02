"""The result of a check, and the checks that need nothing but what they are given: rows, a pack, texts that were read."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Collection, Sequence
from dataclasses import dataclass
from graphlib import CycleError, TopologicalSorter
from typing import Any

from gungye_wiki.domain.derived import compute_fingerprint, derive_term_rules
from gungye_wiki.domain.disclosure import own_sources
from gungye_wiki.domain.documents import DOCUMENT
from gungye_wiki.domain.grouping import NO_GROUPER, look, orphaned_group_words, words_on_groups
from gungye_wiki.domain.index_type import INDEX
from gungye_wiki.domain.layer_rules import LayerViolation, check_all_layers
from gungye_wiki.domain.model import PERSON, REVIEWABLE_TABLES, Rows
from gungye_wiki.domain.pack_schema import Pack, lint_pack
from gungye_wiki.domain.qualified_name import named_twice
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.row_hash import confirmed_problems, confirmed_without_evidence, parse_row_key
from gungye_wiki.domain.shell_words import quoted
from gungye_wiki.domain.told import one_line
from gungye_wiki.domain.writer_rules import SOURCE_FIRST, stored_without_source

C1, C3, C4 = "C1_pack_valid", "C3_inputs_present", "C4_store_fresh"
C5, C6 = "C5_rows_match_pack", "C6_referential_integrity"
C7, C8 = "C7_evidence_current", "C8_evidence_servable"
C9, C10 = "C9_confirmed_reviewed", "C10_no_isa_cycles"
NOTHING_YET = "empty input (expected on a new KB — clear with: add_source.py, then update.py)"
NO_EVIDENCE_YET = "empty input (expected on a new KB until update.py or record.py --evidence adds some)"

LOCAL_DOCUMENTS = frozenset({"doc", "doc_lines", "law", "paper", "design"})


def reviewed_chunk_ids(rows: Rows) -> set[str]:
    pinned = {str(link["chunk_id"]) for link in rows.table("chunk_node") if link.get("confidence") == "confirmed"}
    for table in ("evidence", "review"):
        for row in rows.table(table):
            name, parts = parse_row_key(str(row["row_key"]))
            if name in ("chunk_node", "chunk"):
                pinned.add(parts[0])
    return pinned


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


def pack_valid(pack: Pack | None) -> CheckResult:
    """C1."""
    if pack is None:
        return CheckResult(C1, False, "empty input (expected before init; run: uv run scripts/init.py --pack packs/<name> --kb <dir>)")
    errors = lint_pack(pack)
    return CheckResult(C1, not errors, "; ".join(errors) if errors else f"{len(pack.node_types)}")


def missing_inputs(rows: Rows, pack: Pack | None, term_rules: int, unreached: Collection[str] = ()) -> list[str]:
    """What the registered sources should have given and did not. Only a source of text is expected to give chunks.

    A code source without nodes is named by C15; here it counts when no code source gave any.
    """
    sources = own_sources(rows.table("source"))
    if not sources:
        return ["sources=0"]
    kinds = pack.evidence_kinds if pack else {}
    adapter = {str(s["name"]): kinds[s["kind"]].adapter if s["kind"] in kinds else str(s["kind"]) for s in sources}
    split = {rule.source_kind for rule in pack.chunkers} if pack else set()
    chunked = {str(c["source"]) for c in rows.table("chunk")}
    silent = [
        str(s["name"]) for s in sources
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


def inputs_present(own: Rows, rows: Rows, pack: Pack, n_term_rules: int, unasked: bool, unreached: Collection[str]) -> CheckResult:
    """C3: the sources gave what they should. `own` are the rows without the stand-ins of other knowledge bases."""
    n_sources, n_nodes = len(own.table("source")), len(own.table("node"))
    n_chunks, n_ev = len(rows.table("chunk")), len(own.table("evidence"))
    missing = missing_inputs(own, pack, n_term_rules or int(unasked), unreached)  # `unasked`: no store to count its rules in; C4 says so
    bare = stored_without_source(own)
    # Rows that an older version stored without evidence are only named: they turn no wiki with sources red.
    only_named = bool(bare and n_sources) and missing in ([], ["evidence=0"])
    if (missing or not n_ev) and not only_named:
        if missing and n_sources:
            fix = "run update.py; if it stays, look at the folder and the kind of the source: nothing in it could be read"
        elif n_nodes:
            fix = SOURCE_FIRST
        else:
            fix = "expected on a new KB — clear with: add_source.py, then update.py"
        why = "; ".join(missing) or "no fact with evidence is recorded yet"
        return CheckResult(C3, False, f"empty input ({why}; {fix})", empty=not missing)
    detail = f"{n_sources}/{n_nodes}/{n_chunks}/{n_ev}/{n_term_rules}"
    if bare:
        more = f" and {len(bare) - 5} more" if len(bare) > 5 else ""
        detail += (
            f"; {len(bare)} row(s) cite no source and answers show them as unconfirmed: {', '.join(bare[:5])}{more}. "
            "Cite what says it: uv run scripts/record.py <node or edge> --json <the row> --evidence <source>:<document>:<heading>")
    return CheckResult(C3, True, detail, warning=bool(bare))


# A store that lacks texts which are here now says this behind its fingerprint, so that it equals none.
LACKS_TEXTS = " without texts that are here now"
STORE_LACKS_TEXTS = "the database of this computer lacks texts that are here now: uv run scripts/build.py --kb <dir>"


def store_fresh(pack: Pack, dumps_fingerprint: str, stored: str | None, unreadable: str) -> CheckResult:
    """C4: `stored` is the fingerprint the store holds, None where there is no store to ask."""
    expected = compute_fingerprint(pack.raw_fingerprint, dumps_fingerprint)
    if unreadable:
        fix = "it is only made from the dumps: uv run scripts/build.py --kb <dir> keeps a copy of the file and makes it again"
        return CheckResult(C4, False, f"{unreadable}; {fix}")
    if stored is None:
        return CheckResult(C4, False, "empty input (store missing; expected before first build — clear with: uv run scripts/build.py --kb <dir>)", empty=True)
    if stored == expected + LACKS_TEXTS:
        return CheckResult(C4, False, STORE_LACKS_TEXTS, empty=True)
    if stored != expected:
        return CheckResult(C4, False, f"stale store (got {stored[:12]}, expected {expected[:12]}): uv run scripts/build.py --kb <dir> (run once after a version upgrade or schema change)")
    return CheckResult(C4, True, stored[:12])


def _holds_nothing(own: Rows) -> bool:
    return not own.table("node") and not own.table("source")


def rows_match_pack(own: Rows, rows: Rows, pack: Pack, check_rows: Callable[[Rows, Pack], list[str]]) -> CheckResult:
    """C5."""
    if _holds_nothing(own):
        return CheckResult(C5, False, NOTHING_YET)
    errors = check_rows(rows, pack)
    if errors:
        more = [f"{len(errors) - 5} more"] if len(errors) > 5 else []
        return CheckResult(C5, False, "; ".join([*errors[:5], *more]))
    return CheckResult(C5, True, str(sum(rows.counts().values())))


def references(own: Rows, rows: Rows, integrity_check: Callable[[], list[str]] | None) -> CheckResult:
    """C6: the references of the store. A row of the files that refers to nothing is told by C5."""
    if _holds_nothing(own):
        return CheckResult(C6, False, NOTHING_YET)
    errors = integrity_check() if integrity_check else []
    if errors:
        return CheckResult(C6, False, "; ".join(errors[:5]))
    n_ev, n_chunks = len(own.table("evidence")), len(rows.table("chunk"))
    nodes = sum(node["type"] != INDEX for node in rows.table("node"))
    if not n_ev + n_chunks + nodes:
        return CheckResult(C6, False, "empty input (no row refers to another one yet)", empty=True)
    return CheckResult(C6, True, str(n_ev) if n_ev else f"0 (no evidence yet; chunks={n_chunks}, nodes={len(rows.table('node'))})")


def confirmed_reviewed(rows: Rows, deferred: str = "") -> CheckResult:
    """C9. `deferred`: why `kb.toml` says that nothing is confirmed for now; then that is a warning. It excuses nothing else."""
    confirmed = [r for table in REVIEWABLE_TABLES for r in rows.table(table) if r.get("confidence") == "confirmed"]
    passed = sorted({str(r["row_key"]) for r in rows.table("review") if r["verdict"] == "pass"})
    if not confirmed and deferred:
        return CheckResult(C9, True, f"0 confirmed, {len(passed)} passed a review and are not; kb.toml [check] defer_promotion: {deferred}", warning=True)
    if not confirmed and passed:
        shown = ", ".join(passed[:3]) + (f" and {len(passed) - 3} more" if len(passed) > 3 else "")
        return CheckResult(C9, False, (
            f"no fact is confirmed now, although a review passed: {shown}. Confirm it: uv run scripts/promote.py {quoted(passed[0])}. When that is refused, "
            "its original or the fact has changed since, or a later review refuted it. Then have it reviewed again: "
            f"uv run scripts/review.py next --row-key {quoted(passed[0])}"), empty=True)
    if not confirmed:
        return CheckResult(C9, False, "empty input (expected on a new KB until a row is reviewed and promoted via review.py next + promote.py)", empty=True)
    fails = [f"{key}: {why}" for key, why in confirmed_problems(rows).items()]
    if fails:
        return CheckResult(C9, False, "; ".join(fails[:5]))
    # In an older KB a model may have confirmed these. Only named: a check changes nothing in a KB.
    bare = [key for key, by in confirmed_without_evidence(rows).items() if by != PERSON]
    detail = str(len(confirmed))
    if bare:
        more = f" and {len(bare) - 20} more" if len(bare) > 20 else ""
        detail += (
            f"; {len(bare)} of them confirmed by a model without any evidence, and answers show them as unconfirmed: "
            f"{', '.join(bare[:20])}{more}. Record the source (record.py --evidence) and review again, "
            "or a person confirms it (review.py add --by-person)"
        )
    return CheckResult(C9, True, detail, warning=bool(bare))


def _isa_cycle(concept_rels: list[dict[str, Any]]) -> str | None:
    """One cycle of the `isA` rows, each name followed by what it is said to be; None where there is none."""
    before: dict[str, list[str]] = defaultdict(list)
    for src, dst in sorted((r["src"], r["dst"]) for r in concept_rels):
        before[dst].append(src)
    try:
        TopologicalSorter(before).prepare()  # it walks the graph without calling itself, however long a chain is
    except CycleError as error:
        return " -> ".join(error.args[1])
    return None


def no_isa_cycles(rows: Rows) -> CheckResult:
    """C10."""
    isa = [r for r in rows.table("concept_rel") if r["rel"] == "isA"]
    if not isa:
        return CheckResult(C10, False, "empty input (expected on a new KB until an isA relation is recorded via record.py concept_rel)", empty=True)
    cycle = _isa_cycle(isa)
    return CheckResult(C10, not cycle, f"cycle: {cycle}" if cycle else str(len(isa)))


def dump_format(rows: Rows, errors: list[str]) -> CheckResult:
    """C12."""
    return CheckResult("C12_dump_format", not errors, "; ".join(errors[:5]) if errors else str(sum(rows.counts().values())))


def layers_outcome(violations: Sequence[LayerViolation], module_count: int) -> CheckResult:
    """C13 from pre-evaluated violations and the count of checked modules."""
    if violations:
        return CheckResult("C13_layers", False, "; ".join(v.format() for v in violations[:5]))
    return CheckResult("C13_layers", True, str(module_count))


def layers(sources: dict[str, dict[str, str]]) -> CheckResult:
    """C13: `sources` is layer -> module -> its text."""
    return layers_outcome(check_all_layers(sources), sum(len(v) for v in sources.values()))


def function_names(rows: Rows) -> CheckResult:
    """C22: a function has one row, not one with the types of its parameters and one without."""
    functions = [str(n["id"]) for n in rows.table("node") if n["type"] == "function"]
    twice = [f"{plain} beside {', '.join(typed)}" for plain, typed in named_twice(functions)]
    detail = f"{'; '.join(twice[:5])}. Draw the map again: uv run --extra map --extra ddl scripts/map.py" if twice else str(len(functions))
    return CheckResult("C22_function_names", not twice, detail)


def groups(rows: Rows, pack: Pack, named: str, merge_gate: bool) -> CheckResult:
    """C21: the stored groups are the result of one run, from the rows there are now."""
    found = look(rows, pack, named)
    again = "uv run scripts/group.py --clear removes them" + ("" if named == NO_GROUPER else ", and without --clear it calculates them anew")
    orphans = orphaned_group_words(rows, pack)
    orphan_note = f"; search words refer to {len(orphans)} missing group(s): {again}" if orphans else ""
    if not found.stored:
        waits = named != NO_GROUPER
        detail = f"kb.toml names {named!r}, and it has not run: uv run scripts/group.py" if waits else "no groups"
        return CheckResult("C21_groups", True, detail + orphan_note, warning=waits or bool(orphans))
    if why := [*found.broken, *found.old]:
        words = sum(map(bool, words_on_groups(rows, pack).values()))
        stale_note = f"; re-check {words} search word(s) on these groups" if words else ""
        return CheckResult("C21_groups", not (found.broken or merge_gate),
                           f"{'; '.join(why)}{stale_note}. {again}{orphan_note}", warning=True)
    said = f"{found.name}@{found.version}: {found.groups} group(s), {found.members} member(s)"
    return CheckResult("C21_groups", True, said + orphan_note, warning=bool(orphans))
