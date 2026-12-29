"""`paper` evidence adapter: doi/arXiv + page + paragraph with versioned anchor."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from os.path import isfile  # those of Path stop with an error below a closed folder
from pathlib import Path
from typing import Any

from kagkit.adapters.vcs.git_facts import once
from kagkit.adapters.vcs.inside import is_inside, source_file_name
from kagkit.adapters.vcs.source_files import content_state, files_under, read_text, sha256_text, text_sha256, with_text
from kagkit.domain.cache_policy import check_cache_path_admission
from kagkit.domain.chunking import chunk_paper_paragraphs
from kagkit.domain.model import (
    Anchor,
    CachePolicy,
    Drift,
    DriftStatus,
    Locator,
    Source,
    unsafe_relpath,
)
from kagkit.domain.not_seen import closed_name
from kagkit.domain.paper_files import is_version, title_and_version
from kagkit.domain.signs import is_number
from kagkit.domain.source_date import NO_PAPER_DATE, SourceDate, unknown


def _paragraphs(source: str, doi: str, raw: str) -> list[tuple[dict[str, Any], str]]:
    return once(
        ("paper_paragraphs", source, doi, raw),
        lambda: [(c.locator, c.text) for c in chunk_paper_paragraphs(source, doi, raw)],
    )


def _parse_version_num(ver: str) -> int:
    """12 of `v12`, 2024 of `2024-01`"""
    return int(next(iter("".join(c if is_number(c) else " " for c in ver).split()), "0"))


def _paragraph(src: Source, loc: Locator, raw: str) -> str:
    """What stands at this place of a paper; "" when it has no such place."""
    at = (int(loc.data.get("page", 1)), int(loc.data.get("paragraph", 1)))
    found = _paragraphs(src.name, str(loc.data.get("doi", "")), raw)
    return next((text for where, text in found if (int(where["page"]), int(where["paragraph"])) == at), "")


def _place(loc: Locator) -> str:
    return f"{loc.data.get('doi', '')}#p{loc.data.get('page', 1)}:{loc.data.get('paragraph', 1)}"


def _same_file(anc: Anchor, raw: str, text: str) -> bool:
    """Whether the evidence was taken from this; one without a hash cannot say otherwise."""
    expected = str(anc.data.get("sha256", ""))
    return not expected or expected in (text_sha256(raw), sha256_text(text))


@dataclass(frozen=True)
class _Paper:
    file: str  # below the folder of the source
    title: str  # the same for all versions of a paper
    version: str
    path: Path


def _paper_at(src: Source, file: str, path: Path) -> _Paper:
    return _Paper(file, *title_and_version(file, str(src.settings.get("version", "v1"))), path)


class PaperEvidenceAdapter:
    kind = "paper"

    def parse(self, text: str) -> Locator:
        doi, _, rest = text.strip().partition("#p")
        page, _, rest = rest.partition(":")
        paragraph, at, version = rest.partition("@")
        if not doi or "#" in doi or not is_number(page) or not is_number(paragraph) or at and not is_version(version):
            raise ValueError(f"cannot parse paper locator: {text!r}")
        data: dict[str, Any] = {"doi": doi.strip(), "page": int(page), "paragraph": int(paragraph)}
        if version:
            data["version"] = version
        return Locator(kind=self.kind, data=data)

    def format(self, loc: Locator, anc: Anchor) -> str:
        doi = str(loc.data.get("doi", ""))
        page = int(loc.data.get("page", 1))
        para = int(loc.data.get("paragraph", 1))
        ver = str(anc.data.get("version", loc.data.get("version", "v1")))
        return f"{doi}#p{page}:{para}@{ver}"

    def _papers(self, src: Source) -> list[_Paper]:
        base = Path(src.location).resolve()
        found = []
        seen: set[str] = set()
        for p in files_under(base, "*.txt", "*.md"):
            try:
                file = p.name if isfile(base) else p.resolve(strict=True).relative_to(base.resolve(strict=True)).as_posix()
            except (OSError, RuntimeError, ValueError):
                continue
            if file not in seen:
                seen.add(file)
                found.append(_paper_at(src, file, p))
        return sorted(found, key=lambda paper: (_parse_version_num(paper.version), paper.file))

    def _named(self, src: Source, file: str) -> _Paper:
        base = Path(src.location).resolve()
        path = base if isfile(base) and base.name == file else base / file
        if unsafe_relpath(file) or not isfile(path) or not is_inside(base, path):
            raise FileNotFoundError(f"the paper {file!r} is not there")
        real = source_file_name(src.location, file)
        if not real:
            raise FileNotFoundError(f"the paper {file!r} is not there")
        return _paper_at(src, real, path)

    def _paper(self, src: Source, loc: Locator, anc: Anchor) -> _Paper:
        """The file of this evidence: the one it names, else the one that has the text it was taken from.

        ValueError when that cannot be told: no paper stands in for another.
        """
        if name := str(anc.data.get("file") or loc.data.get("file") or ""):
            return self._named(src, name)
        papers = self._papers(src)
        if not papers:
            raise FileNotFoundError(f"no paper files in {src.location}")
        version = str(anc.data.get("version") or loc.data.get("version") or "")
        if expected := str(anc.data.get("sha256", "")):
            same = with_text([paper.path for paper in papers], expected)
            fits = [paper for paper in papers if paper.path in same] or [
                paper for paper in papers if not closed_name(paper.file) and sha256_text(_paragraph(src, loc, read_text(paper.path))) == expected]
            if not fits:
                raise ValueError("no paper has the text that this evidence was taken from, and it does not name its file")
            return next((paper for paper in fits if paper.version == version), fits[0])  # all of them have the same text
        doi = str(loc.data.get("doi", ""))
        if any(paper.file == doi for paper in papers):
            return self._named(src, doi)
        fits = [paper for paper in papers if not version or paper.version == version]
        if not fits:
            raise FileNotFoundError(f"no paper of version {version} in {src.location}")
        if len({paper.title for paper in fits}) > 1:
            raise ValueError(f"{src.name} has several papers: write the name of the file in place of {doi!r}, as in {fits[0].file!r}")
        return fits[-1]

    def document_of(self, src: Source, loc: Locator, anc: Anchor) -> str:
        for candidate in (anc, anc.file_alone()):
            try:
                return self._paper(src, loc, candidate).file
            except (OSError, RuntimeError, ValueError):
                continue
        file = str(anc.data.get("file") or loc.data.get("file") or "")
        return source_file_name(src.location, file, fallback=True) if file else ""

    def read_full(self, src: Source, loc: Locator, anc: Anchor) -> tuple[str, str]:
        paper = self._paper(src, loc, anc)
        raw = read_text(paper.path)
        text = _paragraph(src, loc, raw)
        if not text:
            raise FileNotFoundError(f"paper paragraph not found: {_place(loc)} in {paper.file}")
        of_text = str(anc.data.get("paragraph_sha256", ""))
        if sha256_text(text) != of_text if of_text else not _same_file(anc, raw, text):
            raise ValueError(f"{paper.file} has another text there than the one this evidence was taken from")
        return raw, text

    def read(self, src: Source, loc: Locator, anc: Anchor) -> str:
        _, snippet = self.read_full(src, loc, anc)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        paper = self._paper(src, loc, Anchor(kind=self.kind))
        raw = read_text(paper.path)
        text = _paragraph(src, loc, raw)
        if not text:
            raise FileNotFoundError(f"paper paragraph not found: {_place(loc)} in {paper.file}")
        return Anchor(
            kind=self.kind,
            data={"version": paper.version, "file": paper.file, "sha256": text_sha256(raw), "paragraph_sha256": sha256_text(text)},
        )

    def is_current(self, src: Source, loc: Locator, anc: Anchor) -> Drift:
        try:
            paper = self._paper(src, loc, anc)
            raw = read_text(paper.path)
        except FileNotFoundError as exc:
            return Drift(status=DriftStatus.GONE, detail=str(exc))
        except ValueError as exc:
            return Drift(status=DriftStatus.UNCHECKED, detail=str(exc))
        text = _paragraph(src, loc, raw)
        if not _same_file(anc, raw, text):
            return Drift(status=DriftStatus.CHANGED, detail=f"file hash changed for {paper.file}")

        latest = [paper, *(other for other in self._papers(src) if other.title == paper.title)][-1]
        if _parse_version_num(latest.version) > _parse_version_num(paper.version):
            return Drift(
                status=DriftStatus.SUPERSEDED,
                detail=f"newer version {latest.version} available",
                new_anchor=Anchor(
                    kind=self.kind,
                    data={"version": latest.version, "file": latest.file, "sha256": text_sha256(read_text(latest.path))},
                ),
            )

        expected = str(anc.data.get("paragraph_sha256", ""))
        if text:
            if not expected or sha256_text(text) == expected:
                return Drift(status=DriftStatus.SAME, detail="unchanged")
            return Drift(status=DriftStatus.CHANGED, detail=f"paragraph {_place(loc)} changed")
        for mloc, mtext in _paragraphs(src.name, str(loc.data.get("doi", "")), raw):
            if expected and sha256_text(mtext) == expected:
                return Drift(
                    status=DriftStatus.MOVED,
                    detail=f"moved to p{mloc['page']}:{mloc['paragraph']}",
                    new_locator=Locator(kind=self.kind, data=dict(mloc)),
                    new_anchor=anc,
                )
        return Drift(status=DriftStatus.GONE, detail=f"paragraph {_place(loc)} gone")

    def source_dates(self, src: Source, cited: list[tuple[Locator, Anchor]]) -> list[SourceDate]:
        return [unknown(NO_PAPER_DATE)] * len(cited)

    def is_servable(
        self, src: Source, anc: Anchor, as_of: date | None = None
    ) -> bool:
        return True

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        papers = self._papers(src)
        if not papers:
            return CachePolicy(allowed=False, reason="paper file missing")
        name = papers[-1].path.name
        ok, reason = check_cache_path_admission(name)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:paper:{name}", reason="ok")

    def state(self, src: Source) -> str | None:
        return content_state(Path(src.location).resolve())
