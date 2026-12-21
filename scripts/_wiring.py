"""Composition root wiring adapters from `kb.toml`."""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from kagkit.adapters.clock import SystemClock
from kagkit.adapters.codec.sqldump import SqlDumpCodec
from kagkit.adapters.evidence.code_adapter import CodeEvidenceAdapter
from kagkit.adapters.evidence.doc_adapter import DocEvidenceAdapter
from kagkit.adapters.fs import LocalFS
from kagkit.adapters.pack_toml import TomlPackLoader
from kagkit.adapters.store.sqlite_store import SqliteStore
from kagkit.adapters.vcs.git_vcs import GitVersionControl
from kagkit.adapters.vcs.none_vcs import NoneVersionControl
from kagkit.domain.model import KBConfig
from kagkit.domain.pack_schema import Pack

REPO_ROOT = Path(__file__).resolve().parents[1]


@dataclass
class KBContext:
    kb_dir: Path
    dump_dir: Path
    cfg: KBConfig
    pack_path: Path
    pack: Pack
    fs: LocalFS
    clock: SystemClock
    codec: Any
    store: Any


def make_codec(name: str) -> Any:
    if name == "sqldump":
        return SqlDumpCodec()
    raise ValueError(f"unknown codec adapter: {name!r} (supported: 'sqldump')")


def make_store(name: str, kb_dir: Path) -> Any:
    if name == "sqlite":
        return SqliteStore(str(kb_dir / "kb.db"))
    raise ValueError(f"unknown store adapter: {name!r} (supported: 'sqlite')")


def make_cache(name: str, cap_bytes: int | None = None) -> Any:
    if name == "null":
        from kagkit.adapters.cache.null_cache import NullCache

        return NullCache()
    if name == "sqlite-cache":
        from kagkit.adapters.cache.sqlite_cache import SqliteSourceCache
        from kagkit.domain.cache_policy import DEFAULT_CACHE_CAP_BYTES

        return SqliteSourceCache(
            cap_bytes=cap_bytes if cap_bytes is not None else DEFAULT_CACHE_CAP_BYTES
        )
    raise ValueError(f"unknown cache adapter: {name!r}")


def make_vcs_by_kind() -> dict[str, Any]:
    git_vcs = GitVersionControl()
    none_vcs = NoneVersionControl()
    return {
        "code": git_vcs,
        "doc": none_vcs,
        "law": none_vcs,
        "paper": none_vcs,
        "web": none_vcs,
        "design": none_vcs,
        "none": none_vcs,
    }


def make_evidence_adapters(kb_dir: Path | None = None) -> dict[str, Any]:
    git_vcs = GitVersionControl()
    adapters: dict[str, Any] = {
        "code": CodeEvidenceAdapter(git_vcs),
        "doc": DocEvidenceAdapter(),
    }
    try:
        from kagkit.adapters.evidence.law_adapter import LawEvidenceAdapter

        adapters["law"] = LawEvidenceAdapter()
    except ImportError:
        pass
    try:
        from kagkit.adapters.evidence.paper_adapter import PaperEvidenceAdapter

        adapters["paper"] = PaperEvidenceAdapter()
    except ImportError:
        pass
    try:
        from kagkit.adapters.evidence.web_adapter import WebEvidenceAdapter

        snap_dir = str(kb_dir / "snapshots") if kb_dir else None
        adapters["web"] = WebEvidenceAdapter(snap_dir)
    except ImportError:
        pass
    try:
        from kagkit.adapters.evidence.design_adapter import DesignEvidenceAdapter

        adapters["design"] = DesignEvidenceAdapter()
    except ImportError:
        pass
    return adapters


def make_projections() -> list[Any]:
    from kagkit.adapters.projection.agy_proj import AgyProjection
    from kagkit.adapters.projection.claude_proj import ClaudeProjection
    from kagkit.adapters.projection.codex_proj import CodexProjection
    from kagkit.adapters.projection.gemini_proj import GeminiProjection
    from kagkit.adapters.projection.plugin_proj import PluginProjection

    return [
        ClaudeProjection(),
        CodexProjection(),
        AgyProjection(),
        GeminiProjection(),
        PluginProjection(),
    ]


def make_asset_cache() -> Any:
    from kagkit.adapters.cache.image_cache import DesignImageCache

    return DesignImageCache()


def make_connector(kind: str) -> Any:
    cache = make_asset_cache()
    if kind == "figma":
        from kagkit.adapters.connectors.figma import FigmaConnector

        return FigmaConnector(image_cache=cache)
    if kind == "confluence":
        from kagkit.adapters.connectors.confluence import ConfluenceConnector

        return ConfluenceConnector(image_cache=cache)
    if kind == "jira":
        from kagkit.adapters.connectors.jira import JiraConnector

        return JiraConnector(image_cache=cache)
    raise ValueError(f"unsupported connector: {kind!r}")


def resolve_pack_path(pack_ref: str) -> Path:
    p = Path(pack_ref)
    if p.is_absolute():
        return p.resolve()
    cand = (REPO_ROOT / p).resolve()
    if cand.exists():
        return cand
    return p.resolve()


def load_kb_context(kb_arg: str) -> KBContext:
    kb_dir = Path(kb_arg).resolve()
    fs = LocalFS(REPO_ROOT)
    clock = SystemClock()
    loader = TomlPackLoader()
    cfg = fs.read_kb_config(str(kb_dir))
    pack_path = resolve_pack_path(cfg.pack)
    pack = loader.load(str(pack_path))
    codec = make_codec(cfg.codec)
    store = make_store(cfg.store, kb_dir)
    return KBContext(
        kb_dir=kb_dir,
        dump_dir=kb_dir / "dumps",
        cfg=cfg,
        pack_path=pack_path,
        pack=pack,
        fs=fs,
        clock=clock,
        codec=codec,
        store=store,
    )
