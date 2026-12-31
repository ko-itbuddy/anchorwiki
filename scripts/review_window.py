"""Open the native window, or export its read-only queue as JSON."""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts._python import stop_if_too_old  # noqa: E402

stop_if_too_old("review_window", packages=True)

from kagkit.application.review_window_uc import ReviewWindow  # noqa: E402
from kagkit.domain.redaction import mask_tree, mask_values  # noqa: E402
from kagkit.domain.review_window import HumanSessionRequired, WindowItem, require_human  # noqa: E402
from scripts._wiring import close_snapshots, closes_snapshots, kb_or_exit, load_kb_context, make_evidence_adapters  # noqa: E402

MANIFEST = "rust/review_window/Cargo.toml"


def _display_available() -> bool:
    # On macOS and Windows eframe checks the native display during startup.
    return sys.platform in ("darwin", "win32") or bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))


def _binary() -> Path:
    name = "review_window.exe" if sys.platform == "win32" else "review_window"
    target = ROOT / "rust" / "review_window" / "target"
    for profile in ("release", "debug"):
        binary = target / profile / name
        if binary.is_file():
            return binary
    raise FileNotFoundError(
        f"검토 창을 먼저 빌드해 주세요. Build it with cargo build --locked --manifest-path {MANIFEST}"
    )


def _window(kb: str) -> ReviewWindow:
    ctx = load_kb_context(kb)
    return ReviewWindow(
        ctx.fs, ctx.pack, make_evidence_adapters(ctx.kb_dir), str(ctx.kb_dir), ctx.codec, str(ctx.dump_dir),
        ctx.clock, ctx.check_rows, ctx.peers.readable if ctx.peers else lambda rows: rows,
    )


def _queue_json(queue: list[WindowItem]) -> str:
    return json.dumps([asdict(item) for item in queue], ensure_ascii=False, indent=2)


def _launch(binary: Path, queue: list[WindowItem]) -> object:
    with TemporaryDirectory(prefix="anchorwiki-review-") as temporary:
        queue_path = Path(temporary) / "queue.json"
        verdict_path = Path(temporary) / "verdicts.json"
        queue_path.write_text(_queue_json(queue), encoding="utf-8")
        subprocess.run([str(binary), str(queue_path), str(verdict_path)], check=True)
        return json.loads(verdict_path.read_text(encoding="utf-8")) if verdict_path.is_file() else []


@closes_snapshots("review_window")
def _run(kb: str, *, export: bool) -> int:
    binary = None if export else _binary()
    folder = kb_or_exit("review_window", kb, reads=True)
    queue = _window(folder).queue()
    if binary is None:
        print(_queue_json(queue))
        return 0
    close_snapshots()
    raw = _launch(binary, queue)
    if raw == []:
        return 0
    require_human(os.environ, stdin_tty=sys.stdin.isatty(), display=_display_available())
    # Refresh source snapshots after the GUI closes before validating and writing.
    summary = _window(folder).apply(raw, queue, os.environ, stdin_tty=sys.stdin.isatty(), display=_display_available())
    print(json.dumps(mask_tree(summary), ensure_ascii=False))
    return int(summary["rejected"] != 0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="근거를 읽고 사실을 판정하는 데스크톱 검토 창")
    parser.add_argument("--kb", required=True, help="지식창고 경로 또는 이름")
    parser.add_argument("--export-queue", action="store_true", help="대기열을 읽어 JSON으로 출력")
    args = parser.parse_args(argv)
    try:
        if not args.export_queue:
            require_human(os.environ, stdin_tty=sys.stdin.isatty(), display=_display_available())
        return _run(args.kb, export=args.export_queue)
    except HumanSessionRequired as exc:
        print(exc, file=sys.stderr)
    except subprocess.CalledProcessError as exc:
        print(f"검토 창 실행 실패. Review window exited with code {exc.returncode}.", file=sys.stderr)
    except (OSError, ValueError, RuntimeError) as exc:
        print(mask_values(str(exc)), file=sys.stderr)
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
