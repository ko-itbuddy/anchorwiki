"""Text that is struck through in its source: written so that nobody takes it for what holds now."""

from __future__ import annotations


def strike(text: str) -> str:
    """Each line between `~~`, with the space around it left outside."""
    lines = []
    for line in text.split("\n"):
        inner = line.strip()
        if inner:
            start = line.index(inner)
            line = f"{line[:start]}~~{inner.replace('~~', '')}~~{line[start + len(inner):]}"
        lines.append(line)
    return "\n".join(lines)
