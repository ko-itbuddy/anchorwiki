"""Pure cache admission rules (§8: extension allowlist, deny list, whole-blob secret scan)."""

from __future__ import annotations

from gungye_wiki.domain.redaction import find_values, is_code_path
from gungye_wiki.domain.signs import in_any_case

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
        ".lua",
        ".luau",
        ".rbxlx",
        ".rbxmx",
        ".meta",
        ".unity",
        ".prefab",
        ".asset",
        ".sql",
        ".md",
        ".txt",
    }
)

# Compared with the name of the file in any case. A line end behind an ending changes nothing.
_DENIED_STARTS = (".env", "id_rsa")
_DENIED_ENDINGS = (".yaml", ".yml", ".properties", ".ini", ".pem", ".key", ".p12", ".jks", ".keystore")
_DENIED_WORDS = ("secret", "credential")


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
    plain = in_any_case(base).rstrip("\r\n")
    if plain.startswith(_DENIED_STARTS) or plain.endswith(_DENIED_ENDINGS) or any(word in plain for word in _DENIED_WORDS):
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


def has_secret_content(text: str, path: str = "") -> bool:
    """Filter 3: scan complete file content for secrets. Never returns matched text."""
    return bool(find_values(text, code=is_code_path(path)))
