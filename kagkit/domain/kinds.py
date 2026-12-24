"""Names of the kinds of things that Figma, Confluence and Jira define themselves.

A macro or an app that somebody made carries a name of its own, which can tell who made it. Where nothing of a unit
may be shown, only the names in this list are.
"""

from __future__ import annotations

from collections import Counter

_OF_THE_SERVICES = frozenset(
    # Figma, the types of a layer
    "BOOLEAN_OPERATION CANVAS COMPONENT COMPONENT_SET CONNECTOR DOCUMENT ELLIPSE EMBED FRAME GROUP INSTANCE LINE LINK_UNFURL "
    "RECTANGLE REGULAR_POLYGON SECTION SHAPE_WITH_TEXT SLICE STAR STICKY TABLE TABLE_CELL TEXT TEXT_PATH VECTOR WASHI_TAPE WIDGET "
    # Jira, the nodes of a description
    "blockCard blockquote bodiedExtension bulletList caption codeBlock date decisionItem decisionList doc embedCard emoji expand "
    "extension hardBreak heading inlineCard inlineExtension layoutColumn layoutSection listItem media mediaGroup mediaInline "
    "mediaSingle mention nestedExpand orderedList panel paragraph placeholder rule status syncBlock table tableCell tableHeader "
    "tableRow taskItem taskList text "
    # Confluence, the macros that come with it
    "anchor attachments blog-posts change-history chart children code content-by-label content-report-table contentbylabel "
    "contributors contributors-summary details detailssummary excerpt excerpt-include favpages gallery iframe include index info "
    "jira jirachart livesearch multimedia noformat note pagetree pagetreesearch popular-labels profile profile-picture "
    "recently-updated related-labels roadmap space-attachments space-details spaces-list tasks-report-macro tip toc toc-zone "
    "userlister view-file viewdoc viewpdf viewppt viewxls warning widget "
    # the places the comparison names itself
    "ac:emoji-fallback datetime href link ri:content-title ri:filename".split()
) | {"macro parameter"}


class Note(str):
    """A sentence that names kinds. `without_own_names` says the same with a number for each name not in the list."""

    without_own_names: str


def known_only(kinds: Counter[str], own: str) -> str:
    known = {kind: count for kind, count in kinds.items() if kind in _OF_THE_SERVICES}
    parts = [f"{kind} {count}" for kind, count in sorted(known.items(), key=lambda one: (-one[1], one[0]))[:8]]
    if rest := kinds.total() - sum(known.values()):
        parts.append(f"{own} {rest}")
    return ", ".join(parts)


def note(before: str, kinds: Counter[str], after: str = "") -> Note:
    told = Note(f"{before}({', '.join(sorted(kinds))}){after}")
    told.without_own_names = f"{before}({known_only(kinds, '직접 만든 종류')}){after}"
    return told
