"""Minimal sample module for code-repo pack lint."""


def compute_total(price: int, discount: int = 0) -> int:
    """Return final price after discount."""
    return max(0, price - discount)
