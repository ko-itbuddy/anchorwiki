"""Re-keying a KB from the old code node ids to the current ones (pure).

Every old primary key ends in exactly one outcome: mapped, merged, regenerated, deleted or
held. Nothing is guessed: a hand-written or reviewed row moves only when exactly one
definition, over the whole history, could have been given its old id.

`Rekey.carry` renames and merges what can be decided from the rows. The caller then runs
extraction on the result, and `Rekey.settle` accounts for the machine-made connections.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from gungye_wiki.domain import former_names
from gungye_wiki.domain.model import TABLE_ORDER, Rows, canonical_json, row_pk_tuple
from gungye_wiki.domain.node_id import NODE_REFERENCES, evidence_by_key, new_id, old_form_nodes
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.qualified_name import inside_file, last
from gungye_wiki.domain.row_hash import compute_row_sha256, confirmed_problems, format_row_key, parse_row_key, row_key_for_row

Row = dict[str, Any]
_ENDS = {"src": "its start", "dst": "its end", "node_id": "its code"}  # how a reason names a column
UNPARSED = "file cannot be parsed by this Python; left as it was"


class UnaccountedError(Exception):
    """An old row would have been lost: nothing is written."""


class ResolveError(Exception):
    """A `--resolve` choice that cannot be applied."""


@dataclass(frozen=True)
class History:
    """What only the sources can tell. Every callable reads; none writes."""

    definition_at: Callable[[Row, Row], str | None]  # (node, evidence) -> qualified name at its commit
    producers: Callable[[Row], set[tuple[str, str, str]]]  # node -> (source, path, qualname) ever possible
    newer: Callable[[Row, Row], bool]  # is evidence a's commit a descendant of b's
    unchanged: Callable[[Row], bool]  # is the file as it was when the evidence was recorded
    missing_sources: Callable[[], list[str]]  # sources the KB once had whose history cannot be read
    unparsed: Callable[[Row], bool] = lambda _: False  # can the evidence's file not be parsed
    # (node, evidence) -> why `definition_at` found nothing, with the ids to choose from
    not_found: Callable[[Row, Row], str] = lambda _node, _evidence: "definition-not-found"


@dataclass(frozen=True)
class Move:
    rows: Rows
    mapping: dict[str, str]  # old id -> new id
    lowered: list[str]
    deleted: list[str]


@dataclass(frozen=True)
class _Contributor:
    table: str
    row: Row  # renamed
    evidence: list[Row]  # renamed
    old_key: str
    protected: bool
    chosen: bool = False  # moved by a person's `--resolve`: reviews stay as history
    asked: bool = False  # the choice named this very row; a relation may also follow its functions


class Rekey:
    def __init__(
        self,
        rows: Rows,
        pack: Pack,
        history: History,
        check: Callable[[Rows], list[str]],
        *,
        unreadable: frozenset[str] = frozenset(),
        resolve: dict[str, list[str]] | None = None,
        copies: dict[str, tuple[str, frozenset[str]]] | None = None,
    ) -> None:
        """`copies`: old node id -> (where the node went, hashes of the copy an earlier run left); `check` tells the faults of rows."""
        self.check = check
        self.rows, self.pack, self.history = rows, pack, history
        self.resolve = {k: list(v) for k, v in (resolve or {}).items()}
        self.evidence = evidence_by_key(rows)
        self.reviews: dict[str, list[Row]] = {}
        for review in rows.table("review"):
            self.reviews.setdefault(str(review["row_key"]), []).append(review)
        self.nodes = {str(n["id"]): n for n in rows.table("node")}
        self.first = old_form_nodes(rows, pack)
        self.old = frozenset(self.first)
        self.unreadable = unreadable
        self.fate: dict[tuple[str, tuple[Any, ...]], tuple[str, Any]] = {}
        self.held: dict[str, str] = {}
        self.lowered: list[str] = []
        self.restamped: list[str] = []
        self.reviewed: set[str] = set()  # new keys whose surviving wording a reviewer passed
        self.frozen: set[str] = set()  # old nodes of files that cannot be parsed
        self.replaced: dict[str, Row] = {}  # hand edits a passed row took the place of
        self.target: dict[str, str] = {}  # old node id -> the id its recorded definition has now
        self._qualname: dict[str, str] = {}
        self._why: dict[str, str] = {}
        self._producers: dict[str, set[tuple[str, str, str]]] = {}
        self._machine: list[tuple[str, Row, str]] = []
        self._chosen: list[tuple[str, str]] = []  # (old node id, chosen id)
        self._out: dict[str, dict[tuple[Any, ...], Row]] = {t: {} for t in TABLE_ORDER}
        self.copies = {
            old: to
            for old, (to, hashes) in (copies or {}).items()
            if old in self.old and to in self.nodes and self._copy_hash(old) in hashes and not self._judged(old)
        }
        self.placed = dict(self.copies)  # old node id -> its new id, decided now or by an earlier run
        self.left: dict[str, dict[str, str]] = {}  # copies this run leaves behind

    def _copy_hash(self, node_id: str) -> str:
        return compute_row_sha256("node", self.nodes[node_id], self.evidence.get(format_row_key("node", (node_id,)), []))

    def _judged(self, node_id: str) -> bool:
        """Did anyone review or confirm the row under its old id?"""
        return bool(self.reviews.get(format_row_key("node", (node_id,)))) or self.nodes[node_id]["confidence"] == "confirmed"

    # --- where an old id can go ------------------------------------------------------------
    def _locate(self) -> None:
        for node_id in sorted(self.old):
            node, evidence = self.nodes[node_id], self.first[node_id]
            path = str(json.loads(evidence["locator_json"])["path"])
            source = str(evidence["source"])
            if node_id in self.copies:
                self.target[node_id] = self.copies[node_id]
            elif node_id in self.unreadable:
                self._why[node_id] = "commit-unreadable"
            elif self.history.unparsed(evidence):
                self.frozen.add(node_id)
                self._why[node_id] = UNPARSED
            elif node["type"] == "module":
                self.target[node_id] = new_id("module", source, path)
            else:
                qualname = self.history.definition_at(node, evidence)
                if qualname is None:
                    self._why[node_id] = self.history.not_found(node, evidence)
                else:
                    self.target[node_id] = new_id(str(node["type"]), source, path, qualname)
                    self._qualname[node_id] = qualname

    def _producers_of(self, node_id: str) -> set[tuple[str, str, str]]:
        if node_id not in self._producers:
            self._producers[node_id] = self.history.producers(self.nodes[node_id])
        return self._producers[node_id]

    def _blocked(self, node_id: str) -> str:
        """Why a protected row may not follow `node_id` automatically ("" = it may)."""
        if node_id not in self.old or node_id in self.placed:
            return ""
        if node_id in self._why:
            return self._why[node_id]
        if missing := self.history.missing_sources():
            return f"a source this KB used before cannot be read: {', '.join(missing)}"
        found = self._producers_of(node_id)
        node_type = str(self.nodes[node_id]["type"])
        if len(found) == 1 and new_id(node_type, *next(iter(found))) == self.target[node_id]:
            return ""
        return "ambiguous: " + ", ".join(sorted(new_id(node_type, *p) for p in found))

    def _is_protected(self, table: str, row: Row) -> bool:
        """Hand-written, confirmed, reviewed, or holding more than the extractor's own evidence."""
        key = row_key_for_row(table, row)
        if table == "node_concept" or row.get("origin") != "extract" or row["confidence"] == "confirmed":
            return True
        if self.reviews.get(key):
            return True
        evidence = self.evidence.get(key, [])
        if table == "chunk_node":
            return bool(evidence)
        if len(evidence) != 1 or int(evidence[0]["seq"]) != 1:
            return True
        if table != "edge":
            return False
        locator = json.loads(evidence[0]["locator_json"])
        stem = str(locator.get("path", "")).rsplit("/", 1)[-1].rsplit(".", 1)[0]
        return not (locator.get("line") == 1 and locator.get("symbol") == stem)

    def _waits(self, columns: tuple[str, ...], row: Row, choice: dict[str, str]) -> str:
        """Why a row that points at old nodes has to wait, for each end that is open ("" = it moves)."""
        parts = []
        for column in columns:
            end = str(row[column])
            reason = "" if end in choice else self._blocked(end)
            if reason:
                own = format_row_key("node", (end,)) in self.held
                parts.append(f"{_ENDS[column]} {end}: {'held itself, choose there' if own else reason}")
        return "; ".join(parts)

    def _row(self, table: str, pk: tuple[Any, ...]) -> Row:
        """The row at a key that was read from these rows, or that another row names."""
        row = self.rows.get(table, pk)
        if row is None:
            raise LookupError(f"no row {format_row_key(table, pk)}")
        return row

    # --- carry -----------------------------------------------------------------------------
    def _keep(self, table: str, row: Row, reason: str) -> None:
        """Leave a row, its evidence and its reviews under the old key."""
        key, pk = row_key_for_row(table, row), row_pk_tuple(table, row)
        self.held[key] = reason
        if row["confidence"] == "confirmed":
            self.lowered.append(key)
            row = dict(row, confidence="heuristic")
        self._out[table][pk] = row
        self.fate[(table, pk)] = ("held", reason)
        self._keep_history(key, "held")

    def _leave(self, table: str, row: Row) -> None:
        """A row of an unparsed file stays exactly as it is."""
        key, pk = row_key_for_row(table, row), row_pk_tuple(table, row)
        self.held[key] = UNPARSED
        self._out[table][pk] = row
        self.fate[(table, pk)] = ("held", UNPARSED)
        self._keep_history(key, "held")

    def _keep_history(self, key: str, outcome: str) -> None:
        for table, items in (("evidence", self.evidence), ("review", self.reviews)):
            for item in items.get(key, []):
                pk = row_pk_tuple(table, item)
                self._out[table][pk] = item
                self.fate[(table, pk)] = (outcome, key)

    def _renamed_node(self, node: Row) -> Row:
        node_id, attrs = str(node["id"]), json.loads(node["attrs_json"] or "{}")
        row = dict(node, id=self.target[node_id])
        qualname = self._qualname.get(node_id)
        if qualname and qualname != attrs.get("symbol"):
            label = qualname if node["label"] == attrs.get("symbol") else node["label"]
            row.update(label=label, attrs_json=canonical_json(dict(attrs, symbol=qualname)))
        return row

    def _renamed_evidence(self, old_key: str, new_key: str, qualname: str = "") -> list[Row]:
        renamed = []
        for evidence in self.evidence.get(old_key, []):
            locator = json.loads(evidence["locator_json"])
            if qualname and int(evidence["seq"]) == 1:
                locator["symbol"] = qualname
            renamed.append(dict(evidence, row_key=new_key, locator_json=canonical_json(locator)))
        return renamed

    def _choices(self, key: str, ends: list[str]) -> dict[str, str]:
        """Old end -> the new id a person chose for it."""
        picked: dict[str, str] = {}
        for chosen in self.resolve.pop(key, []):
            prefix, _, rest = chosen.partition(".")
            head, inside = inside_file(rest)
            name = last(inside) if inside else head.rsplit(".", 1)[-1]
            matching = [
                end
                for end in dict.fromkeys(ends)
                if end in self.old and new_id(str(self.nodes[end]["type"]), "x", "x").partition(".")[0] == prefix
            ]
            if len(matching) > 1:
                matching = [e for e in matching if json.loads(self.nodes[e]["attrs_json"]).get("symbol") == name]
            if len(matching) != 1:
                raise ResolveError(f"{key}: {chosen!r} does not match exactly one old node of the same type")
            picked[matching[0]] = chosen
            self._chosen.append((matching[0], chosen))
        return picked

    def carry(self) -> Rows:
        self._locate()
        contributors: dict[str, list[_Contributor]] = {}

        def add(key: str, item: _Contributor) -> None:
            contributors.setdefault(key, []).append(item)

        for node_id, node in self.nodes.items():
            key = format_row_key("node", (node_id,))
            if node_id not in self.old:
                add(key, _Contributor("node", node, self.evidence.get(key, []), key, True))
                continue
            if node_id in self.frozen:
                self._leave("node", node)
                continue
            protected = self._is_protected("node", node)
            choice = self._choices(key, [node_id]) if key in self.resolve else {}
            if choice:
                self.placed.update(choice)
                new_key = format_row_key("node", (choice[node_id],))
                row = dict(node, id=choice[node_id])
                add(new_key, _Contributor("node", row, self._renamed_evidence(key, new_key), key, True, True, True))
                continue
            if node_id in self.copies:
                # The node itself moved in an earlier run; its copy goes once nothing points at it.
                new_key = format_row_key("node", (self.copies[node_id],))
                self.fate[("node", (node_id,))] = ("merged", new_key)
                for item in self.evidence.get(key, []):
                    self.fate[("evidence", row_pk_tuple("evidence", item))] = ("merged", (new_key, int(item["seq"])))
                continue
            reason = self._blocked(node_id) if protected or node_id in self._why else ""
            if reason:
                self._keep("node", node, reason)
                continue
            new_key = format_row_key("node", (self.target[node_id],))
            evidence = self._renamed_evidence(key, new_key, self._qualname.get(node_id, ""))
            add(new_key, _Contributor("node", self._renamed_node(node), evidence, key, protected))
        self._hold_conflicts(contributors, nodes=True)

        stubs: set[str] = set()
        for table, columns in NODE_REFERENCES.items():
            for row in self.rows.table(table):
                key = row_key_for_row(table, row)
                ends = [str(row[c]) for c in columns]
                if not self.old.intersection(ends):
                    add(key, _Contributor(table, row, self.evidence.get(key, []), key, True))
                    continue
                if self.frozen.intersection(ends):
                    self._leave(table, row)
                    stubs.update(e for e in ends if e in self.old and e not in self.frozen)
                    continue
                if not self._is_protected(table, row):
                    self._machine.append((table, row, key))
                    continue
                choice = self._choices(key, ends) if key in self.resolve else {}
                reason = self._waits(columns, row, choice)
                if reason:
                    self._keep(table, row, reason)
                    stubs.update(e for e in ends if e in self.old)
                    continue
                names = {e: choice.get(e) or self._new(e) for e in ends}
                renamed = dict(row, **{c: names[str(row[c])] for c in columns})
                follows = bool(choice) or any(e in self.placed for e in ends)
                new_key = row_key_for_row(table, renamed)
                evidence = self._renamed_evidence(key, new_key)
                add(new_key, _Contributor(table, renamed, evidence, key, True, follows, bool(choice)))
        for table in ("source", "chunk", "schema_migration"):
            for row in self.rows.table(table):
                pk = row_pk_tuple(table, row)
                self._out[table][pk] = row
                self.fate[(table, pk)] = ("mapped", pk)
        for table in ("concept", "concept_rel", "term"):
            for row in self.rows.table(table):
                key = row_key_for_row(table, row)
                add(key, _Contributor(table, row, self.evidence.get(key, []), key, True))
        stubs.update(self._hold_conflicts(contributors, nodes=False))
        self._merge(contributors)
        # A held row still points at its old node: keep a copy of it next to the new one.
        for node_id in sorted(stubs):
            self._add_stub(node_id)
        # Evidence and reviews whose row is gone are history: they stay as they are.
        for table, items in (("evidence", self.evidence), ("review", self.reviews)):
            for key, group in items.items():
                if any((table, row_pk_tuple(table, item)) not in self.fate for item in group):
                    if not self._has_row(key):
                        self._keep_history(key, "mapped")
        return self._as_rows(self._out)

    def _has_row(self, key: str) -> bool:
        try:
            table, parts = parse_row_key(key)
        except ValueError:
            return False
        return self.rows.get(table, parts) is not None

    def _add_stub(self, node_id: str) -> None:
        key = format_row_key("node", (node_id,))
        if (node_id,) in self._out["node"]:
            return
        self._out["node"][(node_id,)] = dict(self.nodes[node_id], confidence="heuristic")
        for evidence in self.evidence.get(key, []):
            self._out["evidence"].setdefault(row_pk_tuple("evidence", evidence), evidence)
        outcome, to = self.fate.get(("node", (node_id,)), ("", ""))
        if outcome in ("mapped", "merged") and not self._blocked(node_id) and not self._judged(node_id):
            self.left[node_id] = {"to": str(to).removeprefix("node:"), "sha256": self._copy_hash(node_id)}

    def _new(self, node_id: str) -> str:
        return self.placed.get(node_id) or self.target.get(node_id, node_id)

    def _stands(self, item: _Contributor) -> bool:
        """A row a person or a reviewer is behind."""
        row = item.row
        return (
            row.get("origin") not in (None, "extract")
            or row.get("confidence") == "confirmed"
            or bool(self.reviews.get(item.old_key))
        )

    @staticmethod
    def _wording(item: _Contributor) -> str:
        """What the row says, apart from its id and who holds it."""
        skipped = ("id", "confidence", "origin")
        return canonical_json({k: v for k, v in item.row.items() if k not in skipped})

    @staticmethod
    def _hand(item: _Contributor) -> bool:
        return item.row.get("origin") != "extract"

    def _passed(self, item: _Contributor) -> bool:
        """The latest verdict on the row's current content is `pass`."""
        if item.chosen:
            return False
        table, parts = parse_row_key(item.old_key)
        current = compute_row_sha256(table, self._row(table, parts), self.evidence.get(item.old_key, []))
        verdicts = [
            (datetime.fromisoformat(str(r["reviewed_at"])), r["verdict"] != "pass", int(r["round"]))
            for r in self.reviews.get(item.old_key, [])
            if r["row_sha256"] == current
        ]
        return bool(verdicts) and not max(verdicts)[1]

    def _hold_conflicts(self, contributors: dict[str, list[_Contributor]], *, nodes: bool) -> set[str]:
        """What a person wrote or passed is never dropped: where it cannot be merged it is held.

        Returns the old nodes that held links still point at.
        """
        stubs: set[str] = set()
        for key, group in list(contributors.items()):
            if key.startswith("node:") != nodes:
                continue
            movable = [c for c in group if c.old_key != key and not c.asked]
            passed = [c for c in group if self._passed(c)]
            if len({self._wording(c) for c in passed}) > 1:
                losers, reason = [c for c in movable if c in passed], "two reviewed rows differ"
            elif passed:
                reviewed = self._wording(passed[0])
                losers = [c for c in movable if self._hand(c) and self._wording(c) != reviewed]
                reason = "hand edit differs from the reviewed row"
            else:
                losers, reason = [c for c in movable if self._hand(c)], "conflicting hand edits"
                sides = {self._wording(c) for c in losers}
                sides.update(self._wording(c) for c in group if c.old_key == key and losers and self._stands(c))
                if len(sides) < 2:
                    continue
            for item in losers:
                table, parts = parse_row_key(item.old_key)
                old_row = self._row(table, parts)
                if table == "node":
                    self._why[str(parts[0])] = reason
                else:
                    stubs.update(str(old_row[c]) for c in NODE_REFERENCES[table] if str(old_row[c]) in self.old)
                self._keep(table, old_row, reason)
            contributors[key] = [c for c in group if c not in losers]
            if not contributors[key]:
                del contributors[key]
        return stubs

    def _newer(self, a: _Contributor, b: _Contributor) -> bool:
        return bool(a.evidence and b.evidence) and self.history.newer(a.evidence[0], b.evidence[0])

    def _best(self, key: str, group: list[_Contributor]) -> _Contributor:
        """The row that survives: a passed one, else a hand edit, else the newest.

        At the same rank the row already under the new key stays.
        """
        ranked = [c for c in group if self._passed(c)] or [c for c in group if self._hand(c)]
        pool = ranked or group
        existing = next((c for c in pool if c.old_key == key), None)
        if existing is not None and ranked:
            return existing
        best = existing or pool[0]
        for item in pool:
            if item is not best and item.table == "node" and self._newer(item, best):
                best = item
        return best

    def _merged_evidence(self, key: str, best: _Contributor, group: list[_Contributor]) -> list[Row]:
        def identity(evidence: Row) -> tuple[str, str, Any]:
            return evidence["source"], evidence["locator_json"], json.loads(evidence["anchor_json"]).get("sha256")

        merged = [dict(e) for e in best.evidence]
        for item in merged:
            self.fate[("evidence", (best.old_key, int(item["seq"])))] = ("mapped", (key, int(item["seq"])))
        for other in group:
            if other is best:
                continue
            for evidence in other.evidence:
                old = ("evidence", (other.old_key, int(evidence["seq"])))
                same = next((m for m in merged if identity(m) == identity(evidence)), None)
                superseded = (
                    bool(merged)
                    and other.table in ("node", "edge")
                    and int(evidence["seq"]) == 1
                    and other.row.get("origin") == "extract"
                )
                if same is not None or superseded:
                    self.fate[old] = ("merged", (key, int((same or merged[0])["seq"])))
                else:
                    seq = max((int(m["seq"]) for m in merged), default=0) + 1
                    merged.append(dict(evidence, seq=seq))
                    self.fate[old] = ("mapped", (key, seq))
        return merged

    def _merge(self, contributors: dict[str, list[_Contributor]]) -> None:
        mixed: set[str] = set()  # nodes that merged rows with different content
        for key in sorted(contributors, key=lambda k: not k.startswith("node:")):
            group = contributors[key]
            table = group[0].table
            best = self._best(key, group)
            row, evidence = dict(best.row), self._merged_evidence(key, best, group)
            final = compute_row_sha256(table, row, evidence)
            if self._passed(best):
                self.reviewed.add(key)
            if table == "node":
                contents = {compute_row_sha256(table, c.row, c.evidence) for c in group if c.protected}
                if len(contents | {final}) > 1 or len({self._wording(c) for c in group}) > 1:
                    mixed.add(str(row["id"]))
            for item in group:
                if item is not best and item.old_key == key and self._hand(item):
                    if self._wording(item) != self._wording(best):
                        self.replaced[key] = self._row(table, parse_row_key(key)[1])
            untouched = len(group) == 1 and best.old_key == key
            reviews: list[tuple[tuple[Any, ...], str, Row]] = []
            for item in group:
                old_row = self._row(table, parse_row_key(item.old_key)[1])
                before = compute_row_sha256(table, old_row, self.evidence.get(item.old_key, []))
                ends_unmixed = not any(row[c] in mixed for c in NODE_REFERENCES.get(table, ()))
                same = not item.chosen and ends_unmixed and compute_row_sha256(table, item.row, item.evidence) == final
                for review in self.reviews.get(item.old_key, []):
                    stamp = review["row_sha256"]
                    if same and not untouched and stamp == before and stamp != final:
                        stamp = final
                        self.restamped.append(f"{key} (was {item.old_key} round {review['round']})")
                    order: tuple[Any, ...] = (int(review["round"]),)
                    if not untouched:
                        # By time; at the same time, anything but `pass` counts as later.
                        when = datetime.fromisoformat(str(review["reviewed_at"]))
                        order = (when, review["verdict"] != "pass", int(review["round"]), item.old_key)
                    reviews.append((order, item.old_key, dict(review, row_key=key, row_sha256=stamp)))
            reviews.sort(key=lambda entry: entry[0])
            for number, (_, old_key, review) in enumerate(reviews, 1):
                old_round = int(review["round"])
                number = old_round if untouched else number
                self._out["review"][(key, number)] = dict(review, round=number)
                self.fate[("review", (old_key, old_round))] = ("mapped", (key, number))
            if not untouched:
                was = any(c.row["confidence"] == "confirmed" for c in group)
                last = reviews[-1][2] if reviews else None
                good = bool(was and last and last["verdict"] == "pass" and last["row_sha256"] == final)
                if any(c.chosen for c in group):
                    # Only a row that was here and stays word for word keeps its standing.
                    kept = best.old_key == key and best.row["confidence"] == "confirmed"
                    stays = kept and compute_row_sha256(table, best.row, best.evidence) == final
                    good = stays and (last is None or good)
                row["confidence"] = "confirmed" if good else "heuristic"
                if was and not good:
                    self.lowered.append(key)
            self._out[table][row_pk_tuple(table, row)] = row
            for proof in evidence:
                self._out["evidence"][(key, int(proof["seq"]))] = proof
            for item in group:
                self.fate[(table, parse_row_key(item.old_key)[1])] = ("mapped" if item is best else "merged", key)

    # --- settle ----------------------------------------------------------------------------
    def _spots(self, node_id: str) -> set[str]:
        if node_id not in self.old:
            return {node_id}
        node_type = str(self.nodes[node_id]["type"])
        found = {new_id(node_type, *p) for p in self._producers_of(node_id)}
        return found | {self.placed[node_id]} if node_id in self.placed else found

    def settle(self, extracted: Rows, made: set[str]) -> Rows:
        """Account for the machine-made connections, given what extraction produced (`made`)."""
        self._out = {t: {row_pk_tuple(t, r): r for r in extracted.table(t)} for t in TABLE_ORDER}
        # Former names are no rows of the old files to account for: they stay, and the write gives them the new ids.
        self._out[former_names.TABLE] = {row_pk_tuple(former_names.TABLE, r): r for r in self.rows.table(former_names.TABLE)}
        produced: dict[str, list[tuple[str, ...]]] = {}
        for key in made:
            table, parts = parse_row_key(key)
            produced.setdefault(table, []).append(parts)
        for table, row, key in self._machine:
            pk = row_pk_tuple(table, row)
            spots = [self._spots(str(part)) if str(part) in self.old else {str(part)} for part in pk]
            hits = [
                format_row_key(table, parts)
                for parts in produced.get(table, [])
                if all(part in spot for part, spot in zip(parts, spots))
            ]
            if hits:
                self.fate[(table, pk)] = ("regenerated", sorted(hits))
            else:
                # A chunk link has no evidence of its own: the chunk says which file it was read from.
                chunk = table == "chunk_node"
                evidence = self._row("chunk", (row["chunk_id"],)) if chunk else self.evidence[key][0]
                if self.history.unchanged(evidence):
                    self.fate[(table, pk)] = ("deleted", "same file, not reproduced by the analyzer")
                elif any(self._blocked(str(part)) for part in pk if str(part) in self.old):
                    self._keep(table, row, "source changed and the target is not certain")
                    for part in pk:
                        if str(part) in self.old:
                            self._add_stub(str(part))
                    continue
                else:
                    columns = NODE_REFERENCES[table]
                    renamed = dict(row, **{c: self._new(str(row[c])) for c in columns})
                    new_key = row_key_for_row(table, renamed)
                    self._out[table].setdefault(row_pk_tuple(table, renamed), renamed)
                    if table == "edge":
                        self._out["evidence"].setdefault((new_key, 1), dict(evidence, row_key=new_key))
                    self.fate[(table, pk)] = ("mapped", new_key)
            for item in self.evidence.get(key, []):
                self.fate[("evidence", (key, int(item["seq"])))] = self.fate[(table, pk)]
        if self.resolve:
            raise ResolveError(f"no old row to resolve: {', '.join(sorted(self.resolve))}")
        for old_node, chosen in self._chosen:
            node = self._out["node"].get((chosen,))
            if node is None or node["type"] != self.nodes[old_node]["type"]:
                raise ResolveError(f"{chosen!r} is not a node of type {self.nodes[old_node]['type']!r}")
        self.check_accounted()
        return self._as_rows(self._out)

    def check_accounted(self) -> None:
        missing = [
            (table, row_pk_tuple(table, row))
            for table in TABLE_ORDER if table != former_names.TABLE
            for row in self.rows.table(table)
            if (table, row_pk_tuple(table, row)) not in self.fate
        ]
        if missing:
            raise UnaccountedError(f"{len(missing)} old row(s) without an outcome, e.g. {missing[:3]}")

    def _as_rows(self, out: dict[str, dict[tuple[Any, ...], Row]]) -> Rows:
        return Rows({table: [rows[pk] for pk in sorted(rows)] for table, rows in out.items()})

    def new_errors(self, result: Rows) -> list[str]:
        """C5 and C9 problems that did not exist before, old names translated first."""

        def moved(key: str) -> str:
            table, parts = parse_row_key(key)
            outcome = self.fate.get((table, parts))
            return str(outcome[1]) if outcome and outcome[0] in ("mapped", "merged") else key

        def translate(message: str) -> str:
            for old in sorted(self.target, key=len, reverse=True):
                message = message.replace(old, self.target[old])
            return message

        known_c9 = {(moved(k), v) for k, v in confirmed_problems(self.rows).items()}
        errors = [f"{k}: {v}" for k, v in confirmed_problems(result).items() if (k, v) not in known_c9]
        before = self.check(self.rows)
        known = {*before, *(translate(m) for m in before)}
        return errors + [m for m in self.check(result) if m not in known]


class _Moving:
    """The rows while ids change: what stands under an old key is dropped or carried to its new key."""

    def __init__(self, rows: Rows) -> None:
        self.rows = rows
        self.out = {t: {row_pk_tuple(t, r): r for r in rows.table(t)} for t in TABLE_ORDER}
        self.evidence = evidence_by_key(rows)
        self.reviews: dict[str, list[Row]] = {}
        for review in rows.table("review"):
            self.reviews.setdefault(str(review["row_key"]), []).append(review)
        self.lowered: list[str] = []
        self.deleted: list[str] = []

    def drop(self, table: str, key: str, pk: tuple[Any, ...]) -> None:
        self.out[table].pop(pk, None)
        for item in self.evidence.get(key, []):
            self.out["evidence"].pop(row_pk_tuple("evidence", item), None)

    def carry_evidence(self, old_key: str, new_key: str, machine: bool) -> None:
        """Everything a person added goes along; a fresh seq 1 replaces the extractor's old one."""
        have = [e for (key, _), e in self.out["evidence"].items() if key == new_key]
        seq = max((int(e["seq"]) for e in have), default=0)
        for item in self.evidence.get(old_key, []):
            if machine and int(item["seq"]) == 1 and have:
                continue
            seq += 1
            self.out["evidence"][(new_key, seq)] = dict(item, row_key=new_key, seq=seq)

    def demote(self, table: str, new_pk: tuple[Any, ...], new_key: str, was: Row) -> None:
        row = self.out[table][new_pk]
        if "confirmed" in (was["confidence"], row["confidence"]):
            self.out[table][new_pk] = dict(row, confidence="heuristic")
            self.lowered.append(new_key)

    def carry_history(self, old_key: str, new_key: str) -> None:
        last = max((int(r["round"]) for r in self.rows.table("review") if r["row_key"] == new_key), default=0)
        for number, review in enumerate(sorted(self.reviews.get(old_key, []), key=lambda r: int(r["round"])), last + 1):
            self.out["review"].pop((old_key, int(review["round"])), None)
            self.out["review"][(new_key, number)] = dict(review, row_key=new_key, round=number)

    def is_hand(self, table: str, row: Row, key: str) -> bool:
        return (
            table == "node_concept"
            or row.get("origin") != "extract"
            or row["confidence"] == "confirmed"
            or bool(self.reviews.get(key))
            or len(self.evidence.get(key, [])) > 1
        )

    def node(self, old: str, node: Row, target: str, new_path: str) -> None:
        old_key, new_key = format_row_key("node", (old,)), format_row_key("node", (target,))
        if self.is_hand("node", node, old_key):
            if node["origin"] != "extract":
                attrs = dict(json.loads(node["attrs_json"] or "{}"), path=new_path)
                self.out["node"][(target,)] = dict(node, id=target, attrs_json=canonical_json(attrs))
            self.carry_evidence(old_key, new_key, node["origin"] == "extract")
            self.carry_history(old_key, new_key)
            self.demote("node", (target,), new_key, node)
        self.drop("node", old_key, (old,))

    def reference(self, table: str, columns: tuple[str, ...], row: Row, mapping: dict[str, str]) -> None:
        old_key, pk = row_key_for_row(table, row), row_pk_tuple(table, row)
        renamed = dict(row, **{c: mapping.get(str(row[c]), row[c]) for c in columns})
        if not self.is_hand(table, row, old_key):
            self.drop(table, old_key, pk)
            if row_pk_tuple(table, renamed) not in self.out[table]:  # extraction did not make it again
                self.deleted.append(old_key)
            return
        self.out[table].pop(pk, None)
        renamed["confidence"] = "heuristic"
        new_key, new_pk = row_key_for_row(table, renamed), row_pk_tuple(table, renamed)
        existing = self.out[table].get(new_pk)
        if existing is None or renamed.get("origin", "agent") != "extract":
            self.out[table][new_pk] = renamed
        self.carry_evidence(old_key, new_key, row.get("origin") == "extract")
        for item in self.evidence.get(old_key, []):
            self.out["evidence"].pop(row_pk_tuple("evidence", item), None)
        self.carry_history(old_key, new_key)
        self.demote(table, new_pk, new_key, row)


def move_path(rows: Rows, source: str, old_path: str, new_path: str) -> Move:
    """`--resolve-path`: a person says a file moved.

    Only ids whose counterpart already exists under the new path move. Moved hand-written rows
    become heuristic and their reviews stay as history.
    """
    nodes = {str(n["id"]): n for n in rows.table("node")}
    prefixes = {node_id: node_id.partition(".")[0] for node_id in nodes}
    mapping: dict[str, str] = {}
    for node_id, node in nodes.items():
        if "/" not in node_id:
            continue
        head = new_id(str(node["type"]), source, old_path)
        if node_id != head and not node_id.startswith(f"{head}::"):
            continue
        target = new_id(str(node["type"]), source, new_path) + node_id[len(head) :]
        if target in nodes and prefixes[target] == prefixes[node_id]:
            mapping[node_id] = target
    if not mapping:
        raise ResolveError(f"nothing under {source}:{old_path} has a counterpart at {new_path} (run extract first)")

    moving = _Moving(rows)
    for old, target in mapping.items():
        moving.node(old, nodes[old], target, new_path)
    for table, columns in NODE_REFERENCES.items():
        for row in rows.table(table):
            if any(str(row[c]) in mapping for c in columns):
                moving.reference(table, columns, row, mapping)
    result = Rows({table: [items[pk] for pk in sorted(items)] for table, items in moving.out.items()})
    _check_moved(rows, result)
    return Move(result, mapping, moving.lowered, moving.deleted)


def _check_moved(before: Rows, after: Rows) -> None:
    """Only the extractor's own seq 1 may disappear in a move; every verdict stays."""

    def evidence_of(item: Row) -> tuple[Any, ...]:
        return item["source"], item["locator_json"], item["anchor_json"]

    def review_of(item: Row) -> tuple[Any, ...]:
        return item["reviewed_at"], item["verdict"], item["reason"], item["row_sha256"]

    kept = {evidence_of(e) for e in after.table("evidence")}
    machine = {
        row_key_for_row(t, r) for t in ("node", "edge") for r in before.table(t) if r.get("origin") == "extract"
    }
    lost = [
        e["row_key"]
        for e in before.table("evidence")
        if evidence_of(e) not in kept and not (int(e["seq"]) == 1 and e["row_key"] in machine)
    ]
    verdicts = {review_of(r) for r in after.table("review")}
    lost += [r["row_key"] for r in before.table("review") if review_of(r) not in verdicts]
    if lost:
        raise UnaccountedError(f"the move would lose evidence or reviews of: {', '.join(sorted(set(lost)))}")
