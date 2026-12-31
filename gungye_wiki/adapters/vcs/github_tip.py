"""Lightweight remote branch tip lookup via the GitHub REST API with ETag caching.

Falls back cleanly (returns None) on non-GitHub hosts, missing auth/branch, rate limits,
timeouts, or any network error so callers fall back to `git ls-remote`.
"""

from __future__ import annotations

import json
import os
import subprocess
import urllib.parse
from collections.abc import Sequence
from pathlib import Path
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.domain.signs import is_commit

_TIMEOUT_SECONDS = 3.0
_CACHE_NAME = "github-tips.json"
_API_BASE = "https://api.github.com"


def parse_github_repo(remote_url: str) -> tuple[str, str] | None:
    """Extract `(owner, repo)` from a GitHub HTTPS or SSH URL without regexes."""
    raw = remote_url.strip()
    if not raw:
        return None
    path = ""
    if raw.startswith("git@github.com:"):
        path = raw.removeprefix("git@github.com:")
    elif raw.startswith("ssh://git@github.com/"):
        path = raw.removeprefix("ssh://git@github.com/")
    else:
        parsed = urllib.parse.urlsplit(raw)
        if parsed.scheme in ("http", "https") and parsed.hostname and parsed.hostname.lower() == "github.com":
            path = parsed.path.lstrip("/")
    if not path:
        return None
    parts = [p for p in path.removesuffix("/").split("/") if p]
    if len(parts) != 2:
        return None
    owner, repo = parts[0], parts[1].removesuffix(".git")
    if not owner or not repo or any(ch in owner + repo for ch in " \t\r\n?#@"):
        return None
    return owner, repo


def _load_cache(cache_file: Path) -> dict[str, dict[str, str]]:
    try:
        data = json.loads(cache_file.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(k): {"etag": str(v.get("etag", "")), "sha": str(v.get("sha", ""))}
        for k, v in data.items()
        if isinstance(v, dict)
    }


def _save_cache(cache_file: Path, data: dict[str, dict[str, str]]) -> None:
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        tmp = cache_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        os.replace(tmp, cache_file)
    except OSError:
        pass


class GitHubTipLookup:
    """Queries GitHub commit SHA per branch with `If-None-Match` ETag revalidation."""

    def __init__(self, cache_file: Path | None = None, timeout: float = _TIMEOUT_SECONDS) -> None:
        self._cache_file = cache_file or (default_cache_dir() / _CACHE_NAME)
        self._timeout = timeout
        self._token_loaded = False
        self._token: str | None = None

    def _auth_token(self) -> str | None:
        if self._token_loaded:
            return self._token
        self._token_loaded = True
        gh = on_path("gh")
        if not gh:
            return None
        try:
            cp = subprocess.run([gh, "auth", "token", "--hostname", "github.com"], capture_output=True, text=True, timeout=2, check=False)
        except (OSError, subprocess.SubprocessError):
            return None
        if cp.returncode == 0 and (tok := cp.stdout.strip()):
            self._token = tok
        return self._token

    def _fetch_one(self, owner: str, repo: str, branch: str, cached: dict[str, str] | None) -> tuple[str, str] | None:
        from urllib import request  # every command imports this module, and few ask a server
        from urllib.error import HTTPError, URLError

        encoded_branch = urllib.parse.quote(branch, safe="")
        url = f"{_API_BASE}/repos/{owner}/{repo}/commits/{encoded_branch}"
        headers = {
            "Accept": "application/vnd.github.sha",
            "User-Agent": "gungye-wiki",
        }
        if tok := self._auth_token():
            headers["Authorization"] = f"Bearer {tok}"
        if cached and cached.get("etag") and is_commit(cached.get("sha", "")):
            headers["If-None-Match"] = cached["etag"]
        req = request.Request(url, headers=headers)
        try:
            with request.urlopen(req, timeout=self._timeout) as resp:
                sha = resp.read().decode("utf-8").strip()
                etag = str(resp.headers.get("ETag") or "")
                return (sha, etag) if is_commit(sha) else None
        except HTTPError as err:
            if err.code == 304 and cached and is_commit(cached.get("sha", "")):
                return cached["sha"], cached.get("etag", "")
            return None
        except (OSError, ValueError, URLError):
            return None

    def tips(self, remote_url: str, branches: Sequence[str]) -> dict[str, str] | None:
        parsed = parse_github_repo(remote_url)
        wanted = [b for b in dict.fromkeys(branches) if b]
        if parsed is None or not wanted:
            return None
        owner, repo = parsed
        cache = _load_cache(self._cache_file)
        dirty = False
        found: dict[str, str] = {}
        for branch in wanted:
            key = f"{owner}/{repo}@{branch}"
            result = self._fetch_one(owner, repo, branch, cache.get(key))
            if result is None:
                return None
            sha, etag = result
            found[branch] = sha
            if etag and (cache.get(key) != {"etag": etag, "sha": sha}):
                cache[key] = {"etag": etag, "sha": sha}
                dirty = True
        if dirty:
            _save_cache(self._cache_file, cache)
        return found
