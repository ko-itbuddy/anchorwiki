"""Decisions: what is still open, what holds, and what was replaced by which one.

A row stores only `open` or `valid`. That a decision was replaced, or a part of it changed, follows
from the relation that names the newer one, so the two can never disagree. The pack marks its types and relations with a
`role`; the names are its own.
"""

from __future__ import annotations

import re
from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping
from typing import Any

from gungye_wiki.domain.model import Rows
from gungye_wiki.domain.pack_schema import AMENDS, DECISION, REPLACES, SAME_SUBJECT, Pack
from gungye_wiki.domain.redaction import mask_values
from gungye_wiki.domain.refuted import refuted_directly as refuted_directly, without
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.told import span, told
from gungye_wiki.domain.writer_rules import attrs_of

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
    for edge in rows.find("edge", rel=rels):
        if row_key_for_row("edge", edge) not in refuted:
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


def _parts(rows: Rows, pack: Pack, decisions: Collection[str], refuted: Collection[str]) -> list[tuple[str, str, str]]:
    """(new, old, key) of every relation by which a decision changes a part of another one.

    A relation of the same name may join other things, such as two regulations: those are left out.
    """
    rels = _rels(pack, AMENDS)
    return [
        (str(e["src"]), str(e["dst"]), key) for e in rows.find("edge", rel=rels)
        if str(e["src"]) in decisions and str(e["dst"]) in decisions
        and (key := row_key_for_row("edge", e)) not in refuted
    ]


def _part_problem(rows: Rows, pack: Pack, new: str, old: str, node: Mapping[str, Any] | None, refuted: Collection[str]) -> str:
    """Why `new`, whose row is `node`, may not change a part of `old`; "" when it may."""
    if node is not None:
        attrs = attrs_of(dict(node))
        if _text(attrs, "state") != VALID:
            return f"only a valid decision changes a part of another; {new!r} is {_text(attrs, 'state') or NOT_RECORDED}"
        if not _text(attrs, "changed"):
            return f'{new!r} needs "changed" in its attrs_json: one sentence that says which part of {old!r} it changes'
    links = _links(rows, pack, refuted)
    if old in links.get(new, ()):
        return f"{new!r} replaces {old!r}: a decision changes the whole or a part of another one, not both"
    for one, other, _ in _parts(rows, pack, {str(n["id"]) for n in rows.find("node", type=decision_types(pack))}, refuted):
        links[one].add(other)
    if _reaches(links, old, new):
        return f"{old!r} already changes {new!r}, directly or by way of others: decisions cannot change each other in a circle"
    return ""


def write_problem(rows: Rows, pack: Pack, table: str, row: Mapping[str, Any], quoted: bool) -> str:
    """Why this row may not be written; "" when it may, or when it is no decision."""
    if table == "node" and row["type"] in decision_types(pack):
        attrs = attrs_of(dict(row))
        if problem := _state_problem(attrs, quoted):
            return f"decision {row['id']!r}: {problem}"
        replaces = _links(rows, pack, refuted_directly(rows)).get(str(row["id"]))
        if _text(attrs, "state") == OPEN and replaces:
            return f"decision {row['id']!r} replaces {sorted(replaces)[0]!r}; an open decision replaces nothing"
        types = decision_types(pack)
        parts = _parts(rows, pack, {str(n["id"]) for n in rows.find("node", type=types)} | {str(row["id"])}, refuted_directly(rows))
        for old in sorted(old for new, old, _ in parts if new == str(row["id"])):
            if _text(attrs, "state") != VALID:
                return f"decision {row['id']!r} changes a part of {old!r}; only a valid decision does that"
            if not _text(attrs, "changed"):
                return f'decision {row["id"]!r} changes a part of {old!r} and needs "changed" in its attrs_json'
    elif table == "edge" and row["rel"] in _rels(pack, REPLACES):
        new, old = str(row["src"]), str(row["dst"])
        node = rows.get("node", (new,))
        if node is not None and _text(attrs_of(node), "state") != VALID:
            return f"only a valid decision replaces another; {new!r} is {_text(attrs_of(node), 'state') or NOT_RECORDED}"
        if _reaches(_links(rows, pack, refuted_directly(rows)), old, new):
            return f"{old!r} already replaces {new!r}, directly or by way of others: decisions cannot replace each other in a circle"
        if any((one, other) == (new, old) for one, other, _ in _parts(rows, pack, {new, old}, refuted_directly(rows))):
            return f"{new!r} changes a part of {old!r}: a decision changes the whole or a part of another one, not both"
    elif table == "edge" and row["rel"] in _rels(pack, AMENDS):
        new, old = str(row["src"]), str(row["dst"])
        node = rows.get("node", (new,))
        if node is None or node["type"] in decision_types(pack):
            return _part_problem(rows, pack, new, old, node, refuted_directly(rows))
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
    nodes, refuted = rows.by_key("node"), refuted_directly(rows)
    for node in nodes.values():
        if node["type"] not in types:
            continue
        key, attrs = row_key_for_row("node", node), attrs_of(node)
        state = states[str(node["id"])] = _text(attrs, "state")
        if not state:
            warnings.append(f"{key}: state not recorded")
        elif problem := _state_problem(attrs, key in quoted):
            problems.append(f"{key}: {problem}")
        warnings += [f"{key}: {name} looks like an e-mail address; a role is enough" for name in named_by_mail(attrs)]
    links = _links(rows, pack, refuted)
    for edge in rows.table("edge"):
        new, old = str(edge["src"]), str(edge["dst"])
        if edge["rel"] not in rels or old not in links.get(new, ()):
            continue
        if states.get(new) != VALID:
            problems.append(f"{row_key_for_row('edge', edge)}: {new} is {states.get(new) or NOT_RECORDED}, only a valid decision replaces another")
        if _reaches(links, old, new):
            problems.append(f"{row_key_for_row('edge', edge)}: replaces in a circle")
    for new, old, key in _parts(rows, pack, states, refuted):
        if problem := _part_problem(rows, pack, new, old, nodes.get((new,)), refuted):
            problems.append(f"{key}: {problem}")
    return problems, warnings, len(states)


def lost_originals(rows: Rows, pack: Pack, gone: Mapping[str, str]) -> list[str]:
    """One line for each decision in force whose own quote, or that of what it points to, is gone.

    `gone` is row key -> place of the original that is not there any more.
    """
    if not gone:
        return []
    between = _rels(pack, REPLACES) | _rels(pack, AMENDS) | _rels(pack, SAME_SUBJECT)
    points: dict[str, list[str]] = defaultdict(list)
    for edge in rows.table("edge"):
        if edge["rel"] not in between:
            points[str(edge["src"])] += [row_key_for_row("edge", edge), f"node:{edge['dst']}"]
    said = []
    for one, item in sorted(standing(rows, pack, refuted=refuted_directly(rows)).items()):
        if item["state"] != VALID or item["problem"] == REFUTED:
            continue
        lost = dict.fromkeys(gone[key] for key in (f"node:{one}", *points[one]) if key in gone)
        said += [told(f"{one}: what it cites is not there any more: {place}") for place in lost]
    return said


# ---- what a writer is shown ---------------------------------------------------------------------

MOST_OLDER = 5


def older_notes(rows: Rows, pack: Pack, new: str, found: Iterable[str]) -> list[str]:
    """What is said before the decision `new` is saved: up to MOST_OLDER of `found` that it may concern.

    `found` are ids in the order of the search. What was replaced, or what `new` is linked to
    already, is left out. It only shows: a relation is recorded by whoever writes, with its evidence.
    """
    known = standing(rows, pack, refuted=refuted_directly(rows))
    replaces, amends = sorted(_rels(pack, REPLACES)), sorted(_rels(pack, AMENDS))
    linked = {str(e["dst"]) for e in rows.find("edge", src=new) if e["rel"] in (*replaces, *amends)}
    older = [
        one for one in found
        if one != new and one not in linked and one in known and known[one]["state"] != REPLACED and known[one]["problem"] != REFUTED
    ][:MOST_OLDER]
    if not older:
        return []
    said = [f"before {told(new)} is saved: it may concern these older decisions."]
    for one in older:
        label = str((rows.get("node", (one,)) or {}).get("label") or "")
        said.append(f"  {told(one)} {told(mask_values(label))}{describe(known[one])}")
    how = [f'where it decides one of them anew, record an edge {{"src": "{told(new)}", "rel": "{rel}", "dst": "<that one>"}}' for rel in replaces[:1]]
    how += [f'where it changes only a part, say that part in one sentence as "changed" in its attrs_json and record the edge with "rel": "{rel}"' for rel in amends[:1]]
    if how:
        said.append(f"  Nothing is linked by itself: {'; '.join(how)}; otherwise record nothing. An edge takes evidence like any other row.")
    return said


# ---- what a reader is told ----------------------------------------------------------------------


def _trimmed(nodes: Collection[str], onward: Mapping[str, Collection[str]]) -> tuple[list[str], set[str]]:
    """(`nodes` in an order in which everything `onward` of one comes before it, the ones this never ends for)."""
    back: dict[str, set[str]] = defaultdict(set)
    waits = {one: len(onward.get(one, ())) for one in nodes}
    for one in nodes:
        for other in onward.get(one, ()):
            back[other].add(one)
    order = sorted(one for one in nodes if not waits[one])
    for one in order:  # it grows while it is read
        for before in sorted(back[one]):
            waits[before] -= 1
            if not waits[before]:
                order.append(before)
    return order, set(nodes) - set(order)


def _successors(rows: Rows, pack: Pack, valid: Collection[str], known: Collection[str], refuted: Collection[str]) -> tuple[dict[str, set[str]], list[set[str]]]:
    """(decision -> the ones that replace it directly, the circles in which decisions replace each other)."""
    after: dict[str, set[str]] = {one: set() for one in known}
    before: dict[str, set[str]] = {one: set() for one in known}
    for new, olds in _links(rows, pack, refuted).items():
        for old in olds:
            if new in valid and old in after:
                after[old].add(new)
                before[new].add(old)
    rest = _trimmed(known, after)[1]
    rest = _trimmed(rest, {one: before[one] & rest for one in rest})[1]
    circles = []
    while rest:  # what is left are circles and what lies between two of them; nearly always nothing
        one = min(rest)
        circle = _onward(after, one) & _onward(before, one)
        rest -= circle | {one}
        if circle:
            circles.append(circle)
    for circle in circles:
        for one in circle:
            after[one] -= circle
    return after, circles


def _onward(links: Mapping[str, Collection[str]], start: str) -> set[str]:
    """Everything that can be reached from `start`; itself only by way of a circle."""
    seen: set[str] = set()
    todo = list(links.get(start, ()))
    while todo:
        one = todo.pop()
        if one not in seen:
            seen.add(one)
            todo.extend(links.get(one, ()))
    return seen


def standing(
    rows: Rows, pack: Pack, *, refuted: Collection[str] = (), changed: Mapping[str, str] | None = None
) -> dict[str, Standing]:
    """Decision id -> how it stands now.

    `rows` still hold what review refuted. `refuted` are the keys that review refuted themselves,
    `changed` gives QUOTE_CHANGED or NOT_CHECKED for a key whose original is not as it was. A
    successor that has a problem stays the successor and says so: neither the old decision nor an
    earlier successor silently takes its place.
    """
    changed = changed or {}
    types = decision_types(pack)
    nodes = {str(n["id"]): n for n in rows.find("node", type=types)}
    if not nodes:
        return {}
    attrs = {i: attrs_of(n) for i, n in nodes.items()}
    after, circles = _successors(rows, pack, {i for i in nodes if _text(attrs[i], "state") == VALID}, nodes, refuted)
    own = {i: REFUTED if f"node:{i}" in refuted else changed.get(f"node:{i}", "") for i in nodes}
    rels = _rels(pack, REPLACES)
    unsure = {
        (str(e["src"]), str(e["dst"])): changed[key] for e in rows.find("edge", rel=rels)
        if (key := row_key_for_row("edge", e)) in changed
    }

    def age(one: str) -> tuple[str, str]:
        return _text(attrs[one], "decided_on"), one

    # The decisions at the end of every way onward, and the step towards the newest of them.
    ends: dict[str, frozenset[str]] = {}
    step: dict[str, str] = {}
    for one in _trimmed(nodes, after)[0]:
        ends[one] = frozenset().union(*(ends[new] for new in after[one])) if after[one] else frozenset((one,))
        if after[one]:
            newest = max(ends[one], key=age)
            step[one] = max((new for new in after[one] if newest in ends[new]), key=age)

    ranks = {key: spec.authority for key, spec in pack.evidence_kinds.items()}
    authority: dict[str, int] = defaultdict(int)
    for item in rows.find("evidence", row_key={f"node:{one}" for one in nodes}):
        name = str(item["row_key"]).removeprefix("node:")
        authority[name] = max(authority[name], ranks.get(str(item["kind"]), 0))

    found: dict[str, Standing] = {}
    for one in nodes:
        way: list[str] = []
        at, trouble, last = "", "", one
        while last in step:
            new = step[last]
            if problem := own[new] or unsure.get((new, last), ""):
                at, trouble = new, problem  # the last one on the way, the newest itself before all others
            way.append(new)
            last = new
        state = REPLACED if way else _text(attrs[one], "state")
        found[one] = {
            "state": state if state in (OPEN, VALID, REPLACED) else NOT_RECORDED,
            **{name: mask_values(_text(attrs[one], name)) for name in ("question", "owner", "default", "decided_on", "decided_by")},
            "problem": own[one],
            "replaced_by": last if way else "", "way": way, "newest_problem": trouble, "problem_at": at,
            "conflicts_with": [], "authority": authority[one],
        }
        if found[one]["default"].casefold() == NOTHING_IN_USE:
            found[one]["default"] = ""

    against: dict[str, set[str]] = defaultdict(set)
    for one, saying in ends.items():
        if len(saying) > 1:  # several say that they replaced it, also when one of them has a problem
            against[one] |= saying - {found[one]["replaced_by"]}
            for end in saying:
                against[end] |= saying - {end}
    for circle in circles:
        saying = frozenset().union(*(ends[one] for one in circle))
        for end in saying:
            against[end] |= saying - {end}
    same = _rels(pack, SAME_SUBJECT)
    for edge in rows.table("edge"):
        a, b = str(edge["src"]), str(edge["dst"])
        if edge["rel"] not in same or a not in nodes or b not in nodes or row_key_for_row("edge", edge) in refuted:
            continue
        for x in ends[a]:
            for y in ends[b] - {x}:
                if all(found[i]["state"] == VALID and own[i] != REFUTED for i in (x, y)):
                    against[x].add(y)
                    against[y].add(x)
    for one, others in against.items():
        found[one]["conflicts_with"] = sorted(others, key=lambda other: _weight(found, other))
    for new, old, key in sorted(_parts(rows, pack, nodes, refuted)):
        if _text(attrs[new], "state") != VALID:
            continue
        said = mask_values(_text(attrs[new], "changed"))
        trouble = own[new] or changed.get(key, "")
        found[old].setdefault("amended_by", []).append({"by": new, "changed": said, "problem": trouble})
        found[new].setdefault("amends", []).append(old)
        found[new]["changed"] = said
    return found


def replaced_directives(rows: Rows, pack: Pack, replacement: str = "") -> list[tuple[str, str, str]]:
    known = standing(rows, pack, refuted=refuted_directly(rows))
    replaced = {old: str(state["replaced_by"]) for old, state in known.items()
                if state["state"] == REPLACED and (not replacement or state["replaced_by"] == replacement)}
    return sorted((str(row["id"]), str(row["label"]), replaced[str(row["id"])])
                  for row in rows.find("node", id=set(replaced))) if replaced else []


def _weight(found: Mapping[str, Standing], one: str) -> tuple[bool, int, str]:
    return found[one]["problem"] == REFUTED, -int(found[one]["authority"]), one


def is_open(item: Mapping[str, Any] | None) -> bool:
    return item is not None and item["state"] == OPEN and item["problem"] != REFUTED


def not_in_force(item: Mapping[str, Any] | None) -> str:
    """Why this decision is no basis for a statement about what holds; "" when it is one, or is no decision."""
    if item is None:
        return ""
    if item["state"] in (OPEN, REPLACED):
        return REFUTED if item["problem"] == REFUTED else str(item["state"])
    return str(item["problem"])


def back_in_force(rows: Rows, pack: Pack, keys: Collection[str]) -> list[str]:
    """Decisions that are replaced now and would be valid without the rows of these keys and what rests on them."""
    gone = {*keys, *(
        key for edge in rows.table("edge")
        if not {f"node:{edge['src']}", f"node:{edge['dst']}"}.isdisjoint(keys) and (key := row_key_for_row("edge", edge)))}
    left = without(rows, gone)
    now, then = (standing(r, pack, refuted=refuted_directly(r)) for r in (rows, left))
    return sorted(i for i, item in then.items() if item["state"] == VALID and now[i]["state"] == REPLACED)


def place(item: Mapping[str, Any] | None) -> int:
    """Order of reading: 0 what holds, 1 what is open, 2 what was replaced, 3 what review refuted."""
    if item is None:
        return 0
    if item["problem"] == REFUTED:
        return 3
    return {OPEN: 1, REPLACED: 2}.get(item["state"], 0)


def arranged(ids: Iterable[str], known: Mapping[str, Standing], available: Collection[str]) -> list[str]:
    """`ids` in the order of reading, see `place`.

    The newest successor of a replaced decision, the other sides of a conflict and what changed a part
    of a decision are added where they are `available`; of two that conflict the one with the higher authority comes first.
    """
    groups: tuple[list[str], ...] = ([], [], [], [])
    seen: set[str] = set()

    def put(one: str) -> None:
        if one in seen:
            return
        item = known.get(one)
        if item is None:
            seen.add(one)
            groups[0].append(one)
            return
        sides = [i for i in item["conflicts_with"] if i in available and i not in seen]
        if item["state"] == REPLACED:
            seen.add(one)
            if item["replaced_by"] in available:
                put(item["replaced_by"])
            for side in sides:
                put(side)
            groups[place(item)].append(one)
            return
        for side in sorted([one, *sides], key=lambda i: _weight(known, i)):
            seen.add(side)
            groups[place(known[side])].append(side)
        for part in item.get("amended_by", ()):  # what changed a part of it is read with it
            if part["by"] in available:
                put(part["by"])

    for one in ids:
        put(one)
    return [one for group in groups for one in group]


def stands_beside(edge: Mapping[str, Any], known: Mapping[str, Standing]) -> str:
    """What is shown beside a relation of a decision that is not in force. Open ones have a mark of their own there."""
    ends = [end for end in (str(edge["src"]), str(edge["dst"])) if not is_open(known.get(end))]
    said = [(end, why) for end in ends if (why := not_in_force(known.get(end)))]
    return "".join(told(f" [{end}: {why}]") for end, why in said)


_TROUBLE = {REFUTED: "review refuted {it}", QUOTE_CHANGED: "the quote of {it} has changed", NOT_CHECKED: "the quote of {it} could not be checked"}


def doubt_about(item: Mapping[str, Any]) -> str:
    return f" [not certain: {_TROUBLE[item['problem']].format(it='this one')}]" if item["problem"] else ""


def _said_of_parts(item: Mapping[str, Any]) -> str:
    """What still holds of a decision that was not replaced, and what it changes of older ones."""
    said = []
    for part in item.get("amended_by", ()):
        trouble = f" ({_TROUBLE[part['problem']].format(it='it')}, so this change is not certain)" if part["problem"] else ""
        said.append(f" [partly changed by {told(part['by'])}: {told(part['changed']) or 'the part is not named'}; the rest still holds{trouble}]")
    if olds := item.get("amends"):
        said.append(f" [changes a part of {', '.join(told(old) for old in olds)}: {told(item.get('changed', '')) or 'the part is not named'}]")
    return "".join(said)


def describe(item: Mapping[str, Any] | None) -> str:
    """What is shown beside a decision; "" for a row that is none."""
    if not item:
        return ""
    if item["problem"] == REFUTED:
        return " [refuted, not in force]"
    doubt, parts = doubt_about(item), "" if item["state"] == REPLACED else _said_of_parts(item)
    item = {key: told(value) if isinstance(value, str) else [told(one) for one in value] if key in ("conflicts_with", "way") else value for key, value in item.items()}
    against = f" [conflicts with {', '.join(item['conflicts_with'])}]" if item["conflicts_with"] else ""
    if item["state"] == OPEN:
        until = f"until then {item['default']}" if item["default"] else "nothing is in use until then"
        return f" [open: {item['owner'] or 'nobody named'} decides, {until}]{doubt}{parts}"
    if item["state"] == VALID:
        return f" [valid since {item['decided_on'] or 'an unknown date'}]{against}{doubt}{parts}"
    if item["state"] == REPLACED:
        by_way = f" by way of {', '.join(item['way'][:-1])}" if len(item["way"]) > 1 else ""
        which = "that one" if item["problem_at"] == item["replaced_by"] else item["problem_at"]
        trouble = f"; {_TROUBLE[item['newest_problem']].format(it=which)}, so what holds now is not certain" if item["newest_problem"] else ""
        also = f" [also replaced by {', '.join(item['conflicts_with'])}]" if item["conflicts_with"] else ""
        return f" [replaced by {item['replaced_by']}{by_way}{trouble}]{also}"
    return f" [state not recorded]{doubt}{parts}"


def doubts(shown: Iterable[str], known: Mapping[str, Standing]) -> list[str]:
    """Warnings about the decisions among `shown`."""
    why = {REFUTED: "검토에서 반박됐습니다", QUOTE_CHANGED: "근거 원문이 바뀌었습니다", NOT_CHECKED: "근거 원문을 확인하지 못했습니다"}
    said = []
    for one in shown:
        item = known.get(one)
        if item is None or item["problem"] == REFUTED:
            continue
        if item["newest_problem"]:
            said.append(
                f"`{span(one)}` 은(는) `{span(item['replaced_by'])}` (으)로 대체됐는데, `{span(item['problem_at'])}` 의 결정은 {why[item['newest_problem']]}. "
                "옛 결정이 다시 유효하다고 보지 마세요.")
        for part in item.get("amended_by", ()) if item["state"] != REPLACED else ():
            said.append(
                f"`{span(one)}` 은(는) 일부가 `{span(part['by'])}` (으)로 바뀌었습니다: {told(part['changed']) or '바뀐 부분이 적혀 있지 않습니다'}. "
                "나머지는 그대로입니다." + (f" 다만 `{span(part['by'])}` 의 결정은 {why[part['problem']]}." if part["problem"] else ""))
        if item["conflicts_with"] and item["state"] == VALID:
            sides = sorted([one, *item["conflicts_with"]], key=lambda side: _weight(known, side))
            named = [f"`{span(side)}`" + (f" ({why[known[side]['problem']]})" if known[side]["problem"] else "") for side in sides]
            said.append(f"결정끼리 어긋납니다 (근거 순위가 높은 순): {', '.join(named)}. 어느 쪽이 맞는지 정해지지 않았습니다.")
    return list(dict.fromkeys(said))
