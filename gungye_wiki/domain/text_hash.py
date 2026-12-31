"""Hash text through the domain's optional accelerator."""

from gungye_wiki.domain import _rust_accel


def sha256_text(text: str) -> str:
    return _rust_accel.sha256_text(text)
