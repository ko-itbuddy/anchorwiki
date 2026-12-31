"""Default `kag.yaml` schema, merging, checks and convention linter.

Only imports from `PURE_STDLIB` so it stays valid inside `gungye_wiki/domain/`.
"""

from __future__ import annotations

import re
from typing import Any

from gungye_wiki.domain.design_unit import DesignUnitSpec

VALID_SYNC_MODES: frozenset[str] = frozenset(
    {"auto_before_io", "always", "ttl", "periodic", "manual"}
)
VALID_ANSWER_FORMATS: frozenset[str] = frozenset({"markdown", "json"})

# Every setting that something reads, and nothing else: `check.py` names the ones in a file that are not here.
DEFAULT_KAG_CONFIG: dict[str, Any] = {
    "sync": {
        "mode": "auto_before_io",
        "ttl_seconds": 1800,
        "periodic_interval_seconds": 300,
        "auto_refresh_on_drift": True,
        "rebuild_on_drift": True,
    },
    "answer": {
        "default_format": "markdown",
        "require_commit_or_version": True,
        "require_locator": True,
        "unverified_badge": "미확인",
    },
    "models": {
        "reader_backend": "haiku",
        "ollama_host": "http://127.0.0.1:11434",
        "ollama_model": "qwen2.5:3b",
    },
    "conventions": {
        "figma": {
            "require_origin_url": True,
            "max_dimension_px": 4096,
            "naming_regex": "^[A-Za-z0-9가-힣._-]+(?:/[A-Za-z0-9가-힣._-]+)*$",
            "required_sections": ["요약", "구성 및 문구", "상태 및 동작"],
        },
        "confluence": {
            "require_origin_url": True,
            "template_sections": ["개요", "결정 및 규칙", "연관 코드·화면"],
            "require_labels": True,
            "max_image_px": 4096,
        },
        "jira": {
            "require_origin_url": True,
            "key_regex": "^[A-Z][A-Z0-9_]*-[0-9]+$",
            "template_sections": ["배경 및 목적", "요구사항 및 완료 조건", "연관 코드·문서·화면"],
            "require_labels_or_status": True,
            "max_image_px": 4096,
        },
    },
    "context": {
        "max_always_bytes": 3300,
    },
}


def _deep_copy(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _deep_copy(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_deep_copy(v) for v in obj]
    return obj


def deep_merge_dicts(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = _deep_copy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = deep_merge_dicts(out[k], v)
        else:
            out[k] = _deep_copy(v)
    return out


def merge_kag_config(override: dict[str, Any] | None = None) -> dict[str, Any]:
    if not override:
        return _deep_copy(DEFAULT_KAG_CONFIG)
    return deep_merge_dicts(DEFAULT_KAG_CONFIG, override)


def settings_without_effect(override: dict[str, Any], known: dict[str, Any] = DEFAULT_KAG_CONFIG, front: str = "") -> list[str]:
    """The settings in a file, written `section.name`, that nothing reads."""
    found: list[str] = []
    for key, value in override.items():
        if key not in known:
            found.append(f"{front}{key}")
        elif isinstance(value, dict) and isinstance(known[key], dict):
            found += settings_without_effect(value, known[key], f"{front}{key}.")
    return found


def validate_kag_config(cfg: dict[str, Any]) -> list[str]:
    errors: list[str] = []
    for section in ("sync", "answer", "models", "conventions", "context"):
        if section in cfg and not isinstance(cfg.get(section), dict):
            errors.append(f"{section} must be a mapping")
    if errors:
        return errors

    sync = cfg.get("sync") or {}
    if sync.get("mode") not in VALID_SYNC_MODES:
        errors.append(f"sync.mode invalid: {sync.get('mode')!r}")
    for int_key in ("ttl_seconds", "periodic_interval_seconds"):
        v = sync.get(int_key)
        if not isinstance(v, int) or isinstance(v, bool) or v < 0:
            errors.append(f"sync.{int_key} must be non-negative int")
    for bool_key in ("auto_refresh_on_drift", "rebuild_on_drift"):
        if bool_key in sync and not isinstance(sync[bool_key], bool):
            errors.append(f"sync.{bool_key} must be boolean")

    ans = cfg.get("answer") or {}
    if ans.get("default_format") not in VALID_ANSWER_FORMATS:
        errors.append(f"answer.default_format invalid: {ans.get('default_format')!r}")
    for bool_key in ("require_commit_or_version", "require_locator"):
        if bool_key in ans and not isinstance(ans[bool_key], bool):
            errors.append(f"answer.{bool_key} must be boolean")

    convs = cfg.get("conventions") or {}
    for ck in ("figma", "confluence", "jira"):
        if ck in convs and not isinstance(convs.get(ck), dict):
            errors.append(f"conventions.{ck} must be a mapping")
    if any("conventions." in e and "must be a mapping" in e for e in errors):
        return errors

    fig = convs.get("figma") or {}
    max_px = fig.get("max_dimension_px", 0)
    if not isinstance(max_px, int) or isinstance(max_px, bool) or max_px < 1:
        errors.append("conventions.figma.max_dimension_px must be int >= 1")
    naming_re = str(fig.get("naming_regex") or "")
    if naming_re:
        try:
            re.compile(naming_re)
        except re.error as exc:
            errors.append(f"conventions.figma.naming_regex invalid regex: {exc}")

    conf = convs.get("confluence") or {}
    c_px = conf.get("max_image_px", 0)
    if not isinstance(c_px, int) or isinstance(c_px, bool) or c_px < 1:
        errors.append("conventions.confluence.max_image_px must be int >= 1")

    jira = convs.get("jira") or {}
    j_px = jira.get("max_image_px", 0)
    if not isinstance(j_px, int) or isinstance(j_px, bool) or j_px < 1:
        errors.append("conventions.jira.max_image_px must be int >= 1")
    key_re = str(jira.get("key_regex") or "")
    if key_re:
        try:
            re.compile(key_re)
        except re.error as exc:
            errors.append(f"conventions.jira.key_regex invalid regex: {exc}")

    ctx = cfg.get("context") or {}
    mbytes = ctx.get("max_always_bytes", 0)
    if not isinstance(mbytes, int) or isinstance(mbytes, bool) or mbytes < 256:
        errors.append("context.max_always_bytes must be int >= 256")
    return errors


def lint_unit_against_conventions(
    spec: DesignUnitSpec,
    cfg: dict[str, Any],
    *,
    strict_sections: bool = False,
) -> list[str]:
    """Validate a Figma, Confluence, or Jira `.unit.md` against `kag.yaml` conventions."""
    issues: list[str] = []
    convs = cfg.get("conventions") or {}
    connector = (spec.connector or "").lower()

    if connector == "figma" or (not connector and spec.file_key):
        fig = convs.get("figma") or {}
        if fig.get("require_origin_url", True):
            if not spec.origin_url.startswith(("https://", "http://")) or "node-id=" not in spec.origin_url.lower():
                issues.append("figma unit missing origin_url with node-id=")
        max_px = int(fig.get("max_dimension_px", 4096))
        if spec.image_width > max_px or spec.image_height > max_px:
            issues.append(
                f"figma unit exceeds max_dimension_px ({spec.image_width}x{spec.image_height} > {max_px})"
            )
        naming_re = str(fig.get("naming_regex") or "")
        if naming_re and not re.match(naming_re, spec.unit_id):
            issues.append(f"figma unit_id {spec.unit_id!r} violates naming_regex")
        if strict_sections:
            for sec in fig.get("required_sections") or []:
                if f"## {sec}" not in spec.body:
                    issues.append(f"figma unit missing required section '## {sec}'")

    elif connector == "confluence" or spec.page_id:
        conf = convs.get("confluence") or {}
        if conf.get("require_origin_url", True) and not spec.origin_url.startswith(("https://", "http://")):
            issues.append("confluence page missing origin_url")
        if conf.get("require_labels") and not spec.keywords:
            issues.append("confluence page missing labels/keywords")
        max_px = int(conf.get("max_image_px", 4096))
        if spec.image_width > max_px or spec.image_height > max_px:
            issues.append(
                f"confluence image exceeds max_image_px ({spec.image_width}x{spec.image_height} > {max_px})"
            )
        if strict_sections:
            for sec in conf.get("template_sections") or []:
                if f"## {sec}" not in spec.body:
                    issues.append(f"confluence page missing template section '## {sec}'")

    elif connector == "jira" or spec.ticket_key:
        jira = convs.get("jira") or {}
        if jira.get("require_origin_url", True):
            if not spec.origin_url.startswith(("https://", "http://")) or "/browse/" not in spec.origin_url.lower():
                issues.append("jira ticket missing /browse/<KEY> origin_url")
        key_re = str(jira.get("key_regex") or "")
        if key_re and (not spec.ticket_key or not re.match(key_re, spec.ticket_key)):
            issues.append(f"jira ticket_key {spec.ticket_key!r} violates key_regex")
        if jira.get("require_labels_or_status") and not (spec.keywords or spec.ticket_status):
            issues.append("jira ticket missing labels/keywords or ticket_status")
        max_px = int(jira.get("max_image_px", 4096))
        if spec.image_width > max_px or spec.image_height > max_px:
            issues.append(
                f"jira attachment exceeds max_image_px ({spec.image_width}x{spec.image_height} > {max_px})"
            )
        if strict_sections:
            for sec in jira.get("template_sections") or []:
                if f"## {sec}" not in spec.body:
                    issues.append(f"jira ticket missing template section '## {sec}'")

    return issues
