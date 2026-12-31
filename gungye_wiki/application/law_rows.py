"""Draw regulations, their articles and what amends what from the texts of a source (no writing to disk)."""

from __future__ import annotations

from dataclasses import dataclass, field

from gungye_wiki.application.drawing import SUMMARY, Cited, Drawing, first_line
from gungye_wiki.domain.chunking import RawChunk, chunk_law_articles
from gungye_wiki.domain.law_text import amended_act, file_slug
from gungye_wiki.domain.model import Locator, Source, canonical_json
from gungye_wiki.domain.now_reading import one_by_one
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.ports.protocols import EvidenceAdapter, VersionControl


@dataclass
class ActsRead:
    """The acts of all sources: one may amend an act of another source, which is read later."""

    regulations: dict[str, str] = field(default_factory=dict)  # name of the act -> id of its row
    amending: list[tuple[str, str, Cited]] = field(default_factory=list)  # id, name of the act that it amends


def draw_laws(drawing: Drawing, pack: Pack, src: Source, vcs: VersionControl, adapter: EvidenceAdapter, acts: ActsRead) -> None:
    for file in one_by_one(vcs.list_files(src), src.name):
        if not file.endswith((".md", ".txt")) or (text := drawing.text_of(vcs, src, file)) is None:
            continue
        articles = chunk_law_articles(src.name, file, text)
        if not articles or "article" in pack.node_types and not drawing.has_text(articles, src.name, file):
            continue
        drawing.files += 1
        slug, act = file_slug(file), str(articles[0].locator["act"])
        regulation = acts.regulations[act] = f"reg.{slug}"
        cited = _cited(src, adapter, articles[0])
        if "regulation" in pack.node_types:
            _draw_regulation(drawing, regulation, act, articles[0], cited)
        if amended := amended_act(text):
            acts.amending.append((regulation, amended, cited))
        if "article" in pack.node_types:
            contained = "contains" in pack.rels and "regulation" in pack.node_types
            for article in articles:
                _draw_article(drawing, slug, article, _cited(src, adapter, article), regulation if contained else None)


def draw_amendments(drawing: Drawing, pack: Pack, acts: ActsRead) -> None:
    """After all sources were read."""
    for regulation, act, cited in acts.amending:
        amended = acts.regulations.get(act)
        if amended and amended != regulation and "amends" in pack.rels:
            drawing.edge(regulation, "amends", amended, cited)


def _cited(src: Source, adapter: EvidenceAdapter, article: RawChunk) -> Cited:
    locator = Locator(kind="law", data=dict(article.locator))
    return Cited(src, locator, adapter.anchor(src, locator))


def _draw_regulation(drawing: Drawing, regulation: str, act: str, first: RawChunk, cited: Cited) -> None:
    since, version = str(first.locator.get("effective_from", "")), str(first.locator.get("version", "v1"))
    drawing.node(
        {"id": regulation, "type": "regulation", "label": act, "summary": f"{act} (effective_from {since}, {version})",
         "attrs_json": canonical_json({"effective_from": since, "owner_team": None})}, cited)


def _draw_article(drawing: Drawing, slug: str, article: RawChunk, cited: Cited, regulation: str | None) -> None:
    number, title = str(article.locator["article"]), str(article.locator.get("title", ""))
    since = str(article.locator.get("effective_from", ""))
    row_id, dated = f"art.{slug}.{number}", f" (effective_from {since})"
    drawing.node(
        {"id": row_id, "type": "article", "label": f"{number} {title}".strip(),
         "summary": first_line(article.text.splitlines()[1:], title)[:SUMMARY - len(dated)] + dated,
         "attrs_json": canonical_json({"number": number})}, cited)
    drawing.link(article.chunk_id, row_id)
    if regulation is not None:
        drawing.edge(regulation, "contains", row_id, cited)
