"""Pure cache admission rules (§8: extension allowlist, deny list, whole-blob secret scan)."""

from __future__ import annotations

import re

MAX_CACHE_BYTES = 2 * 1024 * 1024  # 2 MiB
DEFAULT_CACHE_CAP_BYTES = 512 * 1024 * 1024  # 512 MiB

DEFAULT_CODE_ALLOW_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".py",
        ".js",
        ".jsx",
        ".ts",
        ".tsx",
        ".java",
        ".kt",
        ".go",
        ".rs",
        ".rb",
        ".php",
        ".swift",
        ".c",
        ".h",
        ".cpp",
        ".cs",
        ".sql",
        ".md",
        ".txt",
    }
)

_DENY_BASENAME_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\.env", re.IGNORECASE),
    re.compile(r"\.ya?ml$", re.IGNORECASE),
    re.compile(r"\.properties$", re.IGNORECASE),
    re.compile(r"\.ini$", re.IGNORECASE),
    re.compile(r"\.pem$", re.IGNORECASE),
    re.compile(r"\.key$", re.IGNORECASE),
    re.compile(r"\.p12$", re.IGNORECASE),
    re.compile(r"\.jks$", re.IGNORECASE),
    re.compile(r"\.keystore$", re.IGNORECASE),
    re.compile(r"^id_rsa", re.IGNORECASE),
    re.compile(r"secret", re.IGNORECASE),
    re.compile(r"credential", re.IGNORECASE),
)

_SECRET_BLOB_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(
        r"""(?i)\b(?:password|passwd|secret|token|api_key)\b\s*[:=]\s*['"][^'"\n]{4,}['"]"""
    ),
    re.compile(r"""(?i)\bIDENTIFIED\s+BY\s+['"][^'"\n]+['"]"""),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{30,}\b"),
    re.compile(r"\bsk-[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bfigd_[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"\bATATT[A-Za-z0-9_-]{20,}\b"),
    re.compile(r"https?://[^/\s:@]+:[^/\s@]+@"),
)


def _basename(path: str) -> str:
    norm = path.replace("\\", "/")
    return norm.rsplit("/", 1)[-1]


def _ext(path: str) -> str:
    base = _basename(path)
    if "." not in base:
        return ""
    return "." + base.rsplit(".", 1)[-1].lower()


def is_denied_cache_path(path: str) -> str | None:
    """Filter 2: deny by filename/path regardless of extension allowlist."""
    norm = path.replace("\\", "/")
    while norm.startswith("./"):
        norm = norm[2:]
    norm = norm.lstrip("/")
    base = _basename(norm)
    parts = [p.lower() for p in norm.split("/")]
    for pat in _DENY_BASENAME_PATTERNS:
        if pat.search(base):
            return f"denied filename pattern: {base}"
    if base.lower().endswith(".toml") and "packs" not in parts:
        return f"denied toml outside packs/: {norm}"
    if base.lower().endswith(".json") and any(
        d in parts[:-1] for d in ("config", "conf", "settings")
    ):
        return f"denied config json: {norm}"
    return None


def check_cache_path_admission(
    path: str,
    allow_extensions: frozenset[str] = DEFAULT_CODE_ALLOW_EXTENSIONS,
) -> tuple[bool, str]:
    """Filters 1 & 2: extension allowlist and filename denylist."""
    denied = is_denied_cache_path(path)
    if denied is not None:
        return False, denied
    ext = _ext(path)
    if allow_extensions and ext not in allow_extensions:
        return False, f"extension {ext!r} not in allowlist"
    return True, "ok"


def has_secret_content(text: str) -> bool:
    """Filter 3: scan complete file content for secrets. Never returns matched text."""
    for pat in _SECRET_BLOB_PATTERNS:
        if pat.search(text):
            return True
    return False
