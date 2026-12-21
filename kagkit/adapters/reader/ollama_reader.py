"""Local Ollama reader adapter implementing ReaderPort (zero cloud cost)."""

from __future__ import annotations

import base64
import json
import urllib.error
import urllib.request
from typing import Any, Callable

from kagkit.adapters.reader.config import parse_reader_json

HttpCaller = Callable[[str, str, dict[str, Any] | None], dict[str, Any]]


def _default_http(method: str, url: str, payload: dict[str, Any] | None) -> dict[str, Any]:
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Content-Type": "application/json"} if data is not None else {}
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))


class OllamaReaderAdapter:
    name = "ollama"

    def __init__(
        self,
        *,
        host: str = "http://127.0.0.1:11434",
        model: str = "qwen2.5:3b",
        vision_model: str = "llava:7b",
        http_fn: HttpCaller | None = None,
    ) -> None:
        self.host = host.rstrip("/")
        self.model = model
        self.vision_model = vision_model
        self._http = http_fn or _default_http

    def is_available(self) -> bool:
        try:
            self._http("GET", f"{self.host}/api/tags", None)
            return True
        except (OSError, ValueError, urllib.error.URLError):
            return False

    def read_document(
        self, title: str, text: str, *, image_bytes: bytes | None = None
    ) -> dict[str, Any]:
        chosen_model = self.vision_model if image_bytes else self.model
        prompt = (
            "Summarize this document in Korean (1-2 sentences) and extract up to 8 keywords. "
            'Return strict JSON: {"summary": "...", "keywords": ["..."]}.\n\n'
            f"Title: {title}\n"
            f"Body:\n{text[:6000]}"
        )
        payload: dict[str, Any] = {
            "model": chosen_model,
            "prompt": prompt,
            "stream": False,
            "format": "json",
        }
        if image_bytes:
            payload["images"] = [base64.b64encode(image_bytes).decode("ascii")]
        resp = self._http("POST", f"{self.host}/api/generate", payload)
        parsed = parse_reader_json(str(resp.get("response") or ""), fallback_text=text)
        return {
            "backend": self.name,
            "model": chosen_model,
            "summary": parsed["summary"],
            "keywords": parsed["keywords"],
        }
