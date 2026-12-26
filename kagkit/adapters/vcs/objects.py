"""What `git cat-file --batch` printed."""

from __future__ import annotations


def objects_in(out: bytes, count: int) -> list[tuple[str, str, bytes] | None]:
    """(type, id, content) for each name that was asked, None for one that git does not have."""
    objects: list[tuple[str, str, bytes] | None] = []
    at = 0
    for _ in range(count):
        end = out.index(b"\n", at)
        head, at = out[at:end].split(b" "), end + 1
        if len(head) != 3 or not head[2].isdigit():  # `<name> missing`
            objects.append(None)
            continue
        size = int(head[2])
        objects.append((head[1].decode(), head[0].decode(), out[at:at + size]))
        at += size + 1
    return objects
