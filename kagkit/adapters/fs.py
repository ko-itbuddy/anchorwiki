"""Filesystem adapter implementing WorkspaceFS."""

from __future__ import annotations

import json
import os
import shutil
import tomllib
from pathlib import Path
from typing import Any

from kagkit.adapters.vcs.inside import inside, is_inside
from kagkit.domain.layer_rules import REQUIRED_LAYERS
from kagkit.domain.model import KBConfig


class LocalFS:
    def __init__(self, repo_root: Path | None = None, redirects: dict[str, str] | None = None) -> None:
        self.redirects = redirects or {}
        self.repo_root = (repo_root or Path(__file__).resolve().parents[2]).resolve()

    def read_text(self, path: str) -> str:
        return Path(path).read_text(encoding="utf-8")

    def write_text(self, path: str, text: str) -> None:
        target = Path(path)
        if target.is_symlink():
            raise ValueError(f"{target} is a link; not writing to what it points at")
        target.parent.mkdir(parents=True, exist_ok=True)
        normalized = text.replace("\r\n", "\n")
        target.write_text(normalized, encoding="utf-8", newline="\n")

    def exists(self, path: str) -> bool:
        return Path(path).exists()

    def is_dir(self, path: str) -> bool:
        return Path(path).is_dir()

    def mkdir(self, path: str) -> None:
        Path(path).mkdir(parents=True, exist_ok=True)

    def list_files(self, root: str, pattern: str = "*") -> list[str]:
        base = Path(root)
        if not base.exists():
            return []
        if base.is_file():
            return [str(base)]
        return sorted(
            str(p)
            for p in inside(base, base.rglob(pattern))
            if p.is_file() and "__pycache__" not in p.parts
        )

    def read_kb_config(self, kb_dir: str) -> KBConfig:
        for name in ("dumps", "snapshots", ".state"):
            if not is_inside(Path(kb_dir), Path(kb_dir) / name):
                raise ValueError(f"{Path(kb_dir) / name} is a link that leads out of the knowledge base")
        cfg_path = Path(kb_dir) / "kb.toml"
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        fallback = data.get("fallback_ok", {})
        if not isinstance(fallback, dict) or not all(isinstance(v, str) for v in fallback.values()):
            raise ValueError(f'{cfg_path}: [fallback_ok] takes lines like <source> = "<why>"')
        return KBConfig(
            pack=str(data["pack"]),
            store=str(data.get("store", "sqlite")),
            codec=str(data.get("codec", "sqldump")),
            cache=str(data.get("cache", "sqlite-cache")),
            grouper=str(data.get("grouper", "none")),
            fallback_ok=fallback,
        )

    def write_kb_config(self, kb_dir: str, cfg: KBConfig) -> None:
        content = (
            f'pack = "{cfg.pack}"\n'
            f'store = "{cfg.store}"\n'
            f'codec = "{cfg.codec}"\n'
            f'cache = "{cfg.cache}"\n'
        )
        self.write_text(str(Path(kb_dir) / "kb.toml"), content)

    def read_json(self, path: str) -> Any:
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def write_json(self, path: str, data: Any) -> None:
        text = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
        self.replace_text(path, text)

    def replace_text(self, path: str, text: str) -> None:
        """Write through a temporary file and a rename: the old content or the new, never half."""
        temporary = f"{path}.tmp"
        self.write_text(temporary, text)
        os.replace(temporary, path)

    def resolve_path(self, base: str, rel: str) -> str:
        p = Path(rel)
        resolved = str(p.resolve() if p.is_absolute() else (Path(base) / p).resolve())
        return self.redirects.get(resolved, resolved)

    def join_path(self, *parts: str) -> str:
        return str(Path(*parts))

    def load_layer_sources(self) -> dict[str, dict[str, str]]:
        layer_dirs = {
            "domain": self.repo_root / "kagkit" / "domain",
            "ports": self.repo_root / "kagkit" / "ports",
            "application": self.repo_root / "kagkit" / "application",
            "adapters": self.repo_root / "kagkit" / "adapters",
            "scripts": self.repo_root / "scripts",
        }
        result: dict[str, dict[str, str]] = {}
        for layer in REQUIRED_LAYERS:
            folder = layer_dirs[layer]
            modules: dict[str, str] = {}
            if folder.is_dir():
                for py_file in sorted(folder.rglob("*.py")):
                    if "__pycache__" in py_file.parts:
                        continue
                    text = py_file.read_text(encoding="utf-8")
                    if py_file.name == "__init__.py" and not text.strip():
                        continue
                    rel = py_file.relative_to(folder).as_posix()
                    modules[rel] = text
            result[layer] = modules
        return result

    def load_agent_src(self) -> dict[str, str]:
        root = self.repo_root / "agent-src"
        out: dict[str, str] = {}
        if not root.is_dir():
            return out
        for f in sorted(root.rglob("*")):
            if f.is_file() and "__pycache__" not in f.parts:
                rel = f.relative_to(root).as_posix()
                out[rel] = f.read_text(encoding="utf-8")
        # Include repo-root `.skillignore` when present so skillshare profiles control projections.
        skillignore = self.repo_root / ".skillignore"
        if skillignore.is_file():
            out[".skillignore"] = skillignore.read_text(encoding="utf-8")
        return out

    def read_projected_files(self, paths: list[str]) -> dict[str, str]:
        out: dict[str, str] = {}
        for rel in paths:
            p = self.repo_root / rel
            if p.is_file():
                out[rel] = p.read_text(encoding="utf-8")
        return out

    def write_projected_file(self, rel_path: str, text: str) -> None:
        self.write_text(str((self.repo_root / rel_path).resolve()), text)

    def list_projected_skill_files(self) -> list[str]:
        skill_roots = (
            ".claude/skills",
            ".agents/skills",
            ".gemini/skills",
            "plugins/anchorwiki/skills",
        )
        found: list[str] = []
        for base_rel in skill_roots:
            base = self.repo_root / base_rel
            if not base.is_dir():
                continue
            for p in sorted(base.glob("*/SKILL.md")):
                if p.is_file():
                    found.append(p.relative_to(self.repo_root).as_posix())
        return sorted(set(found))

    def read_bytes(self, path: str) -> bytes:
        return Path(path).read_bytes()

    def remove_tree(self, path: str) -> None:
        target = Path(path)
        if target.is_dir():
            shutil.rmtree(target)
