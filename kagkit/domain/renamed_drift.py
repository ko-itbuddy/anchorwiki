"""Recognize unambiguous renames from the original file contents."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping
from hashlib import sha256


def classify(before: Mapping[str, bytes], after: Mapping[str, bytes]) -> dict[str, tuple[str, str]]:
    gone: dict[bytes, list[str]] = defaultdict(list)
    new: dict[bytes, list[str]] = defaultdict(list)
    for path in before.keys() - after.keys():
        gone[sha256(before[path]).digest()].append(path)
    for path in after.keys() - before.keys():
        new[sha256(after[path]).digest()].append(path)
    result = {path: ("내용이 바뀜", path) for path in sorted(before.keys() & after.keys()) if before[path] != after[path]}
    for digest, paths in gone.items():
        if len(paths) == 1 and len(new[digest]) == 1:
            result[paths[0]] = ("이름이 바뀜", new[digest][0])
    return result
