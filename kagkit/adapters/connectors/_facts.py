"""What the connectors write below the text of a unit."""

from __future__ import annotations

LEFT_OUT = "가져오지 않은 것"


def with_facts(body: str, facts: dict[str, str]) -> str:
    """The body with every fact in it. The template leaves them out when the text already has all its headings."""
    lines = [f"- {name}: {value}" for name, value in facts.items() if value]
    away = [line for line in lines if line not in body]
    return "\n".join([body, "", *away]) if away else body
