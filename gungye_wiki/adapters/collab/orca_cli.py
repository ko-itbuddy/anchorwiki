"""`orca` CLI cross-space collaboration adapter."""

from __future__ import annotations

from typing import Any

from gungye_wiki.adapters.collab.command import AgentCliCollabAdapter


class OrcaCollabAdapter(AgentCliCollabAdapter):
    name = "orca"
    wait_flags = ("--wait",)

    def __init__(self, *, executable: str = "orca", **options: Any) -> None:
        super().__init__(executable=executable, **options)
