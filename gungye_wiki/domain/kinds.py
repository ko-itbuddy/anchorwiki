"""Names of the kinds of things that Figma, Confluence and Jira define themselves.

A macro or an app that somebody made carries a name of its own, which can tell who made it. Where nothing of a unit
may be shown, only the names in this list are.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable

_NAMES_AT_MOST = 20

OF_FIGMA = frozenset(  # the types of a layer
    "BOOLEAN_OPERATION CANVAS COMPONENT COMPONENT_SET CONNECTOR DOCUMENT ELLIPSE EMBED FRAME GROUP INSTANCE LINE LINK_UNFURL "
    "RECTANGLE REGULAR_POLYGON SECTION SHAPE_WITH_TEXT SLICE STAR STICKY TABLE TABLE_CELL TEXT TEXT_PATH TRANSFORM_GROUP VECTOR "
    "WASHI_TAPE WIDGET".split()
)
OF_JIRA = frozenset(  # the nodes of a description
    "blockCard blockTaskItem blockquote bodiedExtension bodiedSyncBlock bulletList caption codeBlock date decisionItem "
    "decisionList doc embedCard emoji expand extension hardBreak heading inlineCard inlineExtension layoutColumn layoutSection listItem media mediaGroup mediaInline "
    "mediaSingle mention nestedExpand orderedList panel paragraph placeholder rule status syncBlock table tableCell tableHeader "
    "tableRow taskItem taskList text".split()
)
OF_CONFLUENCE = frozenset(  # the macros that come with it
    "anchor attachments blog-posts calendar change-history chart children code column content-by-label "
    "content-by-user content-report-table contentbylabel contributors contributors-summary create-space-button details detailssummary excerpt excerpt-include expand "
    "favpages gallery global-reports html html-include iframe im include index info jira jirachart jiraissues listlabels livesearch loremipsum multimedia navmap network noformat note pagetree pagetreesearch panel "
    "popular-labels profile profile-picture recently-updated-dashboard recently-used-labels rss search section spaces status "
    "recently-updated related-labels roadmap space-attachments space-details spaces-list tasks-report-macro tip toc toc-zone "
    "userlister view-file viewdoc viewpdf viewppt viewxls warning widget".split()
)
_OF_THE_SERVICES = OF_FIGMA | OF_JIRA | OF_CONFLUENCE | frozenset(  # and the places the comparison names itself
    "ac:alt ac:emoji-fallback ac:title annotation datetime description href link ri:content-id ri:content-title ri:filename "
    "ri:key ri:parameter ri:posting-day ri:space-key ri:value".split()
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


def some(names: Iterable[str]) -> str:
    """Each name once; of many the first ones and how many more there are."""
    each = list(dict.fromkeys(" ".join(name.split()) for name in names))
    more = f" 외 {len(each) - _NAMES_AT_MOST}개" if len(each) > _NAMES_AT_MOST else ""
    return f"{', '.join(each[:_NAMES_AT_MOST])}{more}"


def named(before: str, names: Iterable[str]) -> Note:
    """A sentence with names that a person gave."""
    told = Note(f"{before} ({some(names)})")
    told.without_own_names = before
    return told


def note(before: str, kinds: Counter[str], after: str = "") -> Note:
    told = Note(f"{before}({', '.join(sorted(kinds))}){after}")
    told.without_own_names = f"{before}({known_only(kinds, '직접 만든 종류')}){after}"
    return told
