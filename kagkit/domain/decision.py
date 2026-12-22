"""Decisions: what is still open, what holds, and what was replaced by which one.

A row stores only `open` or `valid`. That a decision was replaced follows from the relation that
names its successor, so the two can never disagree. The pack marks its types and relations with a
`role`; the names are its own.
"""

from __future__ import annotations

import json
import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from kagkit.domain.model import Rows
from kagkit.domain.pack_schema import DECISION, REPLACES, SAME_SUBJECT, Pack
from kagkit.domain.row_hash import latest_verdicts, row_key_for_row
from kagkit.domain.writer_rules import attrs_of

OPEN, VALID = "open", "valid"  # stored
REPLACED, NOT_RECORDED = "replaced", "not recorded"  # worked out
NOTHING_IN_USE = "none"  # the default of an open decision until which nothing is in use
REFUTED, QUOTE_CHANGED, NOT_CHECKED = "refuted", "quote changed", "not checked"
_MAIL = re.compile(r"[^\s@]+@[^\s@]+\.[^\s@]+")

Standing = dict[str, Any]


def decision_types(pack: Pack) -> frozenset[str]:
    return frozenset(key for key, spec in pack.node_types.items() if spec.role == DECISION)


def _rels(pack: Pack, role: str) -> frozenset[str]:
    return frozenset(key for key, spec in pack.rels.items() if spec.role == role)


def _text(attrs: Mapping[str, Any], name: str) -> str:
    return str(attrs.get(name) or "").strip()


# ---- what may be stored -------------------------------------------------------------------------


def _state_problem(attrs: Mapping[str, Any], quoted: bool) -> str:
    state = _text(attrs, "state")
    if state == OPEN:
        missing = [name for name in ("question", "owner", "default") if not _text(attrs, name)]
        hint = f'; write "{NOTHING_IN_USE}" as the default when nothing is in use until then' if "default" in missing else ""
        return f"an open decision needs: {', '.join(missing)}{hint}" if missing else ""
    if state == VALID:
        missing = [name for name in ("decided_on", "decided_by") if not _text(attrs, name)]
        missing += [] if quoted else ["a quote from a registered source (evidence)"]
        return f"a valid decision needs: {', '.join(missing)}" if missing else ""
    if state == REPLACED:
        return "'replaced' is not stored: record the relation from the new decision to this one"
    return f"the state of a decision is {OPEN!r} or {VALID!r}, not {state!r}"


def _links(rows: Rows, pack: Pack, refuted: Collection[str]) -> dict[str, set[str]]:
    """New decision -> the ones it replaces, without the relations that review refuted themselves."""
    rels, links = _rels(pack, REPLACES), defaultdict(set)
    for edge in rows.table("edge"):
        if edge["rel"] in rels and row_key_for_row("edge", edge) not in refuted:
            links[str(edge["src"])].add(str(edge["dst"]))
    return links


def _reaches(links: Mapping[str, Collection[str]], start: str, goal: str) -> bool:
    seen, todo = set(), [start]
    while todo:
        one = todo.pop()
        if one == goal:
            return True
        if one not in seen:
            seen.add(one)
            todo.extend(links.get(one, ()))
    return False


def refuted_directly(rows: Rows) -> frozenset[str]:
    return frozenset(key for key, review in latest_verdicts(rows).items() if review["verdict"] == "refuted")


def write_problem(rows: Rows, pack: Pack, table: str, row: Mapping[str, Any], quoted: bool) -> str:
    """Why this row may not be written; "" when it may, or when it is no decision."""
    if table == "node" and row["type"] in decision_types(pack):
        attrs = attrs_of(dict(row))
        if problem := _state_problem(attrs, quoted):
            return f"decision {row['id']!r}: {problem}"
        replaces = _links(rows, pack, refuted_directly(rows)).get(str(row["id"]))
        if attrs["state"] == OPEN and replaces:
            return f"decision {row['id']!r} replaces {sorted(replaces)[0]!r}; an open decision replaces nothing"
    elif table == "edge" and row["rel"] in _rels(pack, REPLACES):
        new, old = str(row["src"]), str(row["dst"])
        node = rows.get("node", (new,))
        if node is not None and _text(attrs_of(node), "state") != VALID:
            return f"only a valid decision replaces another; {new!r} is {_text(attrs_of(node), 'state') or NOT_RECORDED}"
        if _reaches(_links(rows, pack, refuted_directly(rows)), old, new):
            return f"{old!r} already replaces {new!r}, directly or by way of others: decisions cannot replace each other in a circle"
    return ""


def named_by_mail(attrs: Mapping[str, Any]) -> list[str]:
    """Fields that hold an e-mail address where a role belongs."""
    return [name for name in ("owner", "decided_by") if _MAIL.search(_text(attrs, name))]


def stored_problems(rows: Rows, pack: Pack) -> tuple[list[str], list[str], int]:
    """(problems, warnings, number of decisions) of what is stored."""
    types, rels = decision_types(pack), _rels(pack, REPLACES)
    quoted = {str(e["row_key"]) for e in rows.table("evidence")}
    states: dict[str, str] = {}
    problems, warnings = [], []
    for node in rows.table("node"):
        if node["type"] not in types:
            continue
        key, attrs = row_key_for_row("node", node), attrs_of(node)
        state = states[str(node["id"])] = _text(attrs, "state")
        if not state:
            warnings.append(f"{key}: state not recorded")
        elif problem := _state_problem(attrs, key in quoted):
            problems.append(f"{key}: {problem}")
        warnings += [f"{key}: {name} looks like an e-mail address; a role is enough" for name in named_by_mail(attrs)]
    links = _links(rows, pack, refuted_directly(rows))
    for edge in rows.table("edge"):
        new, old = str(edge["src"]), str(edge["dst"])
        if edge["rel"] not in rels or old not in links.get(new, ()):
            continue
        if states.get(new) != VALID:
            problems.append(f"{row_key_for_row('edge', edge)}: {new} is {states.get(new) or NOT_RECORDED}, only a valid decision replaces another")
        if _reaches(links, old, new):
            problems.append(f"{row_key_for_row('edge', edge)}: replaces in a circle")
    return problems, warnings, len(states)


# ---- what a reader is told ----------------------------------------------------------------------


def standing(
    rows: Rows, pack: Pack, *, refuted: Collection[str] = (), changed: Mapping[str, str] | None = None
) -> dict[str, Standing]:
    """Decision id -> how it stands now.

    `rows` still hold what review refuted. `refuted` are the keys that review refuted themselves,
    `changed` gives QUOTE_CHANGED or NOT_CHECKED for a key whose original is not as it was. A successor that has a problem stays the
    successor and says so: the old decision does not silently come back.
    """
    changed = changed or {}
    types = decision_types(pack)
    nodes = {str(n["id"]): n for n in rows.table("node") if n["type"] in types}
    if not nodes:
        return {}
    attrs = {i: attrs_of(n) for i, n in nodes.items()}
    links = _links(rows, pack, refuted)
    after: dict[str, set[str]] = defaultdict(set)
    for new, olds in links.items():
        for old in olds:
            if new in nodes and old in nodes and _text(attrs[new], "state") == VALID and not _reaches(links, old, new):
                after[old].add(new)
    rels = _rels(pack, REPLACES)
    unsure = {
        (str(e["src"]), str(e["dst"])): changed[key] for e in rows.table("edge")
        if e["rel"] in rels and (key := row_key_for_row("edge", e)) in changed
    }

    def problem(new: str, old: str) -> str:
        if f"node:{new}" in refuted:
            return REFUTED
        return changed.get(f"node:{new}") or unsure.get((new, old), "")

    def successor(old: str) -> str:
        return max(after[old], key=lambda new: (not problem(new, old), _text(attrs[new], "decided_on"), new))

    ranks = {key: spec.authority for key, spec in pack.evidence_kinds.items()}
    authority: dict[str, int] = defaultdict(int)
    for item in rows.table("evidence"):
        name = str(item["row_key"]).removeprefix("node:")
        authority[name] = max(authority[name], ranks.get(str(item["kind"]), 0))

    found: dict[str, Standing] = {}
    for one in nodes:
        way = []
        last, trouble = one, ""
        while last in after:
            new = successor(last)
            trouble = problem(new, last)
            way.append(new)
            last = new
        state = REPLACED if way else _text(attrs[one], "state")
        found[one] = {
            "state": state if state in (OPEN, VALID, REPLACED) else NOT_RECORDED,
            **{name: _text(attrs[one], name) for name in ("question", "owner", "default", "decided_on", "decided_by")},
            "replaced_by": last if way else "", "way": way, "newest_problem": trouble,
            "conflicts_with": [], "authority": authority[one],
        }
        if found[one]["default"].casefold() == NOTHING_IN_USE:
            found[one]["default"] = ""

    def in_force(one: str) -> bool:
        return one in found and found[one]["state"] == VALID and not {f"node:{one}"} & {*refuted, *changed}

    same = _rels(pack, SAME_SUBJECT)
    pairs = {(str(e["src"]), str(e["dst"])) for e in rows.table("edge") if e["rel"] in same and row_key_for_row("edge", e) not in refuted}
    pairs |= {(a, b) for news in after.values() for a in news for b in news if a < b}  # both say that they replaced one
    for a, b in pairs:
        if a != b and in_force(a) and in_force(b):
            for one, other in ((a, b), (b, a)):
                if other not in found[one]["conflicts_with"]:
                    found[one]["conflicts_with"].append(other)
    for item in found.values():
        item["conflicts_with"].sort(key=lambda other: _weight(found, other))
    return found


def _weight(found: Mapping[str, Standing], one: str) -> tuple[int, str]:
    return -int(found[one]["authority"]), one


def open_decisions(rows: Rows, pack: Pack) -> frozenset[str]:
    """Ids of the decisions that are not taken yet."""
    return frozenset(i for i, item in standing(rows, pack, refuted=refuted_directly(rows)).items() if item["state"] == OPEN)


def is_undecided(first: str, known: Mapping[str, Standing]) -> bool:
    """Whether the best row that was found says that this is not decided yet."""
    return first in known and known[first]["state"] == OPEN


def arranged(ids: Iterable[str], known: Mapping[str, Standing], available: Collection[str]) -> list[str]:
    """`ids` in the order of reading: what holds, then what is open, then what was replaced.

    The newest successor of a replaced decision and the other side of a conflict are added where
    they are `available`; of two that conflict the one with the higher authority comes first.
    """
    holds: list[str] = []
    is_open: list[str] = []
    replaced: list[str] = []

    def put(one: str) -> None:
        item = known.get(one)
        if one in holds or one in is_open or one in replaced:
            return
        if item is None:
            holds.append(one)
        elif item["state"] == REPLACED:
            if item["replaced_by"] in available:
                put(item["replaced_by"])
            replaced.append(one)
        elif item["state"] == OPEN:
            is_open.append(one)
        else:
            sides = [one, *(o for o in item["conflicts_with"] if o in available and o not in holds)]
            holds.extend(sorted(sides, key=lambda side: _weight(known, side)))

    for one in ids:
        put(one)
    return holds + is_open + replaced


def describe(item: Mapping[str, Any] | None) -> str:
    """What is shown beside a decision; "" for a row that is none."""
    if not item:
        return ""
    if item["state"] == OPEN:
        until = f"until then {item['default']}" if item["default"] else "nothing is in use until then"
        return f" [open: {item['owner'] or 'nobody named'} decides, {until}]"
    if item["state"] == VALID:
        against = f" [conflicts with {', '.join(item['conflicts_with'])}]" if item["conflicts_with"] else ""
        return f" [valid since {item['decided_on'] or 'an unknown date'}]{against}"
    if item["state"] == REPLACED:
        by_way = f" by way of {', '.join(item['way'][:-1])}" if len(item["way"]) > 1 else ""
        trouble = {REFUTED: "; review refuted that one, so what holds now is not certain",
                   QUOTE_CHANGED: "; the quote of that one has changed, so what holds now is not certain",
                   NOT_CHECKED: "; the quote of that one could not be checked"}
        return f" [replaced by {item['replaced_by']}{by_way}{trouble.get(item['newest_problem'], '')}]"
    return " [state not recorded]"


def doubts(shown: Iterable[str], known: Mapping[str, Standing]) -> list[str]:
    """Warnings about the decisions among `shown`."""
    said = []
    for one in shown:
        item = known.get(one)
        if item is None:
            continue
        if item["newest_problem"]:
            why = {REFUTED: "검토에서 반박됐습니다", QUOTE_CHANGED: "근거 원문이 바뀌었습니다"}.get(
                item["newest_problem"], "근거 원문을 확인하지 못했습니다")
            said.append(f"`{one}` 은(는) `{item['replaced_by']}` (으)로 대체됐는데, 새 결정은 {why}. 옛 결정이 다시 유효하다고 보지 마세요.")
        if item["conflicts_with"]:
            sides = sorted([one, *item["conflicts_with"]], key=lambda side: _weight(known, side))
            said.append(f"유효한 결정끼리 어긋납니다 (근거 순위가 높은 순): {', '.join(f'`{side}`' for side in sides)}. 어느 쪽이 맞는지 정해지지 않았습니다.")
    return list(dict.fromkeys(said))
