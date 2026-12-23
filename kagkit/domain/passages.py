"""Which of the passages that a search found are shown."""

from __future__ import annotations

import json
from collections.abc import Collection, Mapping, Sequence
from typing import Any

from kagkit.domain.derived import chunk_title


BESIDE = 3  # how many passages of documents are shown beside rows


def beside_rows(hits: Sequence[Mapping[str, Any]], strong: Collection[str], evidence: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
    """Of the passages of documents, best first, those that are shown although rows were found.

    Only those that hold enough of the question (`strong`): a weak one beside rows is noise. Never one that is the
    `evidence` (source, place) of a shown row: that row brings its text.
    """
    fit = [hit for hit in hits if hit["chunk_id"] in strong and (hit["source"], hit["locator_json"]) not in evidence]
    return [{**hit, "beside": True} for hit in fit[:BESIDE]]


def best_first(hits: Sequence[Mapping[str, Any]], strong: Mapping[str, float], held: Mapping[str, float] | None = None) -> list[Mapping[str, Any]]:
    """Those that hold most of the question, then the other strong ones, then the weak ones by how much they hold (`held`).

    In each part a hit in the text goes before one in the heading alone.
    """
    most = max((strong[hit["chunk_id"]] for hit in hits if hit["chunk_id"] in strong), default=0.0)

    def place(hit: Mapping[str, Any]) -> tuple[bool, float, bool]:
        key = hit["chunk_id"]
        if key in strong:
            return False, float(strong[key] < most), bool(hit.get("by_title"))
        return True, -(held or {}).get(key, 0.0), bool(hit.get("by_title"))

    return sorted(hits, key=place)


def one_for_each_heading(hits: Sequence[Mapping[str, Any]]) -> tuple[list[Mapping[str, Any]], dict[str, list[str]]]:
    """Of the passages below one heading that only the heading brought, the one that says most, and the ids of the others by its id."""
    below: dict[tuple[str, str, str], list[Mapping[str, Any]]] = {}
    for hit in hits:
        if hit.get("by_title"):
            place = json.loads(hit["locator_json"])
            document = next((str(place[k]) for k in ("doc_id", "path", "url", "doi") if place.get(k)), "")
            below.setdefault((hit["source"], document, chunk_title(dict(hit))), []).append(hit)
    others: dict[str, list[str]] = {}
    for found in below.values():
        best = max(found, key=lambda hit: sum(ch.isalpha() for ch in hit["text"]))  # a date or a number alone says little
        if len(found) > 1:
            others[best["chunk_id"]] = [hit["chunk_id"] for hit in found if hit is not best]
    dropped = {i for ids in others.values() for i in ids}
    return [hit for hit in hits if hit["chunk_id"] not in dropped], others
