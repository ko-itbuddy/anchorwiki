"""What a sign-in in the browser gives less than a token, told by kinds and counts. All content is invented.

The html follows public descriptions of the answers of Atlassian; nobody has seen a real one here.
"""

from __future__ import annotations

import unittest
from collections import Counter

import tests  # noqa: F401 - settings of its own
from kagkit.adapters.connectors.both_answers import DONE, HEADING, OPEN, PICTURE, STRUCK, TABLE, adf_signs, both, storage_signs
from kagkit.domain.given_and_stored import adf_texts, storage_texts


def text(words: str, *marks: dict) -> dict:
    return {"type": "text", "text": words, **({"marks": list(marks)} if marks else {})}


def block(kind: str, *content: dict, **attrs) -> dict:
    return {"type": kind, "content": list(content), **({"attrs": attrs} if attrs else {})}


TICKET = block(
    "doc",
    block("heading", text("환불 규칙"), level=2),
    block("paragraph", text("기한은 "), text("14일", {"type": "strong"}), text(" & 주말 제외 "), text("옛 기한 3일", {"type": "strike"})),
    block("paragraph", text("정책", {"type": "link", "attrs": {"href": "https://example.org/a?b=1&c=2"}})),
    block("taskList", block("taskItem", text("문구 확인"), state="DONE"), block("taskItem", text("배포"), state="TODO")),
    block("paragraph", text("흐름은 "), {"type": "mediaInline", "attrs": {"id": "1", "alt": "flow.png"}}, text(" 참고")),
    block("paragraph", {"type": "date", "attrs": {"timestamp": "1796083200000"}}),
)
TICKET_HTML = (
    "<h2>환불 규칙</h2><p>기한은 <strong>14일</strong> &amp; 주말 제외 <s>옛 기한 3일</s></p>"
    '<p><a href="https://example.org/a?b=1&amp;c=2">정책</a></p>'
    "<ul><li><s>문구 확인</s></li><li>배포</li></ul><p>흐름은  참고</p><p>Dec 1, 2026</p>"
)
PAGE = (
    "<h1>배송</h1><table><tbody><tr><td>등급</td><td>기한</td></tr></tbody></table><p>확인</p><p>확인</p>"
    "<ac:task-list><ac:task><ac:task-id>1</ac:task-id><ac:task-status>complete</ac:task-status>"
    "<ac:task-body>포장</ac:task-body></ac:task></ac:task-list>"
    '<ac:structured-macro ac:name="code"><ac:plain-text-body><![CDATA[<table> 는 글자다]]></ac:plain-text-body></ac:structured-macro>'
    '<p><ac:image><ri:attachment ri:filename="flow.png" /></ac:image></p>'
)


class BothAnswers(unittest.TestCase):
    def ticket(self, html: str):
        return both(adf_texts(TICKET), adf_signs(TICKET), html)

    def page(self, html: str):
        return both(storage_texts(PAGE), storage_signs(PAGE), html)

    def test_what_a_ticket_loses(self) -> None:
        found = self.ticket(TICKET_HTML)
        self.assertEqual(found.lost, Counter({"date": 1, "mediaInline": 1}))
        self.assertEqual(found.signs, ((DONE, 1, 0), (OPEN, 1, 0), (STRUCK, 1, 2), (PICTURE, 1, 0)))
        self.assertFalse(found.same)

    def test_what_a_page_loses(self) -> None:
        found = self.page("<h1>배송</h1><p>등급 기한</p><p>확인</p><ul><li>포장</li></ul><pre>&lt;table&gt; 는 글자다</pre>")
        self.assertEqual(found.lost, Counter({"text": 1}))  # `확인` stands there once, not twice
        self.assertEqual(found.signs, ((DONE, 1, 0), (PICTURE, 1, 0), (TABLE, 1, 0)))

    def test_nothing_lost_is_told_as_the_same(self) -> None:
        found = self.page(
            "<h1>배송</h1><table><tr><td>등급</td><td>기한</td></tr></table><p>확인</p><p>확인</p>"
            '<input type="checkbox" checked>포장<pre>&lt;table&gt; 는 글자다</pre><img src="x">'
        )
        self.assertTrue(found.same, found)

    def test_a_short_text_does_not_hide_inside_a_long_one(self) -> None:
        short_and_long = block("doc", block("paragraph", text("환불")), block("paragraph", text("환불 규칙")))
        self.assertEqual(both(adf_texts(short_and_long), Counter(), "<p>환불 규칙</p>").lost, Counter({"text": 1}))

    def test_a_short_text_takes_no_place_of_a_long_one(self) -> None:
        short_and_long = block("doc", block("paragraph", text("환불")), block("paragraph", text("환불 규칙")))
        self.assertTrue(both(adf_texts(short_and_long), Counter(), "<p>환불 규칙</p><p>환불</p>").same)

    def test_a_lost_sign_alone_is_a_difference(self) -> None:
        done = block("taskItem", text("문구 확인"), state="DONE")
        found = both(adf_texts(done), adf_signs(done), "<li>문구 확인</li>")
        self.assertEqual((found.lost.total(), found.same), (0, False))

    def test_texts_of_two_places_are_not_joined(self) -> None:
        self.assertEqual(both(adf_texts(text("환불규칙")), Counter(), "<p>환불</p><p>규칙</p>").lost, Counter({"text": 1}))

    def test_an_element_is_one_sign(self) -> None:
        page = '<p style="text-decoration: underline line-through"><s style="text-decoration:line-through">가</s></p><h2/>'
        self.assertEqual(storage_signs(page), Counter({STRUCK: 2, HEADING: 1}))

    def test_an_empty_answer_loses_everything(self) -> None:
        found = self.ticket("")
        self.assertEqual(found.lost.total(), found.texts)
        self.assertIn((HEADING, 1, 0), found.signs)

    def test_no_word_of_the_content_is_told(self) -> None:
        told = "\n".join([*self.ticket("").lines(), *self.page("").lines()])
        self.assertIn("lost, text:", told)
        self.assertTrue(told.isascii(), told)
        self.assertNotIn("example.org", told)
        self.assertNotIn("flow.png", told)


if __name__ == "__main__":
    unittest.main()
