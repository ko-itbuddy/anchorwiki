"""CLI-backed reader adapters for Claude Haiku, Codex CLI, and Antigravity (`agy`)."""

from __future__ import annotations

import subprocess
from typing import Any, Callable

from kagkit.adapters.on_path import on_path
from kagkit.adapters.reader.config import parse_reader_json

Runner = Callable[[list[str], str], tuple[int, str, str]]


def _default_runner(argv: list[str], stdin_text: str) -> tuple[int, str, str]:
    exe = on_path(argv[0])
    if exe is None:
        return 127, "", f"{argv[0]} is not on PATH"
    try:
        cp = subprocess.run(
            [exe, *argv[1:]],
            input=stdin_text,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=90,
        )
        return cp.returncode, cp.stdout, cp.stderr
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


def _build_prompt(title: str, text: str) -> str:
    return (
        "Summarize this document in Korean (1-2 sentences) and extract up to 8 concise keywords. "
        'Reply ONLY with JSON: {"summary": "...", "keywords": ["..."]}.\n\n'
        f"Title: {title}\n"
        f"Body:\n{text[:6000]}"
    )


class HaikuCliReaderAdapter:
    name = "haiku"

    def __init__(self, model: str = "haiku", runner: Runner | None = None) -> None:
        self.model = model
        self._runner = runner or _default_runner

    def read_document(
        self, title: str, text: str, *, image_bytes: bytes | None = None
    ) -> dict[str, Any]:
        if image_bytes is not None:
            raise ValueError("haiku CLI reader adapter does not support image_bytes; use --backend ollama")
        prompt = _build_prompt(title, text)
        rc, out, err = self._runner(["claude", "-p", "--model", self.model], prompt)
        if rc != 0:
            raise RuntimeError(f"claude haiku reader failed (rc={rc}): {(err or out).strip()[:200]}")
        parsed = parse_reader_json(out, fallback_text=text)
        return {
            "backend": self.name,
            "model": self.model,
            "summary": parsed["summary"],
            "keywords": parsed["keywords"],
        }


class CodexCliReaderAdapter:
    name = "codex"

    def __init__(
        self,
        model: str = "gpt-5.1-codex-mini",
        *,
        use_oss: bool = False,
        runner: Runner | None = None,
    ) -> None:
        self.model = model
        self.use_oss = use_oss
        self._runner = runner or _default_runner

    def read_document(
        self, title: str, text: str, *, image_bytes: bytes | None = None
    ) -> dict[str, Any]:
        if image_bytes is not None:
            raise ValueError("codex CLI reader adapter does not support image_bytes; use --backend ollama")
        prompt = _build_prompt(title, text)
        argv = ["codex", "exec", "-m", self.model]
        if self.use_oss:
            argv.append("--oss")
        argv.append(prompt)
        rc, out, err = self._runner(argv, "")
        if rc != 0:
            raise RuntimeError(f"codex reader failed (rc={rc}): {(err or out).strip()[:200]}")
        parsed = parse_reader_json(out, fallback_text=text)
        return {
            "backend": self.name,
            "model": self.model,
            "summary": parsed["summary"],
            "keywords": parsed["keywords"],
        }


class AgyCliReaderAdapter:
    name = "agy"

    def __init__(self, model: str = "flash_lite", runner: Runner | None = None) -> None:
        self.model = model
        self._runner = runner or _default_runner

    def read_document(
        self, title: str, text: str, *, image_bytes: bytes | None = None
    ) -> dict[str, Any]:
        if image_bytes is not None:
            raise ValueError("agy CLI reader adapter does not support image_bytes; use --backend ollama")
        prompt = _build_prompt(title, text)
        rc, out, err = self._runner(["agy", "--model", self.model, "-p", prompt], "")
        if rc != 0:
            raise RuntimeError(f"agy reader failed (rc={rc}): {(err or out).strip()[:200]}")
        parsed = parse_reader_json(out, fallback_text=text)
        return {
            "backend": self.name,
            "model": self.model,
            "summary": parsed["summary"],
            "keywords": parsed["keywords"],
        }


class GeminiCliReaderAdapter:
    name = "gemini"

    def __init__(self, model: str = "gemini-2.5-flash-lite", runner: Runner | None = None) -> None:
        self.model = model
        self._runner = runner or _default_runner

    def read_document(
        self, title: str, text: str, *, image_bytes: bytes | None = None
    ) -> dict[str, Any]:
        if image_bytes is not None:
            raise ValueError("gemini CLI reader adapter does not support image_bytes; use --backend ollama")
        prompt = _build_prompt(title, text)
        rc, out, err = self._runner(["gemini", "-m", self.model, "-p", prompt], "")
        if rc != 0:
            raise RuntimeError(f"gemini reader failed (rc={rc}): {(err or out).strip()[:200]}")
        parsed = parse_reader_json(out, fallback_text=text)
        return {
            "backend": self.name,
            "model": self.model,
            "summary": parsed["summary"],
            "keywords": parsed["keywords"],
        }
