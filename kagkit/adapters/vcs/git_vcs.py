"""Git VersionControl adapter supporting subpaths inside a git repository."""

from __future__ import annotations

import subprocess
from pathlib import Path

from kagkit.domain.model import Source


class GitVersionControl:
    name = "git"

    def _run(self, cwd: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", *args],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )

    def _repo_and_prefix(self, src: Source) -> tuple[Path, str]:
        loc = Path(src.location).resolve()
        search_dir = loc if loc.is_dir() else loc.parent
        cp = self._run(search_dir, ["rev-parse", "--show-toplevel"])
        if cp.returncode != 0:
            raise RuntimeError(f"not a git repository: {src.location} ({cp.stderr.strip()})")
        repo_root = Path(cp.stdout.strip()).resolve()
        try:
            rel = loc.relative_to(repo_root).as_posix()
        except ValueError:
            rel = ""
        if rel == ".":
            rel = ""
        return repo_root, rel

    def _full_repo_path(self, prefix: str, rel_path: str) -> str:
        clean = rel_path.replace("\\", "/")
        while clean.startswith("./"):
            clean = clean[2:]
        clean = clean.lstrip("/")
        if not prefix:
            return clean
        if clean == prefix or clean.startswith(prefix + "/"):
            return clean
        return f"{prefix}/{clean}" if clean else prefix

    def fetch(self, src: Source) -> tuple[bool, str]:
        try:
            repo_root, _ = self._repo_and_prefix(src)
        except RuntimeError as exc:
            return False, str(exc)
        remotes = self._run(repo_root, ["remote"])
        if remotes.returncode == 0 and remotes.stdout.strip():
            # Best-effort fetch from origin if configured.
            cp = self._run(repo_root, ["fetch", "--quiet", "origin"])
            if cp.returncode != 0:
                return False, f"git fetch failed: {cp.stderr.strip()}"
        branch = src.main_branch or "HEAD"
        rev = self._run(repo_root, ["rev-parse", "--verify", f"{branch}^{{commit}}"])
        if rev.returncode != 0:
            return False, f"branch/commit {branch!r} not found in {repo_root}"
        return True, rev.stdout.strip()

    def head(self, src: Source, branch: str | None = None) -> str:
        repo_root, _ = self._repo_and_prefix(src)
        ref = branch or src.main_branch or "HEAD"
        cp = self._run(repo_root, ["rev-parse", "--verify", f"{ref}^{{commit}}"])
        if cp.returncode != 0:
            raise RuntimeError(f"cannot resolve {ref!r}: {cp.stderr.strip()}")
        return cp.stdout.strip()

    def is_ancestor(self, src: Source, sha: str, branch: str | None = None) -> bool:
        try:
            repo_root, _ = self._repo_and_prefix(src)
        except RuntimeError:
            return False
        ref = branch or src.main_branch or "HEAD"
        cp = self._run(repo_root, ["merge-base", "--is-ancestor", sha, ref])
        return cp.returncode == 0

    def show(self, src: Source, sha: str, rel_path: str) -> str:
        repo_root, prefix = self._repo_and_prefix(src)
        full_rel = self._full_repo_path(prefix, rel_path)
        cp = self._run(repo_root, ["show", f"{sha}:{full_rel}"])
        if cp.returncode != 0:
            raise FileNotFoundError(f"git show {sha}:{full_rel} failed: {cp.stderr.strip()}")
        return cp.stdout

    def blob_sha(self, src: Source, sha: str, rel_path: str) -> str:
        repo_root, prefix = self._repo_and_prefix(src)
        full_rel = self._full_repo_path(prefix, rel_path)
        cp = self._run(repo_root, ["rev-parse", f"{sha}:{full_rel}"])
        if cp.returncode != 0:
            raise FileNotFoundError(f"blob not found: {sha}:{full_rel}")
        return cp.stdout.strip()

    def list_files(self, src: Source, sha: str | None = None) -> list[str]:
        repo_root, prefix = self._repo_and_prefix(src)
        ref = sha or src.main_branch or "HEAD"
        args = ["git", "-c", "core.quotePath=false", "ls-tree", "-r", "--name-only", "-z", ref]
        if prefix:
            args.extend(["--", prefix])
        cp = subprocess.run(args, cwd=str(repo_root), capture_output=True, check=False)
        if cp.returncode != 0:
            return []
        files: list[str] = []
        for raw_part in cp.stdout.split(b"\0"):
            p = raw_part.decode("utf-8", errors="replace").strip()
            if not p:
                continue
            if prefix and p.startswith(prefix + "/"):
                files.append(p[len(prefix) + 1 :])
            else:
                files.append(p)
        return sorted(files)
