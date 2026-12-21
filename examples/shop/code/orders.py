"""Order creation and cancellation helpers for the invented shop example."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class Order:
    order_id: str
    item: str
    amount: int
    paid_days_ago: int
    coupon_code: str | None = None
    status: str = "paid"


def create_order(
    order_id: str,
    item: str,
    amount: int,
    coupon_code: str | None = None,
) -> Order:
    """Create a paid order record."""
    if amount <= 0:
        raise ValueError("order amount must be positive")
    return Order(
        order_id=order_id,
        item=item,
        amount=amount,
        paid_days_ago=0,
        coupon_code=coupon_code,
        status="paid",
    )


def cancel_order(order: Order) -> Order:
    """Mark an order as cancelled before shipment."""
    if order.status == "shipped":
        raise ValueError("shipped order cannot be cancelled directly")
    order.status = "cancelled"
    return order
