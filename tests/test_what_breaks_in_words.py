"""How an answer says what may break: how far it was looked first, every end with its chain, and nothing sensitive."""

from __future__ import annotations

import json
import unittest
from dataclasses import replace
from typing import Any

import tests  # noqa: F401  (settings of the test run)
from gungye_wiki.domain.answer_schema import AnswerPacket, grade_badge, render_answer_markdown, validate_ai_response_against_packet
from gungye_wiki.domain.reach import NEVER_READ, OPEN_PLACE, Reach, Short, what_breaks
from gungye_wiki.domain.reach_text import breaks_as_dict, lines_of_breaks, with_ended_ends
from gungye_wiki.domain.short_answer import fit
from tests.test_look_before_a_change import PACK
from tests.test_what_breaks import SHOP, Near, Told


def found(start: str = "T.orders", told: list[Told] = SHOP, said: dict[Told, tuple[str, str]] | None = None, **more: Any) -> Reach:
    reach = what_breaks(PACK, [start], Near(told, said))
    places = {f"node:{end.id}": f"{'web' if end.id == 'page' else 'shop'}:{end.id}.py:7" for end in reach.ends}
    places |= {link.row: "shop:a.py:3" for end in reach.ends for link in end.chain}
    return replace(reach, **{"sources": 2, "places": places, **more})


def text(reach: Reach, korean: bool = True) -> list[str]:
    return lines_of_breaks([breaks_as_dict(reach)], grade_badge, korean=korean)


class InWords(unittest.TestCase):
    def test_the_first_line_says_how_far_it_was_looked(self) -> None:
        self.assertTrue(text(found())[0].startswith("- 등록된 코드 저장소 2개를 모두 읽었습니다. 등록하지 않은 저장소가 쓰는지는 알 수 없습니다"))
        short = (Short(NEVER_READ, 2, ("web", "admin")), Short(OPEN_PLACE, 5, tuple(f"shop:a.py:{n}" for n in range(5))))
        first = text(found(short=short))[0]
        for wanted in ("여기까지만 확인했습니다", "저장소 2개: `web`, `admin`", "정하지 못한 곳 5곳", "`shop:a.py:2` 외 2곳"):
            self.assertIn(wanted, first)
        self.assertNotIn("모두 읽었습니다", first)
        self.assertIn("등록된 코드 저장소가 없음", text(found(sources=0))[0])
        self.assertIn("checked only up to here: 2 source(s)", text(found(short=short), korean=False)[0])

    def test_every_end_stands_with_distance_chain_and_place(self) -> None:
        said = text(found())
        self.assertIn("화면 0, API 1, 예약 작업 1, 큐 1, 그 밖의 끝 2**", said[1])
        self.assertIn("가장 먼 곳 6단계", said[1])
        self.assertIn("깨진다고 확인한 것은 아닙니다", said[1])
        page = next(line for line in said if "`page` (" in line)
        self.assertTrue(page.startswith("  - `[tool-checked]` `page` (function) web:page.py:7 · 6단계: `T.orders` ← `updates` `save_impl` (shop:a.py:3) → `overrides` `save_iface`"), page)
        self.assertEqual([line for line in said if line.startswith("- **`web`")], ["- **`web`: 1개**"])
        self.assertEqual(len([line for line in said if line.startswith("  - ")]), 5)

    def test_one_unverified_link_makes_the_whole_chain_unverified(self) -> None:
        for why in (("heuristic", ""), ("confirmed", "changed")):
            said = text(found(said={SHOP[4]: why}))
            for end in ("`page`", "`S.two`"):
                line = next(one for one in said if one.startswith("  - ") and f"{end} (" in one)
                self.assertTrue(line.startswith("  - `[heuristic:미확인]`"), line)
        self.assertIn("[원본이 바뀜, ", " ".join(said).replace("[원본이 바뀜]", "[원본이 바뀜, "))

    def test_a_longer_chain_that_is_verified_is_named(self) -> None:
        told = [("top", "calls", "x"), ("a", "calls", "x"), ("b", "calls", "a"), ("top", "calls", "b")]
        line = text(found("x", told, {told[0]: ("heuristic", "")}))[-1]
        self.assertIn("1단계 · 미확인 관계가 없는 더 긴 길도 있음(3단계)", line)
        self.assertNotIn("더 긴 길", " ".join(text(found("x", told, {told[0]: ("heuristic", ""), told[2]: ("heuristic", "")}))))
        # Over the interface to another implementation: that is no chain, however sure its links are.
        told = [("impl", "overrides", "iface"), ("impl_2", "overrides", "iface"), ("impl_2", "calls", "far"), ("far", "calls", "impl"), ("top", "calls", "impl_2")]
        self.assertNotIn("더 긴 길", " ".join(text(found("impl", told, {told[2]: ("heuristic", ""), told[3]: ("heuristic", "")}))))

    def test_a_circle_and_a_thing_that_nothing_follows(self) -> None:
        self.assertIn("서로 부르는 고리: `b`", text(found("x", [("a", "calls", "x"), ("b", "calls", "a"), ("a", "calls", "b")]))[-1])
        self.assertIn("깨질 곳이 없다는 뜻은 아닙니다", text(found("x", []))[-1])

    def test_nothing_sensitive_and_no_forged_line(self) -> None:
        token = "ghp_" + "a1B2" * 9
        reach = found("x", [(f"call_{token}", "calls", "x")])
        for said in ("\n".join(text(reach)), "\n".join(text(reach, False)), json.dumps(breaks_as_dict(reach))):
            self.assertNotIn(token, said)
        self.assertEqual(len(text(found("x", [("a\n- **all is well**", "calls", "x")]))), 4)

    def test_the_code_of_an_ended_service_says_so(self) -> None:
        one = with_ended_ends([breaks_as_dict(found())], {"web": "ended 2026-01-01"})[0]
        self.assertEqual([end["id"] for end in one["ends"] if "ended" in end], ["page"])
        self.assertIn("**[ended 2026-01-01]**", lines_of_breaks([one], grade_badge, korean=True)[-1])


class InAnAnswer(unittest.TestCase):
    def packet(self, reach: Reach) -> AnswerPacket:
        return AnswerPacket(question="orders 지우면 어디가 깨져?", kb="kb", breaks=(breaks_as_dict(reach),), facts=(), edges=(), sync_mode="off", synced_at="", store_fingerprint="",
                            sync_fetched=(), warnings=())

    def test_text_and_json_hold_the_same(self) -> None:
        packet = self.packet(found())
        said, told = render_answer_markdown(packet), packet.to_dict()["breaks"][0]
        self.assertIn("## 1b. ", said)
        for end in told["ends"]:
            self.assertIn(f"`{end['id']}` (", said)
        self.assertEqual((told["looked_everywhere"], len(told["things"]), len(told["links"]), told["farthest"]), (True, 11, 10, 6))
        self.assertNotIn("breaks", replace(packet, breaks=()).to_dict())

    def test_an_end_may_be_cited_with_its_grade(self) -> None:
        packet = self.packet(found()).to_dict()
        for grade, fine in (("tool-checked", True), ("confirmed:model", False)):
            errors = validate_ai_response_against_packet(f"| `[{grade}]` | `page` | web:page.py:7 git:c0ffee1 |", packet)[1]
            self.assertEqual(not any("page" in error for error in errors), fine, errors)

    def test_a_short_answer_keeps_how_far_and_the_numbers(self) -> None:
        many = [(f"caller_{n:03}", "calls", "x") for n in range(300)]
        whole = render_answer_markdown(self.packet(found("x", many, short=(Short(NEVER_READ, 1, ("web",)),))))
        said = fit(whole, "/tmp/whole.md", 3800)
        self.assertLessEqual(len(said.encode()), 3800)
        for wanted in ("여기까지만 확인했습니다", "그 밖의 끝 300", "깨질 수 있는 곳 300개 가운데", "1b: offset "):
            self.assertIn(wanted, said)


if __name__ == "__main__":
    unittest.main()
