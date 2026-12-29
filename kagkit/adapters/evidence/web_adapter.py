"""`web` evidence adapter: offline committed text snapshots (never fetches during query)."""

from __future__ import annotations

from datetime import date
from os.path import isdir, isfile, lexists  # those of Path stop with an error below a closed folder
from pathlib import Path

from kagkit.adapters.system.any_link import is_link
from kagkit.adapters.system.may_open import can_list
from kagkit.adapters.vcs.git_facts import once
from kagkit.adapters.vcs.inside import is_inside
from kagkit.adapters.vcs.source_files import content_state, files_under, read_json, read_text, sha256_text, text_sha256, with_text
from kagkit.domain.cache_policy import check_cache_path_admission
from kagkit.domain.chunking import chunk_web_sections
from kagkit.domain.model import (
    unsafe_relpath,
    Anchor,
    CachePolicy,
    Drift,
    DriftStatus,
    Locator,
    Source,
)
from kagkit.domain.personal_data import find_personal
from kagkit.domain.source_date import NO_PAGE_DATE, SourceDate, unknown


def _paragraph(page: Path, fragment: str) -> str:
    """The paragraph of the page that begins with this fragment, else the first that holds it; "" for none."""
    try:
        return _paragraph_in(read_text(page), fragment)
    except (OSError, ValueError):
        return ""


def _paragraph_in(raw: str, fragment: str) -> str:
    wanted = " ".join(fragment.split())
    if not wanted:
        return ""
    texts = once(("web_paragraphs", raw), lambda: [(" ".join(c.text.split()), c.text) for c in chunk_web_sections("", "", raw)])
    first = next((text for line, text in texts if line.startswith(wanted)), "")
    return first or next((text for line, text in texts if wanted in line), "")


def _proved(anc: Anchor, raw: str, text: str) -> bool:
    """Whether this is what the evidence was taken from; one without a hash cannot say otherwise."""
    expected = str(anc.data.get("sha256", ""))
    return not expected or expected in (text_sha256(raw), sha256_text(text))


class WebEvidenceAdapter:
    reads_folder = False  # but the pages kept in the knowledge base
    kind = "web"

    def __init__(self, snapshots_dir: str | None = None) -> None:
        self.snapshots_dir = Path(snapshots_dir) if snapshots_dir else None

    def parse(self, text: str) -> Locator:
        url, _, fragment = text.strip().partition("#")
        scheme, _, page = url.partition("://")
        if scheme not in ("http", "https") or not page or not fragment:
            raise ValueError(f"cannot parse web locator: {text!r}")
        return Locator(kind=self.kind, data={"url": url.strip(), "fragment": fragment.strip()[:80]})

    def format(self, loc: Locator, anc: Anchor) -> str:
        url = str(loc.data.get("url", ""))
        frag = str(loc.data.get("fragment", ""))[:40]
        ret = str(anc.data.get("retrieved_at", ""))
        suffix = f" ({ret})" if ret else ""
        return f"{url}#{frag}{suffix}"

    def _pages(self, src: Source) -> list[Path]:
        """Every saved page that evidence of this source can come from."""
        base = Path(src.location)
        saved = files_under(self.snapshots_dir, "*.txt", "*.md") if self.snapshots_dir and self.snapshots_dir.is_dir() else ()
        return [*([base] if isfile(base) else []), *saved]

    def _named(self, src: Source, name: str) -> Path:
        if self.snapshots_dir is not None and not unsafe_relpath(name):
            page = self.snapshots_dir / name
            if page.is_file() and is_inside(self.snapshots_dir, page):
                return page
        base = Path(src.location)
        if isfile(base) and base.name == name:
            return base
        raise FileNotFoundError(f"the saved page {name!r} of {src.name} is not there")

    def _page(self, src: Source, loc: Locator, anc: Anchor) -> Path:
        """The file of this evidence: the one it names, else the one that has the text it was taken from.

        ValueError when that cannot be told: no page stands in for another.
        """
        if name := str(anc.data.get("snapshot") or loc.data.get("snapshot") or ""):
            return self._named(src, name)
        pages, fragment = self._pages(src), str(loc.data.get("fragment", ""))
        if expected := str(anc.data.get("sha256", "")):
            if not pages:
                raise FileNotFoundError(f"no web page of {src.name} is saved")
            if fits := with_text(pages, expected) or [p for p in pages if sha256_text(_paragraph(p, fragment)) == expected]:
                return fits[0]  # all of them have the same text
            raise ValueError("no saved page has the text that this evidence was taken from, and it does not name its page")
        if name := str(src.settings.get("snapshot", "")):
            return self._named(src, name)
        if not pages:
            raise FileNotFoundError(f"no web page of {src.name} is saved")
        holding = [p for p in pages if _paragraph(p, fragment)] if fragment else pages
        if len(holding) != 1:
            raise ValueError(
                f"{len(holding)} saved pages hold {fragment[:40]!r}" + ("; name one of them as \"snapshot\"" if holding else ""))
        return holding[0]

    def _resolved_snapshot(self, path: Path) -> str | None:
        if not (self.snapshots_dir and self._inside_snapshots(path)):
            return None
        try:
            return path.resolve(strict=True).relative_to(self.snapshots_dir.resolve(strict=True)).as_posix()
        except (OSError, RuntimeError, ValueError):
            return None

    def _snapshot_name(self, path: Path) -> str:
        return self._resolved_snapshot(path) or path.name

    def _inside_snapshots(self, candidate: Path) -> bool:
        try:
            return bool(self.snapshots_dir and is_inside(self.snapshots_dir, candidate))
        except (OSError, RuntimeError):
            return False

    def _metadata_url(self, path: Path, default: str) -> tuple[bool, str] | None:
        meta_path = Path(f"{path}.meta.json")
        if not (is_link(meta_path) or lexists(meta_path)):
            return False, default
        if not self._inside_snapshots(meta_path) or not isfile(meta_path):
            return None
        meta = read_json(meta_path)
        if not isinstance(meta, dict):
            return None
        if "url" not in meta:
            return True, default
        url = meta["url"]
        return (True, url.strip()) if isinstance(url, str) and url.strip() else None

    def _page_document(self, src: Source, path: Path, patterns: tuple[tuple[str, str], ...]) -> str:
        url = src.location.strip()
        if self.snapshots_dir is None:
            return f"snapshots/{path.name}" if not url or find_personal(url, patterns) else url
        snap = self._resolved_snapshot(path)
        try:
            if snap is None:
                if (not path.is_relative_to(self.snapshots_dir) and url and path == Path(url)
                        and isfile(url) and not is_link(path) and not find_personal(url, patterns)):
                    return url
                return ""
            real_path = path.resolve(strict=True)
            target = self._metadata_url(real_path, url)
            if target is None:
                return ""
            _, url = target
            if path != real_path:
                own = self._metadata_url(path, url)
                if own is None or (own[0] and own[1] != url):
                    return ""
                url = own[1]
        except (OSError, RuntimeError, ValueError):
            return ""
        return f"snapshots/{snap}" if not url or find_personal(url, patterns) else url

    def document_of(
        self, src: Source, loc: Locator, anc: Anchor, patterns: tuple[tuple[str, str], ...] = (),
    ) -> str:
        for candidate in (anc, anc.file_alone()):
            try:
                return self._page_document(src, self._page(src, loc, candidate), patterns)
            except (OSError, RuntimeError, ValueError):
                continue
        snap = str(anc.data.get("snapshot") or loc.data.get("snapshot") or "")
        if not snap or "\x00" in snap or unsafe_relpath(snap):
            return ""
        try:
            if self.snapshots_dir is not None:
                candidate_path = self.snapshots_dir / snap
                parent = candidate_path.parent
                while parent != self.snapshots_dir and self.snapshots_dir in parent.parents:
                    if is_link(parent) or (lexists(parent) and (not isdir(parent) or not can_list(parent) or not self._inside_snapshots(parent))):
                        return ""
                    parent = parent.parent
                if not self._inside_snapshots(candidate_path) or is_link(candidate_path) or lexists(candidate_path):
                    return ""
                # A failed permission check can look like a missing file to lexists.
                try:
                    candidate_path.lstat()
                except FileNotFoundError:
                    return f"snapshots/{snap}"
                return ""
        except (OSError, RuntimeError, ValueError):
            return ""
        return f"snapshots/{snap}"

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        path, fragment = self._page(src, loc, anc), str(loc.data.get("fragment", ""))
        raw = read_text(path)
        text = _paragraph_in(raw, fragment) if fragment else raw
        if not text:
            raise FileNotFoundError(f"fragment not found in {path.name}: {fragment[:40]!r}")
        if not _proved(anc, raw, text):
            raise ValueError(f"{path.name} is another text than the one this evidence was taken from")
        return raw, text

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        path = self._page(src, loc, Anchor(kind=self.kind, data={}))
        ret = str(src.settings.get("retrieved_at") or "")  # never invented: without one there is no date
        name = self._snapshot_name(path)
        return Anchor(
            kind=self.kind,
            data={**({"retrieved_at": ret} if ret else {}), "snapshot": name, "sha256": text_sha256(read_text(path))},
        )

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        try:
            path = self._page(src, loc, anc)
            raw = read_text(path)
        except FileNotFoundError as exc:
            return Drift(status=DriftStatus.GONE, detail=str(exc))
        except ValueError as exc:
            return Drift(status=DriftStatus.UNCHECKED, detail=str(exc))
        fragment = str(loc.data.get("fragment", ""))
        text = _paragraph_in(raw, fragment) if fragment else raw
        if not text:
            return Drift(status=DriftStatus.CHANGED, detail=f"fragment absent from {path.name}")
        if not _proved(anc, raw, text):
            return Drift(
                status=DriftStatus.MOVED,
                detail="snapshot updated, fragment still present",
                new_locator=loc,
                new_anchor=Anchor(kind=self.kind, data={**anc.data, "sha256": text_sha256(raw)}),
            )
        return Drift(status=DriftStatus.SAME, detail="snapshot intact")

    def source_dates(self, src: Source, cited: list[tuple[Locator, Anchor]]) -> list[SourceDate]:
        return [unknown(NO_PAGE_DATE)] * len(cited)

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        if name := str(anc.data.get("snapshot", "")):
            try:
                return self._named(src, name).is_file()
            except FileNotFoundError:
                return False
        return bool(self._pages(src))

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        snap = str(loc.data.get("snapshot") or src.settings.get("snapshot", "snapshot.txt"))
        ok, reason = check_cache_path_admission(snap)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:web:{snap}", reason="ok")

    def state(self, src: Source) -> str | None:
        places = [Path(src.location)] if isfile(src.location) else []
        return content_state(*places, *([self.snapshots_dir] if self.snapshots_dir else []))
