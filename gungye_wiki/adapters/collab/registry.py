"""Factory and auto-detection registry for the collaboration adapters."""

from __future__ import annotations

from typing import Any

from gungye_wiki.adapters.collab.command import AgentCliCollabAdapter
from gungye_wiki.adapters.collab.herdr_cli import HerdrCliCollabAdapter
from gungye_wiki.adapters.collab.herdr_core import HerdrCoreCollabAdapter
from gungye_wiki.adapters.collab.orca_cli import OrcaCollabAdapter


def detect_collab_runtimes() -> dict[str, bool]:
    adapters: list[HerdrCoreCollabAdapter | AgentCliCollabAdapter] = [
        HerdrCoreCollabAdapter(),
        HerdrCliCollabAdapter(),
        OrcaCollabAdapter(),
    ]
    return {a.name: a.is_available() for a in adapters}


def select_collab_adapter(runtime: str = "auto") -> Any:
    mapping = {
        "herdr-core": HerdrCoreCollabAdapter,
        "herdr-cli": HerdrCliCollabAdapter,
        "orca": OrcaCollabAdapter,
    }
    choice = runtime.lower().strip()
    if choice != "auto":
        if choice not in mapping:
            raise ValueError(f"unknown collab runtime: {runtime!r}")
        return mapping[choice]()
    for name in ("herdr-core", "herdr-cli", "orca"):
        adapter = mapping[name]()
        if adapter.is_available():
            return adapter
    raise RuntimeError(
        "no collaboration runtime found on PATH (checked: herdr-core/hc, herdr, orca)"
    )
