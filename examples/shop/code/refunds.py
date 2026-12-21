"""Refund workflow for the invented shop example."""

from __future__ import annotations

from coupons import apply_coupon
from orders import Order
from payments import refund_payment

REFUND_WINDOW_DAYS = 7


def check_refund_window(order: Order) -> bool:
    """Allow refunds only within 7 days after payment."""
    return 0 <= order.paid_days_ago <= REFUND_WINDOW_DAYS


def compute_refundable_amount(order: Order) -> int:
    """Coupon orders receive a partial refund after deducting coupon value."""
    if order.coupon_code:
        return apply_coupon(order.amount, order.coupon_code)
    return order.amount


def request_refund(order: Order) -> dict[str, object]:
    """Validate refund window, compute refundable amount, and refund payment."""
    if not check_refund_window(order):
        raise ValueError("refund window expired (limit is 7 days)")
    amount = compute_refundable_amount(order)
    return refund_payment(order.order_id, amount)
