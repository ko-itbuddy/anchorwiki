"""Atomic local activity file (`<cache>/activity/current.json`) for live status and elapsed time.

Best-effort only: read-only or unavailable cache directories never fail an Gungye Wiki command.
"""

from __future__ import annotations

import json
import os
import time
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from gungye_wiki import __version__
from gungye_wiki.adapters.cache._paths import default_cache_dir
from gungye_wiki.domain.activity import action_label, extract_kb_arg


@dataclass
class CommandOutcome:
    """Mutable flag callers update before `track_command` exits."""

    ok: bool = True


def activity_file(cache_dir: Path | None = None) -> Path:
    base = default_cache_dir() if cache_dir is None else cache_dir
    return base / "activity" / "current.json"


def _write_atomic(target: Path, payload: dict[str, Any]) -> None:
    try:
        cache_root = target.parent.parent
        cache_root.parent.mkdir(parents=True, exist_ok=True)
        for folder in (cache_root, target.parent):
            folder.mkdir(mode=0o700, exist_ok=True)
        tmp = target.with_name(f".{target.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False)
        except Exception:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass
            raise
        os.replace(tmp, target)
    except OSError:
        return


def read_current(cache_dir: Path | None = None) -> dict[str, Any] | None:
    """Read the last recorded command activity object, or None when absent/invalid."""
    try:
        raw = activity_file(cache_dir).read_text(encoding="utf-8")
        data = json.loads(raw)
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


@contextmanager
def track_command(
    verb: str,
    argv: Sequence[str] | None = None,
    *,
    cache_dir: Path | None = None,
) -> Iterator[CommandOutcome]:
    """Record command start and completion atomically without writing to stdout or stderr."""
    target = activity_file(cache_dir)
    kb_label = extract_kb_arg(argv) if argv else ""
    label = action_label(verb)
    started_at = time.time()
    t0 = time.monotonic()
    outcome = CommandOutcome(ok=True)
    _write_atomic(
        target,
        {
            "state": "running",
            "pid": os.getpid(),
            "verb": verb,
            "label": label,
            "kb": kb_label,
            "version": __version__,
            "started_at": started_at,
        },
    )
    try:
        yield outcome
    except BaseException:
        outcome.ok = False
        raise
    finally:
        elapsed_ms = int(max(0.0, time.monotonic() - t0) * 1000)
        _write_atomic(
            target,
            {
                "state": "done" if outcome.ok else "failed",
                "pid": os.getpid(),
                "verb": verb,
                "label": label,
                "kb": kb_label,
                "version": __version__,
                "started_at": started_at,
                "finished_at": time.time(),
                "elapsed_ms": elapsed_ms,
                "ok": outcome.ok,
            },
        )
