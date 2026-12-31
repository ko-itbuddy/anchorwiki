#!/usr/bin/env python3
"""Search one name or value through all registered originals to the end.

  uv run scripts/search_originals.py --kb <dir> '<name or value>' [--json]

Every file of every registered source is read at the state the source is read at. The answer says where the words
stand (known: a row of the wiki points there), what was searched and what could not be read. In each source the
search must also find words that a row is known to stand on; if it does not, nothing it says counts.
Exit 0: found, or proved to stand nowhere. 1: the search itself is wrong. 3: not found, and not all was read.
4: the origin of a source did not answer. Writes nothing.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("search_originals", packages=True)  # before an import that such a Python cannot do

from gungye_wiki.adapters.originals_read import RegisteredOriginals  # noqa: E402
from gungye_wiki.application.negative_proof_uc import (  # noqa: E402
    BROKEN, FOUND, NONE, SourceSearched, Stands, cited_places, controls_of, proof_of, search_source, verdict,
)
from gungye_wiki.application.sources import own_sources, resolve_source  # noqa: E402
from gungye_wiki.domain.model import DriftStatus  # noqa: E402
from gungye_wiki.domain.told import one_line, told  # noqa: E402
from scripts._wiring import (  # noqa: E402
    KBContext, add_kb_option, closes_snapshots, load_kb_context, make_evidence_adapters, make_vcs_by_kind,
)

_SHOWN = 50  # places and files written out of each list
_EXIT = {FOUND: 0, NONE: 0, BROKEN: 1}
_NOT_PROVED, _UNREACHED = 3, 4


def _stands(ctx: KBContext, src: Any, adapters: Mapping[str, Any]) -> Stands:
    def stands(item: Mapping[str, Any]) -> tuple[int, int] | None:
        kind = ctx.pack.evidence_kinds.get(str(item["kind"]))
        if kind is None or (adapter := adapters.get(kind.adapter)) is None:
            return None
        locator, anchor = proof_of(item)
        drift = adapter.is_current(src, locator, anchor)
        if drift.status not in (DriftStatus.SAME, DriftStatus.MOVED):
            return None
        at = (drift.new_locator or locator).data
        return int(at.get("line") or 0), int(at.get("line_end") or at.get("line") or 0)

    return stands


def search_all(ctx: KBContext, term: str) -> list[SourceSearched]:
    with ctx.codec.look(str(ctx.dump_dir), "source", "evidence") as unit:
        raw = own_sources(unit.find("source"))
        cited: dict[str, list[dict[str, Any]]] = {str(s["name"]): [] for s in raw}
        for item in unit.find("evidence", source=list(cited)):  # one look through the index of the sources
            cited[str(item["source"])].append(item)
    kb_dir, adapters = str(ctx.kb_dir), make_evidence_adapters(ctx.kb_dir)
    sources = {str(s["name"]): resolve_source(s, kb_dir, ctx.fs) for s in raw}
    originals = RegisteredOriginals(sources, make_vcs_by_kind(ctx.kb_dir))
    done = []
    for name in sorted(sources):
        if name in ctx.unreached:
            done.append(SourceSearched(name, problem=f"its origin did not answer: {ctx.unreached[name]}"))
            continue
        try:
            listing = originals.listed(name)
            controls = controls_of(name, listing.commit, cited[name], _stands(ctx, sources[name], adapters), originals)
            done.append(search_source(originals, name, listing, term, controls, cited_places(cited[name])))
        except (OSError, ValueError, RuntimeError) as error:
            done.append(SourceSearched(name, problem=str(error)))
    return done


def _cut(lines: Sequence[str]) -> list[str]:
    more = len(lines) - _SHOWN
    return [*lines[:_SHOWN], *([f"  … {more} more, not written out; --json gives all"] if more > 0 else [])]


def _headline(term: str, said: str, sources: Sequence[SourceSearched]) -> str:
    read, places = sum(s.read for s in sources), sum(len(s.found) + len(s.new) for s in sources)
    if said == BROKEN:
        return (f"FAIL: the search did not find what a row is known to stand on. The way of searching is wrong, so it says "
                f"nothing about {term!r}; this is not 'there is none'.")
    if said == FOUND:
        return f"{term!r} stands in {places} place(s) of the registered originals."
    if said == NONE:
        return f"{term!r} stands nowhere in the {len(sources)} registered source(s): {read} file(s) read, the control of each found."
    return f"{term!r} was not found in what was read ({read} file(s)). That is not 'there is none': see what was not read or not proved."


def _of_source(source: SourceSearched) -> list[str]:
    if source.problem:
        return [f"  {source.name}: NOT READ: {source.problem}"]
    line = f"  {source.name} @ {source.commit[:12] or 'folder'}: {source.read} of {source.listed} file(s) read"
    if source.not_text:
        line += f", {source.not_text} hold no text"
    if source.missed:
        line += f"; CONTROL MISSED: {source.missed.path}, which {source.missed.row} points at"
    elif source.control:
        line += f"; control found: {source.control.path}, which {source.control.row} points at"
    else:
        line += "; no control: no row stands on a file of it, so a 'none' of it is not proved"
    return [line]


def as_text(term: str, sources: Sequence[SourceSearched]) -> str:
    said = verdict(sources)
    lines = [_headline(term, said, sources)]
    if said != BROKEN:
        for title, places in (("known already, a row points there", "found"), ("not known yet", "new")):
            found = [f"  {s.name}:{path}:{number}" if number else f"  {s.name}:{path} (on no line: header, note or comment)"
                     for s in sources for path, number in getattr(s, places)]
            lines += [f"{title} ({len(found)}):", *_cut(found)] if found else []
    lines += ["searched:", *(line for s in sources for line in _of_source(s))]
    unread = [f"  {s.name}:{path}: {why}" for s in sources for path, why in s.unread]
    lines += [f"not read, and may hold it ({len(unread)}):", *_cut(unread)] if unread else []
    return "\n".join(told(one_line(line)) for line in lines)


@closes_snapshots("search_originals")
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n")[0])
    parser.add_argument("words", help="the name or value, as it is written in the originals; any letters")
    add_kb_option(parser, reads=True)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if len(args.words.strip()) < 2 or "\n" in args.words:
        parser.error("give one name or value of at least two characters, on one line")
    try:
        unreached: dict[str, str] = {}
        ctx = load_kb_context(args.kb, unreached=unreached)
        sources = search_all(ctx, args.words.strip())
    except (OSError, ValueError, KeyError) as error:
        print(one_line(f"FAIL search_originals {error}"), file=sys.stderr)
        return 1
    said = verdict(sources)
    if args.json:
        print(json.dumps({"words": args.words, "verdict": said, "sources": [asdict(s) for s in sources]}, ensure_ascii=False))
    else:
        print(as_text(args.words.strip(), sources))
    if said == BROKEN:
        return _EXIT[BROKEN]
    return _UNREACHED if ctx.unreached else _EXIT.get(said, _NOT_PROVED)


if __name__ == "__main__":
    sys.exit(main())
