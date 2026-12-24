"""Invented keys for tests, in the shape of real ones.

The security audit reads every tracked file and the whole history, and stops at a text that looks like a key.
So a test takes its key from here, where it is put together from parts, and never writes one down in one piece.
Before such a test is committed: `git add` it, then run `scripts/security_audit.py`.
"""

from __future__ import annotations


def github_token(word: str = "k1te77plumharbor") -> str:
    """`word` can be searched for afterwards: the token holds it at the front."""
    return "gh" + "p_" + ((word + word.capitalize()) * 36)[:36]


def bot_token(word: str = "k1te77plumharbor") -> str:
    """The form that Telegram gives its bots."""
    return "7391846250" + ":" + "AA" + word
