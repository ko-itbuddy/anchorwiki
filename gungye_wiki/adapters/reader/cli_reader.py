"""CLI-backed reader adapters for Claude Haiku, Codex CLI, and Antigravity (`agy`)."""

from __future__ import annotations

import subprocess
from typing import Any, Callable

from gungye_wiki.adapters.system.on_path import on_path
from gungye_wiki.adapters.reader.config import parse_reader_json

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


class _CliReader:
    """One call of a command line that answers the prompt with JSON."""

    name: str
    label: str  # how an error names it

    def __init__(self, model: str, runner: Runner | None) -> None:
        self.model = model
        self._runner = runner or _default_runner

    def _command(self, prompt: str) -> tuple[list[str], str]:
        """The command and what it reads from standard input."""
        raise NotImplementedError

    def _generate(self, prompt: str) -> str:
        rc, out, err = self._runner(*self._command(prompt))
        if rc != 0:
            raise RuntimeError(f"{self.label} failed (rc={rc}): {(err or out).strip()[:200]}")
        return out

    def read_document(
        self, title: str, text: str, *, image_bytes: bytes | None = None
    ) -> dict[str, Any]:
        if image_bytes is not None:
            raise ValueError(f"{self.name} CLI reader adapter does not support image_bytes; use --backend ollama")
        out = self._generate(_build_prompt(title, text))
        parsed = parse_reader_json(out, fallback_text=text)
        return {
            "backend": self.name,
            "model": self.model,
            "summary": parsed["summary"],
            "keywords": parsed["keywords"],
        }


class HaikuCliReaderAdapter(_CliReader):
    name, label = "haiku", "claude haiku reader"

    def __init__(self, model: str = "haiku", runner: Runner | None = None) -> None:
        super().__init__(model, runner)

    def _command(self, prompt: str) -> tuple[list[str], str]:
        return ["claude", "-p", "--model", self.model], prompt


class CodexCliReaderAdapter(_CliReader):
    name, label = "codex", "codex reader"

    def __init__(
        self,
        model: str = "gpt-5.1-codex-mini",
        *,
        use_oss: bool = False,
        runner: Runner | None = None,
    ) -> None:
        super().__init__(model, runner)
        self.use_oss = use_oss

    def generate_batch(self, prompt: str) -> str:
        if not self.use_oss:
            raise ValueError("batch requires a local Codex model")
        rc, out, _ = self._runner(["codex", "exec", "--oss", "--ephemeral", "-m", self.model, "-"], prompt)
        if rc != 0:
            raise RuntimeError(f"local Codex reader failed (rc={rc})")
        return out

    def _command(self, prompt: str) -> tuple[list[str], str]:
        return ["codex", "exec", "-m", self.model, *(["--oss"] if self.use_oss else []), prompt], ""


class AgyCliReaderAdapter(_CliReader):
    name, label = "agy", "agy reader"

    def __init__(self, model: str = "flash_lite", runner: Runner | None = None) -> None:
        super().__init__(model, runner)

    def _command(self, prompt: str) -> tuple[list[str], str]:
        return ["agy", "--model", self.model, "-p", prompt], ""


class GeminiCliReaderAdapter(_CliReader):
    name, label = "gemini", "gemini reader"

    def __init__(self, model: str = "gemini-2.5-flash-lite", runner: Runner | None = None) -> None:
        super().__init__(model, runner)

    def _command(self, prompt: str) -> tuple[list[str], str]:
        return ["gemini", "-m", self.model, "-p", prompt], ""
