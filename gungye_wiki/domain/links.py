"""Links to items of other knowledge bases: how they lie in the rows, and what may be said of them.

A link is a stand-in node, a relation to it, and evidence that names the item with the hash of what it
said. The kinds are built in: a pack that a user made need not know them. Links are no facts of this KB,
so searches, counts and drawings work on rows without them.
"""

from __future__ import annotations

import json
import re
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from typing import Any

from gungye_wiki.domain.disclosure import PEER_EVIDENCE, PEER_ITEM, PEER_KIND, PEER_SOURCE, REFERS_TO, SAME_AS, STAND_IN, RowKey, claims, leave_out
from gungye_wiki.domain.model import DriftStatus, Rows, canonical_json
from gungye_wiki.domain.pack_schema import EvidenceKindSpec, FieldSpec, NodeTypeSpec, Pack, RelSpec
from gungye_wiki.domain.peer_items import PeerItem, PeerReading, compared, quoted
from gungye_wiki.domain.removal import take_out
from gungye_wiki.domain.row_hash import row_key_for_row
from gungye_wiki.domain.told import address, one_line, plain, span

OTHER_SYSTEMS = "other_systems"  # in the row of the other KB, see `two_systems`
RELATIONS = (REFERS_TO, SAME_AS)
ADAPTER = "kb"
_ADDRESS = re.compile(r"(https?)://(?:[^/?#]*@)?([\w.-]+(?::\d+)?)(/[^?#]*)?(?:\?[^#]*)?(?:#(.*))?", re.IGNORECASE)
# Where a repository can be fetched. A host without a dot is a short name of one computer or one network.
_HOST = r"([A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)+)"
_FETCHED = re.compile(rf"(https|ssh)://(?:[^/]*@)?{_HOST}(:\d+)?/([^?#]*)(?:[?#].*)?", re.IGNORECASE)
_FETCHED_SHORT = re.compile(rf"(?:[^/:@\s]+@)?{_HOST}:([^?#]*)(?:[?#].*)?")
_PLAIN_FRAGMENT = re.compile(r"[\w.:-]{1,100}")


def with_links(pack: Pack) -> Pack:
    """The pack with the built-in kinds. No pack has these names itself: the loader refuses it (`reserved_names`)."""
    if not (pack.node_types and pack.rels and pack.evidence_kinds):
        return pack  # its lint says what is missing
    text = ("kb", "kb_id", "item", "item_type", "url")
    external = NodeTypeSpec(PEER_ITEM, "다른 KB 의 항목", {k: FieldSpec(k, "text", k not in ("url", "kb_id")) for k in text}, writer="tool-only")
    rels = {r: RelSpec(r, label, tuple(pack.node_types), (PEER_ITEM,), writer="tool-only") for r, label in ((REFERS_TO, "가리킴"), (SAME_AS, "같은 것"))}
    kinds = {k: EvidenceKindSpec(k, ADAPTER, (PEER_ITEM,)) for k in (PEER_KIND, PEER_EVIDENCE)}
    return replace(
        pack, node_types={**pack.node_types, PEER_ITEM: external}, rels={**pack.rels, **rels}, evidence_kinds={**pack.evidence_kinds, **kinds}
    )


def stored_address(given: str) -> str:
    """The address of a repository as a link keeps it: without user, password, question and token.

    "" for all that is of no use to a teammate, a folder of this computer above all.
    """
    if long := _FETCHED.fullmatch(given):
        scheme, host, port, path = long[1].lower(), long[2], long[3] or "", long[4]
    elif short := _FETCHED_SHORT.fullmatch(given):
        scheme, host, port, path = "ssh", short[1], "", short[2]
    else:
        return ""
    path = path.strip("/").removesuffix(".git").rstrip("/")
    # An `@` here may be the rest of a login that was not written as it should be.
    if not path or not path.isprintable() or re.search(r"[\s@\\]", path) or {"", ".", ".."} & set(path.split("/")):
        return ""
    return f"{scheme}://{host.lower()}{port}/{path}"


@dataclass(frozen=True)
class Link:
    """What this KB stored. `name` and `url` are words of the other KB, as they were when the link was made."""

    node: str
    rel: str
    kb: str
    item: str
    item_type: str
    name: str
    url: str
    sha256: str
    newest: str  # the newest time in the other KB then, "" when it keeps none
    kb_id: str
    confidence: str
    origin: str = ""
    named_id: str = ""  # the id that `kb` stands for in the sources now; another one when two KBs were mixed up

    @property
    def waits(self) -> bool:
        """Found by `link.py scan`: nobody claims it, so it counts only once a review has passed it."""
        return self.origin == "extract" and self.confidence != "confirmed"

    @property
    def mixed_up(self) -> bool:
        return self.named_id not in ("", self.kb_id)

    @property
    def row_key(self) -> str:
        return f"edge:{self.node}|{self.rel}|{stand_in(self.kb, self.item)}"


def stand_in(kb: str, item: str) -> str:
    return f"{STAND_IN}{kb}/{item}"


def without_links(rows: Rows) -> Rows:
    """The rows of this KB itself."""
    named: set[RowKey] = {("source", (s["name"],)) for s in rows.table("source") if s["kind"] == PEER_KIND}
    named |= {("node", (n["id"],)) for n in rows.table("node") if n["type"] == PEER_ITEM and str(n["id"]).startswith(STAND_IN)}
    return leave_out(rows, named)


def links_of(rows: Rows, refuted: Collection[str] = ()) -> list[Link]:
    nodes = {str(n["id"]): n for n in rows.table("node") if n["type"] == PEER_ITEM}
    if not nodes:
        return []
    ids = {name: said[0] for name, said in claims(rows.table("source")).items()}
    anchors = {str(e["row_key"]): _object(e["anchor_json"]) for e in rows.table("evidence") if e["kind"] == PEER_EVIDENCE}
    found = []
    for edge in rows.table("edge"):
        there, key = nodes.get(str(edge["dst"])), row_key_for_row("edge", edge)
        if there is None or edge["rel"] not in RELATIONS or key in refuted:
            continue
        attrs, anchor = _object(there["attrs_json"]), anchors.get(key, {})
        kb = str(attrs.get("kb", ""))
        found.append(Link(
            node=str(edge["src"]), rel=str(edge["rel"]), kb=kb, item=str(attrs.get("item", "")),
            item_type=str(attrs.get("item_type", "")), name=str(there["label"]), url=str(attrs.get("url") or ""),
            sha256=str(anchor.get("sha256", "")), newest=str(anchor.get("revision", "")),
            kb_id=str(attrs.get("kb_id") or ids.get(kb, "")), confidence=str(edge["confidence"]), origin=str(edge["origin"]), named_id=ids.get(kb, ""),
        ))
    return found


def _object(text: Any) -> dict[str, Any]:
    try:
        found = json.loads(text or "{}")
    except ValueError:
        return {}
    return found if isinstance(found, dict) else {}


def link_rows(
    node: str, rel: str, reading: PeerReading, item: PeerItem, *, name: str = "", by_tool: bool = False,
) -> dict[str, list[dict[str, Any]]]:
    """The rows of one link. The stand-in only repeats what was read, the relation is what somebody claims.

    `name`: what this KB calls the other one, whatever that calls itself.
    """
    kb = name or reading.peer.name
    there = stand_in(kb, item.id)
    tool = {"origin": "extract", "confidence": "tool-checked"}
    attrs = {"kb": kb, "kb_id": reading.peer.id, "item": item.id, "item_type": quoted(item.type, 60)}
    if url := address_of(item, reading.items.values()):
        attrs["url"] = url
    edge = {"src": node, "rel": rel, "dst": there, "origin": "extract" if by_tool else "agent", "confidence": "heuristic"}
    anchor = {"sha256": item.sha256, **({"revision": reading.newest} if reading.newest else {})}
    cited = {"seq": 1, "kind": PEER_EVIDENCE, "source": PEER_SOURCE + kb, "locator_json": canonical_json({"item": item.id}), "anchor_json": canonical_json(anchor)}
    return {
        "source": [{
            "name": PEER_SOURCE + kb, "kind": PEER_KIND, "location": "", "main_branch": None,
            "settings_json": canonical_json({"id": reading.peer.id, "visibility": reading.peer.visibility}),
        }],
        "node": [{"id": there, "type": PEER_ITEM, "label": quoted(item.label) or item.id, "summary": "", "attrs_json": canonical_json(attrs), **tool}],
        "edge": [edge],
        "evidence": [{"row_key": f"node:{there}", **cited}, {"row_key": row_key_for_row("edge", edge), **cited}],
    }


def address_of(item: PeerItem, others: Iterable[PeerItem] = ()) -> str:
    """The web address of an item without who asks, what is asked and any token. "" when it has none."""
    given = _object(item.attrs_json).get("origin_url")
    if not (parts := _ADDRESS.fullmatch(given if isinstance(given, str) else "")):
        return ""
    scheme, host, path, fragment = parts.groups()
    plain = quoted(f"{scheme.lower()}://{host}{path or ''}", 500)
    # A part of a page is named only when the page alone would be another item.
    if _PLAIN_FRAGMENT.fullmatch(fragment or "") and any(o.id != item.id and address_of(o) == plain for o in others):
        return f"{plain}#{fragment}"
    return plain


ID_LIMIT = 300


def unfit(item_id: str) -> str:
    """Why an item of another KB cannot be linked. Its id goes into keys, messages and commands of this one, as it is."""
    if len(item_id) > ID_LIMIT:
        return f"its id is longer than {ID_LIMIT} characters"
    return "" if item_id.isprintable() else "its id has characters that cannot be shown"


def older_copy(link: Link, reading: PeerReading) -> bool:
    """The copy read here is of before the link. A stored time that is still to come was never true and says nothing."""
    known = link.newest and (not reading.read_at or link.newest <= reading.read_at)
    return bool(known) and reading.newest < link.newest


def state_of(link: Link, reading: PeerReading) -> tuple[str, str]:
    """(status, why), from what lies on this machine.

    A clock may be wrong, so times only ever turn `changed` and `gone` into `unchecked`.
    A copy that is not on the user's list may be old or planted, so it proves nothing.
    """
    if link.mixed_up:
        return DriftStatus.UNCHECKED.value, f"{link.kb} stands for another knowledge base here now than when this was linked"
    if not reading.peer.problem and link.kb_id != reading.peer.id:
        return DriftStatus.UNCHECKED.value, "another knowledge base has this name on your list now"
    drift = compared(reading, link.item, link.sha256)
    if not reading.peer.listed and drift.status != DriftStatus.UNCHECKED:
        found = "it says the same in" if drift.status == DriftStatus.SAME else "it differs in"
        return DriftStatus.UNCHECKED.value, f"{found} a copy on this computer that is not on your list; if that is the right one: uv run scripts/peers.py list --copies"
    if drift.status in (DriftStatus.CHANGED, DriftStatus.GONE) and older_copy(link, reading):
        return DriftStatus.UNCHECKED.value, "the copy on this machine is older than the one that was linked; bring it up to date"
    return drift.status.value, drift.detail


def without_unused(rows: Rows, held: Iterable[Mapping[str, Iterable[Mapping[str, Any]]]], were: Iterable[str]) -> tuple[Rows, list[str]]:
    """`rows` without the stand-ins among the ids `were` that nothing leads to any more, and without the source of a KB that has none left.

    `held`: the rows that deletions keep. A restore needs both ends of its relation, so what these name stays.
    """
    tables: list[Mapping[str, Iterable[Mapping[str, Any]]]] = [rows.to_dict(), *held]

    def named(table: str, *columns: str) -> set[str]:
        return {str(row[column]) for some in tables for row in some.get(table, ()) for column in columns}

    theirs = {i for i in were if i.startswith(STAND_IN)}
    used = named("edge", "src", "dst") | named("chunk_node", "node_id") | named("node_concept", "node_id")
    gone = [f"node:{i}" for i in sorted(theirs - used) if rows.get("node", (i,))]
    left = take_out(rows, gone)[0]
    tables[0] = left.to_dict()
    names = {PEER_SOURCE + i.removeprefix(STAND_IN).partition("/")[0] for i in theirs}
    names -= named("evidence", "source") | named("chunk", "source")
    kept = [s for s in left.table("source") if s["kind"] != PEER_KIND or s["name"] not in names or _object(s["settings_json"]).get(OTHER_SYSTEMS)]
    gone += [f"source:{s['name']}" for s in left.table("source") if s not in kept]
    left.set_table("source", kept)
    return left, gone


def called(kb: str, now: str) -> str:
    """The name of the other KB here, with the one it has now when that differs."""
    return f"{kb} (now {now})" if now and now != kb else kb


def named_by(words: Collection[str], links: Iterable[Link], all_of_them: bool) -> list[Link]:
    """Links whose name or item holds the words of a question: each of them, or at least half."""
    found = []
    for link in links:
        text = f"{link.name} {link.item}".lower()
        held = sum(1 for w in words if len(w) > 1 and w.lower() in text)
        if held and (held == len(words) if all_of_them else 2 * held >= len(words)):
            found.append((-held, link.row_key, link))
    return [link for _, _, link in sorted(found, key=lambda f: f[:2])]


def two_systems(rows: Rows, name: str) -> list[dict[str, str]]:
    """What a person answered of two sites that give equal keys: `{kind, here, there, reason}`, they are not one system."""
    row = next((s for s in rows.table("source") if s["name"] == PEER_SOURCE + name and s["kind"] == PEER_KIND), None)
    found = _object(row["settings_json"]).get(OTHER_SYSTEMS) if row else None
    return [x for x in found if isinstance(x, dict)] if isinstance(found, list) else []


_SHOWN = {
    "same": "연결한 뒤 그대로 (unchanged since linked)", "changed": "연결한 뒤 바뀜 (changed since)",
    "gone": "거기에 더는 없음 (not there any more)", "unchecked": "확인하지 못함 (not looked at)",
}


def in_quotes(name: str) -> str:
    """Words of another KB between our double quotes, which one of their own would end."""
    return plain(name.replace('"', "'"))


def render_links(links: Iterable[Mapping[str, Any]], left_out: int = 0) -> list[str]:
    """One list entry for each link. What stands in quotes are words of the other KB."""
    lines = []
    for link in links:
        kb, name, before = plain(link["kb"]), in_quotes(link["name"]), in_quotes(link["name_when_linked"])
        now, url, detail = called("", plain(link.get("kb_now", ""))), address(link["url"]), plain(link["detail"])
        lines.append(f"- `{span(link['node'])}` --`{span(link['rel'])}`--> **{kb}**{now} `{span(quoted(link['item']))}` \"{name}\"{' ' + url if url else ''}")
        said = _SHOWN[link["status"]] + (f": {detail}" if detail and link["status"] != "same" else "")
        if link["status"] == "same" and link.get("waits_for_review"):
            said += ". 도구가 같은 키로 찾은 연결이고 아직 검토 전입니다 (found by an equal key, not reviewed). 사실로 쓰지 마세요"
        elif link["status"] == "same":
            said += (
                f", 근거도 이 컴퓨터에서 확인됨 (its evidence holds). {kb} 의 말로만 인용하세요" if link["usable"]
                else f". 근거는 이 컴퓨터에서 확인하지 않음 (its evidence was not checked): {detail}. 사실로 쓰지 마세요"
            )
        else:
            said += ". 사실로 쓰지 마세요 (not a fact)"
        lines.append(f"  - 상태: {said}")
        if name != before:
            lines.append(f"  - 연결할 때 이름 (name when linked): \"{before}\"")
        if link["status"] == "unchecked" and link["as_of"]:
            lines.append(f"  - 이름은 {plain(link['as_of'][:10])} 까지의 상태 (as of then)")
        if link.get("says"):
            lines.append(f"  - {kb} 의 말 (their words): \"{in_quotes(link['says'])}\"")
        if link.get("claimed"):
            doubt = " (거기의 검토 기록과 맞지 않음)" if link.get("claim_doubt") else ""
            lines.append(f"  - {kb} 가 매긴 등급 (their grade): {plain(quoted(link['claimed'], 40))}{doubt}")
        if link["confidence"] != "confirmed":
            lines.append("  - 이 연결은 아직 검토 전 (the link itself is not reviewed)")
    if left_out:
        lines.append(f"- 이 밖에 {left_out}개 더 (more links)")
    return list(map(one_line, lines))
