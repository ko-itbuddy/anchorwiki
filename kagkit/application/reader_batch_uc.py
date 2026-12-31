"""Run and checkpoint one local-model read at a time."""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from hashlib import sha256
from pathlib import Path

from kagkit.domain.reader_batch import BatchItem, BatchResult, prompt_for, verify_result

Write = Callable[[str, str], None]


def _read_one(item: BatchItem, generate: Callable[[str], str]) -> BatchResult | None:
    for retry in (False, True):
        raw = generate(prompt_for(item, retry=retry))
        try:
            return verify_result(item, raw)
        except ValueError:
            continue
    return None


def _job(items: Sequence[BatchItem], model: str) -> str:
    payload = json.dumps([1, model, [[item.id, item.text] for item in items]], ensure_ascii=False)
    return sha256(payload.encode()).hexdigest()


def _saved(path: Path, job: str, items: Sequence[BatchItem]) -> list[BatchResult | None]:
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("job") != job:
        raise ValueError("checkpoint belongs to a different batch or model")
    saved = data.get("completed")
    if not isinstance(saved, list) or len(saved) > len(items):
        raise ValueError("invalid batch checkpoint")
    completed: list[BatchResult | None] = []
    for item, result in zip(items, saved):
        if result is not None:
            if not isinstance(result, dict) or result.keys() != {"id", "summary", "quote", "confidence"}:
                raise ValueError("invalid checkpoint result")
            if result["id"] != item.id or result["confidence"] != "heuristic":
                raise ValueError("invalid checkpoint item or confidence")
            result = verify_result(item, json.dumps({"summary": result["summary"], "quote": result["quote"]}))
        completed.append(result)
    return completed


def _sync_queue(path: Path, lines: list[str], write: Write) -> None:
    queue = "".join(lines)
    previous = path.read_text(encoding="utf-8") if path.exists() else ""
    if not queue.startswith(previous):
        raise ValueError("escalation queue does not belong to this checkpoint")
    if previous != queue or not path.exists():
        write(str(path), queue)


def _escalation(item: BatchItem) -> str:
    return json.dumps({
        "id": item.id, "reason": "response failed schema or verbatim verification twice",
        "confidence": "heuristic",
    }, ensure_ascii=False) + "\n"


def run_batch(
    items: Sequence[BatchItem], model: str, generate: Callable[[str], str],
    checkpoint: Path, queue: Path, write: Write,
) -> dict[str, object]:
    """The caller locks the checkpoint. The queue can be recovered from the committed results."""
    if len({item.id for item in items}) != len(items) or any(not item.id.strip() for item in items):
        raise ValueError("batch item IDs must be nonempty and unique")
    if checkpoint.resolve() == queue.resolve() or checkpoint.is_symlink() or queue.is_symlink():
        raise ValueError("checkpoint and escalation queue must be separate regular files")
    job = _job(items, model)
    completed = _saved(checkpoint, job, items)
    escalations = [_escalation(item) for item, result in zip(items, completed) if result is None]
    _sync_queue(queue, escalations, write)
    for item in items[len(completed):]:
        result = _read_one(item, generate)
        completed.append(result)
        write(str(checkpoint), json.dumps({"job": job, "completed": completed}, ensure_ascii=False) + "\n")
        if result is None:
            escalations.append(_escalation(item))
            _sync_queue(queue, escalations, write)
    return {"results": [result for result in completed if result is not None], "escalated": len(escalations)}
