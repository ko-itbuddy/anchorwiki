"""Ten invented screens and their code: rightly joined, wrongly joined, not joined. Wrongly has to be none."""

from __future__ import annotations

import unittest

from gungye_wiki.domain.screen_facts import screen_facts
from tests.invented_screens import Invented


def ten_screens(tracking: str = "지금 위치") -> Invented:
    shop = Invented()
    save = ("저장", "/api/save")
    shop.code("Refund.tsx", "환불 신청", buttons=(("환불하기", "/api/refunds"),))
    shop.screen("refund", "환불", "환불 신청", "환불하기", "저장", drawn_by="Refund.tsx")
    # A route with a parameter; another file only goes there.
    shop.code("OrderDetail.tsx", "주문 상세", buttons=(save,), address="/orders/{}")
    shop.screen("order", "주문 한 건", "주문 상세", "저장", "/orders/:id", drawn_by="OrderDetail.tsx")
    shop.code("Tracking.tsx", "배송 조회", "지금 위치")
    shop.screen("tracking", "배송", "배송 조회", tracking, drawn_by="Tracking.tsx")
    # Two screens of one name, in two files of one name, with one title.
    shop.code("alarm/Settings.tsx", "설정", "알림 시간", buttons=(save,))
    shop.screen("alarm", "Settings", "설정", "알림 시간", "저장", drawn_by="alarm/Settings.tsx")
    shop.code("profile/Settings.tsx", "설정", "프로필 사진", buttons=(save,))
    shop.screen("profile", "Settings", "설정", "프로필 사진", "저장", drawn_by="profile/Settings.tsx")
    # Two states of one component.
    shop.code("Coupons.tsx", "쿠폰함", "받은 쿠폰", "쿠폰이 없습니다")
    shop.screen("coupons", "쿠폰", "쿠폰함", "받은 쿠폰", drawn_by="Coupons.tsx")
    shop.screen("no-coupons", "쿠폰 없음", "쿠폰함", "쿠폰이 없습니다", drawn_by="Coupons.tsx")
    # The page behind a dialog, and the file of the dialog alone, which holds more of the texts.
    shop.code("Account.tsx", "내 계정")
    shop.code("ConfirmLeave.tsx", "정말 탈퇴할까요?", buttons=(("탈퇴하기", "/api/leave"),))
    shop.screen("leave", "탈퇴 확인", "내 계정", "정말 탈퇴할까요?", "탈퇴하기", drawn_by="Account.tsx")
    # Only the name is the same, and it is another thing.
    shop.code("Login.tsx", buttons=(save,))
    shop.screen("login", "Login", "안내", "저장")
    # A screen without code, and code without a screen.
    shop.screen("gift", "선물 포장", "리본 고르기", "저장")
    shop.code("Statistics.tsx", "하루 매출", buttons=(save,), opens=(("주문 보기", "/orders/{}"),))
    return shop


class TheMeasure(unittest.TestCase):
    def test_ten_screens(self) -> None:
        right, wrong, not_joined = ten_screens().measure()
        self.assertEqual(wrong, [])
        self.assertEqual(right, ["order", "refund", "tracking"])
        self.assertEqual(not_joined, ["alarm", "coupons", "gift", "leave", "login", "no-coupons", "profile"])

    def test_a_design_whose_text_alone_changed_is_open_not_wrong(self) -> None:
        right, wrong, not_joined = ten_screens(tracking="현재 위치").measure()
        self.assertEqual((right, wrong), (["order", "refund"], []))
        self.assertIn("tracking", not_joined)

    def test_the_right_code_is_among_the_candidates_of_what_is_open(self) -> None:
        shop = ten_screens()
        found = screen_facts(shop.rows(), [])
        for view, among in found.open.items():
            files = {"mod." + c.code.partition(".")[2].partition("::")[0] for c in among}
            with self.subTest(view):
                self.assertEqual(files & {shop.truth[view]} if view in shop.truth else set(), {shop.truth[view]} if view in shop.truth else set())
        self.assertEqual(found.open["screen.gift"], [])
        self.assertIn("mod.web/Statistics.tsx", found.without_screen)


if __name__ == "__main__":
    unittest.main()
