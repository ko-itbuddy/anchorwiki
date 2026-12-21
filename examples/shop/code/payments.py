"""Payment charging and refund execution for the invented shop example."""

from __future__ import annotations


def charge(order_id: str, amount: int) -> dict[str, object]:
    """Charge payment for an order."""
    if amount <= 0:
        raise ValueError("charge amount must be positive")
    return {"order_id": order_id, "charged": amount, "status": "charged"}


def refund_payment(order_id: str, amount: int) -> dict[str, object]:
    """Execute a full or partial refund for an order."""
    if amount < 0:
        raise ValueError("refund amount cannot be negative")
    return {"order_id": order_id, "refunded": amount, "status": "refunded"}
