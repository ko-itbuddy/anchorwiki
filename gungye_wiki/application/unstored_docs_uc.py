"""Read document exclusions without changing sources or the search index."""

from collections.abc import Collection, Mapping
from functools import cache

from gungye_wiki.application.cut_files import SourceAt, StoredPieces, personal_in, rules_for
from gungye_wiki.application.sources import own_sources, resolve_source
from gungye_wiki.domain.model import Rows, unsafe_relpath
from gungye_wiki.domain.not_seen import ClosedByName, closed_name
from gungye_wiki.domain.pack_schema import Pack
from gungye_wiki.domain.personal_data import Settings, find_personal
from gungye_wiki.domain.pieces import rule_of
from gungye_wiki.domain.redaction import find_values, is_code_path
from gungye_wiki.domain.source_state import is_read
from gungye_wiki.ports.protocols import DumpCodec, VersionControl, WorkspaceFS

Entry = tuple[str, str, str]


def safe_label(path: str, settings: Settings) -> str:
    return "<path not shown>" if find_personal(path, settings.patterns) or find_values(path) else path


def unstored_docs(
    fs: WorkspaceFS, codec: DumpCodec, pack: Pack, readers: Mapping[str, VersionControl],
    kb_dir: str, dump_dir: str, settings: Settings, unseen: Collection[str],
) -> list[Entry]:
    with codec.look(dump_dir, "source") as unit:
        sources = own_sources(unit.find("source"))

    @cache
    def stored() -> StoredPieces:
        with codec.look(dump_dir, "chunk") as unit:
            return StoredPieces(Rows({"chunk": unit.find("chunk")}), settings, ())

    entries: list[Entry] = []
    for raw in sources:
        kind = pack.adapter_of(raw["kind"])
        if not is_read(raw) or kind == "code" or kind not in readers or raw["name"] in unseen:
            continue
        try:
            src = resolve_source(raw, kb_dir, fs)
            if src.location.startswith(("http://", "https://")):
                continue
            reader = readers[kind]
            files = reader.list_files(src)
        except (OSError, RuntimeError, ValueError):
            continue
        at = SourceAt(src, kind, reader, "", {})
        rules = rules_for(pack, src.kind)
        source = safe_label(src.name, settings)
        masked_seen = 0
        for path in dict.fromkeys(files):
            if unsafe_relpath(path):
                continue
            label = safe_label(path, settings)
            kinds: list[str] = []
            try:
                if part := closed_name(path, src.opens_by_name):
                    raise ClosedByName(part)
                if not (rule := rule_of(path, rules)):
                    continue
                text = at.text(path)
                if find_personal(text, settings.patterns) and (held := personal_in(stored(), at, path, rule.strategy, text)):
                    kinds.extend(dict.fromkeys(item[3] for item in held))
                if find_values(text, code=is_code_path(path)):
                    kinds.append("secret_value")
            except ClosedByName:
                kinds.append("skipped_name")
            except (OSError, RuntimeError, ValueError):
                continue
            if kinds and label == "<path not shown>":
                masked_seen += 1
                if masked_seen > 1:
                    label = f"<path not shown #{masked_seen}>"
            entries.extend((source, label, kind) for kind in kinds)
    return entries


def notice(entries: list[Entry]) -> str:
    count = len({(source, label) for source, label, _ in entries})
    return f"{count} document(s) not stored in full. See sync for details." if count else ""
