"""Load default agent/reader model configuration from `agent-src/models.toml`."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any

DEFAULT_MODELS: dict[str, dict[str, str]] = {
    "reader": {"backend": "haiku"},
    "ollama": {"host": "http://127.0.0.1:11434", "model": "qwen2.5:3b", "vision_model": "llava:7b"},
    "claude": {"default_model": "sonnet", "reader_model": "haiku", "fast_model": "haiku", "strong_model": "sonnet"},
    "codex": {
        "default_model": "gpt-5.4",
        "lead_effort": "medium",
        "reader_model": "gpt-5.1-codex-mini",
        "fast_model": "gpt-5.1-codex-mini",
        "strong_model": "gpt-5.4",
    },
    "agy": {
        "lead_model": "Orchestrator (Neon)",
        "default_model": "flash",
        "reader_model": "flash_lite",
        "fast_model": "flash",
        "strong_model": "pro",
    },
    "gemini": {
        "default_model": "gemini-2.5-pro",
        "reader_model": "gemini-2.5-flash-lite",
        "fast_model": "gemini-2.5-flash",
        "strong_model": "gemini-2.5-pro",
    },
}


def load_models_config(repo_root: Path | None = None) -> dict[str, dict[str, str]]:
    root = repo_root or Path(__file__).resolve().parents[3]
    cfg_path = root / "agent-src" / "models.toml"
    merged: dict[str, dict[str, str]] = {k: dict(v) for k, v in DEFAULT_MODELS.items()}
    if cfg_path.is_file():
        data = tomllib.loads(cfg_path.read_text(encoding="utf-8"))
        for section, vals in data.items():
            if isinstance(vals, dict):
                merged.setdefault(section, {})
                for k, v in vals.items():
                    merged[section][str(k)] = str(v)

    # Overlay `kag.yaml` models.* settings before env-var overrides.
    kag_yaml = root / "kag.yaml"
    if kag_yaml.is_file():
        try:
            from kagkit.domain.yaml_config import YamlShapeError, parse_simple_yaml

            ym = (parse_simple_yaml(kag_yaml.read_text(encoding="utf-8"), str(kag_yaml)).get("models") or {})
            if isinstance(ym, dict):
                if ym.get("reader_backend"):
                    merged["reader"]["backend"] = str(ym["reader_backend"]).strip().lower()
                if ym.get("ollama_host"):
                    merged["ollama"]["host"] = str(ym["ollama_host"]).strip()
                if ym.get("ollama_model"):
                    merged["ollama"]["model"] = str(ym["ollama_model"]).strip()
        except YamlShapeError:
            raise  # without the file the default reader would take the place of the one it names
        except ValueError:
            pass

    if os.environ.get("KAG_READER_BACKEND"):
        merged["reader"]["backend"] = os.environ["KAG_READER_BACKEND"].strip().lower()
    if os.environ.get("OLLAMA_HOST"):
        merged["ollama"]["host"] = os.environ["OLLAMA_HOST"].strip()
    if os.environ.get("OLLAMA_MODEL"):
        merged["ollama"]["model"] = os.environ["OLLAMA_MODEL"].strip()
    return merged


def parse_reader_json(raw_text: str, *, fallback_text: str = "") -> dict[str, Any]:
    """Parse JSON `{summary, keywords}` from an LLM response with safe fallback."""
    text = raw_text.strip()
    if "```" in text:
        parts = text.split("```")
        for part in parts:
            cand = part.strip()
            if cand.lower().startswith("json"):
                cand = cand[4:].strip()
            if cand.startswith("{") and cand.endswith("}"):
                text = cand
                break
    elif "{" in text and "}" in text:
        start = text.find("{")
        end = text.rfind("}")
        if end > start:
            text = text[start : end + 1]
    try:
        obj = __import__("json").loads(text)
        if isinstance(obj, dict):
            summary = str(obj.get("summary") or "").strip()
            kws_raw = obj.get("keywords") or []
            keywords = [str(k).strip() for k in kws_raw if str(k).strip()] if isinstance(kws_raw, list) else []
            return {"summary": summary or fallback_text[:160], "keywords": keywords[:12]}
    except ValueError:
        pass
    first_line = next((ln.strip() for ln in (text or fallback_text).splitlines() if ln.strip()), "")
    return {"summary": first_line[:240], "keywords": []}
