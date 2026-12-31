"""Classic `herdr` CLI cross-space collaboration adapter (scrubs `ORCA_*` env)."""

from __future__ import annotations

from typing import Any

from gungye_wiki.adapters.collab.command import AgentCliCollabAdapter


class HerdrCliCollabAdapter(AgentCliCollabAdapter):
    name = "herdr-cli"
    wait_flags = ("--wait", "--until", "idle", "--until", "done", "--until", "blocked")

    def __init__(self, *, executable: str = "herdr", **options: Any) -> None:
        super().__init__(executable=executable, **options)

    def _environment(self) -> dict[str, str]:
        return {k: v for k, v in super()._environment().items() if not k.startswith("ORCA_")}
