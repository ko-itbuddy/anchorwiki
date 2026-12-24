"""CLI: uv run scripts/reader.py status | summarize --file PATH [--backend ...] [--model ...]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("reader")  # before an import that such a Python cannot do

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from kagkit.adapters.reader.cli_reader import (  # noqa: E402
    AgyCliReaderAdapter,
    CodexCliReaderAdapter,
    GeminiCliReaderAdapter,
    HaikuCliReaderAdapter,
)
from kagkit.adapters.reader.config import load_models_config  # noqa: E402
from kagkit.adapters.reader.ollama_reader import OllamaReaderAdapter  # noqa: E402
from kagkit.domain.redaction import mask_tree  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from kagkit.adapters.reader.rule_reader import RuleReaderAdapter  # noqa: E402


def _make_reader(backend: str, cfg: dict[str, dict[str, str]], model_override: str | None = None):
    b = backend.lower().strip()
    if b == "haiku":
        return HaikuCliReaderAdapter(model=model_override or cfg["claude"]["reader_model"])
    if b == "ollama":
        return OllamaReaderAdapter(
            host=cfg["ollama"]["host"],
            model=model_override or cfg["ollama"]["model"],
            vision_model=model_override or cfg["ollama"].get("vision_model", "llava:7b"),
        )
    if b == "codex":
        return CodexCliReaderAdapter(model=model_override or cfg["codex"]["reader_model"])
    if b == "agy":
        return AgyCliReaderAdapter(model=model_override or cfg["agy"]["reader_model"])
    if b == "gemini":
        return GeminiCliReaderAdapter(model=model_override or cfg["gemini"]["reader_model"])
    if b == "rule":
        return RuleReaderAdapter()
    raise ValueError(f"unknown reader backend: {backend!r}")


@plain_output()
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Inspect default agent models or summarize documents via pluggable ReaderPort."
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="Show default models for Claude, Codex, agy, and Ollama status.")

    p_sum = sub.add_parser("summarize", help="Summarize a text/markdown file and extract keywords.")
    p_sum.add_argument("--file", required=True, help="Input document path")
    p_sum.add_argument(
        "--backend",
        default=None,
        choices=["haiku", "ollama", "codex", "agy", "gemini", "rule"],
        help="Reader backend (default from agent-src/models.toml or KAG_READER_BACKEND)",
    )
    p_sum.add_argument("--model", default=None, help="Optional model override")
    p_sum.add_argument("--image", default=None, help="Optional unit image for vision-capable backends")

    args = parser.parse_args(argv)
    try:
        cfg = load_models_config(ROOT)
    except ValueError as exc:
        print(f"FAIL reader {exc}", file=sys.stderr)
        return 2

    if args.cmd == "status":
        ol = OllamaReaderAdapter(host=cfg["ollama"]["host"], model=cfg["ollama"]["model"])
        out = {
            "active_reader": cfg["reader"]["backend"],
            "ollama_reachable": ol.is_available(),
            "models": cfg,
        }
        print(json.dumps(out, ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    if args.cmd == "summarize":
        src = Path(args.file)
        if not src.is_file():
            print(f"FAIL reader summarize file not found: {src}", file=sys.stderr)
            return 2
        img_bytes = None
        if args.image:
            img_p = Path(args.image)
            if not img_p.is_file():
                print(f"FAIL reader summarize image not found: {img_p}", file=sys.stderr)
                return 2
            img_bytes = img_p.read_bytes()

        backend = args.backend or cfg["reader"]["backend"]
        try:
            reader = _make_reader(backend, cfg, model_override=args.model)
            result = reader.read_document(src.stem, src.read_text(encoding="utf-8"), image_bytes=img_bytes)
        except ValueError as exc:
            print(f"FAIL reader summarize {exc}", file=sys.stderr)
            return 2
        except Exception as exc:  # noqa: BLE001
            print(f"FAIL reader summarize {exc}", file=sys.stderr)
            return 1
        print(json.dumps(mask_tree(result), ensure_ascii=False, indent=2, sort_keys=True))
        return 0

    return 2


if __name__ == "__main__":
    raise SystemExit(main())
