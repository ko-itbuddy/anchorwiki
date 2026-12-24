"""Hexagonal port definitions (typing.Protocol)."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Callable, Collection, ContextManager as AbstractContextManager, Mapping, Protocol, Sequence

from kagkit.domain.left_out import LeftOut
from kagkit.domain.code_facts import FileFacts, SymbolFact
from kagkit.domain.design_unit import DesignUnitSpec
from kagkit.domain.disclosure import Readable
from kagkit.domain.model import (
    Anchor,
    CachePolicy,
    Drift,
    DumpState,
    KBConfig,
    Locator,
    Rows,
    Source,
)
from kagkit.domain.filters import Page, Where
from kagkit.domain.pack_schema import Pack
from kagkit.domain.peer_items import PeerReading
from kagkit.domain.record_date import RecordDate, RowTimes
from kagkit.domain.redaction import Refusal
from kagkit.domain.removal import Content, Deletions, Held
from kagkit.domain.source_date import SourceDate
from kagkit.domain.stale_note import Seen
from kagkit.domain.disclosure import RowKey
from kagkit.ports.rows import Change, Look


class Clock(Protocol):
    def now(self) -> datetime: ...


class PackLoader(Protocol):
    def load(self, path: str, *, beside: bool = False) -> Pack: ...
    def scaffold(self, name: str, dest: str) -> None: ...


class DumpCodec(Protocol):
    name: str
    tables: tuple[str, ...]
    """The tables of the format of this KB. Rows of another one cannot be written to it."""

    def locked(self, dump_dir: str) -> AbstractContextManager[None]: ...
    def look(self, dump_dir: str, *tables: str) -> AbstractContextManager[Look]:
        """One state of the rows, or of these tables alone, for the whole block (`ports.rows`)."""
        ...

    def change(self, dump_dir: str) -> AbstractContextManager[Change]:
        """One unit of work, alone with the knowledge base; nothing is written without `keep`."""
        ...

    def read(self, dump_dir: str) -> Rows: ...
    def load(self, dump_dir: str, known: Callable[[str], Any] | None = None) -> DumpState:
        """Rows, fingerprint and format errors from a single read of the files. `known` may give the rows of a fingerprint."""
        ...

    def read_table(self, dump_dir: str, table: str) -> list[dict[str, Any]]:
        """The rows of one table, without reading the others."""
        ...

    def write(
        self, dump_dir: str, rows: Rows, by_hand: Collection[tuple[str, tuple[Any, ...]]] = (),
        moved: Mapping[str, Collection[str]] | None = None,
        restored: Mapping[str, tuple[str | None, str | None]] | None = None,
        deletions: Deletions | None = None, seen: Seen = Seen(), whole: bool = False,
    ) -> tuple[Refusal, ...]:
        """Also sets the times of the rows, which nobody can hand in. `by_hand` are rows that a person or a
        model wrote, whatever origin they give; `moved`: the key of a row -> the keys it had before;
        `restored`: the key of a row that comes back -> when it was created and last changed;
        `seen`: which cited texts were compared with their originals just now.
        `deletions` comes from `removal_uc` alone; without it the stored ones stay."""
        ...

    def record_dates(self, dump_dir: str, keys: Collection[str], now: datetime) -> dict[str, RecordDate]:
        """Row key -> since when the row exists and says what it says."""
        ...

    def notes(self, dump_dir: str) -> dict[str, str]:
        """Cited text (`stale_note.subject_of`) -> when its change was first noticed."""
        ...

    def begin_times(self, dump_dir: str, known: Mapping[str, tuple[str | None, str | None]] | None) -> None:
        """Gives a KB without times those that its history tells."""
        ...

    def settled(self, state: DumpState, more: Mapping[str, Content] | None = None) -> Deletions:
        """The deletions of `state` with what a merge, or a move of ids (`more`), has brought beside them."""
        ...

    def screen(self, rows: Rows, stored: Rows, by_hand: Collection[tuple[str, tuple[Any, ...]]] = ()) -> tuple[Rows, tuple[Refusal, ...]]:
        """What `write` would keep of `rows`, and what it would refuse."""
        ...

    def check_format(self, dump_dir: str) -> list[str]: ...
    def parse_table(self, table: str, text: str) -> list[dict[str, Any]]: ...
    def fingerprint(self, dump_dir: str) -> str: ...


class PeerGuard(Protocol):
    """What this KB may say about other KBs, on this machine."""

    def itself(self) -> dict[str, str]:
        """Name, id and visibility as this KB states them; empty for an older KB without an id."""
        ...

    def state(self) -> str:
        """Changes with everything the answers below depend on, besides the rows."""
        ...

    def compared(self, rows: Rows) -> Readable:
        """What of `rows` may be shown, and how much was left out or could not be compared."""
        ...

    def readable(self, rows: Rows) -> Rows:
        """`rows` without those that name a KB which this one may not name."""
        ...

    def check(self, rows: Rows, held: Collection[Held] = (), purged: Collection[str] = ()) -> tuple[list[str], str, bool]:
        """What breaks the rules in all rows, in deletions (`held`), in the keys that a purge left and in the history, what was looked at, and whether a part was not."""
        ...


class PeerKB(Protocol):
    """Other KBs, to be read only: nothing there is changed by it."""

    def read(self, kb_id: str) -> PeerReading:
        """The KB with this id, wherever it lies on this machine. What cannot be read is a `problem`, never an error."""
        ...


# (stored rows, rows of a write, keys of the new and changed ones among them) -> the rows with those that follow from them.
# Called once in every write, before anything is checked or stored. The same rows a second time add nothing.
Attach = Callable[[Rows, Rows, frozenset[RowKey]], Rows]

# Every rule that rows break under a pack, in sentences.
RowChecker = Callable[[Rows, Pack], list[str]]


class RowsFirst(Protocol):
    """Takes the rows of a write into the database, checks them there and calls `write` for the files, all or nothing."""

    def __call__(
        self, stored: Rows, rows: Rows, uids: Mapping[Any, int], dates: RowTimes | None, state: str, write: Callable[[], None],
    ) -> None: ...

    def look(self, stored: Rows, rows: Rows) -> None:
        """RowsRefused with every fault that the new and changed rows have by themselves. Begins nothing."""
        ...


class AsksInSql(Protocol):
    """A store that also answers a SELECT of the caller, read-only; `ValueError` says why it did not."""

    def select_ids(self, sql: str, limit: int, seconds: float = ...) -> list[str]: ...


class OpenOnce(Protocol):
    """A search makes all its reads inside `reading`."""

    def reading(self) -> AbstractContextManager[None]: ...


class Filters(Protocol):
    """Searches take `where` too, and apply it before their limit;
    `search_chunks` finds the passages that are linked to a matching row, or with `where.passages` those of its sources."""

    def matching(self, where: Where) -> set[str]:
        """The ids of the nodes that `where` leaves."""
        ...

    def unknown(self, where: Where) -> dict[str, int]:
        """Field of a condition -> the nodes that match all the rest and have no value for it."""
        ...

    def values(self, field: str, ids: Collection[str] | None = None) -> dict[str, Any]:
        """Row -> its value for a field that rows are filtered by; of the rows `ids`, or of every row that has one."""
        ...

    def list_nodes(self, where: Where, page: Page, start: tuple[Any, str] | None = None) -> list[str]:
        """Ids in the order of `page`, from behind `start` (its value and id): one page, and one more when there is more.

        `search_nodes` takes `page` and `start` too and then orders its hits so, instead of by rank."""
        ...


class GroupWords(Protocol):
    """Optional for a store that knows the calculated groups: what a wide search asks, each answered through an index.

    A word is what `themes.parts` makes of a text. Only rows that may be shown in this store are counted."""

    def group_counts(self) -> tuple[int, int, int]:
        """The rows that can be members of a group, the groups that have a member, the members in all."""
        ...

    def rows_with_words(self, words: Collection[str]) -> dict[str, int]:
        """Word -> the rows that hold it, in a group or not; a word that none holds is not in it."""
        ...

    def groups_with_words(self, words: Collection[str]) -> dict[str, tuple[int, dict[str, int]]]:
        """Group -> (its members, word -> those of them that hold it), for the groups that hold one of the words."""
        ...

    def members_of(self, groups: Collection[str], words: Collection[str]) -> dict[str, dict[str, tuple[int, frozenset[str]]]]:
        """Group -> member -> (how many words it holds in all, which of `words` it holds)."""
        ...


class WordHolders(Protocol):
    """How common a word is, and what a question reads by the words, names and ids in it."""

    def holders(self, words: list[str], ids: list[str], said: bool = False, whole: bool = False) -> tuple[int, dict[str, tuple[int, set[str]]]]:
        """(rows and chunks in all, word -> (how many hold it, which of the node and chunk `ids` do)).

        With `said`, a row also holds its unreviewed everyday words. With `whole`, a Korean word
        of one syllable is held only where it is a word of its own, not a part of another.
        """
        ...

    def holding(self, asked: Sequence[tuple[Sequence[Sequence[str]], Callable[[str], str]]]) -> list[dict[str, str]]:
        """For each name asked for: every row and passage that holds it -> how it is written there.

        A name comes as the ways to cut it into parts, one of which must stand side by side, and as `written`, which reads a text and says that, or "": the text of a row with its id, of a passage with its heading, or a path."""
        ...

    def known_words(self, words: Collection[str]) -> dict[str, bool]:
        """Those that name a concept (True) or only stand as a whole word in a row."""
        ...

    def concepts_in(self, question: str) -> Rows:
        """What `expand` needs for this question: the concepts it names, those joined to them, their terms and rows."""
        ...

    def by_id(self, table: str, ids: Collection[str]) -> list[dict[str, Any]]:
        """The rows of "node" or "chunk" with these ids, in the order of their ids."""
        ...

    def passages_in(self, documents: Collection[tuple[str, str]]) -> list[dict[str, Any]]:
        """All passages of these documents: (source, document)."""
        ...

    def sources_read(self) -> list[dict[str, Any]]:
        """The sources that have a passage, each as {"source": name}."""
        ...

    def links_of(self, end: str, ids: Collection[str]) -> list[tuple[str, str, bool]]:
        """(passage, row, whether it is recorded) for the links with one of `ids` at this end: "chunk_id" or "node_id".

        What is recorded comes before what the text only names, each by passage and row.
        """
        ...

    def under_names(self, names: Collection[str]) -> list[dict[str, Any]]:
        """The rows that `keys_of_row` puts under one of these names, by id."""
        ...

    def terms_of(self, concept: str) -> list[dict[str, Any]]: ...

    def sharing(self, pairs: Collection[str], least: int) -> list[tuple[str, int, int]]:
        """Known words with at least `least` of these letter pairs: (word, how many pairs it has, how many it shares)."""
        ...

    def chunks(self, ids: Collection[str]) -> list[dict[str, Any]]:
        """These passages, in the form of `search_chunks`."""
        ...

    def search_said(self, query_terms: list[str], types: list[str] | None = None, limit: int = 20, where: Where = ...) -> list[dict[str, Any]]:
        """Like `search_nodes`, in the unreviewed everyday words only."""
        ...


class KnowledgeStore(OpenOnce, Filters, WordHolders, Protocol):
    name: str

    def load_all(self, without: tuple[str, ...] = ()) -> Rows: ...
    def evidence(self, row_key: str) -> list[dict[str, Any]]:
        """The evidence of one row, so that a search reads only what it cites."""
        ...

    def evidence_of(self, row_keys: Collection[str]) -> dict[str, list[dict[str, Any]]]:
        """`evidence` for many rows: every key asked for is in the answer, one without evidence with an empty list."""
        ...

    def rebuild(
        self, rows: Rows, pack: Pack, fingerprint: str, discard: bool = False,
        times: Mapping[str, Mapping[str, str]] | None = None,
        groups: Mapping[str, Collection[str]] | None = None, refuted: Collection[str] = (),
        uids: Mapping[Any, int] | None = None, dates: RowTimes | None = None,
    ) -> str | None: ...
    def row_times(self, keys: Collection[str]) -> RowTimes: ...
    def search_nodes(
        self, query_terms: list[str], types: list[str] | None = None, limit: int = 20, where: Where = ...,
        page: Page | None = None, start: tuple[Any, str] | None = None,
    ) -> list[dict[str, Any]]: ...
    def search_chunks(self, query_terms: list[str], limit: int = 20, where: Where = ...) -> list[dict[str, Any]]: ...
    def neighbours(
        self,
        ids: list[str],
        rel: str | None = None,
        direction: str = "both",
        depth: int = 1,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]: ...
    def term_rules(self, words: Collection[str] | None = None) -> list[dict[str, str]]: ...
    def chunk_node_rules(self) -> list[dict[str, str]]: ...
    def fingerprint(self) -> str | None: ...
    def integrity_check(self) -> list[str]: ...


class EvidenceAdapter(Protocol):
    kind: str

    def parse(self, text: str) -> Locator: ...
    def format(self, loc: Locator, anc: Anchor) -> str: ...
    def read(self, src: Source, loc: Locator, anc: Anchor) -> str: ...
    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]: ...
    def anchor(self, src: Source, loc: Locator) -> Anchor: ...
    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift: ...
    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool: ...
    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy: ...
    def state(self, src: Source) -> str | None:
        """A value that differs whenever `is_current` could answer differently for any evidence
        of `src`. None when that cannot be told: then nothing checked is kept for later."""
        ...


class PartedEvidence(Protocol):
    """Optional for an adapter whose `is_current` reads one part (a file) of a source."""

    part_key: str
    """The locator field that names the part."""

    def part_states(
        self, src: Source, parts: dict[str, list[dict[str, Any]]], since: str | None
    ) -> dict[str, str]:
        """A value per part. While it stays equal, evidence with these anchors that was "same" is "same".

        `since` is the source state at the earlier check, None when the check is being made now.
        A part for which this cannot be shown is left out.
        """
        ...


class DatedEvidence(Protocol):
    """Optional for an adapter that can tell when the cited original last changed."""

    def source_dates(self, src: Source, cited: list[tuple[Locator, Anchor]]) -> list[SourceDate]:
        """One date per citation, in order. What cannot be known is `unknown`, never a guess."""
        ...

    def outdated_since(self, src: Source, loc: Locator, anc: Anchor) -> str:
        """Optional: date of the change since which the cited text is gone, "" when nobody can tell."""
        ...


class LineHistory(Protocol):
    """When lines of a file last changed, from the version history."""

    def line_dates(
        self, src: Source, sha: str, rel_path: str, ranges: list[tuple[int, int]]
    ) -> dict[tuple[int, int], SourceDate]:
        """The newest change inside each range (first and last line) of the file as it is at `sha`."""
        ...


class ViewCache(Protocol):
    """Keeps the files of the last checked view between commands, with what a question needs beside them and what a new check needs."""

    program: str

    def last(self) -> dict[str, Any] | None:
        """The `proof` kept last, whatever key it has."""
        ...

    def restore(self, key: str, fits: Callable[[dict[str, Any]], bool]) -> dict[str, Any] | None: ...
    def keep(self, key: str, meta: dict[str, Any], proof: dict[str, Any] | None = None) -> None:
        """`meta` comes back with the files of `key`; `proof` serves only the next check and is not read to answer."""
        ...


class SourceArchive(Protocol):
    """Reads over the whole history of a git source. A failed read raises, never returns empty."""

    def has_commit(self, src: Source, sha: str) -> bool: ...
    def is_shallow(self, src: Source) -> bool: ...
    def paths_ever(self, src: Source) -> list[str]: ...
    def commits_of(self, src: Source, rel_path: str) -> list[str]:
        """One commit for each distinct content the file has had."""
        ...

    def blob_at(self, src: Source, sha: str, rel_path: str) -> str | None: ...


class CodeAnalyzer(Protocol):
    name: str
    version: str  # raise it when the same files would give different facts

    def analyze(self, src: Source, sha: str, files: list[str]) -> list[FileFacts]:
        """One `FileFacts` per requested file, in order. Takes a whole source at once
        because resolving a reference may need any other file of it."""
        ...


class DefinitionReader(Protocol):
    """The definitions the map would draw, of one file at one commit."""

    def missing(self) -> str:
        """The command prefix that brings the parsers; empty when they are installed."""
        ...

    def reads(self, rel_path: str) -> bool: ...

    def definitions(self, src: Source, sha: str, rel_path: str) -> tuple[SymbolFact, ...]:
        """Empty when the file cannot be read or parsed."""
        ...


class RevisionedDocPort(Protocol):
    """Optional port for doc sources exposing a cheap per-document revision number."""

    def current_revision(self, src: Source, doc_id: str) -> str | None: ...
    def fetch_doc(self, src: Source, doc_id: str, revision: str) -> str: ...


class ClosedFolders(Protocol):
    """Optional for a `VersionControl` that reads folders as they are on this machine; one that reads commits needs it not."""

    def closed_folders(self, src: Source) -> list[str]:
        """The folders below this source that the user may not list or not enter. `list_files` has nothing of them."""
        ...


class VersionControl(Protocol):
    name: str

    def fetch(self, src: Source) -> tuple[bool, str]: ...
    def head(self, src: Source, branch: str | None = None) -> str: ...
    def is_ancestor(self, src: Source, sha: str, branch: str | None = None) -> bool: ...
    def ancestry(self, src: Source, sha: str, branch: str | None = None) -> bool | None:
        """Like `is_ancestor`, with None when that cannot be decided."""
        ...

    def show(self, src: Source, sha: str, rel_path: str) -> str: ...
    def blob_sha(self, src: Source, sha: str, rel_path: str) -> str: ...
    def branch_read(self, src: Source) -> str:
        """The branch whose newest commit `head` gives, "" when it is not known."""
        ...
    def list_files(self, src: Source, sha: str | None = None) -> list[str]: ...
    def resolve(self, src: Source, sha: str, rel_path: str) -> str:
        """The path in the repository that a recorded path names at one commit. Every read goes
        through this rule. RuntimeError when two files are possible and the commit is unknown."""
        ...
    def has_nested(self, src: Source, sha: str) -> bool:
        """Does the source hold files that can be taken for another file?"""
        ...
    def is_misread(self, src: Source, sha: str, rel_path: str, blob: str) -> bool:
        """Was `blob`, recorded for this path, the content of another file that the path can also name?"""
        ...
    def last_changes(self, src: Source, sha: str, blobs: dict[str, str]) -> dict[str, str]:
        """Path -> the commit that last changed it on the way to `sha`, where that commit holds
        exactly this content (`blobs`: path -> content id). A path that cannot be told is left out."""
        ...
    def prefetch(self, src: Source, sha: str, paths: list[str]) -> None:
        """A hint that these files of one commit are read next; never fails."""
        ...
    def prefetch_all(self, src: Source, files: dict[str, list[str]]) -> None:
        """The same for files of many commits (commit -> paths)."""
        ...


class SourceSnapshotter(Protocol):
    """Reads git sources from a throwaway checkout of their fetched remote state."""

    def prepare(self, kb_dir: str, places: Sequence[tuple[str, str | None]]) -> None:
        """Ask the remotes of all (location, branch) at once; the calls below then need no network."""
        ...

    def branches_read(self) -> dict[str, str]: ...

    def left_out(self) -> dict[str, LeftOut]:
        """Source -> what of its folder is not committed or not pushed, and so is not read."""

    def untracked(self) -> frozenset[str]:
        """Sources whose folder no git keeps: they are read, and their changes and deletions are not followed."""

    def commits_read(self) -> dict[str, tuple[str, str]]:
        """Source -> (commit it is read at, when that was committed)."""
        ...

    def check_kb_repo(self, kb_dir: str) -> str | None: ...
    def is_kb_repo(self, repo_root: str) -> bool: ...
    def snapshot(
        self, name: str, location: str, branch: str | None, *, kb_dir: str, require_path: bool
    ) -> str | None: ...
    def pinned_commit(self, repo_root: str) -> str | None: ...
    def close(self) -> None: ...


class SourceHistory(Protocol):
    def versions(self, src: Source, rel_path: str) -> list[str]:
        """Earlier committed contents of one file of a source, newest first."""
        ...


class SourceCache(Protocol):
    name: str

    def get(self, key: str, locator_path: str) -> str | None: ...
    def put(
        self,
        key: str,
        locator_path: str,
        text: str,
        meta: dict[str, Any],
        *,
        full_text: str | None = None,
    ) -> tuple[bool, str]: ...
    def prune(self, is_servable_fn: Any) -> int: ...
    def purge(self) -> int: ...
    def stats(self) -> dict[str, Any]: ...
    def mark_pruned(self, stamp_iso: str) -> None: ...
    def last_pruned(self) -> str | None: ...


class Projection(Protocol):
    agent: str

    def render(self, agent_src: dict[str, str]) -> dict[str, str]: ...
    def diff(self, rendered: dict[str, str], existing: dict[str, str]) -> list[str]: ...


class WorkspaceFS(Protocol):
    def read_text(self, path: str) -> str: ...
    def write_text(self, path: str, text: str) -> None: ...
    def exists(self, path: str) -> bool: ...
    def is_dir(self, path: str) -> bool: ...
    def can_be_read(self, path: str) -> bool: ...
    def is_empty(self, path: str) -> bool: ...
    def mkdir(self, path: str) -> None: ...
    def list_files(self, root: str, pattern: str = "*") -> list[str]: ...
    def read_kb_config(self, kb_dir: str) -> KBConfig: ...
    def write_kb_config(self, kb_dir: str, cfg: KBConfig) -> None: ...
    def read_json(self, path: str) -> Any: ...
    def write_json(self, path: str, data: Any) -> None: ...
    def replace_text(self, path: str, text: str) -> None: ...
    def change_private(self, path: str, change: Callable[[str], str]) -> None: ...
    def create_private(self, path: str, data: bytes) -> bool: ...
    def exchange_bytes(self, path: str, before: bytes, after: bytes) -> bool: ...
    def resolve_path(self, base: str, rel: str) -> str: ...

    def join_path(self, *parts: str) -> str: ...
    def load_layer_sources(self) -> dict[str, dict[str, str]]: ...
    def load_agent_src(self) -> dict[str, str]: ...
    def read_projected_files(self, paths: list[str]) -> dict[str, str]: ...
    def write_projected_file(self, rel_path: str, text: str) -> None: ...
    def list_projected_skill_files(self) -> list[str]: ...
    def read_bytes(self, path: str) -> bytes: ...
    def remove_tree(self, path: str) -> None: ...


class BinaryAssetCachePort(Protocol):
    """Outbound port for external binary asset storage (e.g., UI/wiki unit images)."""

    def store_image(
        self,
        source: str,
        unit_id: str,
        data: bytes,
        ext: str,
        *,
        version: str = "v1",
        max_px: int = 4096,
    ) -> tuple[str, str, int, int]: ...
    def copy_to(self, rel_path: str, dest_dir: str, stem: str) -> str | None: ...
    def purge(self) -> int: ...


class ConnectorPort(Protocol):
    """Port for external design/wiki/ticket connectors (Figma, Confluence, Jira)."""

    kind: str
    reader: str

    def parse_target(self, target: str) -> dict[str, Any]: ...
    def current_revision(self, target: dict[str, Any]) -> str | None: ...
    def list_units(self, target: dict[str, Any], *, max_px: int = 4096) -> list[dict[str, Any]]: ...
    def sync_unit(
        self,
        target: dict[str, Any],
        *,
        source_name: str,
        source_dir: str,
        unit_id: str = "",
        max_px: int = 4096,
    ) -> DesignUnitSpec: ...


class KeyStorePort(Protocol):
    """Port for the place where the system keeps passwords. Never a file of AnchorWiki."""

    name: str

    def read(self, account: str) -> str | None: ...
    def write(self, account: str, text: str) -> None: ...
    def delete(self, account: str) -> None: ...


class ReaderPort(Protocol):
    """Port for swappable lightweight document/image readers (Haiku, Ollama, Codex, agy, rule)."""

    name: str
    model: str

    def read_document(
        self, title: str, text: str, *, image_bytes: bytes | None = None
    ) -> dict[str, Any]: ...


class WorkspaceCollabPort(Protocol):
    """Port for cross-space multi-agent collaboration (herdr-core, herdr CLI, orca)."""

    name: str

    def is_available(self) -> bool: ...
    def list_spaces(self) -> list[dict[str, Any]]: ...
    def open_space(
        self,
        space_name: str,
        folder: str,
        *,
        agent_cli: str = "claude",
        role: str = "kb-reader",
        task: str = "",
        focus: bool = False,
    ) -> dict[str, Any]: ...
    def send_message(
        self, target: str, message: str, *, wait: bool = False
    ) -> dict[str, Any]: ...
    def read_status(self, target: str) -> dict[str, Any]: ...
