"""Which address of a source's repository a KB may keep, see domain/repository.py."""

from __future__ import annotations

from typing import Any

from gungye_wiki.domain.peers import PRIVATE, Identity
from gungye_wiki.domain.publicity import NOT_PUBLIC, PUBLIC, address_of, verdict
from gungye_wiki.ports.push_check import Publicity


def place_to_keep(me: Identity, address: str, folder: str | None, before: dict[str, Any], ask: Publicity | None) -> tuple[dict[str, Any], str]:
    """(what the row keeps, why it keeps none). `address`: as `stored_address` gives it. Without `ask` no server is asked."""
    if not address:
        return {}, "it has no repository with an address that others could use"
    place: dict[str, Any] = {"address": address, "folder": folder or ""}
    if me.visibility == PRIVATE:
        return place, ""
    if ask is None:
        if before.get("address") == address and before.get("public") is True:
            return {**place, "public": True}, ""
        return {}, "this knowledge base does not state that it is private, and nobody has looked whether the repository is public"
    there = address_of(address)
    found = verdict(ask.ask(there.ask), there.guessed) if there and there.ask else ""
    if found == PUBLIC:
        return {**place, "public": True}, ""
    told = "its server does not show it without a login" if found == NOT_PUBLIC else "its server gave no clear answer whether it is public"
    return {}, f"this knowledge base does not state that it is private, and {told}"
