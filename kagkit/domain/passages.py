"""Which of the passages that a search found are shown."""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from collections.abc import Collection, Mapping, Sequence
from itertools import zip_longest
from typing import Any

from kagkit.domain.derived import chunk_title


BESIDE = 3  # how many passages of documents are shown beside rows, at the usual limit
USUAL = 10  # the limit of a question that names none; each place asked for above it is one passage more
IN_ONE_FILE = 3  # how many passages of one file come before those of others
NEARLY = 0.75  # of what the best passage holds of the rest of a question
Hit = Mapping[str, Any]


def document_of(locator_json: str) -> str:
    """The path, page or paper that a passage stands in."""
    place = json.loads(locator_json)
    return next((str(place[k]) for k in ("doc_id", "path", "url", "doi") if place.get(k)), "")


def place_of(hit: Hit) -> str:
    """Where a passage stands, for a reader: the document and its heading."""
    return "#".join(filter(None, (document_of(hit["locator_json"]) or str(hit["source"]), chunk_title(dict(hit)))))


def two_sides(names: Collection[str], words: Collection[str], held: Mapping[str, Mapping[str, float]], ids: Collection[str]) -> tuple[list[str], list[str]] | None:
    """(what holds a name of the question, what holds most of the rest of it) when nothing holds both, else None.

    A name that one document mentions says nothing about the document that answers the rest, and neither shuts the other out.
    """
    rest = [w for w in words if w not in names]
    known = {w: max((held.get(i, {}).get(w, 0.0) for i in ids), default=0.0) for w in rest}
    named = [i for i in ids if any(n in held.get(i, {}) for n in names)]
    much = {i: sum(held.get(i, {}).get(w, 0.0) for w in rest) for i in ids}
    others = {i for i in ids if much[i] > sum(known.values()) / 2}
    if not named or not others or others & {*named}:
        return None
    return named, [i for i in ids if i in others and much[i] >= NEARLY * max(much.values())]


def spread(hits: Sequence[Hit], strong: Collection[str], held: Mapping[str, Collection[str]], limit: int, second: Collection[str] = ()) -> list[Hit]:
    """In which order passages take the places of an answer. `hits` are in order already, each for itself.

    First those of the document with the passage that holds most of the question, then of the one that holds most of it in all its
    passages: a word counts more the fewer of these documents hold it. The passages in `second` take turns with the others, and start when one of them holds more of the question. A file has `IN_ONE_FILE` places before others had theirs, and among these each word it holds.
    No source with a strong passage is shut out by another. Strong ones stay before weak ones,
    and weak ones keep the order they came in when there is a strong one: the answer is not to be put together from them.
    """
    def file(hit: Hit) -> tuple[str, str]:
        return str(hit["source"]), document_of(hit["locator_json"])

    words: dict[tuple[str, str], set[str]] = defaultdict(set)
    for hit in hits:
        words[file(hit)].update(held.get(hit["chunk_id"], ()))
    common = Counter(w for mine in words.values() for w in mine)

    def worth(mine: Collection[str]) -> float:
        return round(sum(math.log(1 + len(words) / (common[w] + 0.5)) for w in sorted(mine)), 6)

    best: dict[tuple[str, str], float] = defaultdict(float)
    for hit in hits:
        best[file(hit)] = max(best[file(hit)], worth(held.get(hit["chunk_id"], ())))
    fits = {doc: (best[doc], worth(mine)) for doc, mine in words.items()}
    fitting = any(h["chunk_id"] in strong for h in hits)
    out: list[Hit] = []
    used: Counter[tuple[bool, tuple[str, str]]] = Counter()

    def in_places(tier: Sequence[Hit]) -> tuple[list[Hit], list[Hit]]:
        """(the first ones of each file, the others)"""
        waiting: dict[tuple[str, str], list[Hit]] = defaultdict(list)
        tier = sorted(tier, key=lambda h: tuple(-n for n in fits[file(h)]))
        for hit in tier:
            waiting[file(hit)].append(hit)
        first: list[Hit] = []
        seen: dict[tuple[str, str], set[str]] = defaultdict(set)
        for doc in (file(h) for h in tier):
            at = (tier[0]["chunk_id"] in second, doc)
            if used[at] < IN_ONE_FILE:
                hit = next((h for h in waiting[doc] if {*held.get(h["chunk_id"], ())} - seen[doc]), waiting[doc][0])
                waiting[doc].remove(hit)
                seen[doc].update(held.get(hit["chunk_id"], ()))
                used[at] += 1
                first.append(hit)
        taken = {h["chunk_id"] for h in first}
        return first, [h for h in tier if h["chunk_id"] not in taken]

    def most(side: Sequence[Hit]) -> float:
        return max((worth(held.get(h["chunk_id"], ())) for h in side), default=0.0)

    for sound in (True, False):
        if fitting and not sound and not second:
            out += [h for h in hits if h["chunk_id"] not in strong]
            continue
        tier = [h for h in hits if (h["chunk_id"] in strong) == sound]
        if second:  # each side is in order for itself, so a name that one file holds has half of the places too
            here, there = [h for h in tier if h["chunk_id"] not in second], [h for h in tier if h["chunk_id"] in second]
            with_more = [h for h in there if len(held.get(h["chunk_id"], ())) > 1]
            sides = [there, here] if with_more and most(with_more) > most(here) else [here, there]
            first, rest = [h for pair in zip_longest(*(sum(in_places(side), []) for side in sides)) for h in pair if h is not None], []
        else:
            first, rest = in_places(tier)
        if sound:
            shown = [*first, *rest][:limit]
            for hit in first[limit:]:  # the best of a source that has no place takes the last one of a source that has several
                per = Counter(h["source"] for h in shown)
                if hit["source"] not in per and (last := next((n for n in range(len(shown) - 1, -1, -1) if per[shown[n]["source"]] > 1), None)) is not None:
                    shown[last] = hit
            taken = {h["chunk_id"] for h in shown}
            first = shown + [h for h in first if h["chunk_id"] not in taken]
            taken = {h["chunk_id"] for h in first}
            rest = [h for h in rest if h["chunk_id"] not in taken]
        out += [*first, *rest]
    return out


def more_in_file(shown: Sequence[Hit], hits: Sequence[Hit], strong: Collection[str], known: Collection[str] = ()) -> dict[str, int]:
    """The last shown passage of a file -> how many strong ones of that file are not shown (nor in `known`)."""
    def file(hit: Hit) -> tuple[str, str]:
        return str(hit["source"]), document_of(hit["locator_json"])

    there = {h["chunk_id"] for h in shown}
    left = Counter(file(h) for h in hits if h["chunk_id"] in strong and h["chunk_id"] not in there and h["chunk_id"] not in known)
    return {i: left[doc] for doc, i in {file(h): h["chunk_id"] for h in shown}.items() if left[doc]}


def in_different_places(first: Hit, hits: Sequence[Hit], held: Mapping[str, Collection[str]]) -> list[dict[str, Any]]:
    """Which words stand where, when the document of `first` holds all that is known of a question and no passage does."""
    known = {w for h in hits for w in held.get(h["chunk_id"], ())}
    here = [h for h in hits if (h["source"], document_of(h["locator_json"])) == (first["source"], document_of(first["locator_json"]))]
    if len(known) < 2 or known != {w for h in here for w in held.get(h["chunk_id"], ())} or any(known <= {*held.get(h["chunk_id"], ())} for h in hits):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for hit in here:
        if new := [w for w in held.get(hit["chunk_id"], ()) if w not in seen]:
            seen.update(new)
            out.append({"words": new, "in": [place_of(hit)]})
    return out


def beside_rows(hits: Sequence[Mapping[str, Any]], strong: Collection[str], evidence: Collection[tuple[str, str]], limit: int = USUAL) -> list[dict[str, Any]]:
    """Of the passages of documents, best first, those that are shown although rows were found.

    Only those that hold enough of the question (`strong`): a weak one beside rows is noise. Never one that is the
    `evidence` (source, place) of a shown row: that row brings its text.
    """
    fit = [hit for hit in hits if hit["chunk_id"] in strong and (hit["source"], hit["locator_json"]) not in evidence]
    return [{**hit, "beside": True} for hit in fit[:BESIDE + max(0, limit - USUAL)]]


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
            below.setdefault((hit["source"], document_of(hit["locator_json"]), chunk_title(dict(hit))), []).append(hit)
    others: dict[str, list[str]] = {}
    for found in below.values():
        best = max(found, key=lambda hit: sum(ch.isalpha() for ch in hit["text"]))  # a date or a number alone says little
        if len(found) > 1:
            others[best["chunk_id"]] = [hit["chunk_id"] for hit in found if hit is not best]
    dropped = {i for ids in others.values() for i in ids}
    return [hit for hit in hits if hit["chunk_id"] not in dropped], others
