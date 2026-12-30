"""Which pieces of the originals are stored, which stored ones stay, and where the links of a piece go when only the cut changed.

A piece is a row of the table `chunk`."""

from __future__ import annotations

from collections import Counter

import json
from collections.abc import Collection, Iterable, Mapping, Sequence
from typing import Any

from kagkit.domain.chunking import RawChunk, stable_chunk_id
from kagkit.domain.doc_formats import extension_of
from kagkit.domain.model import canonical_json
from kagkit.domain.pack_schema import ChunkerRule
from kagkit.domain.path_pattern import path_matches
from kagkit.domain.personal_data import Settings, find_personal, piece_texts, values_of
from kagkit.domain.redaction import Refusal, find_values, is_code_path
from kagkit.domain.roblox_project import LUA_ENDINGS, ROBLOX_KINDS, vendor_path

Piece = dict[str, Any]


def types_no_rule_takes(paths: Iterable[str], globs: Sequence[str], shown: int = 8) -> str:
    """`.yaml 12, .json 3, no ending 1`: the endings of the files that none of `globs` takes, the most first; "" when there is
    none. So many endings are named, the rest as one count."""
    counts = Counter(extension_of(path) or "no ending" for path in paths if not any(path_matches(path, glob) for glob in globs))
    found = sorted(counts.items(), key=lambda pair: (-pair[1], pair[0]))
    parts = [f"{ending} {number}" for ending, number in found[:shown]]
    if rest := found[shown:]:
        parts.append(f"{len(rest)} more endings {sum(number for _, number in rest)}")
    return ", ".join(parts)


def rule_of(file: str, rules: Iterable[ChunkerRule]) -> ChunkerRule | None:
    """The first rule that takes this file."""
    vendor_script = file.lower().endswith(LUA_ENDINGS) and vendor_path(file)
    return next((
        rule for rule in rules
        if (not vendor_script or rule.source_kind not in ROBLOX_KINDS)
        and any(path_matches(file, glob) for glob in rule.globs)
    ), None)


def without_sensitive(source: str, path: str, text: str, chunks: Iterable[RawChunk]) -> tuple[list[RawChunk], list[Refusal]]:
    """(the chunks of one file that hold no sensitive value, the others by the line of the file that holds it)."""
    code = is_code_path(path)
    # A multi-line private key may be split over chunks: match its long lines too.
    key_lines = {
        line.strip(): finding
        for finding in find_values(text, code=code)
        if finding.kind == "private_key"
        for line in text[finding.start : finding.end].split("\n")
        if len(line.strip()) >= 16
    }
    kept: list[RawChunk] = []
    refused: dict[Refusal, None] = {}
    for chunk in chunks:
        inside = [finding for line, finding in key_lines.items() if line in chunk.text]
        own = find_values(chunk.text, code=code)
        if not inside and not own:
            kept.append(chunk)
            continue
        if inside:
            at_line, kind = inside[0].line, inside[0].kind
        else:
            at = text.find(chunk.text[own[0].start : own[0].end])
            at_line = text.count("\n", 0, at) + 1 if at >= 0 else own[0].line
            kind = own[0].kind
        refused[Refusal("chunk", "chunk", source, f"{path}:{at_line}", kind)] = None
    return kept, list(refused)


def new_personal_data(
    settings: Settings, source: str, document: str, text: str, stored: Iterable[Piece]
) -> list[tuple[str, str, int, str]]:
    """The finds that keep this document from being stored: none when it is allowed, or `stored` holds every value. A stored piece whose
    text is not here holds none: nobody can tell that the value was accepted."""
    if (source, document) in settings.allowed or not (finds := find_personal(text, settings.patterns)):
        return []
    held: set[str] = set()
    for piece in (p for p in stored if p["text"] is not None):
        for part in piece_texts(str(piece["text"]), json.loads(str(piece["locator_json"]))):
            held |= values_of(part, settings.patterns)
    if values_of(text, settings.patterns) <= held:
        return []
    return [(source, document, found.line, found.kind) for found in dict.fromkeys(finds)]


def cut_elsewhere(old: Iterable[Piece], new: Sequence[Piece], text: str) -> dict[str, Piece]:
    """Id of an old piece whose text still stands in the file word for word -> the new piece that holds its first line."""
    ids, whole = {c["chunk_id"] for c in new}, text.replace("\r\n", "\n")
    spans = [(json.loads(str(c["locator_json"])), c) for c in new]
    found: dict[str, Piece] = {}
    for piece in old:
        if piece["chunk_id"] in ids or piece["text"] is None or (at := whole.find(piece["text"])) < 0:
            continue
        line = whole.count("\n", 0, at) + 1
        if home := next((c for place, c in spans if place["line"] <= line <= place["line_end"]), None):
            found[str(piece["chunk_id"])] = home
    return found


def of_unread(
    stored: Iterable[Piece], new: Iterable[Piece], unread: Collection[tuple[str, str]], names_file: Mapping[str, str]
) -> list[Piece]:
    """The stored pieces that stay because their file, or a folder above it, could not be read.

    `unread` holds (source, file, or folder with a / at its end), `names_file` for each source the part of a locator that
    names its file. Where it is "", each piece stays that no new one takes the place of.
    """
    nameless = {source for source, _ in unread if not names_file[source]}
    places = {_place(piece) for piece in new}
    kept = []
    for piece in stored:
        source = piece["source"]
        if source in nameless:
            stays = _place(piece) not in places
        else:
            file = json.loads(piece["locator_json"]).get(names_file.get(source, ""))
            stays = any(
                name == source and (file == at or at.endswith("/") and str(file).startswith(at)) for name, at in unread)
        if stays:
            kept.append(dict(piece))
    return kept


def not_replaced(stored: Iterable[Piece], new: Iterable[Piece]) -> list[Piece]:
    """The stored pieces whose place no new one takes."""
    places = {_place(piece) for piece in new}
    return [dict(piece) for piece in stored if _place(piece) not in places]


def number_repeats(pieces: Iterable[Piece]) -> None:
    """Identical blocks under identical headings would share an id: the second and later ones get their own. Their text is the same, so
    any of them says it for one whose text is not here."""
    seen: dict[str, list[Piece]] = {}
    for piece in pieces:
        shared = str(piece["chunk_id"])
        same = seen.setdefault(shared, [])
        same.append(piece)
        if len(same) > 1 and (text := next((p["text"] for p in same if p["text"] is not None), None)) is not None:
            piece["chunk_id"] = stable_chunk_id(str(piece["source"]), f"{shared}#{len(same)}", text)


def texts_gone(before: Iterable[Piece], now: Iterable[Piece]) -> int:
    """How many texts no piece has any more. One that is not here is there still where its piece is, or one with the hash of its anchor."""
    had, texts, ids, unknown = set[str](), set[str | None](), set[str](), list[Piece]()
    for piece in before:
        if piece["text"] is None:
            unknown.append(piece)
        else:
            had.add(piece["text"])
    there = list(now)
    for piece in there:
        texts.add(piece["text"])
        ids.add(str(piece["chunk_id"]))
    hashes = {_hash(piece) for piece in there} - {""} if unknown else set()
    return len(had - texts) + len({p["chunk_id"] for p in unknown if str(p["chunk_id"]) not in ids and _hash(p) not in hashes})


def _hash(piece: Piece) -> str:
    return str(json.loads(str(piece["anchor_json"])).get("sha256") or "")


def same_cut(old: Iterable[Piece], new: Iterable[Piece]) -> bool:
    """Whether both have the same pieces at the same places."""
    def identity(pieces: Iterable[Piece]) -> list[tuple[str, str]]:
        return sorted((str(p["chunk_id"]), canonical_json(json.loads(str(p["locator_json"])))) for p in pieces)

    return identity(old) == identity(new)


def links_now(links: Sequence[dict[str, Any]], ids: Collection[str], moved: Mapping[str, Piece]) -> list[dict[str, Any]]:
    """The links to pieces that are there (`ids`). One to a piece that is only cut otherwise goes to its new piece (`moved`)."""
    kept = [link for link in links if link["chunk_id"] in ids]
    linked = {(link["chunk_id"], link["node_id"]) for link in kept}
    for link in links:
        if link["chunk_id"] in ids or (home := moved.get(str(link["chunk_id"]))) is None:
            continue
        if (home["chunk_id"], link["node_id"]) not in linked:
            linked.add((home["chunk_id"], link["node_id"]))
            kept.append({**link, "chunk_id": home["chunk_id"]})
    return kept


def _place(piece: Piece) -> tuple[str, str]:
    return piece["source"], piece["locator_json"]
