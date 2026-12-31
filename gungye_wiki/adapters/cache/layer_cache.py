"""Cross-process disk cache for C13 hexagonal layer import checks (`layers-v1.json`).

Every source file is stat'd on every call; any added, edited, or deleted file is
immediately re-checked so results match a full cold `check_all_layers` run.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

from gungye_wiki.adapters.cache._paths import NO_WRITING, default_cache_dir
from gungye_wiki.adapters.system.any_link import is_link
from gungye_wiki.domain import layer_rules
from gungye_wiki.domain.layer_rules import REQUIRED_LAYERS, LayerViolation, check_module_imports

CACHE_NAME = "layers-v1.json"
CACHE_VERSION = 1
_MAX_REPOS = 8


def _rules_stamp() -> list[int]:
    rules_file = layer_rules.__file__
    if not rules_file:
        return [0, 0]
    try:
        st = Path(rules_file).stat()
        return [int(st.st_mtime_ns), int(st.st_size)]
    except OSError:
        return [0, 0]


def _layer_dirs(repo_root: Path) -> dict[str, Path]:
    return {
        "domain": repo_root / "gungye_wiki" / "domain",
        "ports": repo_root / "gungye_wiki" / "ports",
        "application": repo_root / "gungye_wiki" / "application",
        "adapters": repo_root / "gungye_wiki" / "adapters",
        "scripts": repo_root / "scripts",
    }


def _read_cache(cache_path: Path, py_ver: list[int], rules_stamp: list[int]) -> dict[str, dict[str, Any]]:
    if is_link(cache_path) or not cache_path.is_file():
        return {}
    try:
        raw = json.loads(cache_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if (
        not isinstance(raw, dict)
        or raw.get("version") != CACHE_VERSION
        or raw.get("py_version") != py_ver
        or raw.get("rules_stamp") != rules_stamp
        or not isinstance(raw.get("repos"), dict)
    ):
        return {}
    return {str(k): v for k, v in raw["repos"].items() if isinstance(v, dict)}


def _write_cache(cache_path: Path, py_ver: list[int], rules_stamp: list[int], repos: dict[str, dict[str, Any]]) -> None:
    if is_link(cache_path):
        return
    if len(repos) > _MAX_REPOS:
        for old_key in list(repos)[:-_MAX_REPOS]:
            repos.pop(old_key, None)
    payload = json.dumps(
        {"version": CACHE_VERSION, "py_version": py_ver, "rules_stamp": rules_stamp, "repos": repos},
        ensure_ascii=False,
        separators=(",", ":"),
    )
    tmp_path = ""
    try:
        cache_path.parent.parent.mkdir(parents=True, exist_ok=True)
        cache_path.parent.mkdir(mode=0o700, exist_ok=True)
        fd, tmp_path = tempfile.mkstemp(prefix=".layers-", suffix=".tmp", dir=cache_path.parent)
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
            out.write(payload)
        os.chmod(tmp_path, 0o600)
        os.replace(tmp_path, cache_path)
    except OSError as exc:
        if tmp_path:
            try:
                Path(tmp_path).unlink(missing_ok=True)
            except OSError:
                pass
        if exc.errno not in NO_WRITING:
            return


def _scan_layer(
    layer: str,
    folder: Path,
    old_files: dict[str, Any],
    new_files: dict[str, Any],
) -> tuple[list[LayerViolation], int, bool]:
    violations: list[LayerViolation] = []
    module_count = 0
    changed = False
    if not folder.is_dir():
        return violations, 0, False
    for py_file in sorted(folder.rglob("*.py")):
        if "__pycache__" in py_file.parts:
            continue
        rel = py_file.relative_to(folder).as_posix()
        try:
            st = py_file.stat()
        except OSError:
            continue
        if py_file.name == "__init__.py" and st.st_size == 0:
            continue
        key = f"{layer}/{rel}"
        stamp = [int(st.st_mtime_ns), int(st.st_size)]
        cached = old_files.get(key)
        if isinstance(cached, list) and len(cached) == 4 and cached[0] == stamp[0] and cached[1] == stamp[1]:
            is_empty = bool(cached[2])
            raw_viols = cached[3]
            new_files[key] = cached
            if not is_empty:
                module_count += 1
                violations.extend(LayerViolation(*v) for v in raw_viols)
            continue
        changed = True
        text = py_file.read_text(encoding="utf-8")
        is_empty = py_file.name == "__init__.py" and not text.strip()
        found = () if is_empty else check_module_imports(layer, rel, text)
        serialized = [[v.layer, v.module, v.line, v.imported, v.reason] for v in found]
        new_files[key] = [stamp[0], stamp[1], is_empty, serialized]
        if not is_empty:
            module_count += 1
            violations.extend(found)
    return violations, module_count, changed


def cached_layer_check(repo_root: Path) -> tuple[list[LayerViolation], int]:
    """Run C13 layer import checks with a stat-validated per-file disk cache."""
    resolved_root = repo_root.resolve()
    root_key = str(resolved_root)
    py_ver = [sys.version_info[0], sys.version_info[1]]
    rules_stamp = _rules_stamp()
    cache_path = default_cache_dir() / CACHE_NAME
    repos = _read_cache(cache_path, py_ver, rules_stamp)
    old_files = repos.get(root_key, {})
    new_files: dict[str, Any] = {}
    violations: list[LayerViolation] = []
    total_modules = 0
    dirty = root_key not in repos

    layer_dirs = _layer_dirs(resolved_root)
    for layer in REQUIRED_LAYERS:
        layer_viols, count, changed = _scan_layer(layer, layer_dirs[layer], old_files, new_files)
        if changed:
            dirty = True
        if count == 0:
            violations.append(LayerViolation(layer, "<empty>", 0, "<none>", "empty input"))
            continue
        total_modules += count
        violations.extend(layer_viols)

    if dirty or len(new_files) != len(old_files):
        repos[root_key] = new_files
        _write_cache(cache_path, py_ver, rules_stamp, repos)
    return violations, total_modules
