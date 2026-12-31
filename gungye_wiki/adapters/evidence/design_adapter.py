"""`design` evidence adapter for Figma, Confluence, Jira, and local `.unit.md` bundles.

`DesignImageCache` is re-exported from `gungye_wiki.adapters.cache.image_cache` so
existing callers keep working without cross-adapter coupling in connectors.
"""

from __future__ import annotations

from datetime import date
from os.path import isfile
from pathlib import Path

from gungye_wiki.adapters.cache.image_cache import DesignImageCache
from gungye_wiki.adapters.vcs.git_facts import once
from gungye_wiki.adapters.vcs.inside import source_file_name
from gungye_wiki.adapters.vcs.source_files import content_state, files_under, read_text, sha256_text
from gungye_wiki.domain.cache_policy import check_cache_path_admission
from gungye_wiki.domain.design_unit import (
    DesignUnitSpec,
    parse_unit_markdown,
    sanitize_unit_slug,
)
from gungye_wiki.domain.model import Anchor, CachePolicy, Drift, DriftStatus, Locator, Source
from gungye_wiki.domain.not_seen import why_unreadable
from gungye_wiki.domain.signs import is_ticket_key
from gungye_wiki.domain.source_date import FILE, NOT_STORED, OR_EARLIER, PAGE, TICKET, SourceDate, moment_of, unknown

__all__ = ["DesignEvidenceAdapter", "DesignImageCache"]

_SERVICE_DATES = {"confluence": PAGE, "figma": FILE}  # Jira's version is its date


def _place(connector: str, given: str) -> dict[str, str] | None:
    """The part of a locator behind `figma:`, `confluence:` or `jira:`; None when it has another shape."""
    file_key, _, node_id = given.partition("/")
    if connector == "figma" and file_key and node_id:
        return {"file_key": file_key, "node_id": node_id}
    if connector == "confluence" and given:
        return {"page_id": given.strip()}
    if connector == "jira" and is_ticket_key(given.upper()):
        return {"ticket_key": given.upper()}
    return None


def _unit_snippet(spec: DesignUnitSpec) -> str:
    if spec.title:
        return f"# {spec.title}\n{spec.body}".strip()
    return spec.body.strip()


def _not_known(unread: dict[str, str]) -> None:
    """A unit that is not found may be in a file that cannot be read: nothing is then said about it."""
    if unread:
        raise ValueError("; ".join(f"{rel} cannot be read: {why}" for rel, why in unread.items()))


class DesignEvidenceAdapter:
    kind = "design"

    def __init__(self, service_dates: bool = False) -> None:
        """`service_dates`: the format of the KB allows `changed_at` in an anchor."""
        self.service_dates = service_dates

    def _anchor(self, spec: DesignUnitSpec) -> Anchor:
        data = {
            "unit_id": spec.unit_id,
            "version": spec.version,
            "image_sha256": spec.image_sha256,
            "sha256": sha256_text(_unit_snippet(spec)),
            "origin_url": spec.origin_url,
        }
        if self.service_dates and spec.changed_at and spec.connector in _SERVICE_DATES:
            data["changed_at"] = spec.changed_at
        return Anchor(kind=self.kind, data=data)

    def parse(self, text: str) -> Locator:
        given, sharp, unit_id = text.strip().partition("#")
        connector, _, place = given.partition(":")
        if (unit_id or not sharp) and (found := _place(connector, place)) is not None:
            unit_id = unit_id.strip()
            return Locator(kind=self.kind, data={
                "file": f"{sanitize_unit_slug(unit_id)}.unit.md" if unit_id else "", "unit_id": unit_id, "connector": connector,
                "origin_url": "", "file_key": "", "node_id": "", "page_id": "", "ticket_key": "", **found,
            })
        file = given.removeprefix("design:")
        if not (file and unit_id):  # without a file: `design:<unit>`
            if not given.startswith("design:") or not file + sharp:
                raise ValueError(f"cannot parse design locator: {text!r}")
            unit_id = f"{file}{sharp}{unit_id}".strip()
            file = f"{sanitize_unit_slug(unit_id)}.unit.md"
        return Locator(kind=self.kind, data={"file": file, "unit_id": unit_id, "file_key": "", "node_id": ""})

    def format(self, loc: Locator, gye: Anchor) -> str:
        unit_id = str(loc.data.get("unit_id") or gye.data.get("unit_id") or "unit")
        file_key = str(loc.data.get("file_key") or "")
        node_id = str(loc.data.get("node_id") or "")
        page_id = str(loc.data.get("page_id") or "")
        ticket_key = str(loc.data.get("ticket_key") or "")
        origin_url = str(loc.data.get("origin_url") or gye.data.get("origin_url") or "")
        version = str(gye.data.get("version") or "v1")
        img7 = str(gye.data.get("image_sha256") or "")[:7]
        sha7 = str(gye.data.get("sha256") or "")[:7]
        suffix = f"#{img7 or sha7}" if (img7 or sha7) else ""
        url_tag = f" [{origin_url}]" if origin_url else ""

        if file_key and node_id:
            return f"figma:{file_key}/{node_id} ({unit_id}@{version}){suffix}{url_tag}"
        if page_id:
            return f"confluence:{page_id} ({unit_id}@{version}){suffix}{url_tag}"
        if ticket_key:
            return f"jira:{ticket_key} ({unit_id}@{version}){suffix}{url_tag}"
        return f"design:{unit_id}@{version}{suffix}{url_tag}"

    def _iter_units(self, src: Source) -> tuple[list[tuple[str, DesignUnitSpec, str]], dict[str, str]]:
        """Every unit of `src`, read once per command, and why each file that cannot be read has none here."""
        return once(("design_units", src.location), lambda: self._read_units(src))

    def _read_units(self, src: Source) -> tuple[list[tuple[str, DesignUnitSpec, str]], dict[str, str]]:
        base = Path(src.location).resolve()
        out: list[tuple[str, DesignUnitSpec, str]] = []
        unread: dict[str, str] = {}
        seen: set[str] = set()
        for p in files_under(base, "*.unit.md"):
            try:
                rel = p.name if isfile(base) else p.resolve(strict=True).relative_to(base.resolve(strict=True)).as_posix()
            except (OSError, RuntimeError, ValueError):
                continue
            if rel in seen:
                continue
            seen.add(rel)
            try:
                raw = read_text(p)
            except (OSError, UnicodeDecodeError) as exc:
                unread[rel] = why_unreadable(exc)
                continue
            fallback = Path(rel).name.split(".", 1)[0]
            spec = parse_unit_markdown(raw, fallback_unit_id=fallback)
            out.append((rel, spec, raw))
        return out, unread

    def _resolve_unit(self, src: Source, loc: Locator) -> tuple[str, DesignUnitSpec, str]:
        units, unread = self._iter_units(src)
        target_file = str(loc.data.get("file") or "")
        if target_file:
            target_file = source_file_name(src.location, target_file) or target_file
        target_uid = str(loc.data.get("unit_id") or "")
        target_fk = str(loc.data.get("file_key") or "")
        target_nid = str(loc.data.get("node_id") or "")
        target_pid = str(loc.data.get("page_id") or "")
        target_tkey = str(loc.data.get("ticket_key") or "").upper()

        if target_file in unread:
            _not_known({target_file: unread[target_file]})
        if target_file and target_uid:
            for rel, spec, raw in units:
                if rel == target_file and spec.unit_id == target_uid:
                    return rel, spec, raw
        if target_file:
            for rel, spec, raw in units:
                if rel == target_file:
                    return rel, spec, raw
        if target_uid:
            for rel, spec, raw in units:
                if spec.unit_id == target_uid:
                    return rel, spec, raw
        if target_fk and target_nid:
            for rel, spec, raw in units:
                if spec.file_key == target_fk and spec.node_id == target_nid:
                    return rel, spec, raw
        if target_pid:
            for rel, spec, raw in units:
                if spec.page_id == target_pid:
                    return rel, spec, raw
        if target_tkey:
            for rel, spec, raw in units:
                if spec.ticket_key.upper() == target_tkey:
                    return rel, spec, raw
        _not_known(unread)
        raise FileNotFoundError(
            f"design unit not found: file={target_file!r} unit_id={target_uid!r} "
            f"figma={target_fk}/{target_nid} page_id={target_pid!r} ticket_key={target_tkey!r}"
        )

    def document_of(self, src: Source, loc: Locator, gye: Anchor) -> str:
        try:
            return self._resolve_unit(src, loc)[0]
        except (OSError, RuntimeError, ValueError):
            file = str(loc.data.get("file") or gye.data.get("file") or "")
            return source_file_name(src.location, file, fallback=True) if file else ""

    def read_full(self, src: Source, loc: Locator, gye: Anchor) -> tuple[str, str]:
        _, spec, raw = self._resolve_unit(src, loc)
        return raw, _unit_snippet(spec)

    def read(self, src: Source, loc: Locator, gye: Anchor) -> str:
        _, snippet = self.read_full(src, loc, gye)
        return snippet

    def anchor(self, src: Source, loc: Locator) -> Anchor:
        _, spec, _ = self._resolve_unit(src, loc)
        return self._anchor(spec)

    def _build_loc_anc(self, rel: str, spec: DesignUnitSpec) -> tuple[Locator, Anchor]:
        loc = Locator(
            kind=self.kind,
            data={
                "file": rel,
                "unit_id": spec.unit_id,
                "unit_kind": spec.unit_kind,
                "connector": spec.connector,
                "origin_url": spec.origin_url,
                "file_key": spec.file_key,
                "node_id": spec.node_id,
                "page_id": spec.page_id,
                "ticket_key": spec.ticket_key,
                "ticket_status": spec.ticket_status,
            },
        )
        return loc, self._anchor(spec)

    def is_current(self, src: Source, loc: Locator, gye: Anchor) -> Drift:
        expected_sha = str(gye.data.get("sha256") or "")
        expected_img = str(gye.data.get("image_sha256") or "")
        expected_ver = str(gye.data.get("version") or "")
        expected_file = str(loc.data.get("file") or "")
        expected_uid = str(loc.data.get("unit_id") or gye.data.get("unit_id") or "")
        expected_fk = str(loc.data.get("file_key") or "")
        expected_nid = str(loc.data.get("node_id") or "")
        expected_pid = str(loc.data.get("page_id") or "")
        expected_tkey = str(loc.data.get("ticket_key") or "").upper()

        units, unread = self._iter_units(src)
        if expected_file in unread:
            _not_known({expected_file: unread[expected_file]})
        matched: tuple[str, DesignUnitSpec, str] | None = None
        if expected_file:
            matched = next((u for u in units if u[0] == expected_file), None)
        if matched is None and expected_uid:
            matched = next((u for u in units if u[1].unit_id == expected_uid), None)
        if matched is None and expected_fk and expected_nid:
            matched = next((u for u in units if u[1].file_key == expected_fk and u[1].node_id == expected_nid), None)
        if matched is None and expected_pid:
            matched = next((u for u in units if u[1].page_id == expected_pid), None)
        if matched is None and expected_tkey:
            matched = next((u for u in units if u[1].ticket_key.upper() == expected_tkey), None)
        if matched is None:
            for rel, spec, _ in units:
                cur_sha = sha256_text(_unit_snippet(spec))
                if cur_sha == expected_sha and spec.image_sha256 == expected_img:
                    new_loc, new_anc = self._build_loc_anc(rel, spec)
                    return Drift(
                        status=DriftStatus.MOVED,
                        detail=f"moved to {rel} ({spec.unit_id})",
                        new_locator=new_loc,
                        new_anchor=new_anc,
                    )
            _not_known(unread)
            return Drift(status=DriftStatus.GONE, detail="design unit missing")

        rel, spec, _ = matched
        cur_sha = sha256_text(_unit_snippet(spec))
        expected_origin = str(loc.data.get("origin_url") or gye.data.get("origin_url") or "")
        if cur_sha == expected_sha and spec.image_sha256 == expected_img:
            if (
                (expected_file and rel != expected_file)
                or (expected_uid and spec.unit_id != expected_uid)
                or (expected_ver and spec.version != expected_ver)
                or (expected_origin and spec.origin_url != expected_origin)
            ):
                new_loc, new_anc = self._build_loc_anc(rel, spec)
                return Drift(
                    status=DriftStatus.MOVED,
                    detail=f"unit unchanged across relocation/version ({expected_ver or '?'} -> {spec.version})",
                    new_locator=new_loc,
                    new_anchor=new_anc,
                )
            return Drift(status=DriftStatus.SAME, detail="unchanged")

        if spec.image_sha256 != expected_img:
            return Drift(status=DriftStatus.CHANGED, detail="image changed")
        return Drift(status=DriftStatus.CHANGED, detail="spec text changed")

    def source_dates(self, src: Source, cited: list[tuple[Locator, Anchor]]) -> list[SourceDate]:
        """The service's date of the whole ticket, page or file: this text is from then or earlier."""
        found = []
        for loc, gye in cited:
            connector = str(loc.data.get("connector") or "")
            at = moment_of(gye.data.get("version" if connector == "jira" else "changed_at"))
            meaning = TICKET if connector == "jira" else _SERVICE_DATES.get(connector)
            found.append(SourceDate(at, OR_EARLIER, meaning=meaning) if at and meaning else unknown(NOT_STORED))
        return found

    def is_servable(
        self, src: Source, gye: Anchor, as_of: date | None = None
    ) -> bool:
        expected_sha = str(gye.data.get("sha256") or "")
        expected_img = str(gye.data.get("image_sha256") or "")
        if not expected_sha:
            return False
        units, unread = self._iter_units(src)
        servable = once(
            ("design_hashes", src.location),
            lambda: {(sha256_text(_unit_snippet(spec)), spec.image_sha256) for _, spec, _ in units},
        )
        if (expected_sha, expected_img) not in servable:
            _not_known(unread)
            return False
        return True

    def cache_policy(self, src: Source, loc: Locator) -> CachePolicy:
        fk = str(loc.data.get("file_key") or "")
        nid = str(loc.data.get("node_id") or "")
        fallback_name = (
            str(loc.data.get("unit_id") or "").strip()
            or str(loc.data.get("page_id") or "").strip()
            or str(loc.data.get("ticket_key") or "").strip()
            or (f"{fk}-{nid}" if (fk and nid) else "")
            or "unit"
        )
        file_candidate = str(loc.data.get("file") or "").strip() or f"{sanitize_unit_slug(fallback_name)}.unit.md"
        ok, reason = check_cache_path_admission(file_candidate)
        if not ok:
            return CachePolicy(allowed=False, reason=reason)
        return CachePolicy(allowed=True, key=f"{src.name}:design:{file_candidate}", reason="ok")

    def state(self, src: Source) -> str | None:
        return content_state(Path(src.location).resolve())
