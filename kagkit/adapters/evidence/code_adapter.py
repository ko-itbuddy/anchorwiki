"""`code` evidence adapter: path:line(-line_end)@commit with drift and cache policy."""

from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from datetime import date, datetime, timezone
from typing import Any

from kagkit.adapters.call_graph.plain_code import without_comments
from kagkit.adapters.call_graph.roblox_assets import asset_excerpt, project_blob
from kagkit.adapters.call_graph.unity_map import unity_blob, unity_excerpt
from kagkit.adapters.vcs import git_facts
from kagkit.adapters.call_graph.definitions import defined_in, definitions_with_reason, has_definitions
from kagkit.adapters.lsp.definitions import ServerDefinitions
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.domain.not_seen import why_unreadable
from kagkit.domain.qualified_name import parts, without_types
from kagkit.domain.chunking import Defined
from kagkit.domain.cache_policy import (
    DEFAULT_CODE_ALLOW_EXTENSIONS,
    check_cache_path_admission,
)
from kagkit.domain.model import (
    Anchor,
    CachePolicy,
    Drift,
    DriftStatus,
    Locator,
    Source,
)
from kagkit.domain.read_from import taken_over_in, with_branch
from kagkit.domain.not_seen import only_open
from kagkit.domain.roblox_project import opaque_asset
from kagkit.domain.signs import is_hex, is_number
from kagkit.domain.unity_project import unity_language, unity_vendor
from kagkit.domain.source_date import CHANGED_SINCE, NO_GIT, NOT_CHECKED, NOT_ON_BRANCH, SHALLOW, SourceDate, since_missing, unknown

_AT_ONCE = 4


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _blob_hash(blob: str, loc: Locator) -> str:
    line = int(loc.data.get("line", 1))
    return _sha256_text(f"{blob}:{line}:{int(loc.data.get('line_end', line))}")


def _unity_anchor(path: str, loc: Locator, anc: Anchor) -> bool:
    if anc.data.get("unity_projection") is True:
        return True
    # Older projected anchors stored a hash of the blob ID and line range.
    blob = str(anc.data.get("blob_sha") or "")
    return bool(blob and unity_language(path) and anc.data.get("sha256") == _blob_hash(blob, loc))


def _slice_lines(full_text: str, line: int, line_end: int) -> str:
    lines = full_text.replace("\r\n", "\n").split("\n")
    start = max(1, line)
    end = min(len(lines), max(start, line_end))
    return "\n".join(lines[start - 1 : end])


_NO_PATH = (
    "code locator has no 'path' (a markdown chunk in a code source?); "
    "register markdown folders as a 'doc' source"
)


def _require_path(loc: Locator) -> str:
    if "path" not in loc.data:
        raise ValueError(_NO_PATH)
    return str(loc.data["path"])


Scope = tuple[str, ...]


def _defined(rel_path: str, text: str) -> tuple[Defined, ...] | None:
    return git_facts.once(("defined", rel_path, text), lambda: defined_in(rel_path, text))


def _indented_under(lines: list[str], start: int) -> Scope:
    """The lines that the block at `start` is indented under, for a file that no parser reads: `func open() {`."""
    first = next((at for at in range(start, len(lines)) if lines[at].strip()), len(lines) - 1)
    indent = len(lines[first]) - len(lines[first].lstrip())
    above: list[str] = []
    for line in reversed(lines[:first]):
        if line.strip() and (own := len(line) - len(line.lstrip())) < indent:
            above.append(line.strip())
            indent = own
    return tuple(reversed(above))


def _scope(rel_path: str, text: str, start: int) -> Scope:
    """Names of the functions and classes around the block that begins at line `start` (from 0), or that begin there."""
    lines = text.split("\n")
    if (defined := _defined(rel_path, text)) is None:
        return _indented_under(lines, start)
    first = next((at for at in range(start, len(lines)) if lines[at].strip()), start) + 1
    inside = [d for d in defined if d.line <= first <= d.line_end]
    return tuple(parts(without_types(max(inside, key=lambda d: (d.line, -d.line_end)).name))) if inside else ()


def _has_symbol(symbol: str, rel_path: str, text: str) -> bool | None:
    """None: no parser reads the file, so nobody knows."""
    defined = _defined(rel_path, text)
    return None if defined is None else any(without_types(d.name) == symbol for d in defined)


def _encloses(symbol: str, scope: tuple[str, ...]) -> bool:
    if "." not in symbol:
        return symbol in scope
    return f"{'.'.join(scope)}.".startswith(f"{symbol}.")


class CodeEvidenceAdapter:
    kind = "code"
    part_key = "path"

    def __init__(self, vcs: GitVersionControl | None = None, servers: ServerDefinitions | None = None) -> None:
        """`servers` confirm the definitions of the files that are cut; without them the parsers alone say what a file defines."""
        self.vcs = vcs or GitVersionControl()
        self._servers = servers
        self._confirmed: dict[tuple[str, str], tuple[Defined, ...] | None] = {}
        self._assets: dict[tuple[bool, str, str], str] = {}
        self._code: dict[tuple[bytes, str, bool], str] = {}

    def parse(self, text: str) -> Locator:
        path, _, rest = text.strip().partition(":")
        rest, sharp, symbol = rest.partition("#")
        rest, at, commit = rest.partition("@")
        line, dash, line_end = rest.partition("-")
        if not path or "@" in path or not is_number(line) or dash and not is_number(line_end) \
                or at and not is_hex(commit.lower(), 1, len(commit)) or sharp and not symbol:
            raise ValueError(f"cannot parse code locator: {text!r}")
        data: dict[str, object] = {"path": path, "line": int(line), "line_end": int(line_end or line)}
        if symbol:
            data["symbol"] = symbol
        if commit:
            data["commit"] = commit
        return Locator(kind=self.kind, data=data)

    def format(self, loc: Locator, anc: Anchor) -> str:
        path = loc.data.get("path", "")
        line = int(loc.data.get("line", 1))
        commit = str(anc.data.get("commit", loc.data.get("commit", "")))
        short_sha = commit[:7] if commit else "HEAD"
        return f"{path}:{line}@{short_sha}"

    def _unity_at(self, src: Source, path: str, commit: str) -> bool:
        if not unity_language(path) or unity_vendor(path):
            return False
        if src.kind == "unity":
            return True
        if src.kind != "code":
            return False
        return self.vcs.is_unity_project(src, commit)

    def _uses_unity(self, src: Source, path: str, commit: str, loc: Locator, anc: Anchor) -> bool:
        if anc.data.get("sha256"):
            return _unity_anchor(path, loc, anc) and (
                not opaque_asset(path) or anc.data.get("unity_projection") is True or src.kind == "unity"
            )
        if anc.data.get("unity_projection") is True:
            return True
        return self._unity_at(src, path, commit)

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        commit = str(anc.data.get("commit") or self.vcs.head(src))
        rel_path = _require_path(loc)
        line = int(loc.data.get("line", 1))
        line_end = int(loc.data.get("line_end", line))
        unity = self._uses_unity(src, rel_path, commit, loc, anc)
        if unity or opaque_asset(rel_path):
            only_open(rel_path)
            blob = self.vcs.blob_sha(src, commit, rel_path)
            key = unity, rel_path, blob
            if key not in self._assets:
                with self.vcs.stream_blob(src, blob) as stream:
                    projected = (unity_blob(rel_path, stream, lambda: self.vcs.map_blob_size(src, blob))
                                 if unity else project_blob(rel_path, stream))
                self._assets[key] = projected
            excerpt = unity_excerpt if unity else asset_excerpt
            return "", excerpt(self._assets[key], line, line_end)
        full = self.vcs.show(src, commit, rel_path)
        snippet = _slice_lines(full, line, line_end)
        return full, snippet

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def read_code(self, src: Source, loc: Locator, anc: Anchor, *, strings: bool = False) -> str:
        """The lines without comments, and without what their strings say unless `strings` keeps it."""
        full, _ = self.read_full(src, loc, anc)
        if not full:
            return ""
        key = hashlib.sha256(full.encode("utf-8", "surrogateescape")).digest(), str(loc.data["path"]), strings
        if key not in self._code:
            self._code[key] = without_comments(key[1], full, strings=strings)
        line = int(loc.data.get("line", 1))
        return _slice_lines(self._code[key], line, int(loc.data.get("line_end", line)))

    def defined(self, path: str, text: str) -> tuple[Defined, ...]:
        """Where the pieces of a file begin; none for a file with an error. Raises RuntimeError that says which parsers to install."""
        key = path, _sha256_text(text)
        return (self._confirmed[key] if key in self._confirmed else _defined(path, text)) or ()

    def confirm(self, source: str, files: dict[str, str]) -> list[str]:
        """Ask the language servers about all files that `defined` is asked about next. Returns what a person should know."""
        if self._servers is None:
            return []
        try:
            read = {path: _defined(path, text) for path, text in files.items()}
        except RuntimeError:
            return []  # `defined` says it for each file
        found, told = self._servers.check(source, files, read)
        self._confirmed |= {(path, _sha256_text(files[path])): defined for path, defined in found.items()}
        return told

    def definitions(
        self, src: Source, commit: str, paths: list[str], *, limit: bool = True
    ) -> dict[str, dict[tuple[str, str], tuple[int, ...]] | None]:
        """path -> (function | class, name) -> first line of each definition. None: nobody looked, `definitions_with_reason` says why.

        A file that is not in the commit holds nothing. Of a commit that cannot be read, nobody looked into any file.
        """
        return self.definition_reasons(src, commit, paths, limit=limit)[0]

    def definition_reasons(
        self, src: Source, commit: str, paths: list[str], *, limit: bool = True
    ) -> tuple[dict[str, dict[tuple[str, str], tuple[int, ...]] | None], dict[str, str]]:
        """Like `definitions`, paired with a reason for each path whose value is None."""
        read = [p for p in paths if has_definitions(p)]
        found: dict[str, dict[tuple[str, str], tuple[int, ...]] | None] = {p: {} for p in paths}
        reasons: dict[str, str] = {}
        try:
            self.vcs.prefetch(src, commit, read)
            self.vcs.blob_sha(src, commit, "")
        except (RuntimeError, OSError):
            return {**found, **dict.fromkeys(read)}, dict.fromkeys(read, "unreadable")
        for path in read:
            try:
                found[path], why = definitions_with_reason(path, self.vcs.show(src, commit, path), limit=limit)
                if why:
                    reasons[path] = why
            except FileNotFoundError:
                continue
            except (RuntimeError, OSError, ValueError):
                found[path] = None
                reasons[path] = "unreadable"
        return found, reasons

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        requested = str(loc.data.get("commit") or "").strip()
        commit = self.vcs.head(src, requested) if requested else self.vcs.head(src)
        rel_path = _require_path(loc)
        line = int(loc.data.get("line", 1))
        line_end = int(loc.data.get("line_end", line))
        only_open(rel_path)
        blob = self.vcs.blob_sha(src, commit, rel_path)
        unity = self._unity_at(src, rel_path, commit)
        try:
            sha = _blob_hash(blob, loc) if unity or opaque_asset(rel_path) else _sha256_text(
                _slice_lines(self.vcs.show(src, commit, rel_path), line, line_end))
        except UnicodeDecodeError:
            sha = _sha256_text("")  # no text: a gap cites such a file as a whole, by its content id
        data: dict[str, Any] = {"commit": commit, "blob_sha": blob, "sha256": sha}
        if unity:
            data["unity_projection"] = True
        # Of an older commit that somebody names, only the commit is known.
        branch = self.vcs.branch_read(src) if not requested or commit == self.vcs.head(src) else ""
        return Anchor(kind=self.kind, data=with_branch(data, branch))

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        if "path" not in loc.data:
            return Drift(status=DriftStatus.CHANGED, detail=_NO_PATH)
        rel_path = str(loc.data["path"])
        if opaque_asset(rel_path) or _unity_anchor(rel_path, loc, anc):
            return self._asset_drift(src, rel_path, anc)
        return self._text_drift(src, rel_path, loc, anc)

    def _text_drift(self, src: Source, rel_path: str, loc: Locator, anc: Anchor) -> Drift:
        line = int(loc.data.get("line", 1))
        line_end = int(loc.data.get("line_end", line))
        expected_sha = str(anc.data.get("sha256", ""))
        commit = str(anc.data.get("commit", ""))
        symbol = without_types(str(loc.data.get("symbol") or ""))  # the text of a file is searched for names
        try:
            tip = self.vcs.head(src)
            if not self.vcs.exists(src, tip, rel_path):
                return Drift(status=DriftStatus.GONE, detail=f"{rel_path} not found at {src.main_branch or 'HEAD'}")
            try:
                full_tip = self.vcs.show(src, tip, rel_path).replace("\r\n", "\n")
            except UnicodeDecodeError as exc:
                same = str(anc.data.get("blob_sha", "")) == self.vcs.blob_sha(src, tip, rel_path)
                return Drift(status=DriftStatus.SAME if same else DriftStatus.UNCHECKED, detail="unchanged" if same else why_unreadable(exc))
            try:
                old = self.vcs.show(src, commit, rel_path).replace("\r\n", "\n") if commit else None
            except (FileNotFoundError, UnicodeDecodeError):
                old = None
            blob = str(anc.data.get("blob_sha", ""))
            if commit and (old is not None or blob != self.vcs.blob_sha(src, tip, rel_path)):
                then, now = self.vcs.resolve(src, commit, rel_path), self.vcs.resolve(src, tip, rel_path)
                if then != now:
                    # The path from the root of the repository is the shorter one of the two.
                    gone = len(now) < len(then)
                    detail = f"{then} is gone" if gone else f"{rel_path} named {then} and now names {now}"
                    return Drift(status=DriftStatus.GONE if gone else DriftStatus.CHANGED, detail=detail)
                if self.vcs.is_misread(src, commit, rel_path, blob):
                    return Drift(status=DriftStatus.CHANGED, detail=f"recorded from another file than {now}")
            untouched = old == full_tip  # then no definition can have moved or gone
            # A history that was written anew has other commits for the same code: what stands there word for word is
            # taken over to the commit of now. `revision` keeps from where and when it was taken over first: like the commit it does not count for
            # the hash of a review, in every version that reads this KB. A key of its own would undo each review there.
            rewritten = bool(commit) and self.vcs.ancestry(src, commit, tip) is False
            untouched = untouched or rewritten and old is None and bool(blob) and blob == self.vcs.blob_sha(src, tip, rel_path)
            first = taken_over_in(anc.data) or (f"taken over from {commit} on {_today()}" if rewritten else "")

            def moved_to(idx: int, span: int, detail: str) -> Drift:
                return Drift(
                    status=DriftStatus.MOVED,
                    detail=detail,
                    new_locator=Locator(kind=self.kind, data={**loc.data, "line": idx + 1, "line_end": idx + span}),
                    new_anchor=Anchor(kind=self.kind, data=with_branch(
                        {"commit": tip, "blob_sha": self.vcs.blob_sha(src, tip, rel_path), "sha256": expected_sha}, self.vcs.branch_read(src), first)),
                )

            def stands() -> Drift:
                if rewritten:
                    return moved_to(line - 1, line_end - line + 1, f"recorded commit {commit[:7]} is not in the history of the source branch; the same lines stand in {tip[:7]}")
                return Drift(status=DriftStatus.SAME, detail="unchanged")

            if untouched and expected_sha == _sha256_text(_slice_lines(full_tip, line, line_end)):
                return stands()

            tip_lines = full_tip.split("\n")
            if old is not None and old.split("\n")[:line_end] == tip_lines[:line_end] and expected_sha == _sha256_text(_slice_lines(full_tip, line, line_end)):
                return stands()  # nothing above has changed, so no parser is needed to know the function around it
            if symbol and old is not None and not untouched and _has_symbol(symbol, rel_path, old):
                if _has_symbol(symbol, rel_path, full_tip) is False:
                    return Drift(status=DriftStatus.GONE, detail=f"symbol {symbol} gone from {rel_path}")
            old_scope = _scope(rel_path, old, line - 1) if old is not None else None

            def same_scope(idx: int) -> bool:
                if old_scope is not None:
                    return _scope(rel_path, full_tip, idx) == old_scope
                return bool(symbol) and _encloses(str(symbol), _scope(rel_path, full_tip, idx))

            def matches_at(text: str) -> bool:
                return expected_sha in (_sha256_text(text), _sha256_text(text.strip("\n")))

            if matches_at(_slice_lines(full_tip, line, line_end)) and (old_scope is None and not rewritten or same_scope(line - 1)):
                return stands()

            # Search for the identical block at other line numbers; only copies inside the
            # recorded function/class count, so the same line elsewhere is not ambiguous.
            span = max(1, line_end - line + 1)
            found = [
                idx
                for idx in range(0, max(0, len(tip_lines) - span + 1))
                if _sha256_text("\n".join(tip_lines[idx : idx + span])) == expected_sha and same_scope(idx)
            ]
            if len(found) > 1:
                return Drift(
                    status=DriftStatus.CHANGED,
                    detail=f"{len(found)} identical blocks in {rel_path}; cannot tell which one moved",
                )
            if found:
                return moved_to(found[0], span, f"moved from line {line} to {found[0] + 1}")
            if rewritten:
                return Drift(
                    status=DriftStatus.CHANGED,
                    detail=f"recorded commit {commit[:7]} is not in the history of the source branch, and its lines are not found at the same place",
                )
        except (RuntimeError, OSError, ValueError) as exc:
            return Drift(status=DriftStatus.UNCHECKED, detail=f"could not check: {exc}")

        return Drift(status=DriftStatus.CHANGED, detail=f"content differs at {rel_path}:{line}")

    def _asset_drift(self, src: Source, path: str, anc: Anchor) -> Drift:
        expected = str(anc.data.get("blob_sha") or "")
        try:
            tip = self.vcs.head(src)
            if not self.vcs.exists(src, tip, path):
                return Drift(status=DriftStatus.GONE, detail=f"{path} not found at {src.main_branch or 'HEAD'}")
            if not expected:
                return Drift(status=DriftStatus.UNCHECKED, detail="asset evidence has no recorded blob ID")
            if self.vcs.blob_sha(src, tip, path) == expected:
                return Drift(status=DriftStatus.SAME, detail="unchanged")
            return Drift(status=DriftStatus.CHANGED, detail=f"asset blob differs at {path}")
        except (RuntimeError, OSError, ValueError) as exc:
            return Drift(status=DriftStatus.UNCHECKED, detail=f"could not check: {exc}")

    def source_dates(self, src: Source, cited: list[tuple[Locator, Anchor]]) -> list[SourceDate]:
        """Asked at the tip, where the cited text stands now: it may have been changed and put back."""
        found: list[SourceDate | tuple[str, tuple[int, int]]] = []
        files: dict[str, list[str]] = {}
        try:
            tip = self.vcs.head(src)
        except RuntimeError:
            return [unknown(NO_GIT)] * len(cited)
        for loc, anc in cited:
            if path := str(loc.data.get("path") or ""):
                for commit in {tip, str(anc.data.get("commit") or tip)}:
                    files.setdefault(commit, []).append(path)
        self.vcs.prefetch_all(src, files)
        for loc, anc in cited:
            drift = self.is_current(src, loc, anc)
            if drift.status in (DriftStatus.SAME, DriftStatus.MOVED):
                path = str(loc.data.get("path", ""))
                if opaque_asset(path) or _unity_anchor(path, loc, anc):
                    found.append(unknown(NOT_CHECKED))
                    continue
                place = (drift.new_locator or loc).data
                line = int(place.get("line", 1))
                found.append((str(place["path"]), (line, max(line, int(place.get("line_end") or line)))))
            elif drift.status == DriftStatus.UNCHECKED:
                found.append(unknown(NOT_CHECKED))
            else:
                known = self.vcs.ancestry(src, str(anc.data["commit"])) if anc.data.get("commit") else True
                found.append(unknown(CHANGED_SINCE if known else NOT_ON_BRANCH if known is False else SHALLOW))
        ranges: dict[str, list[tuple[int, int]]] = {}
        for entry in found:
            if isinstance(entry, tuple):
                ranges.setdefault(entry[0], []).append(entry[1])
        # One git process per file, a few at a time. Each thread sees what the command read so far.
        with ThreadPoolExecutor(_AT_ONCE) as pool:
            jobs = {p: pool.submit(copy_context().run, self.vcs.line_dates, src, tip, p, spans) for p, spans in ranges.items()}
            dated = {path: job.result() for path, job in jobs.items()}
        return [dated[p[0]][p[1]] if isinstance(p, tuple) else p for p in found]

    def outdated_since(self, src: Source, loc: Locator, anc: Anchor) -> str:
        """The day of the commit since which the cited lines are nowhere in the file."""
        path, sha = str(loc.data.get("path") or ""), str(anc.data.get("sha256") or "")
        line = int(loc.data.get("line", 1))
        span = max(1, int(loc.data.get("line_end") or line) - line + 1)
        if path and _unity_anchor(path, loc, anc) and self._uses_unity(
            src, path, str(anc.data.get("commit") or ""), loc, anc,
        ):
            expected = str(anc.data.get("blob_sha") or "")
            return since_missing(
                self.vcs.dated_versions(src, self.vcs.head(src), path, blobs=True), lambda blob: blob == expected,
            ) if expected else ""

        def has_it(text: str) -> bool:
            lines = text.replace("\r\n", "\n").split("\n")
            blocks = ("\n".join(lines[at : at + span]) for at in range(max(1, len(lines) - span + 1)))
            return any(sha in (_sha256_text(b), _sha256_text(b.strip("\n"))) for b in blocks)

        return since_missing(self.vcs.dated_versions(src, self.vcs.head(src), path), has_it) if path and sha else ""

    def text_then(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str] | None:
        """The cited lines at the recorded commit, only when they still have the recorded hash."""
        path, commit, sha = str(loc.data.get("path") or ""), str(anc.data.get("commit") or ""), str(anc.data.get("sha256") or "")
        if not (path and commit and sha):
            return None
        line = int(loc.data.get("line", 1))
        if self._uses_unity(src, path, commit, loc, anc):
            return self._unity_text_then(src, loc, anc, path, commit, sha)
        try:
            full = self.vcs.show(src, commit, path)
        except (RuntimeError, OSError, ValueError):
            return None
        then = _slice_lines(full, line, int(loc.data.get("line_end", line)))
        if _sha256_text(then) != sha:
            return None
        try:
            scope = _scope(path, full.replace("\r\n", "\n"), line - 1)
        except RuntimeError:  # without the parsers nobody knows the function around it
            return then, ""
        return then, self._last_day(src, path, then, scope)

    def _unity_text_then(
        self, src: Source, loc: Locator, anc: Anchor, path: str, commit: str, sha: str,
    ) -> tuple[str, str] | None:
        try:
            blob = self.vcs.blob_sha(src, commit, path)
            if _blob_hash(blob, loc) == sha:
                return self.read(src, loc, anc), ""
        except (RuntimeError, OSError, ValueError):
            pass
        return None

    def _last_day(self, src: Source, path: str, block: str, scope: tuple[str, ...]) -> str:
        """The day of the newest version that has these lines in the same function or class."""
        span = block.count("\n") + 1
        try:
            for at, text in self.vcs.dated_versions(src, self.vcs.head(src), path):
                text = (text or "").replace("\r\n", "\n")
                lines = text.split("\n") if text else []
                if any("\n".join(lines[idx : idx + span]) == block and _scope(path, text, idx) == scope for idx in range(len(lines) - span + 1)):
                    return at[:10]
        except (RuntimeError, OSError, ValueError):
            pass
        return ""

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        commit = str(anc.data.get("commit", ""))
        if not commit:
            return False
        return self.vcs.is_ancestor(src, commit, src.main_branch)

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        rel_path = str(loc.data.get("path", ""))
        allow_list = src.settings.get("allow_extensions")
        allow_set = (
            frozenset(e.lower() for e in allow_list)
            if allow_list
            else DEFAULT_CODE_ALLOW_EXTENSIONS
        )
        ok, reason = check_cache_path_admission(rel_path, allow_set)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:code:{rel_path}", reason="ok")

    def state(self, src: Source) -> str | None:
        """The commit and folder that are read: they fix every file and which commits came before."""
        try:
            return self.vcs.settled_head(src)
        except (RuntimeError, OSError):
            return None

    def part_states(
        self, src: Source, parts: dict[str, list[dict[str, Any]]], since: str | None
    ) -> dict[str, str]:
        """`is_current` reads the file at the latest commit and at the recorded one, and asks
        whether the recorded one came before. The recorded one never changes; one that came
        before `since` also came before every commit that `since` came before. The state holds the
        file that the path names as well: another commit may give the same path another file."""
        try:
            tip, _, folder = (self.state(src) or "").partition(":")
            if not tip:
                return {}
            if since is not None:
                was, _, was_folder = since.partition(":")
                if was_folder != folder or self.vcs.ancestry(src, was, tip) is not True:
                    return {}
            entries = self.vcs.entries(src, tip)
            names = {path: self.vcs.resolve(src, tip, path) for path in parts}
        except (RuntimeError, OSError, ValueError):
            return {}
        return {
            path: f"{names[path]} {entries[names[path]]}"
            for path, anchors in parts.items()
            if names[path] in entries
            and (
                since is not None
                or all(
                    a.get("commit") and self.vcs.ancestry(src, str(a["commit"]), tip) is True for a in anchors
                )
            )
        }
