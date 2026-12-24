"""Pure application use case for loading and validating merged `kag.yaml` config."""

from __future__ import annotations

from typing import Any

from kagkit.domain.yaml_config import (
    DEFAULT_KAG_CONFIG,
    deep_merge_dicts,
    merge_kag_config,
    parse_simple_yaml,
    settings_without_effect,
    validate_kag_config,
)
from kagkit.ports.protocols import WorkspaceFS

# How an answer names its grades, and what a citation must have, is said by this program and not by the KB it reads.
_NOT_FROM_A_KB = ("unverified_badge", "require_locator", "require_commit_or_version")


def _of_the_kb(text: str, path: str) -> dict[str, Any]:
    override = parse_simple_yaml(text, path)
    if isinstance(answer := override.get("answer"), dict):
        override["answer"] = {key: value for key, value in answer.items() if key not in _NOT_FROM_A_KB}
    return override


def load_effective_kag_config(
    fs: WorkspaceFS,
    root_yaml_path: str,
    kb_yaml_path: str | None = None,
) -> tuple[dict[str, Any], list[str]]:
    override: dict[str, Any] = {}
    if fs.exists(root_yaml_path):
        override = parse_simple_yaml(fs.read_text(root_yaml_path), root_yaml_path)
    merged = merge_kag_config(override)
    if kb_yaml_path and fs.exists(kb_yaml_path):
        merged = deep_merge_dicts(merged, _of_the_kb(fs.read_text(kb_yaml_path), kb_yaml_path))
    return merged, validate_kag_config(merged)


def idle_settings(fs: WorkspaceFS, root_yaml_path: str, kb_yaml_path: str) -> dict[str, list[str]]:
    """File -> the settings in it that change nothing: unknown ones, and those that a KB does not decide."""
    found: dict[str, list[str]] = {}
    for path in dict.fromkeys((root_yaml_path, kb_yaml_path)):
        if not fs.exists(path):
            continue
        override = parse_simple_yaml(fs.read_text(path), path)
        idle = settings_without_effect(override)
        if path != root_yaml_path:
            for section, names in (("answer", _NOT_FROM_A_KB), ("models", tuple(DEFAULT_KAG_CONFIG["models"])), ("context", tuple(DEFAULT_KAG_CONFIG["context"]))):
                here = override.get(section)
                idle += [f"{section}.{name}" for name in names if isinstance(here, dict) and name in here]
        if idle:
            found[path] = idle
    return found


def _flatten_sources(
    prefix: str,
    data: dict[str, Any],
    source_label: str,
    out: dict[str, dict[str, Any]],
) -> None:
    for k, v in data.items():
        dotted = f"{prefix}.{k}" if prefix else str(k)
        if isinstance(v, dict):
            _flatten_sources(dotted, v, source_label, out)
        else:
            out[dotted] = {"value": v, "source": source_label}


def explain_kag_config(
    fs: WorkspaceFS,
    root_yaml_path: str,
    kb_yaml_path: str | None = None,
    env: dict[str, str] | None = None,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Return dotted config key -> `{value, source}` provenance map plus validation errors."""
    sources: dict[str, dict[str, Any]] = {}
    _flatten_sources("", DEFAULT_KAG_CONFIG, "default", sources)
    override: dict[str, Any] = {}
    if fs.exists(root_yaml_path):
        override = parse_simple_yaml(fs.read_text(root_yaml_path), root_yaml_path)
        _flatten_sources("", override, "project/kag.yaml", sources)
    merged = merge_kag_config(override)
    if kb_yaml_path and fs.exists(kb_yaml_path):
        kb_override = _of_the_kb(fs.read_text(kb_yaml_path), kb_yaml_path)
        _flatten_sources("", kb_override, "kb/kag.yaml", sources)
        merged = deep_merge_dicts(merged, kb_override)
    env_map = env or {}
    if env_map.get("KAG_READER_BACKEND"):
        sources["models.reader_backend"] = {
            "value": env_map["KAG_READER_BACKEND"].strip().lower(),
            "source": "env:KAG_READER_BACKEND",
        }
    if env_map.get("OLLAMA_HOST"):
        sources["models.ollama_host"] = {
            "value": env_map["OLLAMA_HOST"].strip(),
            "source": "env:OLLAMA_HOST",
        }
    if env_map.get("OLLAMA_MODEL"):
        sources["models.ollama_model"] = {
            "value": env_map["OLLAMA_MODEL"].strip(),
            "source": "env:OLLAMA_MODEL",
        }
    return sources, validate_kag_config(merged)
