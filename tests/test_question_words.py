"""The words with which a question asks for a kind of relation stand in the packs, beside the relation."""

from __future__ import annotations

import unittest
from dataclasses import replace
from pathlib import Path

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.adapters.pack_toml import TomlPackLoader
from gungye_wiki.application.relations_uc import _named_by_title, _that_it_can_have, _without_empty_guesses, words_of_pack
from gungye_wiki.domain.found_rows import QueryOutcome
from gungye_wiki.domain.pack_merge import merge_packs
from gungye_wiki.domain.pack_read import _rel
from gungye_wiki.domain.pack_schema import lint_pack
from gungye_wiki.domain.relation_catalogue import with_meanings
from gungye_wiki.domain.relations import IN, OUT, asked_for, grouped

PACKS = Path(__file__).resolve().parents[1] / "packs"
LOADER = TomlPackLoader()
SHIPPED = ("code-repo", "confluence-wiki", "jira-tickets", "policy-docs", "ui-design", "work-log")
JIRA = LOADER.load(str(PACKS / "jira-tickets"))
FIVE = merge_packs([LOADER.load(str(PACKS / name)) for name in SHIPPED if name != "work-log"], LOADER.catalogue())


def asked(question: str, pack: str = "jira-tickets", name: str = "SHOP-7", kind: str = "ticket") -> dict[str, str]:
    loaded = LOADER.load(str(PACKS / pack))
    return _that_it_can_have(asked_for(question, name, [name], words_of_pack(loaded, kind)), loaded, kind)


def across(question: str, name: str, kind: str) -> dict[str, str]:
    """The same in a wiki with five packs."""
    return _that_it_can_have(asked_for(question, name, [name], words_of_pack(FIVE, kind)), FIVE, kind)


def of_ones_own(**rels: dict):
    """The pack of the tickets with these relations between tickets instead of its own."""
    ends = {"label_ko": "x", "src": ["ticket"], "dst": ["ticket"]}
    return with_meanings(replace(JIRA, rels={name: _rel(name, ends | {"asked": words}) for name, words in rels.items()}), LOADER.catalogue())


class Words(unittest.TestCase):
    def test_who_blocks_and_what_is_blocked(self) -> None:
        for question, way in (("SHOP-7 은 누가 막고 있어?", IN), ("SHOP-7 은 뭘 막고 있어?", OUT), ("what blocks SHOP-7?", IN),
                              ("what does SHOP-7 block? which one is it blocking?", OUT), ("is SHOP-7 blocked?", IN)):
            self.assertEqual(asked(question), {"blocks": way}, question)

    def test_what_replaces_and_what_implements(self) -> None:
        self.assertEqual(asked("무엇이 D-1 을 대체했어?", name="D-1", kind="decision"), {"replaces": IN})
        self.assertEqual(asked("뭐가 rule.a 를 구현해?", "code-repo", "rule.a", "policy_rule"), {"implements": IN})
        self.assertEqual(asked("what implements rule.a?", "code-repo", "rule.a", "policy_rule"), {"implements": IN})

    def test_who_writes_and_reads_as_before(self) -> None:
        for question, want in (("누가 orders 에 써?", {"writes": IN, "uses_component": IN}), ("who reads orders?", {"reads": IN}),
                               ("orders 는 어디서 삭제해?", {"deletes": IN}), ("삭제된 orders 보여 주세요", {}),
                               ("show me orders", {}), ("orders 써레 불러오기", {})):
            self.assertEqual(asked(question, "code-repo", "orders", "table"), want, question)

    def test_an_ordinary_question_asks_for_no_list(self) -> None:
        for question in ("SHOP-7 마지막으로 바뀐 게 언제야? 막상 보니 모르겠어", "SHOP-7 의 code blocks 를 알려줘", "SHOP-7 을 구현해 줘",
                         "SHOP-7 대신 알려줘", "SHOP-7 요구사항 정리", "what is the root cause field of SHOP-7?",
                         "SHOP-7 에 duplicate key 오류", "SHOP-7 관련해서 참고할 것", "SHOP-7 결정해 줘", "as a reference, what is SHOP-7?"):
            self.assertEqual(asked(question), {}, question)

    def test_a_two_way_relation_is_listed_whichever_way_the_words_point(self) -> None:
        said = asked("D-1 이 같은 주제인 결정은?", name="D-1", kind="decision")
        self.assertEqual(list(said), ["same_subject"])
        entries = [{"rel": "same_subject", "direction": IN, "why": "", "item": {"id": "D-2", "confidence": "confirmed"}}]
        labels = {"same_subject": "같은 주제"}
        groups = grouped(entries, said, labels, {("same_subject", IN): ("같은 주제", "same subject", True)})
        self.assertEqual([(g["asked"], g["total"]) for g in groups], [(True, 1)])
        none = grouped([], said, labels, {("same_subject", OUT): ("같은 주제", "same subject", True)})
        self.assertEqual([(g["asked"], g["direction"]) for g in none], [(True, "both")])

    def test_a_relation_of_a_pack_of_ones_own_brings_its_words(self) -> None:
        pack = of_ones_own(feeds={"ko": ["먹이"], "en": ["feeds"]})
        self.assertEqual(list(asked_for("뭐가 x 를 먹이나?", "x", ["x"], words_of_pack(pack, "ticket"))), ["feeds"])


    def test_what_a_ticket_changes_and_what_code_changes(self) -> None:
        for question, name, kind, want in (
            ("SHOP-7 이 바꾼 함수는?", "SHOP-7", "ticket", {"changes": OUT}), ("which function did SHOP-7 change?", "SHOP-7", "ticket", {"changes": OUT}),
            ("which function was changed by SHOP-7?", "SHOP-7", "ticket", {"changes": OUT}), ("refund 를 바꾼 티켓은?", "refund", "function", {"changes": IN}),
            ("refund 가 바꾸는 테이블은?", "refund", "function", {"updates": OUT}), ("what does refund change?", "refund", "function", {"updates": OUT}),
            ("refund 는 무엇을 고치나?", "refund", "function", {"updates": OUT}),
            ("누가 orders 를 바꿔?", "orders", "table", {"updates": IN, "changes": IN}),
        ):
            self.assertEqual(across(question, name, kind), want, question)

    def test_words_that_ask_from_one_end_only(self) -> None:
        self.assertEqual(across("D-1 이 건드리는 것은?", "D-1", "decision"), {"decides": OUT, "specifies": OUT})  # its retired name too
        self.assertEqual(across("what does SHOP-7 touch?", "SHOP-7", "ticket"), {"changes": OUT})
        self.assertEqual(across("orders 를 건드리는 코드는?", "orders", "table"), {})

    def test_which_policy_a_screen_keeps(self) -> None:
        self.assertEqual(across("refund-form 이 지키는 규정은?", "refund-form", "screen"), {"implements": OUT})
        self.assertEqual(across("which code keeps art.1?", "art.1", "article"), {"implements": IN})
        self.assertEqual(across("refund-form 은 더 지켜보자", "refund-form", "screen"), {})

    def test_groups_projects_and_tickets_that_are_only_related(self) -> None:
        self.assertEqual(across("refund 는 어느 묶음이야?", "refund", "function"), {"groups": IN})
        self.assertEqual(asked("L-1 은 어느 프로젝트 일이야?", "work-log", "L-1", "done"), {"in_project": OUT})
        self.assertEqual(list(asked("SHOP-7 과 관련된 티켓은?")), ["relates_to"])
        self.assertEqual(asked("SHOP-7 과 관련된 코드는?"), {})

    def test_a_guess_without_a_row_is_not_told_beside_the_other_one(self) -> None:
        both, row = {"updates": IN, "changes": IN}, {"rel": "updates"}
        self.assertEqual(_without_empty_guesses(both, [row], FIVE), {"updates": IN})
        self.assertEqual(_without_empty_guesses(both, [row, {"rel": "changes"}], FIVE), both)
        self.assertEqual(_without_empty_guesses({"changes": OUT}, [], FIVE), {"changes": OUT})
        self.assertEqual(_without_empty_guesses({"decides": OUT, "specifies": OUT}, [], FIVE), {"decides": OUT})

    def test_a_thing_is_called_by_its_title_where_the_question_asks_for_its_relations(self) -> None:
        items = [{"id": "s", "type": "screen", "label": "환불 신청 화면"}, {"id": "d", "type": "decision", "label": "환불 기한"},
                 {"id": "one", "type": "section", "label": "기한"}, {"id": "f", "type": "function", "label": "환불 기한"}]
        outcome = QueryOutcome(True, 0, "", bundle={"s1": {"kind": "nodes", "items": items}})
        for question, want in (("환불 신청 화면이 지키는 정책은?", {"s": "환불 신청 화면"}), ("환불 기한이 정한 것은?", {"d": "환불 기한"}),
                               ("환불 기한이 건드리는 화면은?", {"d": "환불 기한"}), ("환불 신청 화면을 알려 줘", {}),
                               ("환불 신청 화면에서 다음은 어디로?", {"s": "환불 신청 화면"})):
            self.assertEqual(_named_by_title(outcome, question, FIVE), want, question)


class Claims(unittest.TestCase):
    def test_every_relation_of_a_shipped_pack_has_words_in_both_languages(self) -> None:
        for pack in (FIVE, LOADER.load(str(PACKS / "work-log"))):
            silent = [name for name, spec in pack.rels.items() if not name.startswith("ext.") and not (spec.asked.ko and (spec.asked.en or spec.asked.done))]
            self.assertEqual(silent, [], pack.name)

    def test_the_words_of_one_end_are_a_table_of_their_own(self) -> None:
        pack = of_ones_own(feeds={"at_src": {"ko": ["먹이"]}}, serves={"at_src": {"ko": ["먹이"]}})
        self.assertIn("both claim '먹이 (at_src)'", "".join(lint_pack(pack)))
        for wrong in ({"at_src": ["먹이"]}, {"at_src": {"at_dst": {"ko": ["먹이"]}}}, {"at": {"ko": ["먹이"]}}):
            with self.assertRaisesRegex(ValueError, "asked has to be a table"):
                of_ones_own(feeds=wrong)

    def test_no_word_of_a_shipped_pack_is_claimed_twice(self) -> None:
        for name in SHIPPED:
            pack = LOADER.load(str(PACKS / name))
            self.assertEqual([e for e in lint_pack(pack) if "both claim" in e], [], name)

    def test_the_check_refuses_a_word_that_two_relations_claim(self) -> None:
        pack = of_ones_own(feeds={"ko": ["먹이"], "en": ["Feeds"]}, serves={"en": ["feeds"]})
        found = [e for e in lint_pack(pack) if "both claim" in e]
        self.assertEqual(len(found), 1, found)
        self.assertIn("'feeds' and 'serves' both claim 'feeds'", found[0])


if __name__ == "__main__":
    unittest.main()
