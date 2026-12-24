"""Pure-Python YAML subset parser/serializer, default `kag.yaml` schema, and convention linter.

Only imports from `PURE_STDLIB` so it stays valid inside `kagkit/domain/`.
"""

from __future__ import annotations

import json
import re
from typing import Any

from kagkit.domain.design_unit import DesignUnitSpec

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


def _strip_yaml_comment(line: str) -> str:
    in_single = False
    in_double = False
    for idx, ch in enumerate(line):
        if ch == "'" and not in_double:
            in_single = not in_single
        elif ch == '"' and not in_single and (idx == 0 or line[idx - 1] != "\\"):
            in_double = not in_double
        elif ch == "#" and not in_single and not in_double:
            if idx == 0 or line[idx - 1] in (" ", "\t"):
                return line[:idx].rstrip()
    return line.rstrip()


class YamlShapeError(ValueError):
    """A shape that would be read as something else than what is written. The message holds no value."""


def _parse_scalar(raw: str) -> Any:
    val = raw.strip()
    if val == "":
        return ""
    if (val.startswith('"') and val.endswith('"')) or (
        val.startswith("'") and val.endswith("'")
    ):
        inner = val[1:-1]
        if val.startswith('"'):
            _esc = {'"': '"', "\\": "\\", "n": "\n", "r": "\r", "t": "\t"}
            inner = re.sub(r'\\(["\\nrt])', lambda m: _esc[m.group(1)], inner)
        elif "''" in inner:
            raise YamlShapeError('two quotes inside single quotes are not read as one. Write the value in double quotes, with one quote: "it\'s".')
        return inner
    if val.startswith("[") and val.endswith("]"):
        body = val[1:-1].strip()
        if not body:
            return []
        items: list[Any] = []
        buf: list[str] = []
        in_s = False
        in_d = False
        escaped = False
        for ch in body:
            if escaped:
                buf.append(ch)
                escaped = False
                continue
            if ch == "\\" and in_d:
                buf.append(ch)
                escaped = True
                continue
            if ch == "'" and not in_d:
                in_s = not in_s
            elif ch == '"' and not in_s:
                in_d = not in_d
            if ch == "," and not in_s and not in_d:
                items.append(_parse_scalar("".join(buf)))
                buf = []
            else:
                buf.append(ch)
        if buf:
            items.append(_parse_scalar("".join(buf)))
        return items
    if val.startswith("{"):
        raise YamlShapeError("{ } is not read as a mapping. Write one 'name: value' per line, indented below the name; if it is text, put it in quotes.")
    if val.startswith("*"):
        raise YamlShapeError("an alias (*name) is not read. Write the value itself here; if it is text, put it in quotes.")
    low = val.lower()
    if low == "true":
        return True
    if low == "false":
        return False
    if low in ("null", "none", "~"):
        return None
    if re.match(r"^-?\d+$", val):
        return int(val)
    if re.match(r"^-?\d+\.\d+$", val):
        return float(val)
    return val


def parse_simple_yaml(text: str, name: str = "kag.yaml") -> dict[str, Any]:
    """Parse a clean indentation-based YAML subset into nested dicts/lists/scalars.

    `name` is the file that a `YamlShapeError` names, beside the line.
    """
    tokens: list[tuple[int, str, int]] = []
    for number, raw_line in enumerate(text.replace("\r\n", "\n").splitlines(), 1):
        if "\t" in raw_line[: len(raw_line) - len(raw_line.lstrip(" \t"))]:
            raise ValueError("tabs are not allowed for YAML indentation")
        cleaned = _strip_yaml_comment(raw_line)
        if not cleaned.strip():
            continue
        indent = len(cleaned) - len(cleaned.lstrip(" "))
        tokens.append((indent, cleaned.lstrip(" "), number))

    if not tokens:
        return {}

    pos = 0

    def scalar(raw: str, number: int) -> Any:
        try:
            return _parse_scalar(raw)
        except YamlShapeError as exc:
            raise YamlShapeError(f"{name} line {number}: {exc}") from None

    def parse_block(min_indent: int) -> Any:
        nonlocal pos
        if pos >= len(tokens):
            return {}
        first = tokens[pos][1]
        if first.startswith("- "):
            arr: list[Any] = []
            while pos < len(tokens):
                ind, txt, number = tokens[pos]
                if ind < min_indent or not txt.startswith("- "):
                    break
                item_raw = txt[2:].strip()
                pos += 1
                if not item_raw:
                    arr.append(parse_block(ind + 1))
                else:
                    arr.append(scalar(item_raw, number))
            return arr

        mapping: dict[str, Any] = {}
        while pos < len(tokens):
            ind, txt, number = tokens[pos]
            if ind < min_indent:
                break
            if ind > min_indent:
                raise ValueError(f"unexpected indentation near: {txt!r}")
            if txt.startswith("- "):
                break
            if ":" not in txt:
                raise ValueError(f"expected 'key: value' near: {txt!r}")
            key, rest = txt.split(":", 1)
            key = key.strip()
            if key[:1] in ("'", '"') and (len(key) == 1 or not key.endswith(key[0])):
                raise YamlShapeError(f"{name} line {number}: a quoted name with ':' in it is cut at that ':'. Write the name without quotes and without ':'.")
            if key in mapping:
                raise ValueError(f"duplicate YAML key: {key!r}")
            rest = rest.strip()
            pos += 1
            if rest == "":
                if pos < len(tokens) and tokens[pos][0] > ind:
                    mapping[key] = parse_block(tokens[pos][0])
                else:
                    mapping[key] = {}
            else:
                mapping[key] = scalar(rest, number)
        return mapping

    parsed = parse_block(tokens[0][0])
    if pos != len(tokens):
        raise ValueError(f"unexpected trailing YAML content near: {tokens[pos][1]!r}")
    if not isinstance(parsed, dict):
        raise ValueError("top-level YAML document must be a mapping")
    return parsed


def _format_scalar(val: Any) -> str:
    if isinstance(val, bool):
        return "true" if val else "false"
    if val is None:
        return "null"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, list):
        return "[" + ", ".join(_format_scalar(v) for v in val) + "]"
    s = str(val)
    if (
        s == ""
        or any(ch in s for ch in (":", "#", "[", "]", ",", '"', "'", "\n", "\r", "\t"))
        or s.lower() in ("true", "false", "null", "none", "~")
        or bool(re.match(r"^-?\d+(?:\.\d+)?$", s))
        or s.startswith(("-", " ", "{", "*"))
        or s.endswith(" ")
    ):
        return json.dumps(s, ensure_ascii=False)
    return s


def dump_simple_yaml(data: dict[str, Any], indent: int = 0) -> str:
    lines: list[str] = []
    pad = " " * indent
    for key, val in data.items():
        if isinstance(val, dict):
            lines.append(f"{pad}{key}:")
            if val:
                lines.append(dump_simple_yaml(val, indent + 2).rstrip("\n"))
        else:
            lines.append(f"{pad}{key}: {_format_scalar(val)}")
    return "\n".join(lines) + "\n"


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
