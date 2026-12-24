"""What a relation means is said once, for all packs, and a pack of somebody's own needs none of it."""

from __future__ import annotations

import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

import tests  # noqa: F401  (settings of the test run)
from kagkit.adapters.pack_toml import TomlPackLoader
from kagkit.application.pack_service import lint_pack_at, pack_warnings_at
from kagkit.domain.relation_catalogue import read_catalogue

ROOT = Path(__file__).resolve().parents[1]

WAITING = """
[relations.holds_up]
purpose = "order"
means = "dst cannot go on until src is done"
way = "one"
at_src = { ko = "이것을 기다리는 일", en = "holds up" }
at_dst = { ko = "이것을 막는 일", en = "held up by" }
between = [["work", "work"]]
waits = "dst"
"""
TWIN = """
[relations.twin_of]
purpose = "sameness"
means = "both say the same"
way = "two"
at_src = { ko = "같은 말", en = "twin of" }
between = [["work", "text"]]
"""
ROLES = """
[roles]
errand = "work"
note = "text"
"""


def read(text: str):
    return read_catalogue(tomllib.loads(text))


class Reading(unittest.TestCase):
    def test_a_relation_has_a_way_and_a_name_for_each_end(self) -> None:
        r = read(WAITING + ROLES).of("holds_up")
        self.assertEqual((r.way, r.waits, r.at_src.en, r.at_dst.ko), ("one", "dst", "holds up", "이것을 막는 일"))
        self.assertTrue(r.joins("work", "work"))
        self.assertFalse(r.joins("work", "text"))

    def test_a_two_way_relation_has_one_name_and_joins_both_ways(self) -> None:
        r = read(TWIN).of("twin_of")
        self.assertEqual(r.at_src, r.at_dst)
        self.assertTrue(r.joins("work", "text") and r.joins("text", "work"))

    def test_a_retired_name_leads_to_the_one_in_use(self) -> None:
        shared = read(WAITING + '[relations.stops]\nnow = "holds_up"\n')
        self.assertEqual(shared.of("stops").name, "holds_up")
        self.assertIsNone(shared.of("never_heard_of"))

    def test_what_is_wrong_is_named(self) -> None:
        for change, said in (
            (('purpose = "order"', 'purpose = "sorting"'), "purpose = 'sorting' is none of"),
            (('way = "one"', 'way = "both"'), "way = 'both' is none of"),
            (('waits = "dst"', 'waits = "left"'), "waits = 'left' is none of"),
            (('waits = "dst"', 'colour = "red"'), "unknown field colour"),
            (('waits = "dst"', 'under = "nowhere"'), "under = 'nowhere' is no wider relation"),
            (('waits = "dst"', 'fields = { until = "moment?" }'), "field 'until' has the unknown type 'moment'"),
            (('en = "held up by"', 'en = "holds up"'), "nobody can tell who acts"),
            (('[["work", "work"]]', '[["work", "wrok"]]'), "unknown role 'wrok'"),
            ((', en = "held up by"', ""), "at_dst needs a name in ko and in en"),
        ):
            with self.subTest(said), self.assertRaises(ValueError) as caught:
                read(WAITING.replace(*change))
            self.assertIn("'holds_up'", str(caught.exception))
            self.assertIn(said, str(caught.exception))

    def test_a_two_way_relation_has_no_end_that_waits(self) -> None:
        with self.assertRaisesRegex(ValueError, "no end that waits"):
            read(TWIN + 'waits = "dst"\n')


class InAPack(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.relations = self.tmp / "relations.toml"
        self.relations.write_text(WAITING + TWIN + ROLES, encoding="utf-8")
        self.loader = TomlPackLoader(self.relations)
        self.pack = self.tmp / "errands"
        self.loader.scaffold("errands", str(self.pack))
        self.types = (self.pack / "types.toml").read_text(encoding="utf-8")

    def with_relation(self, text: str):
        more = '\n[types.errand]\nlabel_ko = "심부름"\n[types.note]\nlabel_ko = "쪽지"\n'
        (self.pack / "types.toml").write_text(self.types + more + text, encoding="utf-8")
        return self.loader.load(str(self.pack))

    def warnings(self) -> str:
        return "\n".join(pack_warnings_at(self.loader, str(self.pack)))

    def test_a_shared_relation_brings_its_meaning(self) -> None:
        pack = self.with_relation('[rels.holds_up]\nsrc = ["errand"]\ndst = ["errand"]\n')
        self.assertEqual(pack.rels["holds_up"].meaning.waits, "dst")
        self.assertEqual(pack.node_types["errand"].part, "work")
        self.assertNotIn("holds_up", self.warnings())

    def test_a_relation_of_its_own_works_as_it_is_and_lint_only_warns(self) -> None:
        pack = self.with_relation('[rels.carries]\nlabel_ko = "나름"\nsrc = ["errand"]\ndst = ["note"]\n')
        self.assertIsNone(pack.rels["carries"].meaning)
        self.assertEqual(pack.rels["carries"].label_ko, "나름")
        self.assertTrue(lint_pack_at(self.loader, str(self.pack))[0])
        self.assertIn("'carries' is not in packs/relations.toml", self.warnings())

    def test_a_pack_may_give_its_own_relation_a_meaning(self) -> None:
        pack = self.with_relation(
            '[rels.carries]\nsrc = ["errand"]\ndst = ["note"]\nway = "one"\n'
            'at_src = { ko = "나르는 것", en = "carries" }\nat_dst = { ko = "나르는 이", en = "carried by" }\n'
        )
        self.assertEqual(pack.rels["carries"].meaning.at_dst.en, "carried by")
        self.assertNotIn("carries", self.warnings())

    def test_a_pack_cannot_turn_a_shared_relation_round(self) -> None:
        with self.assertRaisesRegex(ValueError, "'holds_up': way = 'two', but packs/relations.toml says 'one'"):
            self.with_relation('[rels.holds_up]\nsrc = ["errand"]\ndst = ["errand"]\nway = "two"\n')

    def test_a_wrong_word_of_its_own_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "'carries': way = 'sideways' is none of"):
            self.with_relation('[rels.carries]\nsrc = ["errand"]\ndst = ["note"]\nway = "sideways"\n')

    def test_types_the_meaning_does_not_cover_are_told(self) -> None:
        self.with_relation('[rels.holds_up]\nsrc = ["errand"]\ndst = ["note"]\n')
        self.assertIn("'holds_up' joins errand -> note, which its meaning does not cover", self.warnings())

    def test_a_changed_meaning_makes_a_saved_view_old(self) -> None:
        before = self.loader.load(str(self.pack)).raw_fingerprint
        self.relations.write_text(WAITING + TWIN, encoding="utf-8")
        self.assertNotEqual(self.loader.load(str(self.pack)).raw_fingerprint, before)


if __name__ == "__main__":
    unittest.main()
