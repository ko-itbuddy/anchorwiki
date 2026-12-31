"""CLI: uv run scripts/reader.py status | summarize --file PATH [--backend ...] [--model ...]"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("reader")  # before an import that such a Python cannot do

for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        _stream.reconfigure(encoding="utf-8", errors="replace")

from gungye_wiki.adapters.reader.cli_reader import (  # noqa: E402
    AgyCliReaderAdapter,
    CodexCliReaderAdapter,
    GeminiCliReaderAdapter,
    HaikuCliReaderAdapter,
)
from gungye_wiki.adapters.reader.config import load_models_config  # noqa: E402
from gungye_wiki.adapters.reader.ollama_reader import OllamaReaderAdapter  # noqa: E402
from gungye_wiki.adapters.fs import LocalFS  # noqa: E402
from gungye_wiki.adapters.system.file_lock import take_lock  # noqa: E402
from gungye_wiki.application.reader_batch_uc import run_batch  # noqa: E402
from gungye_wiki.domain.reader_batch import BatchItem  # noqa: E402
from gungye_wiki.domain.redaction import mask_tree, mask_values  # noqa: E402
from scripts._output import plain_output  # noqa: E402
from gungye_wiki.adapters.reader.rule_reader import RuleReaderAdapter  # noqa: E402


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


def _check_batch_files(*paths: Path) -> None:
    if any(path.is_symlink() or (path.exists() and not path.is_file()) for path in paths):
        raise ValueError("input, checkpoint, queue, and lock must be regular files")
    if len({path.resolve() for path in paths}) != len(paths):
        raise ValueError("input, checkpoint, queue, and lock must be separate files")
    stats = [path.stat() for path in paths if path.exists()]
    if len({(info.st_dev, info.st_ino) for info in stats}) != len(stats):
        raise ValueError("input, checkpoint, queue, and lock must be separate files")


def _read_batch_file(path: Path) -> str | None:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None


def _batch(args: argparse.Namespace, cfg: dict[str, dict[str, str]]) -> int:
    try:
        src, checkpoint = args.input, args.checkpoint
        queue = checkpoint.with_name(checkpoint.name + ".escalations.jsonl")
        lock = checkpoint.with_name(checkpoint.name + ".lock")
        _check_batch_files(src, checkpoint, queue, lock)
        items = []
        for line in src.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            raw = json.loads(line)
            if not isinstance(raw, dict) or raw.keys() != {"id", "text"} or not all(isinstance(value, str) for value in raw.values()):
                raise ValueError("each input line must be a JSON object with string id and text")
            items.append(BatchItem(raw["id"], raw["text"]))
        if args.backend == "codex-oss":
            if not args.model:
                raise ValueError("--model is required for codex-oss")
            reader: OllamaReaderAdapter | CodexCliReaderAdapter = CodexCliReaderAdapter(model=args.model, use_oss=True)
        else:
            host = cfg["ollama"]["host"]
            endpoint = urlsplit(host)
            if endpoint.hostname not in {"localhost", "127.0.0.1", "::1"} or endpoint.username or endpoint.scheme not in {"http", "https"}:
                raise ValueError("batch requires an Ollama loopback endpoint")
            model = args.model or cfg["ollama"]["model"]
            if model.casefold().endswith((":cloud", "-cloud")):
                raise ValueError("batch requires a local Ollama model")
            reader = OllamaReaderAdapter(host=host, model=model)
        with lock.open("a+b") as handle:
            take_lock(handle)
            _check_batch_files(src, checkpoint, queue, lock)
            write = LocalFS().replace_text
            result = run_batch(
                items, f"{args.backend}:{reader.model}", reader.generate_batch,
                read_checkpoint=lambda: _read_batch_file(checkpoint),
                write_checkpoint=lambda text: write(str(checkpoint), text),
                read_queue=lambda: _read_batch_file(queue),
                write_queue=lambda text: write(str(queue), text),
            )
    except (OSError, RuntimeError, ValueError) as exc:
        print(f"FAIL reader batch {mask_values(str(exc), words=True)}", file=sys.stderr)
        return 1
    print(json.dumps(mask_tree({**result, "queue": str(queue)}), ensure_ascii=False))
    return 0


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
        help="Reader backend (default from agent-src/models.toml or GUNGYE_WIKI_READER_BACKEND)",
    )
    p_sum.add_argument("--model", default=None, help="Optional model override")
    p_sum.add_argument("--image", default=None, help="Optional unit image for vision-capable backends")

    p_batch = sub.add_parser("batch", help="Read local JSONL items with a resumable checkpoint")
    p_batch.add_argument("--input", required=True, type=Path, help='JSONL with {"id":"…","text":"…"} on each line')
    p_batch.add_argument("--checkpoint", required=True, type=Path, help="Batch state file (also names the escalation queue)")
    p_batch.add_argument("--backend", choices=["ollama", "codex-oss"], default="ollama")
    p_batch.add_argument("--model")
    args = parser.parse_args(argv)
    try:
        cfg = load_models_config(ROOT)
    except ValueError as exc:
        print(f"FAIL reader {exc}", file=sys.stderr)
        return 2

    if args.cmd == "batch":
        return _batch(args, cfg)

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
