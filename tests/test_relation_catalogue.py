"""What a relation means is said once, for all packs, and a pack of somebody's own needs none of it."""

from __future__ import annotations

import re
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.application.pack_service import lint_pack_at, pack_warnings_at
from gungye_wiki.domain.relation_catalogue import read_catalogue

ROOT = Path(__file__).resolve().parents[1]

WAITING = """
[holds_up]
purpose = "order"
means = "dst cannot go on until src is done"
way = "one"
at_src = { ko = "이것을 기다리는 일", en = "holds up" }
at_dst = { ko = "이것을 막는 일", en = "held up by" }
between = [["work", "work"]]
waits = "dst"
"""
TWIN = """
[twin_of]
purpose = "sameness"
means = "both say the same"
way = "two"
at_src = { ko = "같은 말", en = "twin of" }
between = [["work", "text"]]
"""
ROLES = """
[roles]
work = ["errand"]
text = ["note"]
"""


def read(text: str):
    return read_catalogue(tomllib.loads(text))


class Reading(unittest.TestCase):
    def test_a_relation_has_a_way_and_a_name_for_each_end(self) -> None:
        r = read(WAITING + ROLES).relations["holds_up"]
        self.assertEqual((r.way, r.waits, r.at_src.en, r.at_dst.ko), ("one", "dst", "holds up", "이것을 막는 일"))
        self.assertTrue(r.joins("work", "work"))
        self.assertFalse(r.joins("work", "text"))

    def test_a_two_way_relation_has_one_name_and_joins_both_ways(self) -> None:
        r = read(TWIN).relations["twin_of"]
        self.assertEqual(r.at_src, r.at_dst)
        self.assertTrue(r.joins("work", "text") and r.joins("text", "work"))

    def test_a_retired_name_leads_to_the_one_in_use(self) -> None:
        shared = read(WAITING + '[stops]\nnow = "holds_up"\n')
        self.assertEqual([(role, r.name) for role, r in shared.of("stops")], [("*", "holds_up")])
        self.assertEqual(shared.of("never_heard_of"), ())

    def test_what_is_wrong_is_named(self) -> None:
        for change, said in (
            (('purpose = "order"', 'purpose = "sorting"'), "purpose = 'sorting' is none of"),
            (('way = "one"', 'way = "both"'), "way = 'both' is none of"),
            (('waits = "dst"', 'waits = "left"'), "waits = 'left' is none of"),
            (('waits = "dst"', 'now = "nowhere"'), "now = 'nowhere' is no relation in use"),
            (('waits = "dst"', 'now = { wrok = "holds_up" }'), "now names the unknown role 'wrok'"),
            (('waits = "dst"', 'colour = "red"'), "unknown field colour"),
            (('waits = "dst"', 'under = "nowhere"'), "under = 'nowhere' is no wider relation"),
            (('waits = "dst"', 'fields = { until = "moment?" }'), "field 'until' has the unknown type 'moment'"),
            (('en = "held up by"', 'en = "holds up"'), "nobody can tell who acts"),
            (('[["work", "work"]]', '[["work", "wrok"]]'), "unknown role 'wrok'"),
            ((', en = "held up by"', ""), "at_dst needs a name in ko and in en"),
            (('waits = "dst"', 'once = "yes"'), "once = 'yes' is neither true nor false"),
            (('waits = "dst"', 'stands_in = 1'), "stands_in = 1 is neither true nor false"),
            (('waits = "dst"', 'stands_in = true'), "stands_in and once need follows"),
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
        self.assertEqual(pack.meaning("holds_up", "errand", "errand").waits, "dst")
        self.assertEqual(pack.node_types["errand"].part, "work")
        self.assertNotIn("holds_up", self.warnings())

    def test_a_relation_of_its_own_works_as_it_is_and_lint_only_warns(self) -> None:
        pack = self.with_relation('[rels.carries]\nlabel_ko = "나름"\nsrc = ["errand"]\ndst = ["note"]\n')
        self.assertIsNone(pack.meaning("carries", "errand", "note"))
        self.assertEqual(pack.rels["carries"].label_ko, "나름")
        self.assertTrue(lint_pack_at(self.loader, str(self.pack))[0])
        self.assertIn("'carries' is not in packs/relations.toml", self.warnings())

    def test_a_pack_may_give_its_own_relation_a_meaning(self) -> None:
        pack = self.with_relation(
            '[rels.carries]\nsrc = ["errand"]\ndst = ["note"]\nway = "one"\n'
            'at_src = { ko = "나르는 것", en = "carries" }\nat_dst = { ko = "나르는 이", en = "carried by" }\n'
        )
        self.assertEqual(pack.meaning("carries", "errand", "note").at_dst.en, "carried by")
        self.assertNotIn("carries", self.warnings())

    def test_a_pack_cannot_turn_a_shared_relation_round(self) -> None:
        with self.assertRaisesRegex(ValueError, "'holds_up', errand -> errand: way = 'two', but packs/relations.toml says 'one'"):
            self.with_relation('[rels.holds_up]\nsrc = ["errand"]\ndst = ["errand"]\nway = "two"\n')

    def test_a_pack_cannot_let_a_shared_relation_go_further(self) -> None:
        with self.assertRaisesRegex(ValueError, "stands_in = True, but packs/relations.toml says 'none'"):
            self.with_relation('[rels.holds_up]\nsrc = ["errand"]\ndst = ["errand"]\nfollows = "src"\nstands_in = true\n')

    def test_a_wrong_word_of_its_own_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "'carries': way = 'sideways' is none of"):
            self.with_relation('[rels.carries]\nsrc = ["errand"]\ndst = ["note"]\nway = "sideways"\n')

    def test_the_meaning_holds_for_each_pair_apart(self) -> None:
        pack = self.with_relation('[rels.holds_up]\nlabel_ko = "잡음"\nsrc = ["errand"]\ndst = ["errand", "note"]\n')
        self.assertIsNotNone(pack.meaning("holds_up", "errand", "errand"))
        self.assertIsNone(pack.meaning("holds_up", "errand", "note"))
        self.assertIn("'holds_up' is shown by its plain name for errand -> note", self.warnings())

    def test_own_words_stay_where_no_pair_is_shared(self) -> None:
        pack = self.with_relation('[rels.holds_up]\nsrc = ["note"]\ndst = ["note"]\nway = "two"\n')
        self.assertEqual(pack.meaning("holds_up", "note", "note").way, "two")
        self.assertNotIn("holds_up", self.warnings())

    def test_a_changed_meaning_makes_a_saved_view_old(self) -> None:
        before = self.loader.load(str(self.pack)).raw_fingerprint
        self.relations.write_text(WAITING + TWIN, encoding="utf-8")
        self.assertNotEqual(self.loader.load(str(self.pack)).raw_fingerprint, before)



SHIPPED = sorted(p.parent for p in (ROOT / "packs").glob("*/types.toml"))
# `has` says its types in two lists, so it allows these as well. No reader writes them.
PLAIN = {("code-repo", "has", *pair) for pair in (
    ("database", "column"), ("schema", "column"), ("table", "schema"), ("table", "table"))}
_ENDINGS = re.compile(r"(하는|되는|은|는|을|를|에서|에|의|으로|로|이|가|한|된)$")


def pairs(pack):
    return {
        (name, src, dst): pack.meaning(name, src, dst)
        for name, rel in pack.rels.items() if not name.startswith("ext.") for src in rel.src for dst in rel.dst
    }


def bare(name: str) -> set[str]:
    """A Korean name without the word for the thing asked about, endings, and 것 or 곳."""
    left = re.sub(r"(이것|여기)\S*|이 \S+", " ", name).split()
    return {_ENDINGS.sub("", w) for w in left} - {"것", "곳", ""}


class Shipped(unittest.TestCase):
    def test_every_pair_of_every_pack_has_a_meaning(self) -> None:
        self.assertEqual(len(SHIPPED), 10)
        without = set()
        for folder in SHIPPED:
            pack = TomlPackLoader().load(str(folder))
            without |= {(folder.name, *pair) for pair, meaning in pairs(pack).items() if meaning is None}
        self.assertEqual(without, PLAIN)

    def test_a_name_can_be_retired_for_one_role_alone(self) -> None:
        pack = TomlPackLoader().load(str(ROOT / "packs" / "jira-tickets"))
        requirement = pack.meaning("specifies", "requirement", "ticket")
        assert requirement is not None
        self.assertEqual(requirement.name, "specifies")
        for name in ("specifies", "decides"):
            decision = pack.meaning(name, "decision", "ticket")
            assert decision is not None
            self.assertEqual(decision.name, "decides")

    def test_the_names_tell_who_acts(self) -> None:
        for r in TomlPackLoader().catalogue().relations.values():
            if "*" in r.now or r.way == "two":
                continue
            with self.subTest(r.name):
                assert r.at_src is not None and r.at_dst is not None
                for name in (r.at_src.ko, r.at_dst.ko):
                    self.assertRegex(name, r"이것|여기|(^|\s)이 \S")
                self.assertNotEqual(bare(r.at_src.ko), bare(r.at_dst.ko))


class Copies(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def test_a_changed_copy_without_roles_keeps_the_meanings(self) -> None:
        for folder in SHIPPED:
            with self.subTest(folder.name):
                copy = self.tmp / folder.name
                shutil.copytree(folder, copy)
                types = copy / "types.toml"
                said = re.sub(r'(?m)^role = .*\n', "", types.read_text(encoding="utf-8"))
                types.write_text(said + '\n[types.own_thing]\nlabel_ko = "내 것"\n', encoding="utf-8")
                self.assertEqual(pairs(TomlPackLoader().load(str(copy))), pairs(TomlPackLoader().load(str(folder))))

    def test_a_relation_with_a_shared_name_by_chance_stays_the_own_one(self) -> None:
        own = self.tmp / "clinic"
        loader = TomlPackLoader()
        loader.scaffold("clinic", str(own))
        types = own / "types.toml"
        start = types.read_text(encoding="utf-8")

        def with_role(role: str):
            types.write_text(
                f'{start}\n[types.symptom]\nlabel_ko = "증상"\n{role}\n[types.illness]\nlabel_ko = "병"\n{role}\n'
                '[rels.causes]\nlabel_ko = "일으킴"\nsrc = ["symptom"]\ndst = ["illness"]\n', encoding="utf-8")
            return loader.load(str(own))

        pack = with_role("")
        self.assertIsNone(pack.meaning("causes", "symptom", "illness"))
        self.assertEqual(pack.rels["causes"].label_ko, "일으킴")
        self.assertEqual(lint_pack_at(loader, str(own)), (True, []))
        told = "\n".join(pack_warnings_at(loader, str(own)))
        self.assertIn("'causes' is shown by its plain name for symptom -> illness", told)
        self.assertIn("give a role to illness, symptom; if not, give the relation another name", told)

        pack = with_role('role = "work"')
        self.assertEqual(pack.meaning("causes", "symptom", "illness").at_dst.en, "caused by")
        self.assertEqual(lint_pack_at(loader, str(own)), (True, []))
        self.assertNotIn("causes", "\n".join(pack_warnings_at(loader, str(own))))


if __name__ == "__main__":
    unittest.main()
