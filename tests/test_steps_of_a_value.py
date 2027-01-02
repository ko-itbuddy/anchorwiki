"""All steps of one value, from where it comes in to where it goes, and that they are never said to be all when one may be missing."""

from __future__ import annotations

import json
import unittest
from types import SimpleNamespace
from typing import Any

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.application.value_uc import steps_of_value
from gungye_wiki.domain.answer_schema import grade_badge
from gungye_wiki.domain.reach import BEHIND, LIMIT, LIMIT_HIT, NEVER_READ, NOT_ASKED, OPEN_PLACE, READ_FAILED, UNTIED
from gungye_wiki.domain.value_steps import AFTER, BEFORE, CHANGED, ENTERS, FIELD_ENDS, LEAVES, NOT_FOLLOWED, UNDECIDED, ValueTable
from gungye_wiki.domain.value_steps_text import WORDS, lines_of_value, value_as_dict
from gungye_wiki.domain.value_use import DIFFERS, FAILS, FIELD_LEFT_OUT, IF_EMPTY, PASSED_ON, REFUSED, ROW_LEFT_OUT, UNCONFIRMED
from tests.test_how_far_it_looked import Git, Wiki
from tests.test_look_before_a_change import PACK, Known

RAW, ORDER, SCORE = "column.raw/main/parcel::name", "column.shop/main/orders::name", "column.shop/main/score::name"
SENT, GOT, SHOWN, SEEN = "field.in/Out::name", "field.shop/In::name", "field.shop/List::name", "field.web/List::name"
TAKE, SEND, SAVE, FILL, LIST, PAGE = (f"function.{one}" for one in ("in/a.py::take", "in/a.py::send", "shop/b.py::save", "shop/b.py::fill", "shop/b.py::list", "web/c.ts::Page"))
TABLES = {"table.raw/main/parcel": RAW, "table.shop/main/orders": ORDER, "table.shop/main/score": SCORE}
Row = tuple[str, str, str]
Told = dict[Row, list[tuple[int, str, tuple[str, ...]]]]

# The example of the issue: a parcel comes in without the name of its receiver.
STORY: Told = {  # relation -> its statements: line, what becomes of the empty value, what a value is made from
    (TAKE, "sets_value", RAW): [(1, REFUSED, ())],
    (SEND, "uses_value", RAW): [(2, FIELD_LEFT_OUT, ())], (SEND, "sets_value", SENT): [(2, FIELD_LEFT_OUT, (RAW,))],
    (SENT, "same_value", GOT): [(3, PASSED_ON, ())],
    (SAVE, "uses_value", GOT): [(4, PASSED_ON, ())], (SAVE, "sets_value", ORDER): [(4, PASSED_ON, (GOT,))],
    (FILL, "uses_value", ORDER): [(5, ROW_LEFT_OUT, ())], (FILL, "sets_value", SCORE): [(5, ROW_LEFT_OUT, (ORDER,))],
    (LIST, "uses_value", ORDER): [(6, FAILS, ())], (LIST, "sets_value", SHOWN): [(6, FAILS, (ORDER,))],
    (SHOWN, "same_value", SEEN): [(7, PASSED_ON, ())],
    (PAGE, "uses_value", SEEN): [(8, FAILS, ())],
}
ALL = (RAW, ORDER, SCORE)
NAMES = ("in", "shop", "web")  # the registered sources


def key(row: Row) -> str:
    return f"edge:{'|'.join(row)}"


class Values(Wiki):
    def __init__(self, told: Told, read: dict[str, dict[str, str]], gaps: list[dict[str, Any]]) -> None:
        super().__init__(read, gaps)
        self.told = told
        self.edges = [*told, *((table, "has", column) for table, column in TABLES.items())]
        for one in {end for a, _, b in self.edges for end in (a, b)}:
            label = one.rpartition("::")[2] if one.startswith(("function", "field")) else one.rpartition("/")[2].replace("::", ".")
            self.nodes[one] = {"id": one, "type": one.partition(".")[0], "label": label, "attrs_json": "{}", "confidence": "tool-checked"}

    def neighbours(self, ids: Any, rel: Any = None, direction: str = "both", depth: int = 1) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        nodes, edges = super().neighbours(ids, rel, direction, depth)
        out = []
        for e in edges:
            said = self.told.get((e["src"], e["rel"], e["dst"]), [])
            words, made = {word for _, word, _ in said}, sorted({one for _, _, those in said for one in those})
            attrs = {"if_empty": words.pop() if len(words) == 1 else DIFFERS, **({"from": json.dumps(made)} if made else {})}
            out.append({**e, "attrs_json": json.dumps(attrs if said and e["rel"].endswith("_value") else {})})
        return nodes, out

    def evidence(self, row: str) -> list[dict[str, Any]]:
        said = next((places for one, places in self.told.items() if key(one) == row), None)
        if said is None:
            return super().evidence(row)
        several = len({made for _, _, made in said}) > 1
        return [{"row_key": row, "source": row.partition(".")[2].partition("/")[0], "kind": "code", "anchor_json": '{"commit": "c0ffee1"}', "locator_json": json.dumps(
            {"path": "a.py", "line": line, "line_end": line, "said": word, **({"from": json.dumps(list(made))} if several else {})})} for line, word, made in said]


def view_of(told: Told, *, gaps: list[dict[str, Any]] | None = None, read: dict[str, dict[str, str]] | None = None, stale: tuple[Row, ...] = (),
            refuted: tuple[Row, ...] = (), links: tuple[str, ...] = ()) -> SimpleNamespace:
    store = Values(told, dict.fromkeys(NAMES, {}) if read is None else read, gaps or [])
    current = Values({one: said for one, said in told.items() if one not in stale}, {}, [])
    return SimpleNamespace(full=store, current=current, stale=Known({key(one): [{"status": "changed"}] for one in stale}), refuted=Known(dict.fromkeys(map(key, refuted), True)),
                           links=[SimpleNamespace(kb=kb) for kb in links], by_person=Known(), addresses=[])


def look(told: Told = STORY, start: str = ORDER, *, follow: tuple[str, ...] = ALL, git: Git | None = None, limit: int = LIMIT,
         view: SimpleNamespace | None = None, **how: Any) -> ValueTable:
    sources = [{"name": name, "kind": "code", "location": name, "main_branch": "main", "settings_json": "{}"} for name in NAMES]
    fs = SimpleNamespace(resolve_path=lambda base, path: f"{base}/{path}", join_path=lambda *parts: "/".join(parts), exists=lambda path: False)
    found = steps_of_value(view or view_of(told, **how), PACK, {"id": start, "type": start.partition(".")[0]}, follow, sources, git or Git(), fs, "kb", limit)
    assert found is not None
    return found


def reasons(found: ValueTable) -> dict[str, tuple[str, ...]]:
    return {short.reason: short.names for short in found.short}


def without(*rows: Row) -> Told:
    return {one: said for one, said in STORY.items() if one not in rows}


class TheSteps(unittest.TestCase):
    def test_one_line_for_each_step_in_the_order_of_the_value(self) -> None:
        self.assertEqual([(s.number, s.way, s.by, s.takes, s.gives, s.if_empty, s.where) for s in look().steps], [
            (1, BEFORE, TAKE, (), RAW, REFUSED, "in:a.py:1-1"),
            (2, BEFORE, SEND, (RAW,), SENT, FIELD_LEFT_OUT, "in:a.py:2-2"),
            (3, BEFORE, "", (SENT,), GOT, PASSED_ON, "in:a.py:3-3"),
            (4, BEFORE, SAVE, (GOT,), ORDER, PASSED_ON, "shop:a.py:4-4"),
            (5, AFTER, FILL, (ORDER,), SCORE, ROW_LEFT_OUT, "shop:a.py:5-5"),
            (6, AFTER, LIST, (ORDER,), SHOWN, FAILS, "shop:a.py:6-6"),
            (7, AFTER, "", (SHOWN,), SEEN, PASSED_ON, "shop:a.py:7-7"),
            (8, AFTER, PAGE, (SEEN,), "", FAILS, "web:a.py:8-8"),
        ])
        self.assertEqual({s.commit for s in look().steps}, {"c0ffee1"})

    def test_what_is_stored_from_the_value_is_named(self) -> None:
        self.assertEqual([(s.gives, s.by) for s in look().calculated], [(SCORE, FILL)])

    def test_from_a_field_as_well(self) -> None:
        self.assertEqual([s.number for s in look(start=GOT).steps if s.way == BEFORE], [1, 2, 3])
        self.assertEqual({s.by for s in look(start=GOT).steps if s.way == AFTER}, {SAVE, FILL, LIST, "", PAGE})

    def test_a_function_is_left_only_with_what_it_makes_from_this_value(self) -> None:
        told = {**STORY, (FILL, "uses_value", RAW): [(9, PASSED_ON, ())], (FILL, "sets_value", SEEN): [(9, PASSED_ON, (RAW,))]}
        self.assertNotIn((FILL, SEEN), {(s.by, s.gives) for s in look(told).steps})

    def test_statements_of_one_function_are_kept_apart(self) -> None:
        told = {**STORY, (FILL, "sets_value", SCORE): [(5, ROW_LEFT_OUT, (ORDER,)), (9, PASSED_ON, (RAW,)), (10, PASSED_ON, ())]}
        self.assertEqual([(s.where, s.if_empty) for s in look(told).steps if s.by == FILL], [("shop:a.py:5-5", ROW_LEFT_OUT)])
        self.assertEqual([(s.where, s.takes) for s in look(told, SCORE).steps if s.by == FILL and s.way == BEFORE],
                         [("shop:a.py:10-10", ()), ("shop:a.py:5-5", (ORDER,)), ("shop:a.py:9-9", (RAW,))])
        self.assertIn("shop:a.py:10-10", reasons(look(told, SCORE))[ENTERS])

    def test_a_statement_that_sets_the_column_from_itself_and_a_circle(self) -> None:
        told: Told = {(FILL, "uses_value", ORDER): [(5, PASSED_ON, ())], (FILL, "sets_value", ORDER): [(5, PASSED_ON, (ORDER,))]}
        found = look(told)
        self.assertEqual([(s.by, s.takes, s.gives) for s in found.steps], [(FILL, (ORDER,), ORDER)])
        self.assertEqual(found.calculated, ())
        told |= {(FILL, "sets_value", SCORE): [(5, PASSED_ON, (ORDER,))], (SAVE, "uses_value", SCORE): [(6, PASSED_ON, ())], (SAVE, "sets_value", ORDER): [(6, PASSED_ON, (SCORE,))]}
        self.assertEqual(len(look(told).steps), 3)

    def test_steps_that_treat_it_differently_are_marked(self) -> None:
        self.assertTrue(all(s.differs for s in look().steps))
        same = {one: [(line, PASSED_ON, made) for line, _, made in said] for one, said in STORY.items()}
        self.assertFalse(any(s.differs for s in look(same).steps))
        same[PAGE, "uses_value", SEEN] = [(8, UNCONFIRMED, ())]  # not decided is not different
        self.assertFalse(any(s.differs for s in look(same).steps))

    def test_nothing_but_a_column_or_a_field(self) -> None:
        self.assertIsNone(steps_of_value(SimpleNamespace(), PACK, {"id": FILL, "type": "function"}, (), [], None, SimpleNamespace(), "kb"))


class NeverAll(unittest.TestCase):
    # Everything is stored and read, and the value ends in a table that nobody reads.
    WHOLE: Told = {(FILL, "uses_value", ORDER): [(5, ROW_LEFT_OUT, ())], (FILL, "sets_value", SCORE): [(5, ROW_LEFT_OUT, (ORDER,))]}

    def said(self, told: Told | None = None, **how: Any) -> dict[str, tuple[str, ...]]:
        found = look(self.WHOLE if told is None else told, **how)
        self.assertEqual(found.looked_everywhere, not found.short)
        first = lines_of_value(value_as_dict(found), grade_badge, korean=False)[0]
        self.assertEqual("checked only up to here" in first, bool(found.short))
        self.assertEqual("all 3 registered" in first, not found.short)
        self.assertEqual("여기까지만 확인했습니다" in lines_of_value(value_as_dict(found), grade_badge, korean=True)[0], bool(found.short))
        return reasons(found)

    def test_all_is_said_only_when_nothing_was_missed(self) -> None:
        self.assertEqual(self.said(), {})

    def test_each_link_of_the_story_that_is_missing_is_told(self) -> None:
        self.assertEqual(self.said(without((SENT, "same_value", GOT))), {FIELD_ENDS: (GOT,)})
        self.assertEqual(self.said(without((SHOWN, "same_value", SEEN)))[FIELD_ENDS], (SHOWN,))
        self.assertEqual(self.said(without((PAGE, "uses_value", SEEN)))[FIELD_ENDS], (SEEN,))
        self.assertEqual(self.said(without((SEND, "sets_value", SENT)))[FIELD_ENDS], (SENT,))

    def test_a_value_that_goes_on_in_the_code(self) -> None:
        told: Told = {(LIST, "uses_value", ORDER): [(6, PASSED_ON, ())]}
        self.assertEqual(self.said(told), {LEAVES: ("shop:a.py:6-6",)})
        told[LIST, "sets_value", SHOWN] = [(7, PASSED_ON, (ORDER,))]  # another line: whether that is all that becomes of it is not proved
        self.assertEqual(self.said(told)[LEAVES], ("shop:a.py:6-6",))
        self.assertEqual(self.said({(LIST, "uses_value", ORDER): [(6, FAILS, ())]}), {})

    def test_a_value_that_comes_from_the_code(self) -> None:
        self.assertEqual(self.said({(SAVE, "sets_value", ORDER): [(4, PASSED_ON, ())]}), {ENTERS: ("shop:a.py:4-4",)})

    def test_a_column_that_nobody_follows(self) -> None:
        self.assertEqual(self.said(follow=(ORDER,)), {NOT_FOLLOWED: (SCORE,)})
        self.assertEqual(self.said(follow=()), {NOT_FOLLOWED: (ORDER, SCORE)})
        self.assertEqual(self.said(start=SCORE, follow=(SCORE,)), {NOT_FOLLOWED: (ORDER,)})
        alone: Told = {(FILL, "sets_value", SCORE): [(5, ROW_LEFT_OUT, (ORDER,))]}  # what it is made from has no row of its own then
        self.assertEqual(self.said(alone, start=SCORE, follow=(SCORE,)), {NOT_FOLLOWED: (ORDER,)})

    def test_what_no_tool_could_tell(self) -> None:
        self.assertEqual(self.said({(FILL, "uses_value", ORDER): [(5, UNCONFIRMED, ())]})[UNDECIDED], ("shop:a.py:5-5",))
        self.assertEqual(self.said({(FILL, "uses_value", ORDER): [(5, "a new word", ())]})[UNDECIDED], ("shop:a.py:5-5",))
        self.assertEqual(self.said({(FILL, "uses_value", ORDER): []})[UNDECIDED], (FILL,))  # it cites nothing

    def test_a_relation_whose_text_has_changed_is_walked_and_told(self) -> None:
        rows = tuple(self.WHOLE)
        found = look(self.WHOLE, stale=rows)
        self.assertEqual([(s.why, s.differs) for s in found.steps], [("changed", False)])
        self.assertEqual(self.said(stale=rows), {CHANGED: ("shop:a.py:5-5",)})

    def test_a_refuted_relation_is_not_walked(self) -> None:
        self.assertEqual(look(self.WHOLE, refuted=((FILL, "uses_value", ORDER),)).steps, ())

    def test_code_that_shows_no_sql_text(self) -> None:
        gap = {"source": "shop", "kind": "table", "rel": "uses_value", "reason": "value-unread", "from": LIST, "raw": "orders.name"}
        self.assertEqual(self.said(gaps=[{**gap, "candidates": json.dumps([ORDER])}]).keys(), {OPEN_PLACE})
        self.assertEqual(self.said(gaps=[{**gap, "from": FILL, "candidates": json.dumps([ORDER])}]).keys(), {OPEN_PLACE})  # beside an SQL text in the same function
        self.assertEqual(self.said(gaps=[{**gap, "candidates": json.dumps([SCORE])}]).keys(), {OPEN_PLACE})  # further on
        self.assertEqual(self.said(gaps=[{**gap, "candidates": json.dumps([RAW])}]), {})

    def test_a_table_name_that_is_made_while_it_runs_and_a_connection_that_nobody_tied(self) -> None:
        self.assertEqual(self.said(gaps=[{"kind": "table", "rel": "writes", "reason": "table-dynamic", "from": PAGE}]).keys(), {OPEN_PLACE})
        self.assertEqual(self.said(gaps=[{"kind": "db", "rel": "binding", "reason": "base-unbound", "base": "db:main"}]).keys(), {UNTIED})

    def test_sources_that_were_not_read_whole(self) -> None:
        self.assertEqual(self.said(read={"in": {}, "shop": {}}), {NEVER_READ: ("web",)})
        self.assertEqual(self.said(read={"in": {}, "shop": {}, "web": {"coverage": "requests=full routes=full calls=full"}}), {NEVER_READ: ("web",)})
        self.assertEqual(self.said(git=Git(away="web")), {READ_FAILED: ("web",)})
        self.assertEqual(self.said(git=Git(tree="t2")).keys(), {BEHIND})
        self.assertEqual(self.said(links=("payments",)), {NOT_ASKED: ("payments",)})

    def test_the_limit(self) -> None:
        self.assertIn(LIMIT_HIT, self.said(limit=1))


class InWords(unittest.TestCase):
    def test_every_word_and_every_reason_has_its_text(self) -> None:
        self.assertEqual(WORDS.keys(), {*IF_EMPTY})

    def test_the_table_of_the_story(self) -> None:
        lines = lines_of_value(value_as_dict(look()), grade_badge, korean=True)
        self.assertIn("서로 다르게 처리합니다", lines[1])
        self.assertEqual(len(lines), 2 + 8 + 1)
        self.assertEqual(lines[6], "- 5. (뒤) `orders.name` → `fill` → `score.name` — 비면: **그 행을 뺌** (shop:a.py:5-5, c0ffee1) `[tool-checked]` · 다른 단계와 다름")
        self.assertIn(f"`{SCORE}`", lines[-1])
        english = lines_of_value(value_as_dict(look()), grade_badge, korean=False)
        self.assertEqual(len(english), len(lines))
        self.assertIn("if empty: the row is left out (shop:a.py:5-5, c0ffee1)", english[6])

    def test_json_has_the_same_facts(self) -> None:
        found = json.loads(json.dumps(value_as_dict(look())))
        self.assertFalse(found["looked_everywhere"] and found["short"])
        self.assertEqual([(s["number"], s["if_empty"], s["place"], s["commit"], s["differs"]) for s in found["steps"]],
                         [(s.number, s.if_empty, s.where, s.commit, s.differs) for s in look().steps])
        self.assertEqual(found["calculated"], [{"id": SCORE, "by": FILL, "step": 5}])

    def test_nothing_stored_is_not_nothing(self) -> None:
        self.assertIn("없다는 뜻은 아닙니다", lines_of_value(value_as_dict(look({}, follow=ALL)), grade_badge, korean=True)[1])


if __name__ == "__main__":
    unittest.main()
