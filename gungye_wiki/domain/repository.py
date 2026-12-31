"""Where the repository of a source can be fetched, as its row keeps it: `settings_json.repository`.

`{"address": ..., "folder": ..., "public": true}`: the address as `stored_address` writes it, the folder of the source in
that repository, and `public` only after its server showed it to somebody without a login. A KB is read by others, and an
address names a team, a project and often a customer: one that does not state that it is private keeps only public ones.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping
from typing import Any

from gungye_wiki.domain.disclosure import PEER_KIND

REPOSITORY = "repository"
READ_FROM_A_FOLDER = ("code", "doc", "doc_lines")  # the adapters whose source is a folder, which may lie in a repository


def repository_in(source: Mapping[str, Any]) -> dict[str, Any]:
    """{} for a source without one, and for a row that is another KB: those keep their address in another way."""
    if source.get("kind") == PEER_KIND:
        return {}
    try:
        settings = json.loads(source.get("settings_json") or "{}")
    except (TypeError, ValueError, RecursionError):
        return {}
    found = settings.get(REPOSITORY) if isinstance(settings, dict) else None
    return found if isinstance(found, dict) and found.get("address") else {}


def not_known_public(sources: Iterable[Mapping[str, Any]]) -> dict[str, str]:
    """Name of the source -> the address that only a private KB may keep."""
    return {str(s["name"]): str(r["address"]) for s in sources if (r := repository_in(s)) and r.get("public") is not True}
