"""The verdict whether a column can come to be empty: "cannot" needs every fact, and one that is open ends in "unknown"."""

from __future__ import annotations

import random
import unittest
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Any

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.domain.can_it_be import (
    CAN, NO_WAY_FOUND, CONDITIONS, DEFINITION_READ, KEEPS_OUT, LINE_SHOWN, NO_OPEN_PLACE, NOT_NAMED,
    SOURCES_READ, UNKNOWN, WRITERS_KEEP_OUT, WRITERS_KNOWN, Calculated, Chain, Definition, Entrance, Facts, ForeignKey,
    SourceRead, Step, Verdict, Writer, can_it_be,
)
from gungye_wiki.domain.value_use import DIFFERS, FAILS, FIELD_LEFT_OUT, IF_EMPTY, NOT_COUNTED, PASSED_ON, REFUSED, REPLACED, ROW_LEFT_OUT, UNCONFIRMED

SCORE = "column.main/score.receiver_name"


def writer(name: str, word: str, rel: str = "creates", **more: Any) -> Writer:
    return Writer(**{"id": name, "rel": rel, "if_empty": word, "where": f"shop:{name}.sql:7", "tool": True, **more})


FILL = writer("fill", ROW_LEFT_OUT)
SOUND = Definition(where="shop:schema.sql:3", tool=True, nullable=True, has_default=False, complete=True, foreign_keys=(), others=())
HELD = Facts(SCORE, (SourceRead("shop", "c1", ""), SourceRead("web", "c2", "")), (), (FILL,), SOUND, ())
FIELD = Entrance(id="field.shop/POST orders.name", where="shop:body.py:2", tool=True, accepts=True)


def step(name: str, word: str = PASSED_ON, **more: Any) -> Step:
    return Step(**{"id": name, "if_empty": word, "where": f"shop:{name}.py:9", "tool": True, **more})


class CannotTest(unittest.TestCase):
    def missing(self, facts: Facts) -> tuple[str, tuple[str, ...]]:
        found = can_it_be(facts)
        self.assertEqual((found.said, found.lines), (UNKNOWN, ()))
        assert found.first_missing is not None
        return found.first_missing.condition, found.first_missing.names

    def test_the_line_that_leaves_the_row_out_proves_it(self) -> None:
        found = can_it_be(HELD)
        self.assertEqual((found.said, found.missing, found.wished), (NO_WAY_FOUND, (), "empty"))
        self.assertEqual([(line.where, line.if_empty, line.id) for line in found.lines], [("shop:fill.sql:7", ROW_LEFT_OUT, "fill")])
        self.assertEqual(found.commits, {"shop": "c1", "web": "c2"})

    def test_1_a_source_that_was_not_read_whole(self) -> None:
        for why in ("never-read", "read-failed", "behind", "no-reader"):
            self.assertEqual(self.missing(replace(HELD, sources=(SourceRead("shop", "c1", ""), SourceRead("web", "c2", why)))), (SOURCES_READ, ("web",)))
        for none in (None, ()):
            self.assertEqual(self.missing(replace(HELD, sources=none)), (SOURCES_READ, ()))

    def test_2_an_open_place(self) -> None:
        self.assertEqual(self.missing(replace(HELD, open_places=("shop:job.py:4",))), (NO_OPEN_PLACE, ("shop:job.py:4",)))
        self.assertEqual(self.missing(replace(HELD, open_places=None)), (NO_OPEN_PLACE, ()))

    def test_3_a_writer_that_nobody_decided(self) -> None:
        for word in (UNCONFIRMED, DIFFERS, "a word that nobody knows"):
            self.assertEqual(self.missing(replace(HELD, writers=(FILL, writer("job", word)))), (WRITERS_KNOWN, ("shop:job.sql:7",)))
        for other in ({"why": "changed"}, {"why": "refuted"}, {"tool": False}):
            self.assertEqual(self.missing(replace(HELD, writers=(writer("fill", ROW_LEFT_OUT, **other),))), (WRITERS_KNOWN, ("shop:fill.sql:7",)))
        self.assertEqual(self.missing(replace(HELD, writers=(writer("fill", ROW_LEFT_OUT, where=""),))), (WRITERS_KNOWN, ("fill",)))
        self.assertEqual(self.missing(replace(HELD, writers=None)), (WRITERS_KNOWN, ()))
        self.assertEqual(self.missing(replace(HELD, chains=(Chain(FIELD, (step("import_all"),)),))), (WRITERS_KNOWN, ("import_all",)))

    def test_4_a_writer_that_does_not_keep_it_out(self) -> None:
        for word in (PASSED_ON, FAILS, FIELD_LEFT_OUT, NOT_COUNTED):
            self.assertEqual(self.missing(replace(HELD, writers=(FILL, writer("job", word)))), (WRITERS_KEEP_OUT, ("shop:job.sql:7",)))
        self.assertEqual(self.missing(replace(HELD, writers=(FILL, writer("job", NOT_NAMED, "writes")))), (WRITERS_KEEP_OUT, ("shop:job.sql:7",)))
        self.assertEqual(self.missing(replace(HELD, chains=(Chain(FIELD, (step("fill"),)),))), (WRITERS_KEEP_OUT, ("shop:fill.sql:7",)))  # it says both

    def test_5_a_definition_that_leaves_something_open(self) -> None:
        for name, value in {"complete": False, "nullable": None, "has_default": None, "generated": True, "why": "changed", "tool": False}.items():
            self.assertEqual(self.missing(replace(HELD, definition=replace(SOUND, **{name: value}))), (DEFINITION_READ, ("shop:schema.sql:3",)), name)
        key = ForeignKey(where="shop:schema.sql:8", tool=True, sets_empty=True)
        for one in (key, replace(key, sets_empty=None), replace(key, sets_empty=False, why="changed")):
            self.assertEqual(self.missing(replace(HELD, definition=replace(SOUND, foreign_keys=(one,)))), (DEFINITION_READ, ("shop:schema.sql:8",)))
        self.assertEqual(self.missing(replace(HELD, definition=replace(SOUND, others=("shop:trigger.sql:1",)))), (DEFINITION_READ, ("shop:trigger.sql:1",)))
        for name in ("foreign_keys", "others"):
            self.assertEqual(self.missing(replace(HELD, definition=replace(SOUND, **{name: None}))), (DEFINITION_READ, ()))

    def test_6_no_line_that_keeps_it_out(self) -> None:
        self.assertEqual(self.missing(replace(HELD, writers=())), (LINE_SHOWN, ()))
        self.assertEqual(self.missing(replace(HELD, writers=(writer("touch", NOT_NAMED, "updates"),))), (LINE_SHOWN, ()))

    def test_a_column_that_refuses_it_is_a_line_too(self) -> None:
        refuses = replace(HELD, definition=replace(SOUND, nullable=False), writers=(writer("a", PASSED_ON), writer("b", NOT_NAMED)))
        found = can_it_be(refuses)
        self.assertEqual((found.said, [line.where for line in found.lines]), (NO_WAY_FOUND, ["shop:schema.sql:3"]))
        self.assertEqual(can_it_be(replace(refuses, writers=(writer("a", UNCONFIRMED),))).said, UNKNOWN)

    def test_with_nothing_known_every_condition_is_missing(self) -> None:
        self.assertEqual([one.condition for one in can_it_be(Facts(SCORE)).missing], list(CONDITIONS))

    def test_another_state_is_not_judged(self) -> None:
        with self.assertRaises(ValueError):
            can_it_be(HELD, "negative")


class CanTest(unittest.TestCase):
    def test_a_chain_that_passes_it_on_from_end_to_end(self) -> None:
        facts = replace(HELD, writers=(FILL, writer("save", PASSED_ON)), sources=None, chains=(Chain(FIELD, (step("take"), step("save"))),))
        found = can_it_be(facts)
        self.assertEqual((found.said, found.missing), (CAN, ()))
        self.assertEqual([line.where for line in found.lines], ["shop:body.py:2", "shop:take.py:9", "shop:save.py:9", "shop:schema.sql:3"])
        self.assertEqual(found.comes_in, (FIELD,))
        for broken in (Chain(replace(FIELD, accepts=None), facts.chains[0].steps), Chain(replace(FIELD, why="changed"), facts.chains[0].steps),
                       *(Chain(FIELD, (step("take", word), step("save"))) for word in IF_EMPTY if word != PASSED_ON),
                       Chain(FIELD, (step("take", tool=False), step("save"))), Chain(FIELD, ()), Chain(FIELD, (step("take"),))):
            self.assertEqual(can_it_be(replace(facts, chains=(broken,))).said, UNKNOWN)
        leaves_it = replace(writer("save", NOT_NAMED), rel="updates")
        self.assertEqual(can_it_be(replace(facts, writers=(*(facts.writers or ()), leaves_it))).said, CAN)
        self.assertEqual(can_it_be(replace(facts, writers=(*(facts.writers or ()), replace(leaves_it, tool=False)))).said, UNKNOWN)
        for word in (REFUSED, UNCONFIRMED):  # another statement of the same function
            self.assertEqual(can_it_be(replace(facts, writers=(*(facts.writers or ()), writer("save", word)))).said, UNKNOWN)

    def test_an_insert_that_leaves_the_column_out(self) -> None:
        facts = replace(HELD, writers=(FILL, writer("quick", NOT_NAMED)))
        found = can_it_be(facts)
        self.assertEqual((found.said, [line.where for line in found.lines]), (CAN, ["shop:quick.sql:7", "shop:schema.sql:3"]))
        self.assertEqual([one.id for one in found.comes_in], ["quick"])
        self.assertEqual(can_it_be(replace(facts, definition=replace(SOUND, has_default=True))).said, UNKNOWN)

    def test_what_a_trigger_or_the_definition_may_change_is_not_said(self) -> None:
        facts = replace(HELD, writers=(writer("quick", NOT_NAMED),))
        for other in ({"others": ("shop:t.sql:1",)}, {"others": None}, {"nullable": None}, {"complete": False}, {"generated": True}, {"why": "changed"},
                      {"limits": ("shop:v2.sql:1",)}):
            self.assertEqual(can_it_be(replace(facts, definition=replace(SOUND, **other))).said, UNKNOWN, other)
        for unread in (None, ("shop:migrate.py:4",)):
            self.assertEqual(can_it_be(replace(facts, unread=unread)).said, UNKNOWN, unread)

    def test_where_it_comes_in_and_what_is_calculated_is_told_with_every_verdict(self) -> None:
        total = Calculated(id="column.main/total.names", by="count_names", where="shop:total.sql:2", tool=True)
        facts = replace(HELD, chains=(Chain(FIELD, (step("fill", ROW_LEFT_OUT),)),), calculated=(total,))
        for one, said in ((facts, NO_WAY_FOUND), (replace(facts, open_places=None), UNKNOWN)):
            found = can_it_be(one)
            self.assertEqual((found.said, found.comes_in, found.calculated), (said, (FIELD,), (total,)))


Damage = tuple[str, Callable[[Facts], Facts]]


class RandomFactsTest(unittest.TestCase):
    """The facts are drawn with a fixed seed, so that a failure comes again."""

    def held(self, draw: random.Random) -> Facts:
        """Facts of which every one is proved and speaks for "cannot"."""
        nullable = draw.random() < 0.5
        words = [*sorted(KEEPS_OUT), *([] if nullable else [PASSED_ON, NOT_NAMED])]
        writers = [writer(f"w{n}", draw.choice(words), draw.choice(["creates", "updates", "writes"])) for n in range(draw.randint(1, 4))]
        writers += [writer(f"u{n}", NOT_NAMED, "updates") for n in range(draw.randint(0, 2))]
        writers.append(writer("last", REPLACED))
        draw.shuffle(writers)
        keys = tuple(ForeignKey(where=f"shop:schema.sql:{n}", tool=True, sets_empty=False) for n in range(draw.randint(0, 2)))
        return Facts(SCORE, tuple(SourceRead(f"s{n}", f"c{n}", "") for n in range(draw.randint(1, 3))), (), tuple(writers),
                     replace(SOUND, nullable=nullable, has_default=draw.random() < 0.5, foreign_keys=keys), ())

    def damages(self, facts: Facts) -> Iterator[Damage]:
        """Each single fact: undecided, stale, refuted, not proved by a tool, without a place, or missing."""
        spoilt: list[dict[str, Any]] = [{"why": "changed"}, {"why": "gone"}, {"why": "unchecked"}, {"why": "refuted"}, {"tool": False}, {"where": ""}]
        for name in ("sources", "open_places", "writers", "unread"):
            yield f"{name} missing", lambda f, name=name: replace(f, **{name: None})
        yield "an open place", lambda f: replace(f, open_places=("shop:x.py:1",))
        yield "a place that nobody read", lambda f: replace(f, unread=("shop:wipe.sh:1",))
        for n, source in enumerate(facts.sources or ()):
            for more in ({"why": "behind"}, {"why": "never-read"}, {"commit": ""}):
                yield f"source {n} {more}", lambda f, n=n, one=replace(source, **more): replace(f, sources=put(f.sources, n, one))
        for n, w in enumerate(facts.writers or ()):
            for more in (*spoilt, {"if_empty": UNCONFIRMED}, {"if_empty": DIFFERS}):
                yield f"writer {n} {more}", lambda f, n=n, one=replace(w, **more): replace(f, writers=put(f.writers, n, one))
        for more in (*spoilt, {"nullable": None}, {"has_default": None}, {"complete": None}, {"complete": False}, {"foreign_keys": None}, {"others": None},
                     {"others": ("shop:t.sql:1",)}, {"added": ("shop:v2.sql:1",)}):
            yield f"definition {more}", lambda f, more=more: replace(f, definition=replace(f.definition, **more))
        for n, key in enumerate(facts.definition.foreign_keys or ()):
            for more in (*spoilt, {"sets_empty": None}, {"sets_empty": True}):
                yield f"key {n} {more}", lambda f, n=n, one=replace(key, **more): replace(
                    f, definition=replace(f.definition, foreign_keys=put(f.definition.foreign_keys, n, one)))

    def test_one_open_fact_is_enough_against_cannot(self) -> None:
        draw, tried = random.Random(18), 0
        for _ in range(60):
            facts = self.held(draw)
            self.assertEqual(can_it_be(facts).said, NO_WAY_FOUND)
            damages = list(self.damages(facts))
            for name, spoil in damages:
                tried += 1
                self.assertNotEqual(can_it_be(spoil(facts)).said, NO_WAY_FOUND, (name, facts))
            for _, spoil in draw.sample(damages, 5):  # several at once make it no better
                facts = spoil(facts) if facts.writers and facts.sources and facts.definition.foreign_keys is not None else facts
            self.assertNotEqual(can_it_be(facts).said, NO_WAY_FOUND)
        self.assertGreater(tried, 1000)

    def test_cannot_is_never_said_of_facts_drawn_at_random_unless_all_are_proved(self) -> None:
        draw, said = random.Random(81), dict[str, int]()
        for _ in range(3000):
            def fact() -> dict[str, Any]:
                return {"where": "" if draw.random() < 0.04 else f"shop:{draw.randint(1, 9)}", "why": draw.choice(["", "", "", "", "", "changed"]), "tool": draw.random() < 0.9}
            words = [*sorted(KEEPS_OUT) * 2, *IF_EMPTY, NOT_NAMED]
            writers = tuple(Writer(id=f"w{draw.randint(1, 3)}", rel=draw.choice(["creates", "updates", "writes"]), if_empty=draw.choice(words), **fact())
                            for _ in range(draw.randint(0, 2)))
            facts = Facts(
                SCORE, draw.choice([None, *[(SourceRead("s", "c", draw.choice(["", "", "", "behind"])),)] * 5]), draw.choice([None, (), (), (), (), ("shop:1",)]), writers,
                Definition(**fact(), nullable=draw.choice([True, False, False, None]), has_default=draw.choice([True, False, False]), complete=draw.random() < 0.9,
                           foreign_keys=draw.choice([None, (), (), ()]), others=draw.choice([None, (), (), (), ("shop:2",)])),
                draw.choice([None, (), (), (), (), ("shop:3",)]))
            verdict = can_it_be(facts)
            said[verdict.said] = said.get(verdict.said, 0) + 1
            if verdict.said == NO_WAY_FOUND:
                self.assert_all_proved(facts, verdict)
        self.assertEqual(set(said), {NO_WAY_FOUND, CAN, UNKNOWN})

    def assert_all_proved(self, facts: Facts, verdict: Verdict) -> None:
        """Written apart from the rule."""
        d = facts.definition
        self.assertEqual((facts.unread, d.added), ((), ()))
        self.assertTrue(verdict.lines and all(line.where for line in verdict.lines))
        self.assertTrue(facts.sources and all(s.commit and s.why == "" for s in facts.sources))
        self.assertEqual((facts.open_places, d.foreign_keys, d.others, d.complete, d.why, d.tool), ((), (), (), True, "", True))
        self.assertIn(d.nullable, (True, False))
        for w in facts.writers or ():
            self.assertTrue(w.tool and w.where and w.why == "")
            if d.nullable:
                self.assertTrue(w.if_empty in ("refused", "replaced", "row-left-out") or (w.if_empty, w.rel) == ("not-named", "updates"))
            else:
                self.assertIn(w.if_empty, ("refused", "replaced", "row-left-out", "passed-on", "not-named"))


def put(all_of: tuple[Any, ...] | None, n: int, one: Any) -> tuple[Any, ...]:
    return tuple(one if at == n else old for at, old in enumerate(all_of or ()))


if __name__ == "__main__":
    unittest.main()
