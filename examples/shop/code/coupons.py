"""Coupon discount calculations for the invented shop example."""

from __future__ import annotations

COUPON_DISCOUNTS: dict[str, int] = {
    "WELCOME1000": 1000,
    "VIP3000": 3000,
}


def get_coupon_discount(coupon_code: str | None) -> int:
    """Return fixed discount amount for a coupon code."""
    if not coupon_code:
        return 0
    return COUPON_DISCOUNTS.get(coupon_code, 0)


def apply_coupon(amount: int, coupon_code: str | None) -> int:
    """Subtract coupon discount from order amount."""
    discount = get_coupon_discount(coupon_code)
    return max(0, amount - discount)
